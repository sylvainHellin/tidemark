"""tidemark new | session | open | url | tags | meta | drain: create pages, record the sessions that wrote them,
open them in the Mac browser, print their links.

On the Mac, `open` runs macOS `open -g` directly, so the browser gets the tab without coming to the front.
On another machine (a home server), `open` writes a JSON request into the queue folder of the config's
[remote_open] table, which a file sync (Syncthing) carries to the Mac; there a LaunchAgent runs
`tidemark drain` when the folder changes, waits for the page itself to arrive, opens it and deletes the request.
Without [remote_open], `open` on Linux falls back to xdg-open.

A page under the served roots opens from the server (its base_url link) once the server serves the current version,
so what the reader types into it syncs between devices; otherwise, after OPEN_WAIT_S or at once when the server is
unreachable, the file itself opens and its comments stay in that browser.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

from .config import Config
from . import pagefile
from .page import current_session, page_sessions, report_page, with_session
from .server.reports import in_folder, servable

IS_MAC = platform.system() == "Darwin"
# Paths a file sync never carries inside the synced folders.
UNSYNCED_PARTS = {".stversions", ".stfolder"}
# What a queued request may open; anything else (an .app, a .command) is refused on the Mac.
OPENABLE = {".html", ".htm", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
WAIT_S = 120  # how long one drain run waits for pages still in transit
STALE_S = 24 * 3600  # requests older than this are dropped unopened
OPEN_WAIT_S = 15  # how long `open` waits for the server to serve the current version of a page
PAGE_SUFFIXES = {".html", ".htm"}


def die(msg: str, code: int = 1):
    print(f"tidemark: {msg}", file=sys.stderr)
    sys.exit(code)


def state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").expanduser()
    return base / "tidemark" / "open"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def mac_path_for(cfg: Config, path: Path) -> Path | None:
    """Map a resolved local path to its Mac path, or None when no synced folder holds it."""
    for local_root, mac_root in cfg.remote_open.synced:
        try:
            rel = path.relative_to(local_root.resolve())
        except ValueError:
            continue
        if UNSYNCED_PARTS & set(rel.parts):
            return None
        return mac_root / rel
    return None


def synced_hint(cfg: Config) -> str:
    folders = ", ".join(str(a) for a, _ in cfg.remote_open.synced) or "(none configured)"
    return f"save it in a folder the sync mirrors to the Mac: {folders}"


# ------------------------------------------------------------------------- new


def cmd_new(cfg: Config, args) -> None:
    """A page from the template. A page index.html takes its folder's name as id, and a page in lessons_dir the
    config's lesson_theme."""
    dest = Path(args.path).expanduser().absolute()
    if dest.exists():
        die(f"{dest} already exists; refusing to overwrite")
    theme = args.theme or (cfg.lesson_theme if in_folder(dest.resolve(), cfg.lessons_dir) else cfg.theme)
    page = report_page(args.title, args.id or (dest.parent.name if dest.stem == "index" else dest.stem),
                       cfg.theme_css(theme), cfg.vim_default,
                       args.session or current_session())
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(dest, "x", encoding="utf-8") as f:
            f.write(page)
    except FileExistsError:
        die(f"{dest} already exists; refusing to overwrite")
    if not IS_MAC and cfg.remote_open.synced and mac_path_for(cfg, dest.resolve()) is None:
        print(f"tidemark: warning: {dest} does not reach the Mac; {synced_hint(cfg)}", file=sys.stderr)
    print(dest)


# --------------------------------------------------------------------- session


