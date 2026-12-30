"""tidemark migrate: the one-time changes a new version makes to the data folder and the pages.

scripts/deploy.sh runs it on the server with the service stopped: it asks for the pending steps and every file they
write (`--list --json`), backs those up and runs the steps. When one fails the service stays stopped for an operator.
migrations.json in the data folder records the steps done, so each runs once per data folder.
"""

from __future__ import annotations

import datetime
import json
import re
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import Config


@dataclass(frozen=True)
class Step:
    """One change. A step cut off halfway runs again from its start, so `run` must be idempotent."""
    id: str  # its name in migrations.json: never reused, never renamed
    title: str
    files: Callable[[Config], list[Path]]  # every file `run` would write or create outside data_dir, saved whole
    run: Callable[[Config], None]


# ---------- lessons-are-pages: a lesson had its own URL (/lessons/<slug>/), its own key (tutor:<slug>), a lesson.json
# ---------- and comments in review/<slug>.json; a marked page elsewhere had its comments in review/page-<hash>.json

LESSON_DIR = re.compile(r"\d{4}-\d{2}-\d{2}_[a-z0-9][a-z0-9-]{0,80}")


def _json(path: Path) -> dict:
    """A JSON object, {} when there is no such file. An unreadable one raises: read as empty, its values were lost."""
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def _lesson_folders(cfg: Config) -> list[Path]:
    if not cfg.lessons_dir.is_dir():
        return []
    return [d for d in sorted(cfg.lessons_dir.iterdir()) if LESSON_DIR.fullmatch(d.name) and (d / "index.html").is_file()]


def _unmarked(cfg: Config) -> list[Path]:
    """The pages of lesson folders whose file does not say it is a lesson."""
    from .server.reports import page_kind

    pages = [d / "index.html" for d in _lesson_folders(cfg)]
    return [p for p in pages if page_kind(p.read_text(encoding="utf-8", errors="replace")) != "lesson"]


def _former_entry(folder: Path, stored: dict) -> dict:
    """What the list showed for a tutor lesson: lesson.json under its stored entry, but a field of a lesson.json written
    after that entry won when it was no longer the value (kept under "lesson") the entry had replaced."""
    from .server import library

    path = folder / "lesson.json"
    lesson = library.old_fields(_json(path))
    stored, seen = dict(stored), stored.get("lesson")
    stored.pop("lesson", None)
    seen = seen if isinstance(seen, dict) else {}
    newer = path.exists() and path.stat().st_mtime > float(stored.get("updated") or 0)
    wins = {k: v for k, v in lesson.items() if k in stored and (k not in seen or seen[k] != v)} if newer else {}
    entry = {"projects": [], **lesson, **stored, **wins}
    if "status" in wins:
        entry.pop("sent_at", None)
    return entry


def _move_review(old: Path, new: Path, lesson: bool) -> None:
    """Put a lesson's comments where every page has them. Two records: the one the page showed until now is the page's
    (the old one, unless the page is no lesson any more), and the other stays beside it, named in the report."""
    if not old.exists():
        return
    if new.exists():
        if not lesson:
            print(f"  kept {old}: its page is no lesson now and has comments of its own in {new}")
            return
        aside = new.with_name(new.name + ".before-lessons-are-pages")
        if aside.exists():
            raise ValueError(f"{old}, {new} and {aside} all exist")
        new.replace(aside)
        print(f"  two records of one page: {old.name} is now {new}, whose former content is in {aside}")
    new.parent.mkdir(parents=True, exist_ok=True)
    old.replace(new)


def _move_rounds(old: Path, new: Path, fields: dict, former_url: str) -> None:
    if not (old / "rounds.json").exists():
        return
    if new.exists():
        print(f"  kept {old}: the page has rounds of its own in {new}")
        return
    index = {**_json(old / "rounds.json"), **{k: fields[k] for k in ("page", "key", "doc_id")}}
    for r in index.get("rounds", []):
        if r.get("url") == former_url:
            r["url"] = fields["url"]
    _write(old / "rounds.json", index, 1)
    old.replace(new)


