"""Write a page by parts: set, insert, delete, move and patch a section, question card or item.

Each write locks the page, checks the part's hash (`--if-hash`, the hash `outline` and `get` print, over the
part's exact bytes), splices the new bytes in so every other byte stays as it was, runs `check` on the result and
writes it by one rename. A section the write touches (its target, the place it inserts at, and the sections around
both) gets its derived id written into its heading, so its address survives a rename of the heading.

Exit codes: 0 written (or nothing to change), 1 the result has a fault `check` did not report before,
2 a bad address, argument or content, 3 a stale hash (the current one is printed on stdout).
"""

from __future__ import annotations

import bisect
import contextlib
import html
import os
import re
import stat
import sys
import tempfile
from collections import Counter
from html.parser import attrfind_tolerant, tagfind_tolerant
from pathlib import Path

from .pagecli import (
    NOTOC_CLASSES,
    VOID,
    AddressError,
    Node,
    Page,
    PageError,
    Part,
    _fail,
    _Tree,
    clip,
    page_from,
)


class Refused(Exception):
    """A write that is not made: message on stderr, the lines on stdout, exit code."""

    def __init__(self, code: int, msg: str, lines: list[str] | None = None):
        super().__init__(msg)
        self.code = code
        self.lines = lines or []


# content

def fragment_problems(content: bytes) -> list[str]:
    """Why content is not a run of whole elements: unclosed or stray tags, markup cut off at the end, an element
    at the top that its end tag does not close."""
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as e:
        return [f"the content is not UTF-8 (byte 0x{content[e.start]:02x} at offset {e.start})"]
    starts, c = [], 0
    for ln in text.split("\n"):
        starts.append(c)
        c += len(ln) + 1
    tree = _Tree(text, starts)
    tree.feed(text)
    out = []
    if tree.rawdata:
        out.append(f"markup cut off at the end: {tree.rawdata[:40]!r}")
    tree.finish()
    out += [f"line {bisect.bisect_right(starts, at)}: {msg}" for at, msg in tree.faults]
    for n in tree.root.children:
        if n.end == n.close_start and n.end != n.open_end and n.tag not in VOID:
            out.append(f"line {n.line}: <{n.tag}> is not closed by its end tag")
    return out


def _require_whole(content: bytes, what: str) -> None:
    problems = fragment_problems(content)
    if problems:
        raise Refused(2, f"{what} is not whole elements", problems)


def _tree(text: str) -> _Tree:
    tree = _Tree(text, [0] + [m.end() for m in re.finditer("\n", text)])
    tree.feed(text)
    tree.finish()
    return tree


# Elements content may not bring in. They restyle, hide or replace the page around them (style, link, meta, base,
# and a template or noscript whose markup the reader never sees), run code (script, iframe, frame, object, embed),
# or are read as raw text by Python's parser, which then sees different parts than the browser (xmp, noembed,
# noframes, textarea, title, plaintext), or open the document's own structure a second time (html, head, body,
# main). An SVG's <style> restyles the whole page too; an SVG's <title> is an ordinary tooltip.
HAZARDOUS = {"script", "style", "link", "meta", "base", "template", "noscript", "iframe", "frame", "frameset",
             "object", "embed", "xmp", "noembed", "noframes", "textarea", "title", "plaintext", "html", "head",
             "body", "main"}
FOREIGN = {"svg", "math"}
# Inside these the markup is HTML again, even within an <svg> or <math>.
HTML_AGAIN = {"foreignobject", "desc", "title", "mi", "mo", "mn", "ms", "mtext", "annotation-xml"}


def _foreign(n: Node) -> bool:
    """Whether the browser reads n's start tag as SVG or MathML, where <tag/> closes the element."""
    a = n.parent
    while a is not None:
        if a.tag in HTML_AGAIN:
            return False
        if a.tag in FOREIGN:
            return True
        a = a.parent
    return n.tag in FOREIGN