def cmd_session(cfg: Config, args) -> None:
    """Print the ids of the sessions that wrote a page, one per line, oldest first; --add appends one first."""
    path = Path(args.path).expanduser()
    try:
        page = path.read_text(encoding="utf-8")
    except OSError as e:
        die(f"{path}: {e.strerror or e}")
    if args.add is not None:
        session = args.add or current_session()
        if not session:
            die("no session id: pass one to --add or set TIDEMARK_SESSION")
        try:  # under the page's lock, as `tidemark page` writes
            pagefile.rewrite(path, lambda data: with_session(data, session))
            page = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            die(f"{path}: {getattr(e, 'strerror', None) or e}")
        if session not in page_sessions(page):
            die(f"{path}: no <meta charset> line to put the session after")
    for session in page_sessions(page):
        print(session)


# ------------------------------------------------------------------------ open


def fetch_status(cfg: Config, path: str) -> dict | None:
    """The server's GET /api/pages/status for a page path: None when it does not serve the page,
    OSError when it cannot be reached."""
    url = f"{cfg.base_url}/api/pages/status?url={quote(path, safe='')}"
    try:
        with urllib.request.urlopen(url, timeout=4) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise OSError(f"HTTP {e.code}") from e
    except ValueError as e:
        raise OSError(f"bad answer: {e}") from e


def served_url(cfg: Config, real: Path, fetch=None, wait: float = OPEN_WAIT_S, sleep=time.sleep) -> tuple[str | None, list[str]]:
    """The server link of a page once the server serves this version of it, or None; and notes for the user."""
    fetch = fetch or fetch_status
    if real.suffix.lower() not in PAGE_SUFFIXES:
        return None, []
    try:
        url = page_url(cfg, real)
    except ValueError:
        return None, []
    path = url[len(cfg.base_url):]
    digest = sha256(real)
    deadline = time.monotonic() + wait
    while True:
        try:
            st = fetch(cfg, path)
        except OSError as e:
            return None, [f"the server at {cfg.base_url} is unreachable ({e}), so the file opens and comments stay in this browser"]
        if st and st.get("sha256") == digest:
            notes = []
            if st.get("shared"):
                notes.append(f"this page's data-doc-id is also used by {', '.join(st['shared'])}, so its comments "
                             "do not sync; give the page its own data-doc-id")
            return url, notes
        if time.monotonic() >= deadline:
            return None, [f"the server does not serve the current version after {wait:.0f} s, "
                          "so the file opens and comments stay in this browser"]
        sleep(1)


def warn(notes: list[str]) -> None:
    for n in notes:
        print(f"tidemark: {n}", file=sys.stderr)


CSS_LINK = re.compile(r"<link\b[^>]*\bhref=[\"'][^\"']*report\.css[\"']", re.I)
JS_SCRIPT = re.compile(r"<script\b[^>]*\bsrc=[\"'][^\"']*report\.js[\"']", re.I)


def template_notes(path: Path) -> list[str]:
    """A page that links the template's report.css but not its report.js renders the styles without the page's bar
    (search, comments, Export, Send to agent), and the app shows its reduced bar instead; say so."""
    if path.suffix.lower() not in PAGE_SUFFIXES:
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if CSS_LINK.search(text) and not JS_SCRIPT.search(text):
        return [f"warning: {path.name} links report.css but not report.js, so it has no search, comments, Export or "
                "Send to agent; add <script src=\".../report.js\"></script> next to the stylesheet link"]
    return []


