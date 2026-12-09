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
import os
import re
import stat
import sys
from collections import Counter
from pathlib import Path

from .pagecli import (
    LEVEL,
    VOID,
    AddressError,
    Page,
    PageError,
    Part,
    _fail,
    _Tree,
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


def _with_id(content: bytes, key: str) -> bytes:
    """A section's new content with its heading carrying the section's id, unless it has an id of its own."""
    text = content.decode("utf-8")
    tree = _Tree(text, [0] + [m.end() for m in re.finditer("\n", text)])
    tree.feed(text)
    tree.finish()
    first = next(iter(tree.root.children), None)
    lead = "".join(t for at, t, owner in tree.chunks if owner is tree.root and (first is None or at < first.start))
    if first is None or first.tag not in LEVEL or lead.strip():
        raise Refused(2, "a section's content starts with its heading (<h2> or <h3>); use delete to remove one")
    if "id" in first.attrs:
        return content
    at = first.start + 1 + len(first.tag)
    return (text[:at] + f' id="{key}"' + text[at:]).encode("utf-8")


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


def _stamp(page: Page, sections: list[Part]) -> bytes:
    """The page bytes with each derived section's id written into its heading's start tag."""
    data = page.data
    for p in sorted({id(p): p for p in sections if p.derived}.values(), key=lambda p: -p.start):
        at = p.start + 1 + len(p.tag)
        data = data[:at] + f' id="{p.key}"'.encode() + data[at:]
    return data


# faults

def _fault_key(msg: str) -> str:
    return re.sub(r"\bline \d+", "line N", msg)


def _new_faults(before: Page, after: Page) -> list[str]:
    left = Counter(_fault_key(m) for m in before.problems())
    out = []
    for m in after.problems():
        k = _fault_key(m)
        if left[k]:
            left[k] -= 1
        else:
            out.append(m)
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
    """Write data to a temporary file beside the page and rename it over the page, keeping the page's mode."""
    mode = stat.S_IMODE(path.stat().st_mode)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# the write

def write(path, op: str, target: str | None = None, if_hash: str | None = None, anchor: str | None = None,
          where: str | None = None, content: bytes | None = None, old: str | None = None,
          new: str | None = None) -> list[str]:
    """Make one write; returns "address hash" for each part that is new or changed. Raises Refused,
    AddressError or PageError when it writes nothing."""
    path = Path(path)
    with _locked(path) as f:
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
        elif content is not None:
            _require_whole(content, "the content")
        if op == "move" and (anc is tgt or (anc.cstart >= tgt.cstart and anc.cend <= tgt.cend)):
            raise Refused(2, f"{anc.address} is inside {tgt.address}: a part cannot move into itself")

        touched = []
        if tgt is not None:
            touched += _sections_around(page0, tgt, itself=op != "delete")
        if anc is not None:
            touched += _sections_around(page0, anc, itself=True)
        page1 = page_from(path, _stamp(page0, touched))
        tgt = page1.resolve(target) if target else None
        anc = page1.resolve(anchor) if anchor else None
        data = page1.data
        if op in ("set", "patch"):
            if tgt.kind == "sec":
                content = _with_id(content, tgt.key)
            data = data[:tgt.start] + content + data[tgt.end:]
        elif op == "delete":
            data = data[:tgt.start] + data[tgt.end:]
        elif op == "insert":
            at = _position(page1, anc, where)
            data = data[:at] + content + data[at:]
        elif op == "move":
            at = _position(page1, anc, where)
            chunk = data[tgt.start:tgt.end]
            if tgt.start < at < tgt.end:
                raise Refused(2, f"that place is inside {tgt.address}: a part cannot move into itself")
            rest = data[:tgt.start] + data[tgt.end:]
            if at >= tgt.end:
                at -= len(chunk)
            data = rest[:at] + chunk + rest[at:]
        else:
            raise ValueError(op)

        if data == page0.data:
            return []
        page2 = page_from(path, data)
        faults = _new_faults(page0, page2)
        if faults:
            raise Refused(1, f"not written: the result has {len(faults)} new fault(s)",
                          [f"{path}:{m}" for m in faults])
        _replace(path, data)
    seen = {(p.address, p.hash) for p in page0.parts}
    return [f"{p.address} {p.hash}" for p in page2.parts if (p.address, p.hash) not in seen]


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
    for ln in lines:
        print(ln)
    if not lines:
        print(f"{args.path}: unchanged" if kw["op"] in ("set", "patch") else f"{args.path}: written")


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