def _lessons_are_pages(cfg: Config) -> None:
    from .server import app, library, reports

    library.configure(cfg.vault, cfg.data_dir)
    for page in _unmarked(cfg):
        reports.write_kind(page.resolve(), "lesson")
        print(f"  lesson marker written: {page}")
    index = app.scanned_index(cfg)
    entries = {e["file"]: e for e in index.all_entries()}
    review = cfg.data_dir / "review"
    items = _json(library.ITEMS)
    moved = {}  # former key -> what its rounds and sends name now
    for folder in _lesson_folders(cfg):
        e = entries.get((folder / "index.html").resolve())
        if e is None:
            print(f"  not served, so left as it is: {folder}")
            continue
        former, key, rid = f"tutor:{folder.name}", e["key"], reports.review_id(e["key"])
        if len(index.urls_of(key)) > 1:
            print(f"  data-doc-id {key!r} is used by several pages, so they share one entry: {index.urls_of(key)}")
        has = items.get(key) or {}
        if former in items:
            entry = _former_entry(folder, items.pop(former))
            lost = {k: v for k, v in has.items() if k in entry and entry[k] != v}
            if lost:
                print(f"  {key}: replaced by the lesson's own values: {json.dumps(lost, ensure_ascii=False)}")
            entry = {**has, **entry}
        else:  # never changed in the app, or done by a run that was cut off: the entry's own fields stay
            entry = {**_former_entry(folder, {}), **has}
        if entry.get("title") == e["title"]:
            del entry["title"]
        items[key] = entry
        created = str(_json(folder / "lesson.json").get("created") or folder.name[:10])
        if created != folder.name[:10]:
            print(f"  {folder.name}: its lesson.json says created {created}; the list shows the folder's date")
        moved[former] = {"page": rid, "key": key, "url": e["url"], "doc_id": e["doc_id"]}
        _move_review(review / f"{folder.name}.json", review / "pages" / f"{rid}.json", True)
        _move_rounds(cfg.data_dir / "rounds" / reports.review_id(former), cfg.data_dir / "rounds" / rid, moved[former],
                     f"/lessons/{folder.name}/")
    if items:
        _write(library.ITEMS, items)
    for f in sorted((cfg.data_dir / "sends").glob("*.json")):
        send = _json(f)
        if send.get("key") in moved:
            to = moved[send["key"]]
            _write(f, {**send, "page": to["page"], "key": to["key"], "url": to["url"]})
    slugs = {reports.inplace_slug(e["url"]): e for e in entries.values()}
    for f in sorted(review.glob("page-*.json")):
        e = slugs.get(f.stem)
        if e is not None:
            _move_review(f, review / "pages" / f"{reports.review_id(e['key'])}.json", e["kind"] == "lesson")
    for f in sorted(review.glob("*.json")):
        print(f"  comments of no page now, left where they are: {f}")


STEPS: list[Step] = [  # in the order they run; a new step goes last
    Step("lessons-are-pages", "one address, id, entry and comment record for a lesson, as for any page", _unmarked,
         _lessons_are_pages),
]


def _done(path: Path) -> list[dict]:
    """The steps recorded. An unreadable record raises: read as empty, it would run every step again."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return []
    try:
        done = json.loads(text)["done"]
        {d["id"] for d in done}
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"{path} is not a record of migrations: {e!r}") from e
    return done


def _write(path: Path, data: dict, indent: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=indent, ensure_ascii=False) + "\n")
    tmp.replace(path)


def _run(cfg: Config, args) -> None:
    record = cfg.data_dir / "migrations.json"
    done = _done(record)
    ids = {d["id"] for d in done}
    pending = [s for s in STEPS if s.id not in ids]
    if args.list:
        steps = [{"id": s.id, "title": s.title, "files": [str(f.resolve()) for f in s.files(cfg)]} for s in pending]
        if args.json:
            served = [str(p.resolve()) for p in cfg.roots.values()]
            print(json.dumps({"data_dir": str(cfg.data_dir.resolve()), "roots": served, "pending": steps}, indent=2))
            return
        for s in steps:
            print(f"{s['id']}: {s['title']}", *s["files"], sep="\n  ")
        return
    for s in pending:
        try:
            s.run(cfg)
        except Exception as e:
            raise RuntimeError(f"step {s.id} failed: {e}") from e
        done.append({"id": s.id, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")})
        _write(record, {"done": done})
        print(f"{s.id}: done", flush=True)


def cmd_migrate(cfg: Config, args) -> None:
    try:
        _run(cfg, args)
    except Exception as e:
        traceback.print_exc()
        print(f"tidemark migrate: {e}", file=sys.stderr)
        sys.exit(1)


def add_parser(sub) -> None:
    p = sub.add_parser("migrate", help="run the pending one-time changes to the data folder and the pages, with the "
                       "server stopped (scripts/deploy.sh does it)")
    p.add_argument("--list", action="store_true", help="only print the pending steps and the files each would write")
    p.add_argument("--json", action="store_true", help="with --list: as JSON, with the data folder and the served "
                   "roots, symlinks resolved")
    p.set_defaults(fn=cmd_migrate)
