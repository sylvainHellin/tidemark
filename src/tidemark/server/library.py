"""The one list of pages: every page under the server's roots, each with one status and general tags, plus the projects
and areas of the Obsidian vault. No framework, stdlib + PyYAML.

Paths come from the config through configure():
  DATA     server state: review sync, inbox, jobs, items.json (data_dir, by default <lessons_dir>/_data)
  VAULT    the vault whose 01-projects/ and 02-areas/ notes are the projects (vault; None: no projects)

A project's folders are its note's `repo:` and the folders listed under `pages:` (one path or a list). A page
under one of them, or under a folder a symlink directly inside one points to (a repo's .sync and .agents), belongs to
that project, the deepest folder winning, until its own `projects` are set by hand.

The pages are the .html files under the roots (reports.Index, handed over by attach_pages()). One whose head carries the
lesson marker has the tag "lesson", read from and written to the file; nothing else sets a lesson apart.

What the reader sets lives in items.json in the data folder, keyed by the page's storage key (reports.review_key: its
data-doc-id, else its URL): {status, tags, projects, topic, summary, title?, sent_at?, updated}. A page that keeps its
data-doc-id keeps its status and tags through a move. Statuses are open (the default), sent, done and archived; a sent
page whose file changed after sent_at is listed as open again.

items.json is written only by a PATCH and by mark_sent (Send to agent, or the page's export: mark_exported), with the
fields they set, and by the one-time migrations (migrate_items(), migrate.py). The older _data/pages.json (URL-keyed, so
its fields were lost on a move and inherited by a new page at an old URL) is never read for the list; `tidemark
migrate-items` moves it into items.json once.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import yaml

from . import reports

DATA = Path.home() / ".local/share/tidemark/lessons/_data"  # replaced by configure()
VAULT: Path | None = None
PROJECT_DIRS = ("02-areas", "01-projects")
CLOSED = {"done", "archived", "completed", "cancelled", "dropped"}

DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})")
PAGES_META = DATA / "pages.json"  # the older store of the marked pages, URL-keyed: read only by migrate_items()
ITEMS = DATA / "items.json"
STATUSES = ("open", "sent", "done", "archived")
SETTABLE = ("open", "done", "archived")  # sent is set by a send or an export (mark_sent), never by PATCH
OLD_STATUS = {"learning": "open", "understood": "done", "archived": "archived"}
EDITABLE = {"title", "topic", "summary", "projects", "tags", "status"}
TAG_DELTA = ("add_tags", "remove_tags")  # PATCH api/items/<id>: tags to add and to remove, instead of the whole list
LESSON_TAG = "lesson"

_lock = threading.RLock()
_pages = None  # the report page index (reports.Index)


def configure(vault: Path | None, data_dir: Path) -> None:
    """Point the library at the configured vault and data folder."""
    global DATA, VAULT, PAGES_META, ITEMS
    DATA = Path(data_dir)
    PAGES_META = DATA / "pages.json"
    ITEMS = DATA / "items.json"
    VAULT = Path(vault) if vault else None
    _reg_cache.update(key=None, projects=[], real=[])


def attach_pages(index) -> None:
    """The page index whose pages make the list (None: no pages)."""
    global _pages
    _pages = index


# ---------- registry ----------

def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + " …"


_reg_cache: dict = {"key": None, "projects": [], "real": []}
_FRONT = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.S)
_WIKI = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")


def _note_files() -> list[Path]:
    out = []
    if VAULT is None:
        return out
    for sub in PROJECT_DIRS:
        d = VAULT / sub
        if d.is_dir():
            out += sorted(d.glob("*.md"), key=lambda p: p.stem.lower())
    return out


def _first_line(body: str) -> str:
    """The note's first prose line after the title, wikilinks reduced to their label."""
    for line in body.splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "!", "|", ">", "-", "```")):
            return _WIKI.sub(lambda m: m.group(2) or m.group(1), line)
    return ""


def _folders(fm: dict) -> list[str]:
    """The note's folders as written: `repo:`, then each path under `pages:`."""
    pages = fm.get("pages")
    out: list[str] = []
    for v in [fm.get("repo"), *(pages if isinstance(pages, list) else [pages])]:
        v = v.strip() if isinstance(v, str) else ""
        if v and v not in out:
            out.append(v)
    return out