def cmd_open(cfg: Config, args) -> None:
    target = Path(args.path).expanduser().absolute()
    if not target.is_file():
        die(f"{target} is not a file")
    warn(template_notes(target))
    if IS_MAC:
        url, notes = served_url(cfg, target.resolve())
        warn(notes)
        sys.exit(subprocess.call(["open", "-g", url or str(target)]))

    ro = cfg.remote_open
    if not (ro.queue and ro.synced):
        opener = shutil.which("xdg-open")
        if opener:
            url, notes = served_url(cfg, target.resolve())
            warn(notes)
            sys.exit(subprocess.call([opener, url or str(target)]))
        die("no browser here and no [remote_open] queue in the config; see config.example.toml")

    real = target.resolve()
    mac = mac_path_for(cfg, real)
    if mac is None:
        die(f"{target} is not in a folder the sync mirrors to the Mac; {synced_hint(cfg)}")
    if real.suffix.lower() not in OPENABLE:
        die(f"{real.suffix or 'files without an extension'} cannot be opened remotely; "
            f"allowed: {' '.join(sorted(OPENABLE))}")

    url, notes = served_url(cfg, real)
    warn(notes)
    now = time.time()
    req_id = f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime(now))}-{secrets.token_hex(4)}"
    request = {
        "id": req_id,
        "server_path": str(real),
        "mac_path": str(mac),
        "sha256": sha256(real),
        "size": real.stat().st_size,
        "time": now,
        "time_iso": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)),
        "host": socket.gethostname(),
    }
    if url:
        request["url"] = url  # the Mac opens the server's copy at once, without waiting for the file
    ro.queue.mkdir(parents=True, exist_ok=True)
    final = ro.queue / f"{req_id}.json"
    part = ro.queue / f".{req_id}.json.part"  # hidden and not .json, so drain never reads it half-written
    part.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
    os.replace(part, final)
    if url:
        print(f"queued for the Mac: {url}")
        print("it opens there within seconds, from the server, so comments sync between devices")
    else:
        print(f"queued for the Mac: {mac}")
        print("it opens there once the sync has delivered the page (usually a few seconds)")


# ----------------------------------------------------------------------- drain


class Drain:
    def __init__(self, cfg: Config):
        ro = cfg.remote_open
        if not ro.queue:
            die("remote_open.queue is not set in the config, so there is no queue to drain")
        self.queue = ro.queue
        self.mac_home = ro.mac_home or Path.home()
        self.log_path = ro.log or Path.home() / "Library/Logs/tidemark-open.log"
        self.state = state_dir()

    def log(self, msg: str) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


def is_request(p: Path) -> bool:
    n = p.name
    return p.is_file() and n.endswith(".json") and not n.startswith((".", "~")) and ".sync-conflict-" not in n


def remove(p: Path) -> None:
    try:
        p.unlink()
    except FileNotFoundError:
        pass