def _hazards(content: bytes) -> list[tuple[int, str]]:
    """(line, why) for each element in content that would hide or alter the page around it in the browser."""
    out = []
    for n in _tree(content.decode("utf-8", errors="surrogateescape")).nodes:
        foreign = _foreign(n)
        if n.tag in HAZARDOUS and not (n.tag == "title" and foreign):
            out.append((n.line, f"<{n.tag}> may not be written into a page: it hides, restyles or reshapes the "
                                f"page around it"))
        elif n.self_closing and n.tag not in VOID and not foreign:
            out.append((n.line, f"<{n.tag}/> leaves the element open in the browser (HTML ignores the slash); "
                                f"write <{n.tag}></{n.tag}>"))
        if n.repeated:
            out.append((n.line, f"<{n.tag}> has more than one {' and more than one '.join(n.repeated)} attribute"))
    return out


def _require_safe(content: bytes, before: bytes, what: str) -> None:
    """Refuse content with a hazard the bytes it replaces (before) did not already have."""
    had = Counter(msg for _, msg in _hazards(before))
    out = []
    for line, msg in _hazards(content):
        if had[msg]:
            had[msg] -= 1
        else:
            out.append(f"line {line}: {msg}")
    if out:
        raise Refused(2, f"{what} has markup that would hide or alter the page", out)


def _with_tag_id(tag: str, key: str, keep: bool) -> str:
    """The start tag text with id="key", in place of an empty or valueless id; with keep, an id with a value
    stays as it is. A tag with more than one id attribute is refused: the browser reads the first, Python the
    last. Attributes are found as Python's HTMLParser finds them."""
    m = tagfind_tolerant.match(tag, 1)
    k, ids = m.end(), []
    while k < len(tag):
        a = attrfind_tolerant.match(tag, k)
        if not a:
            break
        if a.group(1).lower() == "id":
            ids.append(a)
        k = a.end()
    if len(ids) > 1:
        raise Refused(2, f"{clip(tag)} has more than one id attribute; keep one and redo the write")
    new = f'id="{html.escape(key, quote=True)}"'
    if not ids:
        return f"{tag[:m.end(1)]} {new}{tag[m.end(1):]}"
    a = ids[0]
    value = (a.group(3) or "").strip("'\"") if a.group(2) else ""
    if keep and value:
        return tag
    return tag[:a.start(1)] + new + tag[a.end(2) if a.group(2) else a.end(1):]


def _with_id(content: bytes, key: str) -> bytes:
    """A section's new content with its heading carrying the section's id, unless it has an id of its own."""
    text = content.decode("utf-8")
    tree = _tree(text)
    first = next(iter(tree.root.children), None)
    lead = "".join(t for at, t, owner in tree.chunks if owner is tree.root and (first is None or at < first.start))
    if (first is None or first.tag not in ("h2", "h3") or lead.strip() or first.classes & NOTOC_CLASSES
            or "data-item-id" in first.attrs):
        raise Refused(2, "a section's content starts with its heading, an <h2> or <h3> the outline shows; "
                         "use delete to remove a section")
    tag = _with_tag_id(text[first.start:first.open_end], key, keep=True)
    return (text[:first.start] + tag + text[first.open_end:]).encode("utf-8")


# positions

def _position(page: Page, part: Part, where: str) -> int:
    """The byte offset where content goes: before or after the part, or first or last inside it."""
    if where == "before":
        return part.start
    if where == "after":
        return part.end
    node = page.node_of(part)
    if part.kind == "sec":
        return page.byte(node.end) if where == "first" else part.end
    if node.open_end == node.end:
        raise Refused(2, f"{part.address} is an empty element (<{node.tag}>): nothing goes into it")
    return page.byte(node.open_end if where == "first" else node.close_start)


def _sections_around(page: Page, part: Part, itself: bool) -> list[Part]:
    out = [part] if itself else []
    out += list(page._part_ancestors(part))
    return [p for p in out if p.kind == "sec"]


Edits = list[tuple[int, int, int]]  # (offset, old length, new length) of each change, in offset order


