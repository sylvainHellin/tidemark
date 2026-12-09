"""Round history: what each Send to agent sent, kept under the page's id in the data folder.

At each send the route takes (a live session, a resumed or new agent), the server copies the page file's exact bytes
and the export it sent. One page's rounds stay together, under the same id as its review and its sends
(reports.review_id of its key):

    _data/rounds/<rid>/rounds.json        {page, key, doc_id, rounds: [{n, at, sends, sha256, size, url, path}]}
    _data/rounds/<rid>/pages/<sha256>.html  the page file as it was, once per distinct content
    _data/rounds/<rid>/exports/<n>.md       the export of round n

A send of the same bytes and the same export as the last round adds its id to that round; the same bytes with a new
export make a new round that shares the copy. Only pages with an id of their own keep rounds (a data-doc-id fit for a
permanent link, or a tutor lesson): a page keyed by its URL would lose its history when it moves, as it has no
permanent link either.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from . import library
from .reports import page_id_ok

RID_RE = re.compile(r"^r[0-9a-f]{16}$")
ROUND_RE = re.compile(r"^[1-9][0-9]{0,5}$")

_lock = threading.Lock()


def eligible(key: str | None) -> bool:
    """Whether a page with this review key keeps rounds."""
    return bool(key) and (key.startswith("tutor:") or page_id_ok(key))


def root(data_dir: Path | None = None) -> Path:
    return Path(data_dir if data_dir is not None else library.DATA) / "rounds"


def _dir(rid: str, data_dir: Path | None) -> Path | None:
    return root(data_dir) / rid if isinstance(rid, str) and RID_RE.match(rid) else None


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _index(d: Path) -> dict | None:
    try:
        data = json.loads((d / "rounds.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("rounds"), list) else None


def record(rec: dict, md: str, data_dir: Path | None = None) -> dict | None:
    """Keep the round of a send (rec: its record, with the page file under "file"; md: its export). Returns the
    round, or None when the page keeps none or its file is gone."""
    d = _dir(rec.get("page"), data_dir)
    file = rec.get("file")
    if d is None or not eligible(rec.get("key")) or not file:
        return None
    try:
        data = Path(file).read_bytes()
    except OSError:
        return None
    sha = hashlib.sha256(data).hexdigest()
    with _lock:
        index = _index(d) or {"page": rec["page"], "rounds": []}
        index.update(key=rec["key"], doc_id=None if rec["key"].startswith("tutor:") else rec["key"])
        rounds = index["rounds"]
        last = rounds[-1] if rounds else None
        if last and last["sha256"] == sha and _export(d, last["n"]) == md:
            if rec["id"] not in last["sends"]:
                last["sends"].append(rec["id"])
            _write(d / "rounds.json", json.dumps(index, indent=1).encode("utf-8"))
            return last
        blob = d / "pages" / f"{sha}.html"
        if not blob.exists():
            _write(blob, data)
        n = (last["n"] if last else 0) + 1
        _write(d / "exports" / f"{n}.md", md.encode("utf-8"))
        rnd = {"n": n, "at": time.time(), "sends": [rec["id"]], "sha256": sha, "size": len(data),
               "url": rec.get("url"), "path": str(file)}
        rounds.append(rnd)
        _write(d / "rounds.json", json.dumps(index, indent=1).encode("utf-8"))
        return rnd


def _export(d: Path, n: int) -> str | None:
    try:
        return (d / "exports" / f"{n}.md").read_text(encoding="utf-8")
    except OSError:
        return None


def list_rounds(rid: str, data_dir: Path | None = None) -> list[dict]:
    """A page's rounds, oldest first; [] when it has none. ValueError: not a page id."""
    d = _dir(rid, data_dir)
    if d is None:
        raise ValueError("page must be a page id")
    index = _index(d)
    return list(index["rounds"]) if index else []


def _round(rid: str, n: str | int, data_dir: Path | None) -> tuple[Path, dict, int] | None:
    d = _dir(rid, data_dir)
    if d is None or not ROUND_RE.match(str(n)):
        return None
    index = _index(d) or {"rounds": []}
    found = next((r for r in index["rounds"] if r.get("n") == int(n)), None)
    return (d, found, len(index["rounds"])) if found else None


def get(rid: str, n: str | int, data_dir: Path | None = None) -> tuple[dict, int, bytes] | None:
    """Round n of a page: (its entry, the number of rounds, the page bytes); None when there is no such round."""
    found = _round(rid, n, data_dir)
    if found is None:
        return None
    d, rnd, count = found
    try:
        return rnd, count, (d / "pages" / f"{rnd['sha256']}.html").read_bytes()
    except OSError:
        return None


def export(rid: str, n: str | int, data_dir: Path | None = None) -> str | None:
    """The export round n sent; None when there is no such round."""
    found = _round(rid, n, data_dir)
    return _export(found[0], found[1]["n"]) if found else None
