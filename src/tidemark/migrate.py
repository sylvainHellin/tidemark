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
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config


@dataclass(frozen=True)
class Step:
    """One change. A step cut off halfway runs again from its start, so `run` must be idempotent."""
    id: str  # its name in migrations.json: never reused, never renamed
    title: str
    files: Callable[[Config], list[Path]]  # every file `run` would write or create outside data_dir, saved whole
    run: Callable[[Config], None]
    # raises when `run` could not finish, and writes nothing: --list calls it, so a deploy stops before activation
    check: Callable[[Config], object] = lambda cfg: None


# ---------- lessons-are-pages: a lesson had its own URL (/lessons/<slug>/), its own key (tutor:<slug>), a lesson.json
# ---------- and comments in review/<slug>.json; a marked page elsewhere had its comments in review/page-<hash>.json

LESSON_DIR = re.compile(r"\d{4}-\d{2}-\d{2}_[a-z0-9][a-z0-9-]{0,80}")
FORMER = "tutor:"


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
    entry = {**lesson, **stored, **wins}
    if "status" in wins:
        entry.pop("sent_at", None)
    return entry


@dataclass
class Plan:
    """What the step does, worked out before its first write."""
    unmarked: list[Path]
    items: dict | None = None  # the new items.json, None when it stays
    reviews: list[tuple[Path, Path]] = field(default_factory=list)  # (old, new)
    rounds: list[tuple[Path, Path, dict]] = field(default_factory=list)  # (old folder, new folder, new index)
    sends: list[tuple[Path, dict]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _plan(cfg: Config) -> Plan:
    """Read every record of a former lesson and name the page it belongs to; ValueError with the whole list when a
    file cannot be read or two records of one page differ, since only a person can say which one counts.

    Each record tells by its own name or key that it is an old one, whatever the others say, so a run after a
    cut-off plans exactly the writes that are missing."""
    from .server import app, library, reports

    library.configure(cfg.vault, cfg.data_dir)
    plan, problems = Plan(_unmarked(cfg)), []
    index = app.scanned_index(cfg)
    pages: dict[str, dict | None] = {}

    def read(path: Path) -> dict | None:
        """The file, None when it is unreadable."""
        try:
            return _json(path)
        except (OSError, ValueError) as e:
            problems.append(f"{path} cannot be read: {e}")
            return None

    def page(slug: str) -> dict | None:
        """The page of a former lesson: the one in its folder, whose comments these were whatever id it has, else the
        one its old links lead to."""
        if slug not in pages:
            own = (cfg.lessons_dir / slug / "index.html").resolve()
            linked = index.lesson(slug)
            e = next((e for e in index.served if e["file"] == own), linked)
            same = [s["url"] for s in index.served if s["key"] == (e["key"] if e else slug)]
            if len(same) > 1:
                problems.append(f"{slug}: several pages have its data-doc-id: {', '.join(same)}")
            elif linked and e["file"] != linked["file"]:
                problems.append(f"{slug}: the lesson is {e['url']}, but the data-doc-id {slug} is that of {linked['url']}")
            pages[slug] = e
        return pages[slug]

    for p in plan.unmarked:
        try:
            reports.set_kind(p.read_text(encoding="utf-8", errors="replace"), "lesson")
        except ValueError as e:
            problems.append(f"{p}: {e}")

    # items.json
    items = read(library.ITEMS)
    for slug in sorted({k.removeprefix(FORMER) for k in items or {} if k.startswith(FORMER)}
                       | {d.name for d in _lesson_folders(cfg)}):
        former, e, folder = FORMER + slug, page(slug), cfg.lessons_dir / slug
        meta = read(folder / "lesson.json")
        if items is None or meta is None:
            continue
        if e is None:
            plan.notes.append(f"left, no served page: {former} in {library.ITEMS}" if former in items else
                              f"left, not served: {folder}")
            continue
        has = items.get(e["key"])
        if former not in items and has is not None:
            if meta:  # as after a run that was cut off, which had put lesson.json's fields there
                plan.notes.append(f"{e['key']} has an entry in {library.ITEMS}, so {folder / 'lesson.json'} was not read")
            continue
        entry, has = _former_entry(folder, items.pop(former, {})), has or {}
        differ = [k for k in entry if k != "updated" and k in has and has[k] != entry[k]]
        if differ:
            problems.append(f"{library.ITEMS}: {former} and {e['key']} are one page and differ in {', '.join(differ)}")
        updated = max(entry.get("updated") or 0, has.get("updated") or 0)
        entry = {"projects": [], **has, **entry, **({"updated": updated} if updated else {})}
        if entry.get("title") == e["title"]:
            del entry["title"]
        items[e["key"]] = entry
        plan.items = items
        created = str(meta.get("created") or slug[:10])
        if created != slug[:10]:
            plan.notes.append(f"{slug}: its lesson.json says created {created}; the list shows the folder's date")

    # comments
    review, taken = cfg.data_dir / "review", {}
    for f in sorted(review.glob("*.json")):
        old = LESSON_DIR.fullmatch(f.stem) or f.stem.startswith(reports.INPLACE_PREFIX)
        e, data = page(f.stem) if old else None, read(f)
        if e is None:
            plan.notes.append(f"left, no served page: {f}")
            continue
        to = review / "pages" / f"{reports.review_id(e['key'])}.json"
        other = taken.get(to, to)
        if other.exists():
            beside = read(other)
            if None not in (data, beside) and data != beside:
                problems.append(f"{f} and {other} are comments of one page, {e['url']}, and differ")
        taken[to] = f
        plan.reviews.append((f, to))

    # rounds and sends
    for f in sorted((cfg.data_dir / "rounds").glob("*/rounds.json")):
        data = read(f)
        if data is None or not str(data.get("key")).startswith(FORMER):
            continue
        slug = data["key"].removeprefix(FORMER)
        e = page(slug)
        if e is None:
            plan.notes.append(f"left, no served page: {f}")
            continue
        rid = reports.review_id(e["key"])
        to = f.parent.with_name(rid)
        if to != f.parent and to.exists():
            problems.append(f"{f.parent} and {to} are both rounds of {e['url']}")
        for r in data.get("rounds", []):
            if r.get("url") == f"/lessons/{slug}/":
                r["url"] = e["url"]
        plan.rounds.append((f.parent, to, {**data, "page": rid, "key": e["key"], "doc_id": e["doc_id"]}))
    for f in sorted((cfg.data_dir / "sends").glob("*.json")):
        data = read(f)
        if data is None or not str(data.get("key")).startswith(FORMER):
            continue
        e = page(data["key"].removeprefix(FORMER))
        if e is None:
            plan.notes.append(f"left, no served page: {f}")
        else:
            plan.sends.append((f, {**data, "page": reports.review_id(e["key"]), "key": e["key"], "url": e["url"]}))
    if problems:
        raise ValueError("nothing was changed; settle these by hand first:\n  " + "\n  ".join(problems))
    return plan


def _lessons_are_pages(cfg: Config) -> None:
    from .server import library, reports

    plan = _plan(cfg)
    for page in plan.unmarked:
        reports.write_kind(page.resolve(), "lesson")
        print(f"  lesson marker written: {page}")
    if plan.items is not None:
        _write(library.ITEMS, plan.items)
    for old, new in plan.reviews:
        new.parent.mkdir(parents=True, exist_ok=True)
        old.replace(new)
    for old, new, data in plan.rounds:
        if old != new:
            old.replace(new)
        _write(new / "rounds.json", data, 1)  # last: its old key is what names a folder a cut-off run had moved
    for f, data in plan.sends:
        _write(f, data)
    for note in plan.notes:
        print(f"  {note}")


STEPS: list[Step] = [  # in the order they run; a new step goes last
    Step("lessons-are-pages", "one address, id, entry and comment record for a lesson, as for any page", _unmarked,
         _lessons_are_pages, check=_plan),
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
        for s in pending:
            try:
                s.check(cfg)
            except Exception as e:
                raise RuntimeError(f"step {s.id} cannot run: {e}") from e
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