def _stamp(page: Page, keys: list[tuple[Part, str]]) -> tuple[bytes, Edits]:
    """The page bytes with each section's heading carrying id="key", and the edits that made them."""
    data, edits = page.data, []
    for p, key in sorted({id(p): (p, key) for p, key in keys}.values(), key=lambda pk: -pk[0].start):
        end = page.byte(page.node_of(p).open_end)
        tag = data[p.start:end].decode("utf-8", errors="surrogateescape")
        new = _with_tag_id(tag, key, keep=False).encode("utf-8", errors="surrogateescape")
        data = data[:p.start] + new + data[end:]
        edits.insert(0, (p.start, end - p.start, len(new)))
    return data, edits


def _after_edits(x: int, edits: Edits) -> int:
    """Where the byte at x of a heading's "<" lands after edits inside start tags."""
    return x + sum(n - o for at, o, n in edits if at < x)


def _settle(path: Path, data: bytes, origin: dict[int, str]) -> bytes:
    """data with each id-less heading that was on the page before (origin: its offset in data -> its address
    key then) keeping that key, by writing it into the heading whenever the derived one has moved on, and with
    each new id-less heading carrying the id it derives now. No address is then taken over by another part."""
    while True:
        page = page_from(path, data)
        secs = [p for p in page.parts if p.kind == "sec" and p.derived]
        moved = [(p, origin[p.start]) for p in secs if p.start in origin and origin[p.start] != p.key]
        if not moved:
            break
        data, edits = _stamp(page, moved)
        origin = {_after_edits(x, edits): k for x, k in origin.items()}
    data, _ = _stamp(page, [(p, p.key) for p in secs if p.start not in origin])
    return data


def _derived_heads(page: Page) -> dict[int, str]:
    return {p.start: p.key for p in page.parts if p.kind == "sec" and p.derived}


# faults

def _new_faults(before: Page, after: Page) -> list[str]:
    """after's faults that before does not have; a fault is its message, wherever it sits."""
    left = Counter(msg for _, msg, _ in before.faults())
    out = []
    for at, msg, note in after.faults():
        if left[msg]:
            left[msg] -= 1
        else:
            out.append(f"line {after.line_of(at)}: {msg}{note}")
    return out


# files

@contextlib.contextmanager
def _locked(path: Path):
    """The page open and locked against other tidemark writes; a lock taken on a file a rename has since
    replaced is dropped and taken again on the new one."""
    import fcntl
    while True:
        with open(path, "rb") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                same = os.fstat(f.fileno()).st_ino == os.stat(path).st_ino
            except FileNotFoundError:
                same = False
            if same:
                yield f
                return


def _replace(path: Path, data: bytes) -> None:
    """Write data to a new private temporary file beside the page and rename it over the page, keeping the
    page's mode."""
    mode = stat.S_IMODE(path.stat().st_mode)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise


# the write

