"""Report pages: the index of every .html page under the configured roots, and the links between them.

Only indexed pages and the files they reference (stylesheets, scripts, images, fonts, linked PDF, Office and
CSV files) are served from a root; the rest of the folder stays unreachable. Pages written on one machine link the
template and their neighbours by file:///Users/<name>/... or file:///home/<name>/... URLs; those are read
as paths under the local home, so a page written on either machine resolves on the other, and the server
rewrites them to its own URLs on the way out.

A page carries the lesson tag when its head has <meta name="tidemark-kind" content="lesson"> (KIND_META).
The index lists unmarked pages in `pages` (/index.json); `entries` holds every listed page with its storage key, which
the library (library.py) turns into the one list of GET /api/items, a marked page with a `slug` (inplace_slug(url)) for
the lesson jobs. set_kind() adds or removes the marker line in a page's text and write_kind() writes it to the file
(the lesson tag in PATCH /api/items).

A page marked <meta name="tidemark-kind" content="app"> is an app of its own (the "apps" of GET /api/items): in
neither list, with a sidebar entry in the library app; its review record stays, so it can store its state there.

What a reader types into a page (comments, answers, notes) is stored on the server under the page's review id,
review_id(key) with the key its data-doc-id (its URL when it has none), so the record follows the page through a
move. Pages that share a data-doc-id are not synced; each scan warns about them once.
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, unquote

from .. import pagefile
from ..page import page_sessions

PAGE_EXT = {".html", ".htm"}
ASSET_EXT = {
    ".css", ".js", ".mjs", ".json", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".avif", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".webm", ".pdf",
    ".xlsx", ".docx", ".pptx", ".csv",
}
# Images a reader pastes into a comment box, by their first bytes; a page's pasted images live in <stem>.assets/
# beside it and are served with it (Index.is_allowed), though the page does not reference them.
PASTED_MAGIC = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF87a", ".gif"), (b"GIF89a", ".gif"))
PASTED_EXT = {".png", ".jpg", ".gif", ".webp"}
PASTED_DIR = ".assets"
SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "venv", "_site", "dist"}
# The one hidden folder name that is served: a repo's .sync, where agents save the pages a person reads
# (a git repo inside a root, such as ~/Documents/basenord). Hidden folders inside it stay private.
SERVED_DOT_DIRS = {".sync"}
# A repo's .sync and .agents folders as mirrored under the code root by Syncthing (no dot), and a repo's own .sync.
REPO_MIRRORS = {"sync", "agents", ".sync"}
REFRESH_S = 300  # background rescan interval
MISS_RESCAN_S = 10  # a 404 under a root triggers a rescan at most this often
RACY_NS = 50_000_000  # file times tick coarser than the clock: an mtime this close to a scan's start is unsettled

REF_RE = re.compile(r"""(?:src|href|poster|data)\s*=\s*["']([^"'#?]+)""", re.I)
COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.S)  # an HTML comment; one left open runs to the end
CSS_URL_RE = re.compile(r"""url\(\s*["']?([^"')#?]+)""", re.I)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
KIND_META = '<meta name="tidemark-kind" content="lesson">'
KIND_NAMES = ("tidemark-kind", "agent-pages-kind")  # the second from before the rename to Tidemark
KIND_HEAD = 20_000  # the marker is read from the start of the file only
META_RE = re.compile(r"<meta\b[^>]*>", re.I)
ATTR_RE = re.compile(r"""([a-zA-Z-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
DOC_ID_RE = re.compile(r"""<html\b[^>]*?\bdata-doc-id\s*=\s*["']([^"']*)["']""", re.I)
INPLACE_PREFIX = "page-"
PLACEHOLDER_ID = "report-slug"  # the data-doc-id of template/report.html, which no page keeps as its own
# A data-doc-id that /p/<id> answers for, matched on the path as sent: no percent sign, slash or leading dot, so an
# id never becomes a path. A page whose id has other characters keeps its path link only.
PAGE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._~-]{0,199}")
# A home folder in a file:// link: macOS /Users/<name>, Linux /home/<name>.
HOME_RE = re.compile(r"^/(?:Users|home)/[^/]+/")
# file:// URLs inside a page, up to the end of the attribute value (query and fragment excluded).
FILE_URL_RE = re.compile(r"""file://(/[^"'\s<>)?#]+)""")


def _attrs(tag: str) -> dict[str, str]:
    return {m.group(1).lower(): next(g for g in m.groups()[1:] if g is not None) for m in ATTR_RE.finditer(tag)}


def _is_kind_meta(tag: str) -> bool:
    return _attrs(tag).get("name", "").strip().lower() in KIND_NAMES


def page_kind(text: str) -> str:
    """'lesson' or 'app' when the start of the page carries the marker with that content, else 'report'."""
    for m in META_RE.finditer(text[:KIND_HEAD]):
        a = _attrs(m.group(0))
        if a.get("name", "").strip().lower() in KIND_NAMES:
            kind = a.get("content", "").strip().lower()
            return kind if kind in ("lesson", "app") else "report"
    return "report"


def page_icon(text: str) -> str:
    """The icon an app page asks for with <meta name="tidemark-icon" content="book-open">, else ''; the library app
    knows which names it can draw."""
    metas = (_attrs(m.group(0)) for m in META_RE.finditer(text[:KIND_HEAD]))
    return next((a.get("content", "").strip().lower() for a in metas if a.get("name", "").strip().lower() == "tidemark-icon"), "")


def set_kind(text: str, kind: str) -> str:
    """The page text with the marker line removed (report) or present once (lesson): right after
    <meta charset ...>, else right after <head>. ValueError when a lesson page has no head."""
    if kind not in ("lesson", "report"):
        raise ValueError("kind must be lesson or report")
    if kind == "report" and page_kind(text) == "app":  # made an app since the caller saw it as a lesson
        return text
    head = text[:KIND_HEAD]
    cut = [m for m in META_RE.finditer(head) if _is_kind_meta(m.group(0))]
    for m in reversed(cut):  # the tag and the line break after it, so no empty line is left
        end = m.end()
        if text[end:end + 2] == "\r\n":
            end += 2
        elif text[end:end + 1] == "\n":
            end += 1
        text = text[:m.start()] + text[end:]
    if kind == "report":
        return text
    head = text[:KIND_HEAD]
    charset = next((m for m in META_RE.finditer(head) if "charset" in _attrs(m.group(0))), None)
    anchor = charset or re.search(r"<head\b[^>]*>", head, re.I)
    if anchor is None:
        raise ValueError("the page has no <head>")
    nl = "\r\n" if "\r\n" in head else "\n"
    return text[:anchor.end()] + nl + KIND_META + text[anchor.end():]


def write_kind(real: Path, kind: str) -> bool:
    """Add or remove the marker in a page file, keeping its mode and date; False when it already has that kind.
    ValueError when a lesson page has no head. Written under the page's lock, as `tidemark page` writes."""
    def change(raw: bytes) -> bytes | None:
        text = raw.decode("utf-8", errors="surrogateescape")
        if page_kind(text) == kind:
            return None
        return set_kind(text, kind).encode("utf-8", errors="surrogateescape")

    return pagefile.rewrite(real, change, keep_date=True)  # the page keeps its date in the lists


def inplace_slug(url: str) -> str:
    """The slug of a lesson page in the lesson jobs and in old links: a fixed prefix and a short hash of its URL."""
    return INPLACE_PREFIX + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def review_key(doc_id: str | None, url: str) -> str:
    """What a page's review is stored under: its data-doc-id (the template's placeholder does not count), else its URL."""
    return doc_id if doc_id and doc_id != PLACEHOLDER_ID else url


def page_id_ok(doc_id: str | None) -> bool:
    """Whether a data-doc-id can stand in a permanent link /p/<id>."""
    return bool(doc_id) and doc_id != PLACEHOLDER_ID and PAGE_ID_RE.fullmatch(doc_id) is not None


def file_doc_id(path: Path) -> str | None:
    """The data-doc-id a page file carries now (entities decoded), as the index reads it; None when it has none or
    is gone."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(KIND_HEAD)
    except OSError:
        return None
    m = DOC_ID_RE.search(head)
    return html.unescape(m.group(1)) if m else None


def review_id(key: str) -> str:
    """The review record of a key, safe as a file name and in /api/reviews/<id>."""
    return "r" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def pasted_ext(data: bytes) -> str | None:
    """The file extension of a PNG, JPEG, GIF or WebP image judged by its first bytes; None for anything else."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return next((ext for magic, ext in PASTED_MAGIC if data.startswith(magic)), None)


def hidden(parts) -> bool:
    """Whether a path under a root, as its segments, sits in a folder the server never serves or lists: a dot
    segment other than .sync, or one of SKIP_DIRS. A file's own name counts too (dotfiles stay private)."""
    return any(skipped_dir(p) for p in parts)


def skipped_dir(name: str) -> bool:
    return (name.startswith(".") and name not in SERVED_DOT_DIRS) or name in SKIP_DIRS


def servable(path: Path, roots: dict[str, Path], data_dir: Path,
             known: dict[Path, bool] | None = None) -> tuple[str, Path] | None:
    """The first root (in config order) that may serve a file, and the file's path under it, judged on the file
    the path resolves to after every symlink: inside the resolved root, with no hidden() segment below it, and
    outside the server's data folder. None for anything else, so a link whose own path is harmless but whose
    target is private or outside every root is refused. The server (pages, assets, listing) and tidemark url and
    open share this one check. known keeps, for one scan, which folders lie in the data folder: a folder is then
    looked up once, not once per file in it."""
    real = _resolve(path)
    if known is None:
        private = in_folder(real, data_dir)
    else:
        private = known.get(real.parent)
        if private is None:
            private = known[real.parent] = in_folder(real.parent, data_dir)
    if private:
        return None
    for name, root in roots.items():
        try:
            rel = real.relative_to(_resolve(Path(root)))
        except ValueError:
            continue
        if not hidden(rel.parts):
            return name, rel
    return None


def in_folder(real: Path, folder: Path) -> bool:
    """Whether a resolved path is a folder or lies in it, the folder resolved too (symlinks and ..). Folders are
    compared by identity as well, since a disk that ignores case (a Mac's) opens one folder under many spellings
    and resolving a path keeps the spelling given."""
    if real.is_relative_to(_resolve(folder)):
        return True
    fid = _folder_id(folder)
    return fid is not None and any(_folder_id(p) == fid for p in (real, *real.parents))


def _folder_id(path: Path) -> tuple[int, int] | None:
    """The device and inode of a file or folder, the same under every spelling of its path; None when it is missing."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _under(path: Path, folder: Path) -> Path | None:
    """path relative to folder, or None; tries the path as given and resolved (symlinked roots)."""
    for p in (path, _resolve(path)):
        for f in (folder, _resolve(folder)):
            try:
                return p.relative_to(f)
            except ValueError:
                continue
    return None


def _resolve(p: Path) -> Path:
    try:
        return p.resolve()
    except OSError:
        return p


class Site:
    """What the server publishes: roots, the repo template and the folders that alias it; never its data folder."""

    def __init__(self, roots: dict[str, Path], template: Path, aliases: list[Path], data_dir: Path,
                 home: Path | None = None, lessons_dir: Path | None = None):
        self.lessons_dir = lessons_dir  # only for the old addresses of its pages (Index.lesson)
        self.roots = {name: Path(p) for name, p in roots.items()}
        self.data_dir = Path(data_dir)
        self.template = Path(template)
        self.aliases = [Path(a) for a in aliases]
        self.home = Path(home or Path.home())

    def local_path(self, file_url_path: str) -> Path:
        """The local file for the path part of a file:// URL written on this or the other machine."""
        p = unquote(file_url_path)
        m = HOME_RE.match(p)
        if m:
            return self.home / p[m.end():]
        return Path(p)

    def template_file(self, path: Path) -> Path | None:
        """The repo template file that stands for a path in the template or in one of its aliases."""
        for folder in (self.template, *self.aliases):
            rel = _under(path, folder)
            if rel is not None and ".." not in rel.parts:
                return self.template / rel
        return None

    def url_for(self, path: Path) -> str | None:
        """Server URL path of a local file, or None when the server does not publish it."""
        t = self.template_file(path)
        if t is not None:
            return "/_template/" + quote(t.relative_to(self.template).as_posix())
        url = None
        for name, root in self.roots.items():
            rel = _under(path, root)
            if rel is not None:
                here = f"/{name}/" + quote(rel.as_posix())
                if not hidden(rel.parts):
                    return here
                url = url or here  # a later root may lie in the folder this one hides
        return url

    def rewrite(self, text: str) -> str:
        """Replace the file:// links of a page by server URLs where the server publishes the target."""
        def sub(m: re.Match) -> str:
            url = self.url_for(self.local_path(m.group(1)))
            return url if url is not None else m.group(0)
        return FILE_URL_RE.sub(sub, text)

    def target(self, ref: str, page_dir: Path) -> Path | None:
        """A src/href value of a page as a local path, or None for external and site-absolute links."""
        ref = ref.strip()
        if ref.lower().startswith("file://"):
            return self.local_path(ref[len("file://"):])
        ref = unquote(ref)
        if re.match(r"^[a-z][a-z0-9+.-]*:", ref, re.I) or ref.startswith("/"):
            return None
        return page_dir / ref

    def display(self, path: Path) -> str:
        try:
            return "~/" + path.relative_to(self.home).as_posix()
        except ValueError:
            return path.as_posix()

    def servable(self, path: Path, known: dict[Path, bool] | None = None) -> tuple[str, Path] | None:
        return servable(path, self.roots, self.data_dir, known)

    def listed(self, path: Path) -> bool:
        return not any(_under(path, f) is not None for f in self.aliases)


def area_of(root: str, rel: Path) -> str:
    """Group label for the app: the top folder under the root; for a repo's mirrored .sync or .agents
    folder (<org>/<repo>/sync/...), the folders before it, at most two."""
    parts = rel.parts[:-1]
    if not parts:
        return root
    for i, p in enumerate(parts[:3]):
        if p in REPO_MIRRORS and i:
            return "/".join(parts[:i])
    return parts[0]


class Index:
    def __init__(self, site: Site):
        self.site = site
        self.lock = threading.Lock()
        self.pages: list[dict] = []  # listed report pages, newest first
        self.entries: list[dict] = []  # every listed page, marked or not, with its key, doc_id, sessions and file
        self.allowed: set[Path] = set()  # resolved paths that may be served
        self.keys: dict[str, list[str]] = {}  # review key -> URLs of the listed pages carrying it
        self.reviews: dict[str, str] = {}  # review id of a page -> its key
        self.page_keys: dict[Path, tuple[str, str]] = {}  # resolved page file -> (its key, its URL)
        self.served: list[dict] = []  # the entries and, in the same form, the pages that are part of another
        self.warned: set[str] = set()  # keys already reported as shared
        self.built = 0.0
        self.last_miss_scan = 0.0
        self.scan_lock = threading.RLock()  # one scan at a time, so an older scan never overwrites a newer one
        self.scan_started = 0  # time.time_ns() at the start of the last scan
        self.stamps: dict[str, int] | None = None  # mtime_ns of every folder walked and page file read, at that scan

    def scan(self) -> None:
        with self.scan_lock:
            self._scan()

    def _scan(self) -> None:
        site = self.site
        data = _folder_id(site.data_dir)  # left out of the walk, which stats every folder it visits anyway
        known: dict[Path, bool] = {}  # folder -> whether it lies in the data folder (servable())
        started = time.time_ns()
        stamps: dict[str, int] = {}
        pages, allowed, entries = [], set(), []
        keys: dict[str, list[str]] = {}
        reviews: dict[str, str] = {}
        page_keys: dict[Path, tuple[str, str]] = {}
        listed: set[Path] = set()  # a page reached through a symlink as well is listed once, under its target
        found_pages: list[tuple[Path, dict, str | None, list]] = []  # listing candidates, in walk order
        below_of: dict[Path, set[Path]] = {}  # page file -> the page files it links in a folder below its own
        served: list[dict] = []
        for name, root in site.roots.items():
            if not root.is_dir():
                continue
            rroot = root.resolve()
            for dirpath, dirnames, filenames in os.walk(rroot):
                dirnames[:] = [d for d in dirnames if not skipped_dir(d)]
                try:
                    folder = os.stat(dirpath)
                except OSError:
                    continue
                if (folder.st_dev, folder.st_ino) == data:
                    dirnames.clear()
                    continue
                stamps[dirpath] = folder.st_mtime_ns  # a file added, removed or renamed here changes it
                for fn in filenames:
                    if Path(fn).suffix.lower() not in PAGE_EXT or fn.startswith((".", "~")) or ".sync-conflict-" in fn:
                        continue
                    p = Path(dirpath) / fn
                    try:
                        st = p.stat()
                        text = p.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    stamps[str(p)] = st.st_mtime_ns  # a page rewritten in place (another data-doc-id) changes it
                    real = p.resolve()
                    found = site.servable(real, known)
                    if found is None:
                        continue  # a symlink into a hidden or the data folder or out of every root: never served or listed
                    allowed.add(real)
                    for ref in REF_RE.findall(text):
                        self._allow_asset(site.target(ref, p.parent), allowed, known)
                    # Pages without an id it links in a folder below its own are part of it. Its links are read
                    # from the page's own folder, as the browser reads them at its URL, whichever path (the file
                    # or a symlink to it) the walk meets first; a link inside an HTML comment does not count.
                    below = below_of.setdefault(real, set())
                    for ref in REF_RE.findall(COMMENT_RE.sub("", text)):
                        target = site.target(ref, real.parent)
                        if target is None or target.suffix.lower() not in PAGE_EXT:
                            continue
                        try:
                            t = target.resolve()
                        except (OSError, RuntimeError):  # a symlink loop (RuntimeError before Python 3.13)
                            continue
                        if t.parent != real.parent and t.parent.is_relative_to(real.parent):
                            below.add(t)
                    if real in listed or not site.listed(real):
                        continue
                    listed.add(real)
                    m = TITLE_RE.search(text[:200_000])
                    title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""
                    home_root, rel = found  # the target's own URL, the one tidemark url prints
                    entry = {
                        "title": title or p.stem,
                        "url": f"/{home_root}/" + quote(rel.as_posix()),
                        "path": site.display(site.roots[home_root] / rel),
                        "mtime": st.st_mtime,
                        "root": home_root,
                        "area": area_of(home_root, rel),
                        "kind": page_kind(text),
                        "icon": page_icon(text),
                    }
                    d = DOC_ID_RE.search(text[:KIND_HEAD])
                    doc_id = html.unescape(d.group(1)) if d else None
                    found_pages.append((real, entry, doc_id, page_sessions(text[:KIND_HEAD])))
        # Listing is decided after the walk. A page without an id of its own that a listed page links, in a folder
        # below that page's, is part of it: served but not listed. A link always goes deeper, so the shallower pages
        # settle first; a page hidden this way hides nothing.
        own_id = {real for real, entry, doc_id, _ in found_pages if review_key(doc_id, entry["url"]) != entry["url"]}
        part_of: set[Path] = set()
        for real, *_ in sorted(found_pages, key=lambda f: len(f[0].parts)):
            if real not in part_of:
                part_of |= below_of[real] - own_id
        for real, entry, doc_id, sessions in found_pages:
            key = review_key(doc_id, entry["url"])
            full = {**entry, "key": key, "doc_id": doc_id, "file": real, "slug": None, "sessions": sessions}
            served.append(full)
            if real in part_of and entry["kind"] != "app":  # an app stays one whichever page links it
                continue
            keys.setdefault(key, []).append(entry["url"])
            if entry["kind"] == "lesson":
                full["slug"] = inplace_slug(entry["url"])
            elif entry["kind"] != "app":
                pages.append(entry)
            reviews[review_id(key)] = key
            page_keys[real] = (key, entry["url"])
            entries.append(full)
        pages.sort(key=lambda d: d["mtime"], reverse=True)
        shared = {k: sorted(u) for k, u in keys.items() if len(u) > 1}
        for k in sorted(set(shared) - self.warned):
            print(f"tidemark serve: data-doc-id {k!r} is used by {len(shared[k])} pages, so their comments are not "
                  f"synced: {', '.join(shared[k])}", file=sys.stderr, flush=True)
        with self.lock:
            self.pages, self.allowed, self.built = pages, allowed, time.time()
            self.entries, self.stamps, self.scan_started = entries, stamps, started
            self.keys, self.reviews, self.page_keys, self.warned = keys, reviews, page_keys, set(shared)
            self.served = served

    def changed(self) -> bool:
        """Whether a folder or page under the roots changed since the last scan, judged by their mtimes. A stamp
        taken within RACY_NS of that scan's start counts as changed, since a write in the same clock tick as the
        scan's stat keeps the same mtime (the next scan then settles it)."""
        with self.lock:
            stamps, started = self.stamps, self.scan_started
        if stamps is None:
            return True
        for path, ns in stamps.items():
            if ns >= started - RACY_NS:
                return True
            try:
                if os.stat(path).st_mtime_ns != ns:
                    return True
            except OSError:
                return True
        return False

    def refresh(self, since: int) -> None:
        """Scan unless a scan started after since (time.time_ns()); concurrent callers share one scan."""
        with self.scan_lock:
            if self.scan_started <= since:
                self.scan()

    def _allow_asset(self, target: Path | None, allowed: set, known: dict[Path, bool], depth: int = 0) -> None:
        if target is None or target.suffix.lower() not in ASSET_EXT:
            return
        try:
            real = target.resolve()
            if real in allowed or not real.is_file():
                return
        except OSError:
            return
        if self.site.servable(real, known) is None:
            return  # the template has its own route; hidden folders and anything outside the roots have none
        allowed.add(real)
        if real.suffix.lower() == ".css" and depth < 3:
            try:
                css = real.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return
            for ref in CSS_URL_RE.findall(css):
                self._allow_asset(self.site.target(ref, real.parent), allowed, known, depth + 1)

    def _rescan_on_miss(self) -> bool:
        """Rescan for something the index does not know (a page just written), at most every MISS_RESCAN_S."""
        with self.lock:
            stale = time.time() - self.last_miss_scan > MISS_RESCAN_S
            if stale:
                self.last_miss_scan = time.time()
        if stale:
            self.scan()
        return stale

    def is_allowed(self, real: Path) -> bool:
        if self.site.servable(real) is None:
            return False
        with self.lock:
            if real in self.allowed or self._pasted(real):
                return True
        if self._rescan_on_miss():
            with self.lock:
                return real in self.allowed or self._pasted(real)
        return False

    def _pasted(self, real: Path) -> bool:
        """An image pasted into a page's comments: <stem>.assets/<image> beside an allowed page <stem>.html."""
        folder = real.parent
        if real.suffix.lower() not in PASTED_EXT or not folder.name.endswith(PASTED_DIR):
            return False
        stem = folder.name[:-len(PASTED_DIR)]
        return any(folder.parent / (stem + ext) in self.allowed for ext in PAGE_EXT)

    def review_of(self, real: Path) -> dict | None:
        """The review record of a listed page: {id, key, shared: the other pages with its key}; None for others."""
        with self.lock:
            found = self.page_keys.get(real)
            if found is None:
                return None
            key, url = found
            return {"id": review_id(key), "key": key, "shared": [u for u in self.keys.get(key, []) if u != url]}

    def review_target(self, rid: str) -> dict | None:
        """The key and pages of a review id ({key, urls}), rescanning once for an id it does not know."""
        for attempt in (0, 1):
            with self.lock:
                key = self.reviews.get(rid)
                if key is not None:
                    return {"key": key, "urls": list(self.keys.get(key, []))}
            if attempt or not self._rescan_on_miss():
                return None
        return None

    def _catch_up(self) -> None:
        """Scan when anything under the roots changed since the last scan."""
        asked = time.time_ns()
        if self.changed():
            self.refresh(asked)

    def permalink(self, doc_id: str) -> list[str]:
        """The URLs of the pages whose data-doc-id is doc_id, for /p/<id>, marked or not.
        Any change under the roots since the last scan (a page written, moved, renamed or edited) rescans first,
        with no rate limit, since a stale answer would send the reader to the wrong page or hide a duplicate; and
        each page found must still carry the id when read now, else the index rescans again."""
        if not page_id_ok(doc_id):
            return []

        def look() -> list[tuple[str, Path]]:
            with self.lock:
                return [(e["url"], e["file"]) for e in self.entries if e["key"] == doc_id]

        self._catch_up()
        found = look()
        if not all(file_doc_id(f) == doc_id for _, f in found):  # changed after that check
            self.refresh(time.time_ns())
            found = [(u, f) for u, f in look() if file_doc_id(f) == doc_id]
        return sorted(u for u, _ in found)

    def snapshot(self) -> dict:
        """The unmarked pages (/index.json); GET /api/items lists every page."""
        with self.lock:
            return {"pages": list(self.pages), "built": self.built}

    def all_entries(self) -> list[dict]:
        """Every listed page, marked or not: the index fields plus key, doc_id, sessions, file and slug."""
        with self.lock:
            return list(self.entries)

    def urls_of(self, key: str) -> list[str]:
        with self.lock:
            return list(self.keys.get(key, []))

    def lesson(self, slug: str) -> dict | None:
        """The served page a former lesson address names, as an entry (all_entries()), listed or part of another page:
        <lessons_dir>/<slug>/index.html unless it has an id of its own that is not the slug, else the one page whose
        data-doc-id is the slug, else the page whose inplace_slug(url) it is. None when there is no such page or
        several, since a wrong one would get the lesson's comments. Old links, the old review address, lesson jobs and
        the migration all ask here."""
        if slug in ("", ".", "..") or "/" in slug:
            return None
        self._catch_up()
        with self.lock:
            served = self.served
        if self.site.lessons_dir is not None:
            own = _resolve(self.site.lessons_dir / slug / "index.html")
            page = next((e for e in served if e["file"] == own), None)
            if page is not None and page["key"] in (slug, page["url"]):
                return page
        found = [e for e in served if e["key"] == slug] or [e for e in served if inplace_slug(e["url"]) == slug]
        return found[0] if len(found) == 1 else None

    def page_file(self, url: str) -> tuple[Path, str] | None:
        """The file behind a page's server URL and its root name, when the URL names a page that may be served
        under a root. None for anything else (no such root, '..', hidden folders, other file types), judged on
        the requested path and on the file it resolves to (servable())."""
        name, _, rest = unquote(url).lstrip("/").partition("/")
        root = self.site.roots.get(name)
        rel = Path(rest)
        if root is None or not rest or ".." in rel.parts or hidden(rel.parts) or rel.suffix.lower() not in PAGE_EXT:
            return None
        try:
            real = (root / rel).resolve()
        except OSError:
            return None
        if real.suffix.lower() not in PAGE_EXT or self.site.servable(real) is None or not real.is_file() \
                or not self.is_allowed(real):
            return None
        return real, name

    def loop(self) -> None:
        while True:
            time.sleep(REFRESH_S)
            try:
                self.scan()
            except Exception as e:  # noqa: BLE001 - keep serving the last index
                print(f"tidemark serve: rescan failed: {e}", file=sys.stderr, flush=True)