class Done:
    """Ids already opened, so a request the sync delivers twice opens once."""

    def __init__(self, state: Path):
        self.path = state / "opened.txt"
        try:
            self.ids = self.path.read_text().split()
        except FileNotFoundError:
            self.ids = []

    def __contains__(self, req_id: str) -> bool:
        return req_id in self.ids

    def add(self, req_id: str) -> None:
        self.ids = (self.ids + [req_id])[-500:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("\n".join(self.ids) + "\n")
        os.replace(tmp, self.path)


def load_request(p: Path) -> dict | None:
    try:
        req = json.loads(p.read_text(encoding="utf-8"))
        req["id"], req["mac_path"], req["time"] = str(req["id"]), str(req["mac_path"]), float(req["time"])
        return req
    except (OSError, ValueError, KeyError, TypeError):
        return None


def check(req: dict) -> str:
    """'ok' when the page on disk is the one requested, 'missing', or 'other' (a different version)."""
    target = Path(req["mac_path"])
    try:
        if not target.is_file():
            return "missing"
        if req.get("sha256") and sha256(target) == req["sha256"]:
            return "ok"
        return "other"
    except OSError:
        return "missing"


def settled(target: Path) -> bool:
    try:
        a = target.stat()
        time.sleep(1)
        b = target.stat()
    except OSError:
        return False
    return a.st_size == b.st_size and a.st_mtime == b.st_mtime and a.st_size > 0


def request_url(cfg: Config, req: dict) -> str | None:
    """The server link a request carries, when it points at the configured server (a synced folder must not
    be a way to open any web address on the Mac)."""
    url = req.get("url")
    if not isinstance(url, str) or not cfg.base_url:
        return None
    a, b = urlsplit(url), urlsplit(cfg.base_url)
    if (a.scheme, a.netloc) != (b.scheme, b.netloc) or not a.path.startswith("/"):
        return None
    return url


def open_on_mac(d: Drain, p: Path, req: dict, done: Done, note: str = "", url: str | None = None) -> None:
    target = url or Path(req["mac_path"])
    rc = subprocess.call(["/usr/bin/open", "-g", str(target)])
    if rc == 0:
        done.add(req["id"])
        d.log(f"opened {target} (request {req['id']} from {req.get('host', '?')}){note}")
    else:
        d.log(f"open failed with exit {rc}: {target} (request {req['id']}); dropped")
    remove(p)


def cmd_drain(cfg: Config, _args) -> None:
    if not IS_MAC:
        die("drain runs on the Mac only")
    import fcntl

    d = Drain(cfg)
    d.state.mkdir(parents=True, exist_ok=True)
    d.queue.mkdir(parents=True, exist_ok=True)
    lock = open(d.state / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return  # another run is draining; it rescans the queue until it is empty

    done = Done(d.state)
    start = time.time()
    waiting_logged: set[str] = set()
    while True:
        pending = []
        for p in sorted(d.queue.iterdir()):
            if not is_request(p):
                continue
            req = load_request(p)
            if req is None:
                d.log(f"unreadable request {p.name}; dropped")
                remove(p)
                continue
            if req["id"] in done:
                remove(p)
                continue
            age = time.time() - req["time"]
            if age > STALE_S:
                d.log(f"stale request {req['id']} ({age / 3600:.0f} h old) for {req['mac_path']}; dropped")
                remove(p)
                continue
            target = Path(req["mac_path"])
            if target.suffix.lower() not in OPENABLE or not target.is_relative_to(d.mac_home):
                d.log(f"refused request {req['id']}: {target} is not an openable file under {d.mac_home}")
                remove(p)
                continue
            url = request_url(cfg, req)
            if url:
                open_on_mac(d, p, req, done, url=url)
                continue
            state = check(req)
            if state == "ok" and settled(target):
                open_on_mac(d, p, req, done)
                continue
            pending.append((p, req, state))

        if not pending:
            return
        if time.time() - start >= WAIT_S:
            for p, req, state in pending:
                if state == "other" and settled(Path(req["mac_path"])):
                    open_on_mac(d, p, req, done, note=f"; content differs from the request after {WAIT_S} s, opened what is there")
                else:
                    d.log(f"page not here after {WAIT_S} s: {req['mac_path']} (request {req['id']}); retrying on the next run")
            return
        for p, req, state in pending:
            if req["id"] not in waiting_logged:
                waiting_logged.add(req["id"])
                d.log(f"waiting for {req['mac_path']} ({state}, request {req['id']})")
        time.sleep(2)


# ------------------------------------------------------------------------- url


def page_url(cfg: Config, path: Path) -> str:
    """The server link of a file under one of the configured roots (raises ValueError otherwise), judged as the
    server judges it: on the file the path resolves to after every symlink (reports.servable)."""
    real = path.expanduser().absolute().resolve()
    found = servable(real, cfg.roots, cfg.data_dir)
    if found is not None:
        name, rel = found
        return f"{cfg.base_url}/{name}/{quote(rel.as_posix())}"
    if in_folder(real, cfg.data_dir):
        raise ValueError(f"{real} is in the server's data folder ({cfg.data_dir}), which the server does not serve")
    if any(real.is_relative_to(root.resolve()) for root in cfg.roots.values()):
        raise ValueError(f"{real} sits in a hidden or skipped folder (only a repo's .sync is served), "
                         "which the server does not serve")
    roots = ", ".join(f"{k}={v}" for k, v in cfg.roots.items()) or "none configured"
    raise ValueError(f"{real} is outside the served roots ({roots}), so it has no link")


def page_id(real: Path) -> str | None:
    """The page's own data-doc-id as written (entities decoded), or None."""
    from .server.reports import DOC_ID_RE
    try:
        m = DOC_ID_RE.search(real.read_text(encoding="utf-8", errors="replace")[:20000])
    except OSError:
        return None
    return html.unescape(m.group(1)) if m else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # the 302 surfaces as an HTTPError, its Location unread


def fetch_permalink(cfg: Config, doc_id: str) -> tuple[int, str]:
    """The server's answer to HEAD /p/<id>, not followed: (status, Location); for a 409, the pages that share the
    id (its Link headers) in place of the Location. OSError when the server cannot be reached."""
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(f"{cfg.base_url}/p/{doc_id}", method="HEAD")
    try:
        with opener.open(req, timeout=4) as r:
            return r.status, ""
    except urllib.error.HTTPError as e:
        if e.code == 409:
            return e.code, ", ".join(re.findall(r"<([^>]*)>", ", ".join(e.headers.get_all("Link") or [])))
        return e.code, e.headers.get("Location", "")
    except (urllib.error.URLError, TimeoutError) as e:
        raise OSError(str(getattr(e, "reason", e))) from e


def permalink(cfg: Config, real: Path, fetch=None) -> tuple[str | None, list[str]]:
    """The permanent link /p/<data-doc-id> of a page when it has its own id and the server sends that link to this
    very file, else None; and notes for the user on why it falls back."""
    from .server.reports import page_id_ok
    doc_id = page_id(real)
    if not page_id_ok(doc_id):
        return None, []
    fetch = fetch or fetch_permalink
    link = f"{cfg.base_url}/p/{doc_id}"
    try:
        status, loc = fetch(cfg, doc_id)
    except OSError as e:
        return None, [f"the server at {cfg.base_url} is unreachable ({e}), so this is the path link"]
    direct = page_url(cfg, real)
    if status == 302:
        parts = urlsplit(urljoin(link, loc))
        if parts.fragment.startswith("/r/"):  # the app's reader, #/r/<the page's server path, encoded once more>
            parts = parts._replace(path=parts.path.rstrip("/") + "/" + unquote(parts.fragment[len("/r/"):]))
        target = parts._replace(query="", fragment="").geturl()
        if target == direct:
            return link, []
        return None, [f"the server sends {link} to {urlsplit(target).path}, not to this page, so this is the path "
                      "link; give the page its own data-doc-id"]
    if status == 404:
        return None, [f"the server does not know the data-doc-id {doc_id} yet, so this is the path link"]
    if status == 409:
        path = urlsplit(direct).path
        others = ", ".join(u for u in (s.strip() for s in loc.split(",")) if u and u != path)
        return None, [f"the data-doc-id {doc_id} is also used by another page{f' ({others})' if others else ''}, "
                      "so this is the path link; give each page its own data-doc-id"]
    return None, [f"the server answers {status} for {link}, so this is the path link"]


def cmd_url(cfg: Config, args) -> None:
    real = Path(args.path).expanduser().absolute().resolve()
    if not real.is_file():
        die(f"{real} is not a file")
    try:
        url = page_url(cfg, real)
    except ValueError as e:
        die(str(e))
    if real.suffix.lower() not in PAGE_SUFFIXES:
        print("tidemark: warning: the server serves only pages and the files they link", file=sys.stderr)
    elif not getattr(args, "direct", False):
        link, notes = permalink(cfg, real)
        warn(notes)
        url = link or url
    warn(template_notes(real))
    print(url)


# ------------------------------------------------------------------------- items


def page_items(cfg: Config, real: Path) -> dict:
    """The read/archived state of a page's data-item-id elements, {id: {s, at}}, as the reader left it: from the server
    (its review record, which every device syncs to), else from the record in the data folder on this machine."""
    from .server.reports import DOC_ID_RE, review_id, review_key
    import html as _html
    m = DOC_ID_RE.search(real.read_text(errors="replace")[:20000])
    url = page_url(cfg, real)
    rid = review_id(review_key(_html.unescape(m.group(1)) if m else None, url[len(cfg.base_url):]))
    try:
        with urllib.request.urlopen(f"{cfg.base_url}/api/reviews/{rid}", timeout=4) as r:
            rec = json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:  # the server has not listed the page yet, so nobody has marked anything on it
            return {}
        die(f"the server refused the page's state ({e.code}: {e.read().decode(errors='replace')[:200]})")
    except (urllib.error.URLError, OSError) as e:
        data = cfg.data_dir
        if not data.is_dir():
            die(f"the server at {cfg.base_url} is unreachable ({e}) and this machine holds no copy of its data")
        local = data / "review" / "pages" / f"{rid}.json"
        rec = json.loads(local.read_text()) if local.is_file() else {}
    items = (rec.get("data") or {}).get("items") or {}
    return {k: v for k, v in items.items() if isinstance(v, dict)}


def cmd_items(cfg: Config, args) -> None:
    real = Path(args.path).expanduser().absolute().resolve()
    if not real.is_file():
        die(f"{real} is not a file")
    try:
        items = page_items(cfg, real)
    except ValueError as e:
        die(str(e))
    if args.json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return
    for k, v in items.items():
        if args.state == "all" or v.get("s") == args.state:
            print(k)


# ------------------------------------------------------------------------- rounds


def _rounds_page(cfg: Config, real: Path) -> tuple[str, str]:
    """A page's server link and the id its rounds are kept under. ValueError: a page the server does not serve."""
    from .server.reports import review_id, review_key
    url = page_url(cfg, real)
    return url, review_id(review_key(page_id(real), url[len(cfg.base_url):]))


def _from_server(cfg: Config, path: str, local, what: str):
    """GET <base_url><path> (local(None) turns its body into the answer; local(data folder) answers from this
    machine's copy of the server's data when the server is unreachable); a 404 answers None."""
    try:
        with urllib.request.urlopen(f"{cfg.base_url}{path}", timeout=4) as r:
            return local(None, r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        die(f"the server refused {what} ({e.code}: {e.read().decode(errors='replace')[:200]})")
    except (urllib.error.URLError, OSError) as e:
        data = cfg.data_dir
        if not data.is_dir():
            die(f"the server at {cfg.base_url} is unreachable ({e}) and this machine holds no copy of its data")
        return local(data, None)


def page_rounds(cfg: Config, real: Path) -> tuple[str, list[dict]]:
    """A page's server link and its rounds, newest first (server/rounds.py: what each Send to agent sent): from the
    server, else from the data folder on this machine. A page without a data-doc-id of its own keeps them under its
    URL, as Send to agent keys it. ValueError: a page the server does not serve."""
    from .server import rounds
    url, rid = _rounds_page(cfg, real)
    found = _from_server(cfg, f"/api/rounds?page={rid}", lambda data, body: json.loads(body)["rounds"]
                         if data is None else rounds.list_rounds(rid, data)[::-1], "the page's rounds")
    return url, found or []


def _round_text(cfg: Config, real: Path, rid: str, spec: str, found: dict) -> tuple[str, list[str]]:
    """The heading and the text lines of one side of a --diff: round <spec>, or the page file now ("live")."""
    from .server import rounds
    if spec == "live":
        return f"live page, {real}", rounds.page_text(real.read_bytes())
    rnd = found.get(int(spec)) if rounds.ROUND_RE.match(spec) else None
    data = rnd and _from_server(cfg, f"/api/rounds/{rid}/{spec}", lambda d, body: body if d is None else
                                (rounds.get(rid, spec, d) or (None, None, None))[2], f"round {spec}")
    if data is None:
        die(f"the page has no round {spec}" + (f" (its rounds: 1 to {max(found)})" if found else ""))
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(rnd["at"]))
    return f"round {spec}, {when}", rounds.page_text(data)


def rounds_diff(cfg: Config, real: Path, spec: str) -> list[str]:
    """`tidemark rounds --diff`: N..M, N.. or N..live (round N against the page file now), N (N-1..N)."""
    from .server import rounds
    url, rid = _rounds_page(cfg, real)
    found = {r["n"]: r for r in page_rounds(cfg, real)[1]}
    parts = spec.split("..")
    if len(parts) > 2 or not all(p == "" or p == "live" or rounds.ROUND_RE.match(p) for p in parts) \
            or parts[0] in ("", "live"):
        die(f"--diff takes N, N..M or N..live (N, M: round numbers), not {spec!r}")
    if len(parts) == 1:
        if parts[0] == "1":
            die("round 1 has no round before it: compare it with another (--diff 1..M) or the live page (1..live)")
        parts = [str(int(parts[0]) - 1), parts[0]]
    old = _round_text(cfg, real, rid, parts[0], found)
    new = _round_text(cfg, real, rid, parts[1] or "live", found)
    return [f"--- {old[0]}", f"+++ {new[0]}"] + (rounds.text_diff(old[1], new[1]) or ["(no change in the page text)"])


def rounds_grep(cfg: Config, real: Path, words: list[str]) -> list[dict]:
    """`tidemark rounds --grep`: the rounds whose page or export holds every word, newest first, with their hits."""
    from .server import rounds
    url, rid = _rounds_page(cfg, real)
    q = " ".join(" ".join(words).split())
    found = _from_server(cfg, f"/api/rounds?page={rid}&q={quote(q)}", lambda data, body: json.loads(body)["rounds"]
                         if data is None else rounds.search(rid, q, data), "the search") or []
    return [{**r, "view": f"{url}?round={r['n']}"} for r in found]


def cmd_rounds(cfg: Config, args) -> None:
    real = Path(args.path).expanduser().absolute().resolve()
    if not real.is_file():
        die(f"{real} is not a file")
    try:
        if args.diff is not None:
            print("\n".join(rounds_diff(cfg, real, args.diff)))
            return
        if args.grep:
            hits = rounds_grep(cfg, real, args.grep)
            if args.json:
                print(json.dumps(hits, indent=2, ensure_ascii=False))
                return
            for r in hits:
                when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["at"]))
                for h in r["hits"]:
                    print(f"{r['n']}  {when}  {h['in']}  {h['snippet']}")
            return
        url, found = page_rounds(cfg, real)
    except ValueError as e:
        die(str(e))
    found = [{**r, "view": f"{url}?round={r['n']}"} for r in found]
    if args.json:
        print(json.dumps(found, indent=2, ensure_ascii=False))
        return
    for r in found:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["at"]))
        print(f"{r['n']}  {when}  {','.join(r['sends'])}  {r['view']}")