def write(path, op: str, target: str | None = None, if_hash: str | None = None, anchor: str | None = None,
          where: str | None = None, content: bytes | None = None, old: str | None = None,
          new: str | None = None) -> list[str] | None:
    """Make one write; returns "address hash" for each part that is new or changed, or None when the page
    stays as it was. Raises Refused, AddressError or PageError when it writes nothing."""
    path = Path(path)
    real = path.resolve()  # a symlinked page: the target is written and the link stays
    if op in ("set", "insert") and not (content or b"").strip():
        raise Refused(2, "no content on stdin or in --file; use delete to remove a part")
    with _locked(real) as f:
        page0 = page_from(path, f.read())
        tgt = page0.resolve(target) if target else None
        anc = page0.resolve(anchor) if anchor else None
        if tgt is not None and if_hash is not None and tgt.hash != if_hash.strip():
            raise Refused(3, f"{tgt.address} has changed: its hash is {tgt.hash}, not {if_hash}; "
                             f"get it again and redo the edit", [tgt.hash])
        if op == "patch":
            part = page0.source(tgt)
            o, n = old.encode("utf-8"), new.encode("utf-8")
            count = part.count(o) if o else 0
            if count != 1:
                raise Refused(2, f"--old is found {count} times in {tgt.address}; it must be found exactly once")
            content = part.replace(o, n)
            _require_whole(content, f"{tgt.address} after the patch")
            _require_safe(content, part, f"{tgt.address} after the patch")
        elif content is not None:
            _require_whole(content, "the content")
            _require_safe(content, page0.source(tgt) if op == "set" else b"", "the content")
        if op == "move" and (anc is tgt or (anc.cstart >= tgt.cstart and anc.cend <= tgt.cend)):
            raise Refused(2, f"{anc.address} is inside {tgt.address}: a part cannot move into itself")

        touched = []
        if tgt is not None:
            touched += _sections_around(page0, tgt, itself=op != "delete")
        if anc is not None:
            touched += _sections_around(page0, anc, itself=True)
        page1 = page_from(path, _stamp(page0, [(p, p.key) for p in touched if p.derived])[0])
        tgt = page1.resolve(target) if target else None
        anc = page1.resolve(anchor) if anchor else None
        data, heads = page1.data, _derived_heads(page1)
        if op in ("set", "patch"):
            if tgt.kind == "sec":
                content = _with_id(content, tgt.key)
            data, origin = _splice(data, heads, tgt.start, tgt.end, content)
        elif op == "delete":
            data, origin = _splice(data, heads, tgt.start, tgt.end, b"")
        elif op == "insert":
            at = _position(page1, anc, where)
            data, origin = _splice(data, heads, at, at, content)
        elif op == "move":
            at = _position(page1, anc, where)
            if tgt.start < at < tgt.end:
                raise Refused(2, f"that place is inside {tgt.address}: a part cannot move into itself")
            data, origin = _move(data, heads, tgt.start, tgt.end, at)
        else:
            raise ValueError(op)

        data = _settle(path, data, origin)
        if data == page0.data:
            return None
        page2 = page_from(path, data)
        faults = _new_faults(page0, page2)
        if faults:
            raise Refused(1, f"not written: the result has {len(faults)} new fault(s)",
                          [f"{path}:{m}" for m in faults])
        _replace(real, data)
    seen = {(p.address, p.hash) for p in page0.parts}
    return [f"{p.address} {p.hash}" for p in page2.parts if (p.address, p.hash) not in seen]


def _splice(data: bytes, heads: dict[int, str], a: int, b: int, content: bytes) -> tuple[bytes, dict[int, str]]:
    """data with bytes a..b replaced by content, and heads (offset -> key) moved along; a heading in a..b
    survives where the old and the new bytes agree from the start or from the end."""
    old = data[a:b]
    pre = len(os.path.commonprefix([old, content]))
    suf = len(os.path.commonprefix([old[pre:][::-1], content[pre:][::-1]]))
    out = {}
    for x, k in heads.items():
        if x < a + pre:
            out[x] = k
        elif x >= b - suf:
            out[x - b + a + len(content)] = k
    return data[:a] + content + data[b:], out


def _move(data: bytes, heads: dict[int, str], s: int, e: int, at: int) -> tuple[bytes, dict[int, str]]:
    """data with bytes s..e moved to offset at (outside them), and heads moved along."""
    chunk, rest = data[s:e], data[:s] + data[e:]
    to = at - len(chunk) if at >= e else at
    out = {}
    for x, k in heads.items():
        if s <= x < e:
            out[to + x - s] = k
        else:
            r = x if x < s else x - len(chunk)
            out[r if r < to else r + len(chunk)] = k
    return rest[:to] + chunk + rest[to:], out


# commands

def _content(args) -> bytes:
    if args.file and args.file != "-":
        try:
            return Path(args.file).read_bytes()
        except OSError as e:
            _fail(e)
    stdin = sys.stdin
    if stdin is None or stdin.isatty():
        _fail(PageError("give the content on stdin or with --file"))
    return stdin.buffer.read() if hasattr(stdin, "buffer") else stdin.read().encode("utf-8")


