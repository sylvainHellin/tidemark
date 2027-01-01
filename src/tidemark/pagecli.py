"""Read and write a page by parts: sections, question cards and items, each addressed by a stable id.

  tidemark page outline <path> [--depth N] [--find TEXT|/RE/] [--json]   list the parts with hash and size
  tidemark page get <path> <address> [--json]                            print a part's hash, then its exact bytes
  tidemark page check <path>                                             ids, data-doc-id, tags and cards
  tidemark page set <path> <address> --if-hash H [--file F]              replace a part (content on stdin or F)
  tidemark page insert <path> --before|--after ADDR [--file F]           insert content next to a part
  tidemark page insert <path> --into ADDR --first|--last [--file F]      insert content inside a part
  tidemark page delete <path> <address> --if-hash H                      remove a part
  tidemark page move <path> <address> --before|--after ADDR --if-hash H  move a part (or --into ADDR --first|--last)
  tidemark page patch <path> <address> --if-hash H --old S --new S       replace the one S found in the part

Addresses: sec:<heading id> (an h2 section or h3 subsection), q:<data-id> (a question card),
item:<data-item-id>; sec:a/q:b narrows to a part inside another. A heading without an id gets the id report.js
gives it (outline marks it with *); reading never writes the page, and a write writes that id into every section
it touches. The hash is the first 8 hex digits of the SHA-256 of the part's exact bytes.

Writes: content must be whole elements; the result must add no fault to `check`; the page is replaced by one
rename. Exit 1: new faults (listed), 2: bad address, argument or content, 3: stale hash (current hash printed).
"""

from __future__ import annotations

import bisect
import difflib
import hashlib
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "keygen", "link", "meta", "param", "source",
        "track", "wbr"}
# Elements whose end tag HTML lets a page leave out.
OPTIONAL_END = {"li", "p", "dt", "dd", "tr", "td", "th", "thead", "tbody", "tfoot", "option", "optgroup",
                "colgroup", "caption", "rt", "rp", "html", "head", "body"}