# ------------------------------------------------------------------------- tags


class _Unreachable(Exception):
    """The server does not answer, or does not list the page yet; the message says so."""


def _server_json(cfg: Config, path: str, body: dict | None = None):
    """GET (or PATCH with body) <base_url><path> and its JSON answer. _Unreachable: no server there."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{cfg.base_url}{path}", data=data, method="PATCH" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        try:
            raw = json.loads(raw).get("error") or raw
        except (ValueError, AttributeError):
            pass
        die(f"the server refused the change ({e.code}: {str(raw)[:200]})")
    except (urllib.error.URLError, OSError) as e:
        raise _Unreachable(f"the server at {cfg.base_url} is unreachable ({e}), so nothing changed") from e


def _listed(cfg: Config, real: Path, wait: float = OPEN_WAIT_S) -> dict:
    """The page's row in /api/items, waiting for a page the server has not seen yet. The row must be this very page: a
    copy elsewhere that reuses its data-doc-id is not it, and a page whose data-doc-id several pages share is refused,
    as the app refuses it. ValueError: a page the server does not serve."""
    url, rid = _rounds_page(cfg, real)
    path = unquote(url[len(cfg.base_url):])
    deadline = time.monotonic() + wait
    while True:
        listing = _server_json(cfg, "/api/items")
        if path in {unquote(a["url"]) for a in listing.get("apps", [])}:
            die(f"{url} is an app (its tidemark-kind marker), which has no tags")
        item = next((i for i in listing["items"]
                     if i["id"] == rid and path in {unquote(u) for u in [i["url"], *i.get("shared", [])]}), None)
        if item is not None:
            break
        if time.monotonic() >= deadline:
            raise _Unreachable(f"the server does not list {url} (a new page shows up once the server has scanned it)")
        try:
            fetch_status(cfg, path)  # asking for a page it does not know makes the server look for it
        except OSError:
            pass
        time.sleep(1)
    if item.get("shared"):
        die(f"data-doc-id {page_id(real)!r} is used by several pages: {', '.join([item['url'], *item['shared']])}; "
            "give each its own id first")
    return item


def page_tags(cfg: Config, real: Path, add: list[str], remove: list[str]) -> dict:
    """A page's {id, url, tags} after adding and removing tags through the server's PATCH api/items/<id> with
    add_tags and remove_tags, so a tag set meanwhile (in the app, say) stays: the server keeps them in its items.json
    and writes the lesson marker into the file for the lesson tag. A tag both added and removed is removed.
    The lesson tag alone needs no server: without one its marker is written into the file here."""
    from .server.library import LESSON_TAG, norm_tags
    from .server.reports import page_kind, write_kind
    url, rid = _rounds_page(cfg, real)
    gone = norm_tags(remove)
    add = [t for t in norm_tags(add) if t not in gone]
    try:
        item = _listed(cfg, real)
        if any(t not in item["tags"] for t in add) or any(t in item["tags"] for t in gone):
            item = _server_json(cfg, f"/api/items/{rid}", {"add_tags": add, "remove_tags": gone})
    except _Unreachable as e:
        if {*add, *gone} != {LESSON_TAG}:
            die(str(e))
        if page_kind(real.read_text(encoding="utf-8", errors="replace")) == "app":
            die(f"{real} is an app (its tidemark-kind marker), which has no tags")
        write_kind(real, "lesson" if add else "report")
        print(f"tidemark: the lesson tag is set in the file; its other tags are unknown here: {e}", file=sys.stderr)
        return {"id": rid, "url": url, "tags": add}
    return {"id": rid, "url": url, "tags": item["tags"]}


def cmd_tags(cfg: Config, args) -> None:
    real = Path(args.path).expanduser().absolute().resolve()
    if not real.is_file():
        die(f"{real} is not a file")
    try:
        found = page_tags(cfg, real, args.add, args.remove)
    except ValueError as e:
        die(str(e))
    print(json.dumps(found, indent=2, ensure_ascii=False) if args.json else ", ".join(found["tags"]))


# ------------------------------------------------------------------------- meta


META = ("title", "topic", "summary", "projects", "status")


def cmd_meta(cfg: Config, args) -> None:
    """Print what the library keeps about a page, after setting the fields given through the server's
    PATCH api/items/<id>, as the app's dialog does."""
    real = Path(args.path).expanduser().absolute().resolve()
    if not real.is_file():
        die(f"{real} is not a file")
    patch = {k: v for k in META if (v := getattr(args, k)) is not None}
    if "projects" in patch:
        patch["projects"] = [p for p in patch["projects"] if p]  # --project "" clears them
    try:
        item = _listed(cfg, real)
        if patch:
            item = _server_json(cfg, f"/api/items/{item['id']}", patch)
    except (ValueError, _Unreachable) as e:
        die(str(e))
    found = {k: item[k] for k in META}
    if args.json:
        print(json.dumps({"id": item["id"], "url": cfg.base_url + item["url"], **found}, indent=2, ensure_ascii=False))
        return
    for k, v in found.items():
        print(f"{k}: {', '.join(v) if isinstance(v, list) else v or ''}".rstrip())