def _real_folders(folders: list[str]) -> list[Path]:
    """Each folder as it resolves, and where every symlink directly inside it points to."""
    out: list[Path] = []
    for f in folders:
        p = Path(f).expanduser()
        out.append(p.resolve())
        try:
            out += [c.resolve() for c in p.iterdir() if c.is_symlink() and c.is_dir()]
        except OSError:
            pass
    return out


def registry_projects() -> list[dict]:
    """Open projects and areas from the vault (02-areas, then 01-projects), re-read when a note changes.
    The id is the note name, so a page links to [[<id>]] in Obsidian terms."""
    files = _note_files()
    key = tuple((p.name, p.stat().st_mtime) for p in files)
    if _reg_cache["key"] != key:
        out, real = [], []
        for f in files:
            m = _FRONT.match(f.read_text(errors="replace"))
            try:
                fm = (yaml.safe_load(m.group(1)) if m else None) or {}
            except yaml.YAMLError:
                fm = {}
            if not isinstance(fm, dict):
                fm = {}
            status = str(fm.get("status") or "").strip() or None
            if status and status.lower() in CLOSED:
                continue
            folders = _folders(fm)
            real.append((f.stem, _real_folders(folders)))
            out.append({
                "id": f.stem,
                "status": status,
                "type": fm.get("type") or ("area" if f.parent.name == "02-areas" else "project"),
                "path": str(fm.get("repo") or "") or None,
                "folders": folders,
                "note": str(f.relative_to(VAULT)),
                "notes": _clip(_first_line(m.group(2) if m else f.read_text(errors="replace")), 280),
            })
        _reg_cache.update(key=key, projects=out, real=real)
    return _reg_cache["projects"]


def folder_project(path: Path) -> str | None:
    """The open project whose folders hold `path` (the deepest folder wins; on a tie, the first note)."""
    registry_projects()
    real = Path(path).resolve()
    best, depth = None, -1
    for pid, folders in _reg_cache["real"]:
        for f in folders:
            if (f == real or f in real.parents) and len(f.parts) > depth:
                best, depth = pid, len(f.parts)
    return best


def project_ids() -> set[str]:
    return {p["id"] for p in registry_projects()}


def _count(page: Path) -> dict:
    try:
        text = page.read_text(errors="replace")
    except OSError:
        return {"sections": 0, "questions": 0, "figures": 0}
    main = text.split("<main", 1)[-1]
    return {
        "sections": len(re.findall(r"<h2[\s>]", main)),
        "questions": len(re.findall(r'data-type="(?:text|choice|multi)"', main)),
        "figures": len(re.findall(r"<figure[\s>]", main)),
    }


def read_meta(slug: str) -> dict | None:
    """The slug, title, url and file of the page a lesson job names (Index.lesson), None when there is no such page."""
    e = _pages.lesson(slug) if _pages is not None else None
    if e is None:
        return None
    title = (_items().get(e["key"]) or {}).get("title") or e["title"]
    return {"slug": reports.inplace_slug(e["url"]), "title": title, "url": e["url"], "file": e["file"]}


# ---------- the store: _data/items.json ----------

class MetaError(ValueError):
    pass


class SharedKey(MetaError):
    """Several pages carry the same data-doc-id, so one entry would stand for all of them."""


def norm_tags(tags) -> list[str]:
    """Tags as stored and shown: lower case, inner spaces collapsed, no empties, no repeats, in the given order."""
    out: list[str] = []
    for t in tags or []:
        t = " ".join(str(t).split()).lower()
        if t and t not in out:
            out.append(t)
    return out


def _status(value) -> str:
    """A stored or legacy status as one of STATUSES: learning -> open, understood -> done; anything else open."""
    v = str(value or "").strip().lower()
    return v if v in STATUSES else OLD_STATUS.get(v, "open")


