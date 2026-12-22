"""tidemark migrate: the one-time changes a new version makes to the data folder and the pages.

scripts/deploy.sh runs it on the server with the service stopped: it asks for the pending steps and every file they
write (`--list --json`), backs those up and runs the steps. When one fails the service stays stopped for an operator.
<lessons_dir>/_data/migrations.json records the steps done, so each runs once per data folder.
"""

from __future__ import annotations

import datetime
import json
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
    files: Callable[[Config], list[Path]]  # every file `run` would write or create outside _data, which is saved whole
    run: Callable[[Config], None]


STEPS: list[Step] = []  # in the order they run; a new step goes last


def data_dir(cfg: Config) -> Path:
    return cfg.lessons_dir / "_data"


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


def _record(path: Path, done: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"done": done}, indent=2) + "\n")
    tmp.replace(path)


def _run(cfg: Config, args) -> None:
    record = data_dir(cfg) / "migrations.json"
    done = _done(record)
    ids = {d["id"] for d in done}
    pending = [s for s in STEPS if s.id not in ids]
    if args.list:
        steps = [{"id": s.id, "title": s.title, "files": [str(f.resolve()) for f in s.files(cfg)]} for s in pending]
        if args.json:
            served = [str(p.resolve()) for p in (*cfg.roots.values(), cfg.lessons_dir)]
            print(json.dumps({"data_dir": str(data_dir(cfg).resolve()), "roots": served, "pending": steps}, indent=2))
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
        _record(record, done)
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