# A start tag that closes open elements of its own kind: (closed tags, tags the search stops at).
IMPLIED_CLOSE = {
    "li": ({"li"}, {"ul", "ol", "menu"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr", "td", "th"}, {"table", "thead", "tbody", "tfoot"}),
    "td": ({"td", "th"}, {"tr", "table"}),
    "th": ({"td", "th"}, {"tr", "table"}),
    "thead": ({"thead", "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup"}, {"table"}),
    "tbody": ({"thead", "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup"}, {"table"}),
    "tfoot": ({"thead", "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup"}, {"table"}),
    "option": ({"option"}, {"select", "datalist", "optgroup"}),
    "optgroup": ({"optgroup", "option"}, {"select"}),
}
# A start tag of these closes an open p, as the HTML parser's "in body" rules do ("close a p element").
CLOSES_P = {"address", "article", "aside", "blockquote", "center", "details", "dialog", "dir", "div", "dl", "dd", "dt",
            "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
            "hgroup", "hr", "li", "listing", "main", "menu", "nav", "ol", "p", "plaintext", "pre", "search",
            "section", "summary", "table", "ul", "xmp"}
# The p that start tag closes must be in button scope: the search stops at these.
P_SCOPE = {"applet", "button", "caption", "html", "marquee", "object", "table", "td", "th", "template", "svg", "math"}
LEVEL = {f"h{i}": i for i in range(1, 7)}
# report.js keeps a heading inside these out of the outline (and so out of the sections).
NOTOC_CLASSES = {"callout", "kpi", "card", "question", "bn-notoc"}
NOTOC_TAGS = {"figure", "details"}
# Ids report.js's buildChrome gives its chrome before it names the headings (main also gets "content" when it has
# no id); a derived heading id skips them as the browser does. tests/test_page_cli.py keeps this in step with it.
CHROME_IDS = frozenset({
    "top", "bn-toc", "bn-toc-btn", "bn-toc-list", "bn-lightbox", "bn-doc-title", "bn-acts", "bn-search", "bn-q", "bn-count",
    "bn-prev", "bn-next", "bn-filter", "bn-chg", "bn-chg-tog", "bn-chg-n", "bn-chg-prev", "bn-chg-next",
    "bn-chg-read", "bn-pick", "bn-hl", "bn-comments", "bn-q-wrap", "bn-q-n", "bn-more-wrap", "bn-more",
    "bn-menu", "bn-open-notes", "bn-send", "bn-export", "bn-download", "bn-restore", "bn-clear", "bn-theme",
    "bn-vim", "bn-menu-app", "bn-customize", "bn-progress"})
# report.js keeps its used ids in a plain object, so a name Object.prototype has counts as used ("Constructor"
# becomes constructor-2); only the all-lowercase ones can be slugs, the rest are listed to match it exactly.
JS_PROTO_NAMES = frozenset({
    "constructor", "__proto__", "__defineGetter__", "__defineSetter__", "__lookupGetter__", "__lookupSetter__",
    "hasOwnProperty", "isPrototypeOf", "propertyIsEnumerable", "toLocaleString", "toString", "valueOf"})
# Attributes a part's address comes from; the browser takes the first of a repeated one, this parser the last.
KEY_ATTRS = ("id", "data-id", "data-item-id")
TITLE_LEN = 60


class PageError(Exception):
    """A page or argument the commands cannot read: one line on stderr, exit 2."""


class AddressError(Exception):
    pass


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict
    start: int            # character offset of "<"
    line: int
    parent: "Node | None"
    open_end: int = 0     # just after the start tag's ">"
    close_start: int = -1  # start of the end tag, or of what closed the element implicitly
    end: int = -1         # just after the end tag
    children: list = field(default_factory=list)
    self_closing: bool = False  # written <tag/>
    repeated: tuple = ()  # KEY_ATTRS its start tag has more than once

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def ancestors_and_self(self):
        n = self
        while n is not None:
            yield n
            n = n.parent


@dataclass(eq=False)
class Part:
    kind: str             # sec, q or item
    key: str
    tag: str
    start: int            # byte offsets into the file
    end: int
    line: int
    title: str
    derived: bool = False
    hash: str = ""
    depth: int = 0
    cards: int = 0
    items: int = 0
    parent: "Part | None" = None
    text: str = ""
    cstart: int = 0       # character offsets, for containment
    cend: int = 0

    @property
    def address(self) -> str:
        return f"{self.kind}:{self.key}"


class _Tree(HTMLParser):
    """A lenient tree of the page with source offsets; tag faults are noted as (offset, message)."""

    def __init__(self, src: str, line_starts: list[int]):
        super().__init__(convert_charrefs=True)
        self.src = src
        self.line_starts = line_starts
        self.root = Node("#root", {}, 0, 1, None)
        self.stack = [self.root]
        self.nodes: list[Node] = []
        self.faults: list[tuple[int, str]] = []
        self.chunks: list[tuple[int, str, Node]] = []  # (offset, text, innermost open element)

    def _pos(self) -> int:
        line, col = self.getpos()
        return self.line_starts[line - 1] + col

    def _close(self, idx: int, at: int, end: int, explicit: Node | None = None) -> None:
        """Close stack[idx:] at offset at; elements other than explicit that need an end tag are faults."""
        for n in reversed(self.stack[idx:]):
            n.close_start = at
            n.end = end if n is explicit else at
            if n is not explicit and n.tag not in OPTIONAL_END:
                self.faults.append((n.start, f"unclosed <{n.tag}>"))
        del self.stack[idx:]

    def _implied(self, tag: str, at: int) -> None:
        if tag in CLOSES_P:
            for i in range(len(self.stack) - 1, 0, -1):
                t = self.stack[i].tag
                if t == "p":
                    self._close(i, at, at)
                    break
                if t in P_SCOPE:
                    break
        if tag in IMPLIED_CLOSE:
            closed, stop = IMPLIED_CLOSE[tag]
            found = None
            for i in range(len(self.stack) - 1, 0, -1):
                t = self.stack[i].tag
                if t in stop or t == "template":
                    break
                if t in closed:
                    found = i
            if found is not None:
                self._close(found, at, at)

    def _open(self, tag: str, attrs, self_closing: bool) -> None:
        at = self._pos()
        self._implied(tag, at)
        parent = self.stack[-1]
        n = Node(tag, {k: ("" if v is None else v) for k, v in attrs}, at, self.getpos()[0], parent)
        n.open_end = at + len(self.get_starttag_text() or "")
        n.self_closing = self_closing
        names = [k for k, _ in attrs]
        n.repeated = tuple(a for a in KEY_ATTRS if names.count(a) > 1)
        parent.children.append(n)
        self.nodes.append(n)
        if self_closing or tag in VOID:
            n.close_start = n.end = n.open_end
        else:
            self.stack.append(n)

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, True)

    def handle_endtag(self, tag):
        at = self._pos()
        gt = self.src.find(">", at)
        end = len(self.src) if gt < 0 else gt + 1
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                self._close(i, at, end, explicit=self.stack[i])
                return
            if self.stack[i].tag == "template":  # an end tag in a template's content cannot close what is outside
                break
        self.faults.append((at, f"stray </{tag}>"))

    def handle_data(self, data):
        self.chunks.append((self._pos(), data, self.stack[-1]))

    def finish(self) -> None:
        self.close()
        if len(self.stack) > 1:
            self._close(1, len(self.src), len(self.src))


def slug_base(text: str) -> str:
    """report.js's heading slug before de-duplication."""
    b = unicodedata.normalize("NFD", text.lower())
    b = re.sub("[\u0300-\u036f]", "", b)
    b = re.sub(r"[^a-z0-9]+", "-", b).strip("-")[:60]
    return b or "section"


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def clip(s: str, n: int = TITLE_LEN) -> str:
    return s if len(s) <= n else s[: n - 1] + "\u2026"


def short_hash(source: bytes) -> str:
    """The first 8 hex digits of the SHA-256 of a part's exact bytes, the hash `--if-hash` checks."""
    return hashlib.sha256(source).hexdigest()[:8]


class Page:
    def __init__(self, path: Path, data: bytes):
        self.path = path
        self.data = data
        self.src = data.decode("utf-8", errors="surrogateescape")
        lines = self.src.split("\n")
        self.line_starts, self.line_bytes = [], []
        c = b = 0
        for ln in lines:
            self.line_starts.append(c)
            self.line_bytes.append(b)
            c += len(ln) + 1
            b += len(ln.encode("utf-8", errors="surrogateescape")) + 1
        tree = _Tree(self.src, self.line_starts)
        tree.feed(self.src)
        tree.finish()
        self.tree = tree
        # A <template>'s content is inert, outside the document report.js sees: no parts, ids or cards from it.
        self.all_nodes = tree.nodes
        self.nodes = [n for n in tree.nodes if not any(a.tag == "template" for a in n.ancestors_and_self())]
        self.chunk_pos = [c[0] for c in tree.chunks]
        inert_owner: dict[int, bool] = {}
        for _, _, owner in tree.chunks:
            if id(owner) not in inert_owner:
                inert_owner[id(owner)] = any(a.tag == "template" for a in owner.ancestors_and_self())
        self.chunk_inert = [inert_owner[id(owner)] for _, _, owner in tree.chunks]  # text in a template's content
        self.main = next((n for n in self.nodes if n.tag == "main"), None)
        self.parts = self._parts()

    # offsets
    def byte(self, i: int) -> int:
        k = bisect.bisect_right(self.line_starts, i) - 1
        return self.line_bytes[k] + len(self.src[self.line_starts[k]:i].encode("utf-8", errors="surrogateescape"))

    def line_of(self, i: int) -> int:
        return bisect.bisect_right(self.line_starts, i)

    def source(self, part: Part) -> bytes:
        return self.data[part.start:part.end]

    # text
    def text_in(self, a: int, b: int) -> str:
        i, j = bisect.bisect_left(self.chunk_pos, a), bisect.bisect_left(self.chunk_pos, b)
        return norm("".join(c[1] for k, c in enumerate(self.tree.chunks[i:j], i) if not self.chunk_inert[k]))

    def text_of(self, node: Node) -> str:
        """report.js textOf: the text content without .badge and [data-bn-ui] descendants, whitespace collapsed;
        a template's content is no text of the page."""
        i = bisect.bisect_left(self.chunk_pos, node.open_end)
        j = bisect.bisect_left(self.chunk_pos, node.close_start)
        out = []
        for k, (_, text, owner) in enumerate(self.tree.chunks[i:j], i):
            skip = self.chunk_inert[k]
            for a in owner.ancestors_and_self():
                if a is node:
                    break
                if "badge" in a.classes or "data-bn-ui" in a.attrs:
                    skip = True
                    break
            if not skip:
                out.append(text)
        return norm("".join(out))

    # parts
    def in_main(self, n: Node) -> bool:
        return self.main is None or (self.main.open_end <= n.start < self.main.close_start)

    def _headings(self) -> list[Node]:
        def outlined(h: Node) -> bool:
            for a in h.ancestors_and_self():
                if a.classes & NOTOC_CLASSES or a.tag in NOTOC_TAGS or "data-item-id" in a.attrs:
                    return False
            return True
        return [n for n in self.nodes if n.tag in ("h2", "h3") and self.in_main(n) and outlined(n)]

    def _parts(self) -> list[Part]:
        heads = self._headings()
        used = {n.attrs["id"] for n in self.nodes if "id" in n.attrs} | CHROME_IDS | JS_PROTO_NAMES
        if self.main is not None and not self.main.attrs.get("id"):
            used.add("content")
        ids = {}
        for h in heads:
            if h.attrs.get("id"):
                ids[h] = (h.attrs["id"], False)
                continue
            base = s = slug_base(self.text_of(h))
            k = 2
            while s in used:
                s = f"{base}-{k}"
                k += 1
            used.add(s)
            ids[h] = (s, True)
        # A section runs to the next sibling heading of its level or higher, outlined or not (report.js folds the
        # same way), or to the next sibling that wraps an outlined heading of that level, so one never holds another.
        inner: dict[Node, int] = {}
        for h in heads:
            for a in h.ancestors_and_self():
                if a is not h:
                    inner[a] = min(inner.get(a, 9), LEVEL[h.tag])
        parts = []
        for h in heads:
            lv, siblings = LEVEL[h.tag], h.parent.children
            end = h.parent.close_start if h.parent.close_start >= 0 else len(self.src)
            for s in siblings[siblings.index(h) + 1:]:
                if LEVEL.get(s.tag, 9) <= lv or inner.get(s, 9) <= lv:
                    end = s.start
                    break
            key, derived = ids[h]
            parts.append(self._part("sec", key, h.tag, h.start, end, self.text_of(h), derived))
        for n in self.nodes:
            if not self.in_main(n):
                continue
            if "question" in n.classes:
                q = next((d for d in self._descendants(n) if "q-text" in d.classes), None) \
                    or next((d for d in self._descendants(n) if d.tag == "p"), None)
                parts.append(self._part("q", n.attrs.get("data-id") or "?", "question", n.start, n.end,
                                        self.text_of(q) if q else ""))
            if "data-item-id" in n.attrs:
                t = next((d for d in self._descendants(n) if "item-title" in d.classes), None) \
                    or next((d for d in self._descendants(n) if re.fullmatch(r"h[1-6]", d.tag)), None) \
                    or (n.children[0] if n.children else None)
                parts.append(self._part("item", n.attrs["data-item-id"], n.tag, n.start, n.end,
                                        self.text_of(t) if t else self.text_of(n)))
        # Sections nest as in the browser's outline (report.js): an h3 under the top-level section before it, and
        # an h3 before any h2 at the top. A card or item sits in the innermost part whose bytes hold it.
        parts.sort(key=lambda p: (p.cstart, -p.cend))
        stack: list[Part] = []
        last_top = None
        for p in parts:
            while stack and not (p.cstart >= stack[-1].cstart and p.cend <= stack[-1].cend):
                stack.pop()
            if p.kind == "sec":
                p.parent = None if p.tag == "h2" else last_top
                if p.parent is None:
                    last_top = p
            else:
                p.parent = stack[-1] if stack else None
            p.depth = p.parent.depth + 1 if p.parent else 0
            stack.append(p)
        for p in parts:
            if p.kind == "q" or p.kind == "item":
                for a in self._part_ancestors(p):
                    if p.kind == "q":
                        a.cards += 1
                    else:
                        a.items += 1
        return parts

    @staticmethod
    def _part_ancestors(p: Part):
        a = p.parent
        while a is not None:
            yield a
            a = a.parent

    @staticmethod
    def _descendants(n: Node):
        """n's descendants in document order, none from a template's inert content."""
        todo = list(reversed(n.children))
        while todo:
            d = todo.pop()
            yield d
            if d.tag != "template":
                todo.extend(reversed(d.children))

    def _part(self, kind, key, tag, cstart, cend, title, derived=False) -> Part:
        start, end = self.byte(cstart), self.byte(cend)
        return Part(kind, key, tag, start, end, self.line_of(cstart), clip(title),
                    derived, short_hash(self.data[start:end]), text=self.text_in(cstart, cend), cstart=cstart,
                    cend=cend)

    def node_of(self, part: Part) -> Node:
        """The element a part starts with: a section's heading, a card's or an item's own element."""
        return next(n for n in self.nodes if n.start == part.cstart)

    # addresses
    def resolve(self, address: str) -> Part:
        scope = None
        # A "/" starts a new step only before a kind, so an id with a "/" in it is addressed as outline lists it.
        for seg in re.split(r"\s*/\s*(?=(?:sec|q|item):)", address.strip()):
            seg = seg.strip()
            if ":" not in seg:
                raise AddressError(f"{seg!r} is no address: use sec:<id>, q:<data-id> or item:<data-item-id>")
            pool = [p for p in self.parts
                    if scope is None or any(a is scope for a in self._part_ancestors(p))]
            hits = [p for p in pool if p.address == seg]  # an id ending in "*" as it is, else the outline's mark off
            if not hits:
                seg = seg.rstrip("*")
                hits = [p for p in pool if p.address == seg]
            where = f" inside {scope.address}" if scope else ""
            if not hits:
                near = difflib.get_close_matches(seg, [p.address for p in pool], n=5, cutoff=0.5)
                hint = f"; close: {', '.join(near)}" if near else ""
                raise AddressError(f"no part {seg}{where}{hint}")
            if len(hits) > 1:
                names = ", ".join(f"{p.address} ({p.tag} line {p.line})" for p in hits)
                raise AddressError(f"{seg}{where} matches {len(hits)} parts: {names}")
            scope = hits[0]
        if scope is None:
            raise AddressError("empty address")
        return scope

    # check
    def problems(self) -> list[str]:
        return [f"line {self.line_of(at)}: {msg}{note}" for at, msg, note in self.faults()]

    def faults(self) -> list[tuple[int, str, str]]:
        """What check reports, as (offset, message, note): the note only points elsewhere on the page, so two
        faults with the same message are the same fault wherever they sit."""
        out: list[tuple[int, str] | tuple[int, str, str]] = []
        html_el = next((n for n in self.nodes if n.tag == "html"), None)
        if html_el is None:
            out.append((0, "no <html> element"))
        elif not html_el.attrs.get("data-doc-id"):
            out.append((html_el.start, "<html> has no data-doc-id"))
        for n in self.nodes:
            if "data-doc-id" in n.attrs and n is not html_el:
                out.append((n.start, f"data-doc-id on <{n.tag}>, only <html> may carry it"))
        for attr in ("id", "data-id", "data-item-id"):
            seen: dict[str, Node] = {}
            for n in self.nodes:
                v = n.attrs.get(attr)
                if v is None:
                    continue
                if v in seen:
                    out.append((n.start, f'duplicate {attr} "{v}"', f" (first on line {seen[v].line})"))
                else:
                    seen[v] = n
        if self.main is None:
            out.append((0, "no <main> element"))
            lo, hi = 0, len(self.src)
        else:
            lo, hi = self.main.start, self.main.end
        out += [(at, msg) for at, msg in self.tree.faults if lo <= at < hi]
        for n in self.nodes:
            if "question" not in n.classes or not self.in_main(n):
                continue
            qid = n.attrs.get("data-id")
            name = f'question "{qid}"' if qid else "question card"
            if not qid:
                out.append((n.start, "question card without data-id"))
            if not any(d.tag == "p" and "q-text" in d.classes for d in self._descendants(n)):
                out.append((n.start, f"{name} has no p.q-text"))
            kind = n.attrs.get("data-type") or "single"
            if kind not in ("single", "multi", "text"):
                out.append((n.start, f'{name} has data-type "{kind}", not single, multi or text'))
            elif kind != "text":
                lists = [c for c in n.children if c.tag in ("ul", "ol")]
                if not any(li.tag == "li" for c in lists for li in c.children):
                    out.append((n.start, f"{name} ({kind}) has no ul or ol of options with li"))
        out.sort(key=lambda x: x[0])
        return [(f[0], f[1], f[2] if len(f) > 2 else "") for f in out]


def read_page(path) -> Page:
    path = Path(path)
    return page_from(path, path.read_bytes())


def page_from(path: Path, data: bytes) -> Page:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise PageError(f"{path} is not UTF-8 (byte 0x{data[e.start]:02x} at offset {e.start})") from None
    return Page(path, data)


def _matcher(find: str):
    m = re.fullmatch(r"/(.*)/(i?)", find, re.S)
    if m:
        try:
            rx = re.compile(m.group(1), re.I if m.group(2) else 0)
        except re.error as e:
            raise PageError(f"bad regex {find}: {e}") from None
        return lambda s: bool(rx.search(s))
    needle = find.casefold()
    return lambda s: needle in s.casefold()


def select(page: Page, depth: int = 0, find: str | None = None) -> list[Part]:
    """The parts down to depth levels (0: all); with find, only those whose text matches, and their ancestors."""
    parts = [p for p in page.parts if not depth or p.depth < depth]
    if find:
        match = _matcher(find)
        hit = [p for p in parts if match(p.title) or match(p.text)]
        keep = set(hit)
        for p in hit:
            keep.update(page._part_ancestors(p))
        parts = [p for p in parts if p in keep]
    return parts


def human_size(n: int) -> str:
    return f"{n} B" if n < 1000 else f"{n / 1000:.1f} kB"


def outline_lines(page: Page, depth: int = 0, find: str | None = None) -> list[str]:
    parts = select(page, depth, find)
    if not parts:
        return []
    addr = ["  " * p.depth + p.address + ("*" if p.derived else "") for p in parts]
    wa = max(len(a) for a in addr)
    wt = max(len(p.tag) for p in parts)
    lines = []
    for a, p in zip(addr, parts):
        counts = []
        if p.cards:
            counts.append(f"{p.cards} card" + ("s" if p.cards > 1 else ""))
        if p.items:
            counts.append(f"{p.items} item" + ("s" if p.items > 1 else ""))
        title = json.dumps(p.title, ensure_ascii=False)
        lines.append(f"{a:<{wa}}  {p.tag:<{wt}}  {p.hash}  {human_size(p.end - p.start):>8}  {title}"
                     + (f"  {', '.join(counts)}" if counts else ""))
    return lines


def part_json(p: Part) -> dict:
    return {"address": p.address, "tag": p.tag, "hash": p.hash, "start": p.start, "end": p.end,
            "size": p.end - p.start, "line": p.line, "depth": p.depth, "title": p.title,
            "id_written": not p.derived, "cards": p.cards, "items": p.items,
            "parent": p.parent.address if p.parent else None}


def _load(args) -> Page:
    try:
        return read_page(args.path)
    except (OSError, PageError) as e:
        _fail(e)


def _fail(e: Exception):
    print(f"tidemark page: {e}", file=sys.stderr)
    sys.exit(2)


def cmd_outline(_cfg, args) -> None:
    page = _load(args)
    try:
        if args.json:
            out = json.dumps([part_json(p) for p in select(page, args.depth, args.find)], ensure_ascii=False, indent=1)
        else:
            out = "\n".join(outline_lines(page, args.depth, args.find))
    except PageError as e:
        _fail(e)
    if out:
        print(out)


def cmd_get(_cfg, args) -> None:
    page = _load(args)
    try:
        part = page.resolve(args.address)
    except AddressError as e:
        _fail(e)
    data = page.source(part)
    if args.json:
        d = part_json(part)
        d["source"] = data.decode("utf-8", errors="surrogateescape")
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return
    out = sys.stdout
    out.write(part.hash + "\n")
    out.flush()
    if hasattr(out, "buffer"):
        out.buffer.write(data)
        out.buffer.flush()
    else:
        out.write(data.decode("utf-8", errors="surrogateescape"))


def cmd_check(_cfg, args) -> None:
    page = _load(args)
    problems = page.problems()
    for p in problems:
        print(f"{args.path}:{p}")
    if problems:
        sys.exit(1)
    print(f"{args.path}: ok")


def add_parser(sub) -> None:
    p = sub.add_parser("page", help="read and write a page by parts: outline, get, check, set, insert, "
                       "delete, move, patch",
                       description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                       formatter_class=__import__("argparse").RawDescriptionHelpFormatter)
    psub = p.add_subparsers(dest="page_cmd", required=True)
    o = psub.add_parser("outline", help="list sections, question cards and items with hash, size and title")
    o.add_argument("path")
    o.add_argument("--depth", type=int, default=0,
                   help="levels to show (1: the top level, h2 sections and parts outside them; default: all)")
    o.add_argument("--find", metavar="TEXT|/RE/", help="only parts whose text holds TEXT (any case) or matches RE "
                   "(/RE/i ignores case), with the parts around them")
    o.add_argument("--json", action="store_true", help="print the parts as JSON, with byte offsets")
    o.set_defaults(fn=cmd_outline)
    g = psub.add_parser("get", help="print a part's hash on the first line, then its exact source bytes")
    g.add_argument("path")
    g.add_argument("address", help="sec:<id>, q:<data-id>, item:<data-item-id>, or a path such as sec:a/q:b")
    g.add_argument("--json", action="store_true", help="print the part with its source as JSON")
    g.set_defaults(fn=cmd_get)
    c = psub.add_parser("check", help="check ids, data-doc-id, tags in <main> and question cards; exit 1 on a fault")
    c.add_argument("path")
    c.set_defaults(fn=cmd_check)
    from . import pagewrite
    pagewrite.add_parsers(psub)