def _run(args, **kw) -> None:
    try:
        lines = write(args.path, **kw)
    except Refused as e:
        for ln in e.lines:
            print(ln)
        print(f"tidemark page: {e}", file=sys.stderr)
        sys.exit(e.code)
    except (OSError, PageError, AddressError) as e:
        _fail(e)
    if lines is None:
        print(f"{args.path}: unchanged")
        return
    for ln in lines:
        print(ln)
    if not lines:
        print(f"{args.path}: written")


def _place(args) -> tuple[str, str]:
    for where in ("before", "after", "into"):
        if getattr(args, where):
            anchor = getattr(args, where)
            if where == "into":
                if not (args.first or args.last):
                    _fail(PageError("--into takes --first or --last"))
                return anchor, "first" if args.first else "last"
            if args.first or args.last:
                _fail(PageError("--first and --last go with --into"))
            return anchor, where
    raise AssertionError


def cmd_set(_cfg, args) -> None:
    _run(args, op="set", target=args.address, if_hash=args.if_hash, content=_content(args))


def cmd_insert(_cfg, args) -> None:
    anchor, where = _place(args)
    _run(args, op="insert", anchor=anchor, where=where, content=_content(args))


def cmd_delete(_cfg, args) -> None:
    _run(args, op="delete", target=args.address, if_hash=args.if_hash)


def cmd_move(_cfg, args) -> None:
    anchor, where = _place(args)
    _run(args, op="move", target=args.address, if_hash=args.if_hash, anchor=anchor, where=where)


def cmd_patch(_cfg, args) -> None:
    _run(args, op="patch", target=args.address, if_hash=args.if_hash, old=args.old, new=args.new)


ADDRESS = "sec:<id>, q:<data-id>, item:<data-item-id>, or a path such as sec:a/q:b"


def _hash_arg(p) -> None:
    p.add_argument("--if-hash", required=True, metavar="H",
                   help="the part's hash from outline or get; a different current hash refuses the write (exit 3)")


def _place_args(p) -> None:
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--before", metavar="ADDR", help="just before that part")
    g.add_argument("--after", metavar="ADDR", help="just after that part (after a section: before the next heading)")
    g.add_argument("--into", metavar="ADDR", help="inside that part, with --first or --last")
    h = p.add_mutually_exclusive_group()
    h.add_argument("--first", action="store_true", help="with --into: right after its start tag (a section: its "
                   "heading)")
    h.add_argument("--last", action="store_true", help="with --into: right before its end tag (a section: its end)")


def add_parsers(psub) -> None:
    s = psub.add_parser("set", help="replace a part's exact bytes with the content of stdin or --file")
    s.add_argument("path")
    s.add_argument("address", help=ADDRESS)
    _hash_arg(s)
    s.add_argument("--file", help="read the new content from this file (default: stdin)")
    s.set_defaults(fn=cmd_set)
    i = psub.add_parser("insert", help="insert the content of stdin or --file before, after or into a part")
    i.add_argument("path")
    _place_args(i)
    i.add_argument("--file", help="read the content from this file (default: stdin)")
    i.set_defaults(fn=cmd_insert)
    d = psub.add_parser("delete", help="remove a part's bytes")
    d.add_argument("path")
    d.add_argument("address", help=ADDRESS)
    _hash_arg(d)
    d.set_defaults(fn=cmd_delete)
    m = psub.add_parser("move", help="move a part before, after or into another")
    m.add_argument("path")
    m.add_argument("address", help=ADDRESS)
    _place_args(m)
    _hash_arg(m)
    m.set_defaults(fn=cmd_move)
    p = psub.add_parser("patch", help="replace the one occurrence of --old inside a part with --new")
    p.add_argument("path")
    p.add_argument("address", help=ADDRESS)
    _hash_arg(p)
    p.add_argument("--old", required=True, help="exact text found once in the part's source (--old=-x for a "
                   "leading dash)")
    p.add_argument("--new", required=True, help="its replacement, possibly empty")
    p.set_defaults(fn=cmd_patch)