def _read_items(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def _items() -> dict:
    """The stored entries by key ({} while nothing has been set)."""
    with _lock:
        return _read_items(ITEMS) or {}


def old_fields(old) -> dict:
    """The fields an entry of pages.json (or a former lesson.json, migrate.py) gives, as items.json holds them."""
    if not isinstance(old, dict):
        return {}
    entry = {}
    if "status" in old:
        entry["status"] = _status(old["status"])
    if isinstance(old.get("tags"), list):
        entry["tags"] = [t for t in norm_tags(old["tags"]) if t != LESSON_TAG]
    if isinstance(old.get("projects"), list):
        entry["projects"] = [str(p) for p in old["projects"]]
    for k in ("title", "topic", "summary"):
        if isinstance(old.get(k), str) and old[k].strip():
            entry[k] = old[k]
    return entry


def _store(items: dict, key: str, patch: dict, now: float) -> dict:
    """Merge `patch` into the stored entry of a page."""
    entry = items.setdefault(key, {})
    entry.update(patch, updated=now)
    if entry.get("status") != "sent":
        entry.pop("sent_at", None)
    return entry


def mark_sent(key: str, at: float | None = None) -> dict:
    """Status sent from now (Send to agent); the page is open again once its file changes after `at`."""
    with _lock:
        items = _items()
        now = time.time()
        entry = _store(items, key, {"status": "sent", "sent_at": now if at is None else at}, now)
        _write_json(ITEMS, items)
        return entry


class MigrationError(RuntimeError):
    pass


def migrate_items(index) -> list[str]:
    """Move _data/pages.json into items.json once: each URL that names a page of `index` gives its fields to that
    page's entry (understood -> done, learning -> open), never over a field the entry has; a URL with no page now, or
    one whose data-doc-id several pages share, is dropped. pages.json is then renamed pages.json.migrated, so a second
    run finds nothing. The report, one line each. MigrationError: pages.json unreadable, or a .migrated already there."""
    done = PAGES_META.with_name(PAGES_META.name + ".migrated")
    with _lock:
        if not PAGES_META.exists():
            return [f"nothing to migrate: {PAGES_META} does not exist"]
        if done.exists():
            raise MigrationError(f"{done} already exists; move it away to migrate {PAGES_META} again")
        try:
            old = json.loads(PAGES_META.read_text())
        except (OSError, ValueError) as e:
            raise MigrationError(f"cannot read {PAGES_META}: {e}") from e
        if not isinstance(old, dict):
            raise MigrationError(f"{PAGES_META} is not a JSON object")
        keys = {e["url"]: e["key"] for e in index.all_entries()}
        items = _items()
        report, changed = [], False
        for url, fields in old.items():
            key = keys.get(url)
            if key is None:
                report.append(f"dropped {url}: no page at this URL now")
                continue
            if len(index.urls_of(key)) > 1:
                report.append(f"dropped {url}: data-doc-id {key!r} is used by several pages")
                continue
            entry = items.get(key) or {}
            new = {k: v for k, v in old_fields(fields).items() if k not in entry}
            if new:
                items[key] = {**entry, **new}
                changed = True
            report.append(f"migrated {url} -> {key}: " + (", ".join(f"{k}={v}" for k, v in new.items()) or "nothing new"))
        if changed:
            _write_json(ITEMS, items)
        PAGES_META.rename(done)
        report.append(f"renamed {PAGES_META} to {done.name}")
        return report


# ---------- the one list ----------

def _created(file: Path, mtime: float) -> str:
    """The date a page's name starts with (its folder's for an index.html), else the day of its last change."""
    m = DATE_PREFIX.match(file.parent.name if file.stem == "index" else file.name)
    return m.group(1) if m else time.strftime("%Y-%m-%d", time.localtime(mtime))


def _item(base: dict, entry: dict, lesson: bool, known: set[str], folder: str | None = None,
          file: Path | None = None) -> dict:
    """One row of the list: the page's own fields under its entry (its items.json entry). Its projects are
    the entry's when set, else the project whose folders hold the page. A sent page whose file is newer than its
    sent_at is listed as open; its `file` is read again for that, since the index rescans only every few minutes
    and the agent's answer should reopen the page at once."""
    tags = [t for t in norm_tags(entry.get("tags") or []) if t != LESSON_TAG] + ([LESSON_TAG] if lesson else [])
    if "projects" in entry:
        projects = [str(p) for p in entry.get("projects") or []]
    else:
        projects = [folder] if folder else []
    item = {
        **base,
        "id": reports.review_id(base["key"]),
        "title": entry.get("title") or base["title"],
        "status": _status(entry.get("status")),
        "tags": tags,
        "projects": projects,
        "unknown_projects": [p for p in projects if p not in known],
        "topic": str(entry.get("topic") or ""),
        "summary": str(entry.get("summary") or ""),
    }
    if item["status"] == "sent":
        sent_at = float(entry.get("sent_at") or 0)
        if file is not None:
            try:
                item["mtime"] = max(item["mtime"], file.stat().st_mtime)
            except OSError:
                pass
        if item["mtime"] > sent_at:
            item["status"] = "open"
        else:
            item["sent_at"] = sent_at
    item["changed"] = max(item["mtime"], float(entry.get("updated") or 0))
    return item


def _page_bases(entries: list[dict]) -> list[tuple[dict, str | None, Path]]:
    out = []
    for e in entries:
        base = {k: e[k] for k in ("key", "url", "title", "path", "mtime", "root", "area", "slug", "doc_id", "sessions")}
        base.update(created=_created(Path(e["file"]), e["mtime"]),
                    shared=[u for u in _pages.urls_of(e["key"]) if u != e["url"]])
        if e["slug"]:
            base["counts"] = _count(Path(e["file"]))
        out.append((base, folder_project(Path(e["file"])), Path(e["file"])))
    return out


def list_items(apps: bool = False) -> list[dict]:
    """Every page, newest change first; reads the stores and writes nothing. The pages marked as apps are in no list
    (listing has them apart); apps=True adds them, to find one by its id or key."""
    entries = _pages.all_entries() if _pages is not None else []
    return _items_of([e for e in entries if apps or e["kind"] != "app"])


def listing() -> tuple[list[dict], list[dict]]:
    """GET /api/items: the pages of list_items, and the pages marked as apps by title ({url, title, path, changed, icon}),
    both from one scan, so a page whose marker changes is always in exactly one of them."""
    entries = _pages.all_entries() if _pages is not None else []
    apps = [{"url": e["url"], "title": e["title"], "path": e["path"], "changed": e["mtime"], "icon": e["icon"]}
            for e in entries if e["kind"] == "app"]
    apps.sort(key=lambda a: (a["title"].casefold(), a["url"]))
    return _items_of([e for e in entries if e["kind"] != "app"]), apps


def _items_of(entries: list[dict]) -> list[dict]:
    known = project_ids()
    with _lock:
        items = _items()
        out = [_item(b, items.get(b["key"]) or {}, b["slug"] is not None, known, folder, file)
               for b, folder, file in _page_bases(entries)]
    out.sort(key=lambda i: i["changed"], reverse=True)
    return out


def get_item(rid: str) -> dict | None:
    return next((i for i in list_items(apps=True) if i["id"] == rid), None)


def _check(patch: dict) -> dict:
    if not isinstance(patch, dict):
        raise MetaError("the body must be a JSON object")
    bad = set(patch) - EDITABLE
    if bad:
        raise MetaError(f"not editable: {', '.join(sorted(bad))}")
    out = dict(patch)
    if "status" in out:
        if out["status"] == "sent":
            raise MetaError("sent is set by Send to agent or an export, not by hand")
        if out["status"] not in SETTABLE:
            raise MetaError(f"status must be one of {', '.join(SETTABLE)}")
    if "projects" in out:
        projects = out["projects"]
        if not isinstance(projects, list) or not all(isinstance(p, str) for p in projects):
            raise MetaError("projects must be a list of project ids")
        unknown = [p for p in projects if p not in project_ids()]
        if unknown:
            raise MetaError(f"not an open project or area in the vault: {', '.join(unknown)}")
        out["projects"] = list(dict.fromkeys(projects))
    if "tags" in out:
        if not isinstance(out["tags"], list):
            raise MetaError("tags must be a list")
        out["tags"] = norm_tags(out["tags"])
    for k in ("title", "topic", "summary"):
        if k in out and not isinstance(out[k], str):
            raise MetaError(f"{k} must be text")
    return out


def _tag_delta(patch: dict) -> tuple[dict, list[str], list[str]] | None:
    """Split add_tags and remove_tags off a PATCH body: None when it has neither. MetaError: a delta beside the
    whole tags list, a delta that is not a list, or a tag both added and removed."""
    if not isinstance(patch, dict) or not any(k in patch for k in TAG_DELTA):
        return None
    if "tags" in patch:
        raise MetaError("send tags or add_tags and remove_tags, not both")
    add, remove = (patch.get(k, []) for k in TAG_DELTA)
    if not all(isinstance(v, list) and all(isinstance(t, str) for t in v) for v in (add, remove)):
        raise MetaError("add_tags and remove_tags must be lists of tags")
    add, remove = norm_tags(add), norm_tags(remove)
    both = [t for t in add if t in remove]
    if both:
        raise MetaError(f"added and removed at once: {', '.join(both)}")
    return {k: v for k, v in patch.items() if k not in TAG_DELTA}, add, remove


def update_item(rid: str, patch: dict) -> dict:
    """Merge the editable fields of `patch` into the page's entry in items.json. `tags` replaces the page's tags;
    `add_tags` and `remove_tags` change only the tags they name, on the tags stored when the write happens, so an edit
    from a stale view keeps the tags it did not mean to touch. The lesson tag adds or removes the marker in the page's
    file. KeyError: no such page; MetaError: a bad field;
    SharedKey: the page's data-doc-id is used by other pages too."""
    item = get_item(rid)
    if item is None:
        raise KeyError(rid)
    delta = _tag_delta(patch)
    if delta is not None:
        patch, add, remove = delta
    patch = _check(patch)
    if item["shared"]:
        raise _shared(item)
    wants = None
    if delta is not None:
        wants = True if LESSON_TAG in add else False if LESSON_TAG in remove else None
    elif "tags" in patch:
        wants = LESSON_TAG in patch["tags"]
        patch["tags"] = [t for t in patch["tags"] if t != LESSON_TAG]
    if wants is not None and wants != (item["slug"] is not None):
        _set_marker(item["url"], "lesson" if wants else "report")
    with _lock:
        if delta is not None:
            now = get_item(rid) or item  # the tags as stored now, under the lock every write takes
            kept = [t for t in now["tags"] if t != LESSON_TAG and t not in remove]
            patch["tags"] = kept + [t for t in add if t != LESSON_TAG and t not in kept]
        items = _items()
        _store(items, item["key"], patch, time.time())
        _write_json(ITEMS, items)
    return get_item(rid)


def mark_exported(rid: str) -> dict:
    """POST /api/items/<id>/sent: the reader copied or downloaded the page's export (to paste it into a session), so
    the page is sent from now, open again once its file changes. KeyError: no such page; SharedKey: shared id."""
    item = get_item(rid)
    if item is None:
        raise KeyError(rid)
    if item["shared"]:
        raise _shared(item)
    mark_sent(item["key"])
    return get_item(rid)


def _shared(item: dict) -> SharedKey:
    return SharedKey(f"data-doc-id {item['key']!r} is used by several pages: {', '.join([item['url'], *item['shared']])}")


def update_items(body) -> list[dict]:
    """One status for several pages ({"ids": [...], "status": ...}), all or none, in one write of items.json.
    KeyError: an id names no page; MetaError: a bad body or status; SharedKey: a page's data-doc-id is shared."""
    if not isinstance(body, dict) or set(body) != {"ids", "status"}:
        raise MetaError('the body must be {"ids": [...], "status": ...}')
    ids = body["ids"]
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise MetaError("ids must be a list of page ids")
    patch = _check({"status": body["status"]})
    by_id = {i["id"]: i for i in list_items()}
    wanted = list(dict.fromkeys(ids))
    for rid in wanted:
        if rid not in by_id:
            raise KeyError(rid)
        if by_id[rid]["shared"]:
            raise _shared(by_id[rid])
    with _lock:
        items = _items()
        now = time.time()
        for rid in wanted:
            _store(items, by_id[rid]["key"], patch, now)
        _write_json(ITEMS, items)
    fresh = {i["id"]: i for i in list_items()}
    return [fresh[rid] for rid in wanted if rid in fresh]


def _set_marker(url: str, kind: str) -> None:
    found = _pages.page_file(url) if _pages is not None else None
    if found is None:
        raise MetaError("not a page under the server's folders")
    real, _ = found
    try:
        reports.write_kind(real, kind)
    except ValueError as e:
        raise MetaError(str(e)) from e
    _pages.scan()  # also when the file had the marker already: the index did not know it
