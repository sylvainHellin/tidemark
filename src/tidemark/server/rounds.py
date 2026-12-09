"""Round history: what each Send to agent sent, kept under the page's id in the data folder.

At each send the route takes (a live session, a Paseo agent or a new agent), the server copies the page file's exact bytes
and the export it sent. One page's rounds stay together, under the same id as its review and its sends
(reports.review_id of its key):

    _data/rounds/<rid>/rounds.json        {page, key, doc_id, rounds: [{n, at, sends, sha256, size, url, path}]}
    _data/rounds/<rid>/pages/<sha256>.html  the page file as it was, once per distinct content
    _data/rounds/<rid>/exports/<n>.md       the export of round n

Each send is a round of its own, numbered and timed, even when it sends the same bytes and export as the one before;
rounds of the same bytes share one copy. A send stored again under the same id keeps its one round. Every page Send to
agent takes keeps rounds under the id its sends use: a page without a data-doc-id of its own is keyed by its URL, so
its rounds stay with that URL and a move starts a new history.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import threading
import time
from html.parser import HTMLParser
from pathlib import Path

from . import library
from .reports import page_id_ok

RID_RE = re.compile(r"^r[0-9a-f]{16}$")
ROUND_RE = re.compile(r"^[1-9][0-9]{0,5}$")

_lock = threading.Lock()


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


def record(rec: dict, md: str, snapshot: tuple[bytes, float] | None = None,
           data_dir: Path | None = None) -> dict | None:
    """Keep the round of a send (rec: its record, with the page file under "file"; md: its export; snapshot: the
    page's bytes and the time when the send came in, else the file as it is now). Returns the round, or None when
    the page keeps none or its file is gone."""
    d = _dir(rec.get("page"), data_dir)
    file = rec.get("file")
    if d is None or not rec.get("key") or not file:
        return None
    if snapshot is not None:
        data, at = snapshot
    else:
        try:
            data, at = Path(file).read_bytes(), time.time()
        except OSError:
            return None
    sha = hashlib.sha256(data).hexdigest()
    with _lock:
        index = _index(d) or {"page": rec["page"], "rounds": []}
        key = rec["key"]
        index.update(key=key, doc_id=key if not key.startswith("tutor:") and page_id_ok(key) else None)
        rounds = index["rounds"]
        known = next((r for r in rounds if rec["id"] in r.get("sends", ())), None)
        if known is not None:  # the same send stored again: its round already exists
            return known
        blob = d / "pages" / f"{sha}.html"
        if not blob.exists():
            _write(blob, data)
        n = (rounds[-1]["n"] if rounds else 0) + 1
        _write(d / "exports" / f"{n}.md", md.encode("utf-8"))
        rnd = {"n": n, "at": at, "sends": [rec["id"]], "sha256": sha, "size": len(data),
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


# ---- the text of a page, what a search finds, and a text diff (the browser's change marks are report.js's) ----

_BLOCK_TAGS = {"address", "article", "aside", "blockquote", "br", "caption", "dd", "details", "div", "dl", "dt",
               "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
               "hr", "li", "main", "nav", "ol", "p", "pre", "section", "summary", "table", "td", "th", "tr", "ul"}
_SKIP_TAGS = {"script", "style", "template", "noscript", "svg", "head", "title", "textarea"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _Text(HTMLParser):
    """Lines of a page's visible text, one per block, from its <main> when it has one; data-bn-ui elements (the
    template's controls) and scripts, styles and the head left out."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines: dict[str, list[str]] = {"main": [], "all": []}
        self.cur = {"main": "", "all": ""}
        self.skip = 0  # depth inside a skipped element
        self.stack: list[tuple[str, bool]] = []  # open elements: (tag, skips)
        self.in_main = 0
        self.saw_main = False

    def _break(self):
        for k in self.cur:
            if self.cur[k].strip():
                self.lines[k].append(" ".join(self.cur[k].split()))
            self.cur[k] = ""

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCK_TAGS:
            self._break()
        if tag in _VOID:
            return
        skips = tag in _SKIP_TAGS or any(k == "data-bn-ui" for k, _ in attrs)
        self.stack.append((tag, skips))
        self.skip += skips
        if tag == "main":
            self.in_main += 1
            self.saw_main = True

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK_TAGS:
            self._break()

    def handle_endtag(self, tag):
        if not any(t == tag for t, _ in self.stack):
            return
        while self.stack:
            t, skips = self.stack.pop()
            self.skip -= skips
            if t == "main":
                self.in_main -= 1
            if t == tag:
                break
        if tag in _BLOCK_TAGS:
            self._break()

    def handle_data(self, data):
        if self.skip:
            return
        self.cur["all"] += data
        if self.in_main:
            self.cur["main"] += data

    def result(self) -> list[str]:
        self._break()
        return self.lines["main"] if self.saw_main else self.lines["all"]


def page_text(data: bytes | str) -> list[str]:
    """A page's visible text, one line per block (paragraph, list item, cell, heading), whitespace collapsed."""
    p = _Text()
    p.feed(data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data)
    p.close()
    return p.result()


def _snippet(text: str, at: int, length: int, around: int = 50) -> str:
    start, end = max(0, at - around), min(len(text), at + length + around)
    return ("\u2026" if start else "") + text[start:end].strip() + ("\u2026" if end < len(text) else "")


def words_of(q: str) -> list[str]:
    return [w.casefold() for w in q.split()]


def find(words: list[str], page: str, md: str) -> list[dict] | None:
    """Where the words are in a round (page: its text, md: its export): a hit {in, snippet} for the page and one for
    the export when each holds a word; None unless every word is in one or the other. Case is left aside."""
    texts = {"page": page, "export": " ".join(md.split())}
    folded = {k: v.casefold() for k, v in texts.items()}
    if not words or not all(any(w in f for f in folded.values()) for w in words):
        return None
    hits = []
    for k, f in folded.items():
        at = [(f.find(w), w) for w in words if w in f]
        if at:
            i, w = min(at)
            hits.append({"in": k, "snippet": _snippet(texts[k], i, len(w))})
    return hits


def search(rid: str, q: str, data_dir: Path | None = None) -> list[dict]:
    """The rounds of a page whose page text or export holds every word of q, newest first, each with its "hits".
    ValueError: not a page id."""
    words = words_of(q)
    d = _dir(rid, data_dir)
    out = []
    for rnd in list_rounds(rid, data_dir)[::-1]:
        try:
            page = " ".join(page_text((d / "pages" / f"{rnd['sha256']}.html").read_bytes()))
        except OSError:
            page = ""
        hits = find(words, page, _export(d, rnd["n"]) or "")
        if hits:
            out.append({**rnd, "hits": hits})
    return out


_TOKEN = re.compile(r"\s+|\w+|[^\w\s]")


def _words(old: str, new: str) -> str:
    a, b = _TOKEN.findall(old), _TOKEN.findall(new)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.append("".join(a[i1:i2]))
            continue
        if i2 > i1:
            out.append("[-" + "".join(a[i1:i2]) + "-]")
        if j2 > j1:
            out.append("{+" + "".join(b[j1:j2]) + "+}")
    return "".join(out)


def _alike(a: str, b: str) -> bool:
    return difflib.SequenceMatcher(None, a.casefold().split(), b.casefold().split(), autojunk=False).ratio() >= 0.4


def text_diff(old: list[str], new: list[str]) -> list[str]:
    """What changed between two pages' text lines: "- line" removed, "+ line" added, and "~ line" for a line that
    changed, its removed words in [-...-] and added ones in {+...+} (a new line pairs with the next old line of the
    same stretch that shares enough words with it, as report.js pairs blocks); stretches apart by a blank line."""
    out: list[str] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        if out:
            out.append("")
        k = i1
        for line in new[j1:j2]:
            hit = next((x for x in range(k, i2) if _alike(old[x], line)), None)
            if hit is None:
                out.append("+ " + line)
                continue
            out += ["- " + o for o in old[k:hit]]
            out.append("~ " + _words(old[hit], line))
            k = hit + 1
        out += ["- " + o for o in old[k:i2]]
    return out
