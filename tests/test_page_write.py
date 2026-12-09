"""`tidemark page set|insert|delete|move|patch`: writes by part, guarded by the part's hash and by `check`.

    uv run python -m unittest discover -s tests -p test_page_write.py
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import unittest
from unittest import mock

try:
    import test_page_cli as base
except ImportError:  # run as tests.test_page_write
    from tests import test_page_cli as base

from tidemark import TEMPLATE_DIR, pagecli, pagewrite

GOOD_B, CRLF, between = base.GOOD_B, base.CRLF, base.between

# The first and second "Results" headings, told apart by what follows them.
RESULTS_1 = b"<h2>Results</h2>\n<p>First"
RESULTS_2 = b"<h2>Results</h2>\n<p>Second"
CARD_VENUE = between(GOOD_B, b'<div class="question" data-id="venue"', b"\n<h2>Results</h2>\n<p>Second")
ITEM = between(GOOD_B, b'<section class="entry"', b'\n<h2 id="kept-id"')
KEPT = between(GOOD_B, b'<h2 id="kept-id">', "<h2>Straße".encode())


def xhash(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:8]


def once(data: bytes, old: bytes, new: bytes) -> bytes:
    """data with its one occurrence of old replaced by new."""
    assert data.count(old) == 1, (old, data.count(old))
    return data.replace(old, new)


def stamp(data: bytes, marker: bytes, sid: str) -> bytes:
    """data with id="sid" written into the heading that starts marker (a "<h2>" or "<h3>" opener)."""
    tag = marker[1:3]
    return once(data, marker, b"<" + tag + f' id="{sid}"'.encode() + marker[3:])


class WriteCase(base.CliCase):
    def content(self, data: bytes | str) -> str:
        path = self.tmp / f"content-{len(list(self.tmp.iterdir()))}.txt"
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return str(path)

    def reread(self, path=None):
        return pagecli.read_page(path or self.good)

    def h(self, address, path=None) -> str:
        return self.reread(path).resolve(address).hash

    def get(self, address, path=None) -> bytes:
        p = self.reread(path)
        return p.source(p.resolve(address))

    def snapshot(self, path=None):
        path = path or self.good
        st = path.stat()
        return path.read_bytes(), st.st_mtime_ns, st.st_ino

    def assertUnchanged(self, before, path=None):
        self.assertEqual(self.snapshot(path), before)


class Set(WriteCase):
    def test_set_replaces_the_exact_bytes_and_stamps_the_section_around(self):
        new = b'<section class="entry" data-item-id="exp-ocr"><h3>OCR v2</h3><p>CER 3 %.</p></section>'
        code, out = self.run_cli("page", "set", str(self.good), "item:exp-ocr", "--if-hash", xhash(ITEM),
                                 "--file", self.content(new))
        self.assertEqual(code, 0, out)
        want = stamp(once(GOOD_B, ITEM, new), RESULTS_2, "results-2")
        self.assertEqual(self.good.read_bytes(), want)
        self.assertEqual(self.get("item:exp-ocr"), new)
        self.assertIn(f"item:exp-ocr {xhash(new)}", out)  # the new hash, ready for the next write

    def test_a_stale_hash_is_refused_with_exit_3_and_the_current_hash(self):
        before = self.snapshot()
        code, out = self.run_cli("page", "set", str(self.good), "item:exp-ocr", "--if-hash", "0badc0de",
                                 "--file", self.content("<p>x</p>"))
        self.assertEqual(code, 3)
        self.assertIn(xhash(ITEM), out)
        self.assertUnchanged(before)

    def test_a_whitespace_only_change_makes_the_hash_stale(self):
        old = xhash(ITEM)
        self.good.write_bytes(GOOD_B.replace(b"<p>Character error", b"<p>Character\terror"))
        before = self.snapshot()
        code, _ = self.run_cli("page", "set", str(self.good), "item:exp-ocr", "--if-hash", old,
                               "--file", self.content("<p>x</p>"))
        self.assertEqual(code, 3)
        self.assertUnchanged(before)

    def test_first_touch_writes_the_id_once_and_it_survives_a_heading_rename(self):
        sec = between(GOOD_B, RESULTS_1, RESULTS_2)
        new = "<h2>Outcomes</h2>\n<p>New first.</p>\n"
        code, out = self.run_cli("page", "set", str(self.good), "sec:results", "--if-hash", xhash(sec),
                                 "--file", self.content(new))
        self.assertEqual(code, 0, out)
        written = b'<h2 id="results">Outcomes</h2>\n<p>New first.</p>\n'
        self.assertEqual(self.good.read_bytes(), once(GOOD_B, sec, written))
        part = self.reread().resolve("sec:results")
        self.assertEqual((part.derived, part.title), (False, "Outcomes"))
        # The second "Results" keeps its address: the written id does not shift the derived ones.
        self.assertIn("sec:results-2", [p.address for p in self.reread().parts])
        code, out = self.run_cli("page", "set", str(self.good), "sec:results", "--if-hash", xhash(written),
                                 "--file", self.content("<h2>Outcomes again</h2>\n<p>Newer.</p>\n"))
        self.assertEqual(code, 0, out)
        data = self.good.read_bytes()
        self.assertEqual(data.count(b'id="results"'), 1)
        self.assertIn(b'<h2 id="results">Outcomes again</h2>\n<p>Newer.</p>\n', data)

    def test_a_write_inside_a_section_stamps_every_section_around_it_and_no_other(self):
        code, out = self.run_cli("page", "set", str(self.good), "q:venue", "--if-hash", xhash(CARD_VENUE),
                                 "--file", self.content(CARD_VENUE.replace(b"Hall B", b"Hall C")))
        self.assertEqual(code, 0, out)
        want = once(GOOD_B, CARD_VENUE, CARD_VENUE.replace(b"Hall B", b"Hall C"))
        want = stamp(stamp(want, RESULTS_1, "results"), "<h3>Détails".encode(), "details-notes")
        self.assertEqual(self.good.read_bytes(), want)
        derived = {p.address for p in self.reread().parts if p.derived}
        self.assertEqual(derived, {"sec:results-2", "sec:stra-e-olmuhle", "sec:section"})

    def test_a_section_keeps_a_written_id_when_the_new_heading_has_none(self):
        code, _ = self.run_cli("page", "set", str(self.good), "sec:kept-id", "--if-hash", xhash(KEPT),
                               "--file", self.content("<h2>Plain</h2>\n"))
        self.assertEqual(code, 0)
        self.assertEqual(self.good.read_bytes(), once(GOOD_B, KEPT, b'<h2 id="kept-id">Plain</h2>\n'))

    def test_a_section_must_start_with_its_heading(self):
        before = self.snapshot()
        code, out = self.run_cli("page", "set", str(self.good), "sec:kept-id", "--if-hash", xhash(KEPT),
                                 "--file", self.content("<p>No heading</p>\n"))
        self.assertEqual(code, 2, out)
        self.assertIn("heading", out)
        self.assertUnchanged(before)

    def test_an_unchanged_result_writes_nothing(self):
        before = self.snapshot()
        code, out = self.run_cli("page", "set", str(self.good), "sec:kept-id", "--if-hash", xhash(KEPT),
                                 "--file", self.content(KEPT))
        self.assertEqual(code, 0, out)
        self.assertUnchanged(before)

    def test_stdin_feeds_the_content(self):
        new = '<section class="entry" data-item-id="exp-ocr"><h3>Ünï 🙂</h3></section>'.encode()
        res = subprocess.run([sys.executable, "-m", "tidemark.cli", "page", "set", str(self.good), "item:exp-ocr",
                              "--if-hash", xhash(ITEM)], input=new, capture_output=True, env=dict(os.environ), check=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.get("item:exp-ocr"), new)


class Refusals(WriteCase):
    def test_content_that_is_not_whole_elements_is_refused(self):
        before = self.snapshot()
        for bad in ("<div><p>x</p>", "<p>x</p></div>", "<p>x</p><div", "<p>x", "<!-- open", "</main><main>"):
            for argv in (("insert", "--before", "sec:kept-id"),
                         ("set", "item:exp-ocr", "--if-hash", xhash(ITEM))):
                code, out = self.run_cli("page", argv[0], str(self.good), *argv[1:], "--file", self.content(bad))
                self.assertEqual(code, 2, (bad, argv, out))
                self.assertUnchanged(before)

    def test_a_write_that_adds_a_check_fault_is_refused_and_lists_it(self):
        before = self.snapshot()
        code, out = self.run_cli("page", "insert", "--after", "q:venue", str(self.good),
                                 "--file", self.content('<h2 id="kept-id">Again</h2>'))
        self.assertEqual(code, 1)
        self.assertIn('duplicate id "kept-id"', out)
        self.assertUnchanged(before)
        code, out = self.run_cli("page", "set", str(self.good), "q:venue", "--if-hash", xhash(CARD_VENUE),
                                 "--file", self.content('<div class="question" data-id="venue"><p class="q-text">?</p>'
                                                        "</div>"))
        self.assertEqual(code, 1)
        self.assertIn("no ul or ol", out)
        self.assertUnchanged(before)

    def test_a_faulty_page_takes_writes_that_add_no_fault(self):
        page = pagecli.read_page(self.bad)
        n = len(page.problems())
        code, out = self.run_cli("page", "insert", "--into", "q:no-text", "--last", str(self.bad),
                                 "--file", self.content('<p class="q-text">Now?</p>'))
        self.assertEqual(code, 0, out)
        self.assertEqual(len(pagecli.read_page(self.bad).problems()), n - 1)
        before = self.snapshot(self.bad)
        code, out = self.run_cli("page", "insert", "--into", "q:no-text", "--last", str(self.bad),
                                 "--file", self.content('<p id="dup">third dup</p>'))
        self.assertEqual(code, 1, out)
        self.assertUnchanged(before, self.bad)

    def test_an_unknown_address_writes_nothing(self):
        before = self.snapshot()
        code, _ = self.run_cli("page", "delete", str(self.good), "sec:nope", "--if-hash", "00000000")
        self.assertEqual(code, 2)
        self.assertUnchanged(before)


class Insert(WriteCase):
    CARD = b'<div class="question" data-id="new" data-type="text"><p class="q-text">New?</p></div>'

    def test_before_a_card_then_get_is_byte_exact(self):
        code, out = self.run_cli("page", "insert", "--before", "q:venue", str(self.good),
                                 "--file", self.content(self.CARD + b"\n"))
        self.assertEqual(code, 0, out)
        want = once(GOOD_B, CARD_VENUE, self.CARD + b"\n" + CARD_VENUE)
        want = stamp(stamp(want, RESULTS_1, "results"), "<h3>Détails".encode(), "details-notes")
        self.assertEqual(self.good.read_bytes(), want)
        self.assertEqual(self.get("q:new"), self.CARD)
        self.assertEqual(self.reread().resolve("q:new").parent.address, "sec:details-notes")

    def test_after_a_section_lands_before_the_next_heading(self):
        code, _ = self.run_cli("page", "insert", "--after", "sec:kept-id", str(self.good),
                               "--file", self.content("<p>P</p>\n"))
        self.assertEqual(code, 0)
        self.assertEqual(self.good.read_bytes(), once(GOOD_B, KEPT, KEPT + b"<p>P</p>\n"))

    def test_into_a_section_first_and_last(self):
        code, _ = self.run_cli("page", "insert", "--into", "sec:kept-id", "--first", str(self.good),
                               "--file", self.content("<p>F</p>"))
        self.assertEqual(code, 0)
        code, _ = self.run_cli("page", "insert", "--into", "sec:kept-id", "--last", str(self.good),
                               "--file", self.content("<p>L</p>\n"))
        self.assertEqual(code, 0)
        head = b'<h2 id="kept-id">Renamed <span class="badge">new</span> heading</h2>'
        want = once(GOOD_B, KEPT, head + b"<p>F</p>" + KEPT[len(head):] + b"<p>L</p>\n")
        self.assertEqual(self.good.read_bytes(), want)

    def test_into_a_card_and_an_item(self):
        code, _ = self.run_cli("page", "insert", "--into", "q:venue", "--last", str(self.good),
                               "--file", self.content("<p>Last</p>\n"))
        self.assertEqual(code, 0)
        code, _ = self.run_cli("page", "insert", "--into", "item:exp-ocr", "--first", str(self.good),
                               "--file", self.content("<p>First</p>"))
        self.assertEqual(code, 0)
        card = CARD_VENUE[:-len(b"</div>")] + b"<p>Last</p>\n</div>"
        item = ITEM.replace(b'data-item-id="exp-ocr">', b'data-item-id="exp-ocr"><p>First</p>')
        self.assertEqual(self.get("q:venue"), card)
        self.assertEqual(self.get("item:exp-ocr"), item)

    def test_optional_end_tags_inside_the_content_are_fine(self):
        code, out = self.run_cli("page", "insert", "--into", "sec:kept-id", "--last", str(self.good),
                                 "--file", self.content("<ul><li>a<li>b</ul>\n"))
        self.assertEqual(code, 0, out)

    def test_a_derived_id_avoids_report_js_ids(self):
        path = self.tmp / "top.html"
        path.write_bytes(base.wrap("<h2>Top</h2><p>x</p>"))
        code, out = self.run_cli("page", "insert", "--into", "sec:top-2", "--last", str(path),
                                 "--file", self.content("<p>y</p>"))
        self.assertEqual(code, 0, out)
        self.assertEqual(path.read_bytes(), base.wrap('<h2 id="top-2">Top</h2><p>x</p><p>y</p>'))


class MoveDelete(WriteCase):
    def test_move_a_section_before_another_then_get_is_byte_exact(self):
        code, out = self.run_cli("page", "move", str(self.good), "sec:kept-id", "--before", "sec:results",
                                 "--if-hash", xhash(KEPT))
        self.assertEqual(code, 0, out)
        want = once(GOOD_B, KEPT, b"")
        want = once(want, RESULTS_1, KEPT + RESULTS_1)
        want = stamp(want, RESULTS_1, "results")
        self.assertEqual(self.good.read_bytes(), want)
        self.assertEqual(self.get("sec:kept-id"), KEPT)
        self.assertEqual([p.address for p in self.reread().parts if p.depth == 0][:3],
                         ["q:top-q", "sec:kept-id", "sec:results"])

    def test_move_an_item_after_a_card(self):
        code, out = self.run_cli("page", "move", str(self.good), "item:exp-ocr", "--after", "q:venue",
                                 "--if-hash", xhash(ITEM))
        self.assertEqual(code, 0, out)
        want = once(GOOD_B, ITEM, b"")
        want = once(want, CARD_VENUE, CARD_VENUE + ITEM)
        want = stamp(stamp(stamp(want, RESULTS_1, "results"), "<h3>Détails".encode(), "details-notes"),
                     RESULTS_2, "results-2")
        self.assertEqual(self.good.read_bytes(), want)
        self.assertEqual(self.get("item:exp-ocr"), ITEM)

    def test_move_into_itself_is_refused(self):
        before = self.snapshot()
        sec = between(GOOD_B, RESULTS_1, RESULTS_2)
        code, out = self.run_cli("page", "move", str(self.good), "sec:results", "--after", "q:venue",
                                 "--if-hash", xhash(sec))
        self.assertEqual(code, 2, out)
        self.assertUnchanged(before)

    def test_move_with_a_stale_hash_is_refused(self):
        before = self.snapshot()
        code, _ = self.run_cli("page", "move", str(self.good), "sec:kept-id", "--before", "sec:results",
                               "--if-hash", xhash(KEPT + b" "))
        self.assertEqual(code, 3)
        self.assertUnchanged(before)

    def test_delete_removes_exactly_the_part(self):
        code, out = self.run_cli("page", "delete", str(self.good), "item:exp-ocr", "--if-hash", xhash(ITEM))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), stamp(once(GOOD_B, ITEM, b""), RESULTS_2, "results-2"))
        self.assertNotIn("item:exp-ocr", [p.address for p in self.reread().parts])

    def test_delete_with_a_stale_hash_is_refused(self):
        before = self.snapshot()
        code, _ = self.run_cli("page", "delete", str(self.good), "item:exp-ocr", "--if-hash", xhash(b"x"))
        self.assertEqual(code, 3)
        self.assertUnchanged(before)


class Patch(WriteCase):
    def test_old_string_replaced_once_inside_the_part(self):
        code, out = self.run_cli("page", "patch", str(self.good), "q:venue", "--if-hash", xhash(CARD_VENUE),
                                 "--old", "Hall B", "--new", "Hall B (closed)")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.get("q:venue"), CARD_VENUE.replace(b"Hall B", b"Hall B (closed)"))

    def test_old_string_must_match_exactly_once(self):
        before = self.snapshot()
        for old in ("Hall Z", "Hall", "Second results"):  # missing, twice, outside the part
            code, out = self.run_cli("page", "patch", str(self.good), "q:venue", "--if-hash", xhash(CARD_VENUE),
                                     "--old", old, "--new", "x")
            self.assertEqual(code, 2, (old, out))
            self.assertUnchanged(before)

    def test_a_patch_that_unbalances_the_part_is_refused(self):
        before = self.snapshot()
        code, out = self.run_cli("page", "patch", str(self.good), "q:venue", "--if-hash", xhash(CARD_VENUE),
                                 "--old", "</ul>", "--new", "")
        self.assertNotEqual(code, 0, out)
        self.assertUnchanged(before)

    def test_a_patch_of_a_derived_heading_keeps_the_id(self):
        sec = between(GOOD_B, RESULTS_2, b'<h2 id="kept-id">')
        code, out = self.run_cli("page", "patch", str(self.good), "sec:results-2", "--if-hash", xhash(sec),
                                 "--old", "<h2>Results</h2>", "--new", "<h2>Findings</h2>")
        self.assertEqual(code, 0, out)
        self.assertIn(b'<h2 id="results-2">Findings</h2>\n<p>Second', self.good.read_bytes())


class Files(WriteCase):
    def test_the_write_is_an_atomic_rename_that_keeps_the_mode(self):
        os.chmod(self.good, 0o640)
        ino = self.good.stat().st_ino
        code, _ = self.run_cli("page", "delete", str(self.good), "item:exp-ocr", "--if-hash", xhash(ITEM))
        self.assertEqual(code, 0)
        st = self.good.stat()
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o640)
        self.assertNotEqual(st.st_ino, ino)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir() if not p.name.startswith("content-")),
                         ["bad.html", "good.html"])


class CrlfMultibyte(WriteCase):
    def setUp(self):
        super().setUp()
        self.crlf = self.tmp / "crlf.html"
        self.crlf.write_bytes(CRLF)

    def test_set_insert_delete_on_crlf_and_multibyte_text(self):
        zwei = between(CRLF, b"<h2>Zwei", b"</main>")
        new = "<h2>Zwei ✓✓</h2>\r\n<p>Ende 😀 ß</p>\r\n".encode()
        code, out = self.run_cli("page", "set", str(self.crlf), "sec:zwei", "--if-hash", xhash(zwei),
                                 "--file", self.content(new))
        self.assertEqual(code, 0, out)
        written = '<h2 id="zwei">Zwei ✓✓</h2>\r\n<p>Ende 😀 ß</p>\r\n'.encode()
        want = once(CRLF, zwei, written)
        self.assertEqual(self.crlf.read_bytes(), want)
        self.assertEqual(self.get("sec:zwei", self.crlf), written)

        card = between(CRLF, b'<div class="question"', b"\r\n<h2>Zwei")
        code, out = self.run_cli("page", "insert", "--into", "q:q😀", "--last", str(self.crlf),
                                 "--file", self.content("<p>Noch 🙂</p>\r\n"))
        self.assertEqual(code, 0, out)
        card2 = card[:-len(b"</div>")] + "<p>Noch 🙂</p>\r\n</div>".encode()
        want = once(want, card, card2)
        self.assertEqual(self.crlf.read_bytes(), want)
        self.assertEqual(self.get("q:q😀", self.crlf), card2)

        code, out = self.run_cli("page", "delete", str(self.crlf), "q:q😀", "--if-hash", xhash(card2))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.crlf.read_bytes(), once(want, card2, b""))
        self.assertEqual(pagecli.read_page(self.crlf).problems(), [])


class PageCase(WriteCase):
    """Writes on a small page of its own, given as the body of its <main>."""

    def use_page(self, body: str):
        self.good.write_bytes(base.wrap(body))
        return self.good


class EmptyContent(WriteCase):
    def cli(self, *argv, stdin=None, input=None):
        return subprocess.run([sys.executable, "-m", "tidemark.cli", "page", *argv], stdin=stdin, input=input,
                              capture_output=True, env=dict(os.environ), check=False)

    def test_set_with_nothing_on_stdin_deletes_nothing(self):
        before = self.snapshot()
        argv = ("set", str(self.good), "item:exp-ocr", "--if-hash", xhash(ITEM))
        for res in (self.cli(*argv, stdin=subprocess.DEVNULL), self.cli(*argv, input=b""),
                    self.cli(*argv, input=b" \n\t\n")):
            self.assertEqual(res.returncode, 2, res)
            self.assertIn(b"delete", res.stderr)
            self.assertUnchanged(before)

    def test_set_and_insert_with_an_empty_file_are_refused(self):
        before = self.snapshot()
        for data in (b"", b"\n  \n"):
            code, out = self.run_cli("page", "set", str(self.good), "q:venue", "--if-hash", xhash(CARD_VENUE),
                                     "--file", self.content(data))
            self.assertEqual(code, 2, out)
            code, out = self.run_cli("page", "insert", "--after", "q:venue", str(self.good),
                                     "--file", self.content(data))
            self.assertEqual(code, 2, out)
            self.assertUnchanged(before)


class AddressStability(PageCase):
    """No write moves the address of a part it did not touch, nor lets a saved address and hash name another part."""

    def addresses(self):
        return [(p.address, p.derived) for p in self.reread().parts]

    def test_inserting_a_same_named_section_keeps_the_old_one_at_its_address(self):
        self.use_page("<h2>A</h2><p>a</p><h2>Notes</h2><p>old</p>")
        code, out = self.run_cli("page", "insert", "--into", "sec:a", "--last", str(self.good),
                                 "--file", self.content("<h2>Notes</h2><p>new</p>"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), base.wrap(
            '<h2 id="a">A</h2><p>a</p><h2 id="notes-2">Notes</h2><p>new</p><h2 id="notes">Notes</h2><p>old</p>'))
        self.assertEqual(self.get("sec:notes"), b'<h2 id="notes">Notes</h2><p>old</p>')
        self.assertIn(f"sec:notes-2 {xhash(b'<h2 id=\"notes-2\">Notes</h2><p>new</p>')}", out)
        self.assertIn(f"sec:notes {xhash(b'<h2 id=\"notes\">Notes</h2><p>old</p>')}", out)

    def test_deleting_one_of_two_same_named_sections_keeps_the_other_at_its_address(self):
        self.use_page("<h2>Notes</h2><p>1</p><h2>Notes</h2><p>2</p>")
        code, out = self.run_cli("page", "delete", str(self.good), "sec:notes", "--if-hash",
                                 xhash(b"<h2>Notes</h2><p>1</p>"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), base.wrap('<h2 id="notes-2">Notes</h2><p>2</p>'))
        self.assertEqual(self.addresses(), [("sec:notes-2", False)])

    def test_a_saved_address_and_hash_never_edit_another_wrapper(self):
        rep = "<h2>Repeat</h2><p>same</p>"
        self.use_page(f'<div data-w="A">{rep}</div><div data-w="B">{rep}</div><div data-w="C">{rep}</div>')
        h = self.h("sec:repeat-2")
        self.assertEqual(h, self.h("sec:repeat"))  # identical bytes, identical hashes
        code, out = self.run_cli("page", "delete", str(self.good), "sec:repeat", "--if-hash", h)
        self.assertEqual(code, 0, out)
        code, out = self.run_cli("page", "patch", str(self.good), "sec:repeat-2", "--if-hash", h,
                                 "--old", "same", "--new", "edited")
        self.assertEqual(code, 3, out)
        data = self.good.read_bytes()
        self.assertNotIn(b"edited", data)
        self.assertIn(b'<div data-w="C"><h2 id="repeat-3">Repeat</h2><p>same</p></div>', data)

    def test_a_move_keeps_the_addresses_of_the_sections_it_reorders(self):
        self.use_page("<h2>A</h2><p>a</p><h3>X</h3><p>1</p><h2>B</h2><h3>X</h3><p>2</p>")
        b = between(base.wrap("<h2>A</h2><p>a</p><h3>X</h3><p>1</p><h2>B</h2><h3>X</h3><p>2</p>"), b"<h2>B", b"</main>")
        code, out = self.run_cli("page", "move", str(self.good), "sec:b", "--before", "sec:a", "--if-hash", xhash(b))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), base.wrap(
            '<h2 id="b">B</h2><h3 id="x-2">X</h3><p>2</p><h2 id="a">A</h2><p>a</p><h3 id="x">X</h3><p>1</p>'))

    def test_a_heading_with_two_id_attributes_is_never_stamped(self):
        self.use_page('<h2 id="a" id="">A</h2><p>a</p>')
        before = self.snapshot()
        code, out = self.run_cli("page", "insert", "--into", "sec:a", "--last", str(self.good),
                                 "--file", self.content("<p>b</p>"))
        self.assertEqual(code, 2, out)
        self.assertIn("id attribute", out)
        self.assertUnchanged(before)

    def test_content_with_a_repeated_id_attribute_is_refused(self):
        before = self.snapshot()
        for bad in ('<h2 id="x" id="y">X</h2>', '<div class="question" data-id="a" data-id="b" data-type="text">'
                    '<p class="q-text">?</p></div>'):
            code, out = self.run_cli("page", "insert", "--after", "sec:kept-id", str(self.good),
                                     "--file", self.content(bad))
            self.assertEqual(code, 2, (bad, out))
            self.assertUnchanged(before)


class IdStamping(PageCase):
    def test_an_empty_or_valueless_id_is_replaced_not_doubled(self):
        for head in ('<h2 id="">', "<h2 id>", "<h2 ID=''>", '<h2 class="x" id="" title="t">'):
            self.use_page(f"{head}Venue</h2><p>v</p>")
            code, out = self.run_cli("page", "insert", "--into", "sec:venue", "--last", str(self.good),
                                     "--file", self.content("<p>w</p>"))
            self.assertEqual(code, 0, (head, out))
            data = self.good.read_bytes()
            self.assertEqual(len(re.findall(rb"\sid\b", data, re.I)), 1, data)
            self.assertIn(b'<h2 id="venue"', data.replace(b'<h2 class="x"', b"<h2"))
            self.assertEqual(self.addresses(), [("sec:venue", False)])

    def addresses(self):
        return [(p.address, p.derived) for p in self.reread().parts]

    def test_set_keeps_an_escaped_id_intact(self):
        self.use_page('<h2 id="a&quot;b&amp;c">A</h2><p>a</p>')
        code, out = self.run_cli("page", "set", str(self.good), 'sec:a"b&c', "--if-hash",
                                 xhash(b'<h2 id="a&quot;b&amp;c">A</h2><p>a</p>'),
                                 "--file", self.content("<h2>Renamed</h2><p>n</p>"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), base.wrap('<h2 id="a&quot;b&amp;c">Renamed</h2><p>n</p>'))
        self.assertEqual(self.addresses(), [('sec:a"b&c', False)])

    def test_set_with_an_empty_id_in_the_new_heading_keeps_the_section_id(self):
        code, out = self.run_cli("page", "set", str(self.good), "sec:kept-id", "--if-hash", xhash(KEPT),
                                 "--file", self.content('<h2 id="">Plain</h2>\n'))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), once(GOOD_B, KEPT, b'<h2 id="kept-id">Plain</h2>\n'))

    def test_only_an_h2_or_h3_starts_a_section(self):
        before = self.snapshot()
        for new in ("<h1>Renamed</h1><p>x</p>", "<h4>Renamed</h4><p>x</p>",
                    '<h2 class="bn-notoc">Renamed</h2><p>x</p>'):
            code, out = self.run_cli("page", "set", str(self.good), "sec:kept-id", "--if-hash", xhash(KEPT),
                                     "--file", self.content(new))
            self.assertEqual(code, 2, (new, out))
            self.assertUnchanged(before)

    def test_a_write_that_leaves_no_part_says_written_not_unchanged(self):
        card = '<div class="question" data-id="z" data-type="text"><p class="q-text">?</p></div>'
        self.use_page(card)
        code, out = self.run_cli("page", "set", str(self.good), "q:z", "--if-hash", xhash(card.encode()),
                                 "--file", self.content("<p>plain</p>"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), base.wrap("<p>plain</p>"))
        self.assertNotIn("unchanged", out)
        self.assertIn("written", out)


def report_js_slugs(seed: list[str], texts: list[str]) -> list[str]:
    """The ids report.js's slug() gives these heading texts in turn, with seed already in use."""
    src = (TEMPLATE_DIR / "report.js").read_text(encoding="utf-8")
    m = re.search(r"\n([ \t]*)function slug\(s\) \{.*?\n\1\}", src, re.S)
    js = (f"var used = {{}};\n{json.dumps(seed)}.forEach(function (i) {{ used[i] = true; }});\n{m.group(0)}\n"
          f"process.stdout.write(JSON.stringify({json.dumps(texts)}.map(slug)));")
    res = subprocess.run(["node", "-e", js], capture_output=True, check=True, text=True)
    return json.loads(res.stdout)


class ReportJsParity(PageCase):
    HEADS = ["Constructor", "constructor", "Top", "Notes", "Notes", "valueOf", "Ça va", "hasOwnProperty",
             "__proto__", "", "toString", "Constructor 2"]

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_derived_ids_are_the_ones_report_js_gives(self):
        body = '<h2 id="notes-2">Kept</h2>' + "".join(f"<h2>{t}</h2><p>x</p>" for t in self.HEADS)
        page = pagecli.page_from(self.good, base.wrap(body))
        derived = [p.key for p in page.parts if p.kind == "sec" and p.derived]
        seed = sorted(pagecli.CHROME_IDS) + ["content", "notes-2"]
        self.assertEqual(derived, report_js_slugs(seed, self.HEADS))
        self.assertEqual(derived[:2], ["constructor-2", "constructor-3"])

    def test_a_constructor_heading_is_stamped_as_the_browser_names_it(self):
        self.use_page("<h2>Constructor</h2><p>c</p>")
        code, out = self.run_cli("page", "insert", "--into", "sec:constructor-2", "--last", str(self.good),
                                 "--file", self.content("<p>d</p>"))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), base.wrap('<h2 id="constructor-2">Constructor</h2><p>c</p><p>d</p>'))


class ContentHazards(PageCase):
    """Content that would hide or alter the rest of the page in the browser is refused."""

    BAD = ["<style>main{display:none}</style>", "<style/>", "<script>alert(1)</script>", "<script/>",
           "<div/>", "<textarea/>", "<p/>", '<link rel="stylesheet" href="x.css">',
           '<meta http-equiv="refresh" content="0;url=http://x">', '<base href="http://x/">',
           "<noscript><h2>Hidden</h2></noscript>", "<plaintext></plaintext>", "<title>T</title>",
           '<iframe src="x"></iframe>', "<xmp>x</xmp>", "<noembed>x</noembed>", "<main>x</main>",
           "<body><p>x</p></body>", "<svg><style>main{display:none}</style></svg>",
           "<svg><script>alert(1)</script></svg>"]

    def test_hazardous_elements_are_refused_and_the_page_kept(self):
        before = self.snapshot()
        for bad in self.BAD:
            code, out = self.run_cli("page", "insert", "--into", "sec:kept-id", "--first", str(self.good),
                                     "--file", self.content(bad))
            self.assertEqual(code, 2, (bad, out))
            self.assertUnchanged(before)
            code, out = self.run_cli("page", "set", str(self.good), "item:exp-ocr", "--if-hash", xhash(ITEM),
                                     "--file", self.content(ITEM.replace(b"</section>", bad.encode() + b"</section>")))
            self.assertEqual(code, 2, (bad, out))
            self.assertUnchanged(before)
        code, out = self.run_cli("page", "patch", str(self.good), "q:venue", "--if-hash", xhash(CARD_VENUE),
                                 "--old", "Hall B", "--new", "Hall B<style/>")
        self.assertEqual(code, 2, out)
        self.assertUnchanged(before)

    def test_svg_math_and_void_elements_may_close_themselves(self):
        for ok in ('<svg viewBox="0 0 1 1"><path d="M0 0"/><circle r="1"/></svg>', "<p>a<br/>b</p>",
                   '<img src="x.png" alt=""/>', "<math><mi>x</mi><mspace/></math>"):
            code, out = self.run_cli("page", "insert", "--into", "sec:kept-id", "--last", str(self.good),
                                     "--file", self.content(ok))
            self.assertEqual(code, 0, (ok, out))

    def test_a_part_may_keep_an_element_it_already_has(self):
        self.use_page('<h2 id="f">F</h2><svg><style>.a{fill:red}</style><rect class="a"/></svg><p>x</p>')
        sec = b'<h2 id="f">F</h2><svg><style>.a{fill:red}</style><rect class="a"/></svg><p>x</p>'
        code, out = self.run_cli("page", "patch", str(self.good), "sec:f", "--if-hash", xhash(sec),
                                 "--old", "<p>x</p>", "--new", "<p>y</p>")
        self.assertEqual(code, 0, out)


class FaultKeys(PageCase):
    def test_a_new_duplicate_whose_value_reads_like_a_line_number_is_caught(self):
        sec = ('<h2 id="s">S</h2><p data-id="agenda line 2">a</p><p data-id="agenda line 2">b</p>'
               '<p data-id="agenda line 3">c</p>')
        self.use_page(sec)
        before = self.snapshot()
        code, out = self.run_cli("page", "patch", str(self.good), "sec:s", "--if-hash", xhash(sec.encode()),
                                 "--old", 'data-id="agenda line 2">b', "--new", 'data-id="agenda line 3">b')
        self.assertEqual(code, 1, out)
        self.assertIn('duplicate data-id "agenda line 3"', out)
        self.assertUnchanged(before)


class Symlinked(WriteCase):
    def test_a_write_through_a_symlink_changes_the_target_and_keeps_the_link(self):
        alias = self.tmp / "alias.html"
        alias.symlink_to(self.good)
        code, out = self.run_cli("page", "insert", "--after", "sec:kept-id", str(alias),
                                 "--file", self.content("<p>P</p>\n"))
        self.assertEqual(code, 0, out)
        self.assertTrue(alias.is_symlink())
        self.assertEqual(alias.resolve(), self.good.resolve())
        self.assertEqual(self.good.read_bytes(), once(GOOD_B, KEPT, KEPT + b"<p>P</p>\n"))


class TempFile(WriteCase):
    def test_a_file_planted_at_a_guessable_temp_name_is_left_alone(self):
        victim = self.tmp / "victim"
        victim.write_bytes(b"secret")
        plant = self.tmp / f".good.html.{os.getpid()}.tmp"
        plant.symlink_to(victim)
        code, out = self.run_cli("page", "delete", str(self.good), "item:exp-ocr", "--if-hash", xhash(ITEM))
        self.assertEqual(code, 0, out)
        self.assertEqual(victim.read_bytes(), b"secret")
        self.assertFalse(self.good.is_symlink())
        self.assertTrue(plant.is_symlink())
        self.assertEqual(self.good.read_bytes(), stamp(once(GOOD_B, ITEM, b""), RESULTS_2, "results-2"))

    def test_the_temp_file_of_a_private_page_is_never_readable_by_others(self):
        os.chmod(self.good, 0o600)
        modes, real = [], os.fsync

        def spy(fd):
            modes.append(stat.S_IMODE(os.fstat(fd).st_mode))
            return real(fd)

        umask = os.umask(0o022)
        try:
            with mock.patch.object(os, "fsync", spy):
                code, out = self.run_cli("page", "delete", str(self.good), "item:exp-ocr", "--if-hash", xhash(ITEM))
        finally:
            os.umask(umask)
        self.assertEqual(code, 0, out)
        self.assertTrue(modes)
        self.assertEqual([m & 0o077 for m in modes], [0] * len(modes))
        self.assertEqual(stat.S_IMODE(self.good.stat().st_mode), 0o600)


class Lock(WriteCase):
    """A second writer waits for the first and then works on the page the first one wrote."""

    def race(self, other: bytes, **kw):
        """Run write(**kw) while this test holds the page's lock; once it waits on the old file, replace the page
        with other by rename, as a writer finishing first does, and release. Returns write's result or error."""
        real = fcntl.flock
        waiting = threading.Event()
        result = {}

        def spy(f, op):
            if op == fcntl.LOCK_EX:
                waiting.set()
            return real(f, op)

        def run():
            try:
                result["out"] = pagewrite.write(self.good, **kw)
            except Exception as e:  # noqa: BLE001 - handed back to the test
                result["err"] = e

        with open(self.good, "rb") as held:
            real(held, fcntl.LOCK_EX)
            with mock.patch.object(fcntl, "flock", spy):
                t = threading.Thread(target=run)
                t.start()
                self.assertTrue(waiting.wait(5), "the writer never asked for the lock")
                t.join(0.3)
                self.assertTrue(t.is_alive(), "the writer did not wait for the lock")
                tmp = self.tmp / "first-writer.tmp"
                tmp.write_bytes(other)
                os.replace(tmp, self.good)
        t.join(10)
        self.assertFalse(t.is_alive())
        return result

    def test_distinct_edits_of_two_writers_both_survive(self):
        other = once(GOOD_B, KEPT, KEPT + b"<p>first writer</p>\n")
        result = self.race(other, op="insert", anchor="q:venue", where="before", content=Insert.CARD + b"\n")
        self.assertNotIn("err", result)
        data = self.good.read_bytes()
        self.assertIn(b"<p>first writer</p>", data)
        self.assertIn(Insert.CARD, data)

    def test_a_competing_edit_with_the_old_hash_is_refused(self):
        other = once(GOOD_B, b"Hall B", b"Hall D")
        before = other
        result = self.race(other, op="set", target="q:venue", if_hash=xhash(CARD_VENUE),
                           content=CARD_VENUE.replace(b"Hall B", b"Hall C"))
        self.assertIsInstance(result.get("err"), pagewrite.Refused)
        self.assertEqual(result["err"].code, 3)
        self.assertEqual(self.good.read_bytes(), before)


HEADED = (b'<!DOCTYPE html>\n<html data-doc-id="t">\n<head>\n<meta charset="utf-8">\n<title>T</title>\n</head>\n'
          b"<body><main><h2>A</h2><p>a</p></main></body></html>\n")


class OtherWriters(WriteCase):
    """tidemark's other writers of a page (Send's session line, the lesson tag, `session --add`) take the page's
    lock too, so neither they nor a `page` write lose the other's change."""

    def race(self, write) -> bytes:
        """Run write() while this test holds the page's lock; meanwhile a first writer replaces the page by rename
        with "<p>first writer</p>" and a date an hour back, then the lock is released. Returns the page's bytes."""
        self.good.write_bytes(HEADED)
        result = {}

        def run():
            try:
                write()
            except Exception as e:  # noqa: BLE001 - handed back to the test
                result["err"] = e

        with open(self.good, "rb") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            t = threading.Thread(target=run)
            t.start()
            t.join(0.5)
            waited = t.is_alive()
            tmp = self.tmp / "first-writer.tmp"
            tmp.write_bytes(HEADED.replace(b"<p>a</p>", b"<p>first writer</p>"))
            self.old = self.good.stat().st_mtime_ns - 3600 * 10**9
            os.utime(tmp, ns=(self.old, self.old))
            os.replace(tmp, self.good)
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertNotIn("err", result)
        self.assertTrue(waited, "the writer did not wait for the page lock")
        data = self.good.read_bytes()
        self.assertIn(b"<p>first writer</p>", data)
        return data

    def test_send_adds_its_session_under_the_lock_and_keeps_the_date(self):
        from tidemark.server import agents
        with mock.patch.object(agents.library, "_pages", None):
            data = self.race(lambda: agents._add_page_session("no-such-send", "pi-session-1", self.good))
        self.assertIn(b'<meta name="tidemark-session" content="pi-session-1">', data)
        self.assertEqual(self.good.stat().st_mtime_ns, self.old)

    def test_the_lesson_tag_is_written_under_the_lock_and_keeps_the_date(self):
        from tidemark.server import reports
        data = self.race(lambda: reports.write_kind(self.good.resolve(), "lesson"))
        self.assertIn(reports.KIND_META.encode(), data)
        self.assertEqual(self.good.stat().st_mtime_ns, self.old)

    def test_session_add_is_written_under_the_lock(self):
        from tidemark import report
        args = argparse.Namespace(path=str(self.good), add="pi-session-2")
        with contextlib.redirect_stdout(io.StringIO()):
            data = self.race(lambda: report.cmd_session(None, args))
        self.assertIn(b'<meta name="tidemark-session" content="pi-session-2">', data)


class CrlfWriters(WriteCase):
    """The session line and the lesson tag keep a CRLF page's line ends, as `tidemark page` writes do."""

    CRLF_PAGE = HEADED.replace(b"\n", b"\r\n")

    def assertCrlf(self, data: bytes):
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), data)

    def test_send_session_line_keeps_crlf(self):
        from tidemark.server import agents
        self.good.write_bytes(self.CRLF_PAGE)
        with mock.patch.object(agents.library, "_pages", None):
            agents._add_page_session("no-such-send", "s1", self.good)
            agents._add_page_session("no-such-send", "s2", self.good)  # the line exists: replaced in place
        data = self.good.read_bytes()
        self.assertEqual(data, self.CRLF_PAGE.replace(
            b'<meta charset="utf-8">\r\n', b'<meta charset="utf-8">\r\n<meta name="tidemark-session" content="s1 s2">\r\n'))

    def test_session_add_keeps_crlf(self):
        from tidemark import report
        self.good.write_bytes(self.CRLF_PAGE)
        with contextlib.redirect_stdout(io.StringIO()):
            for sid in ("s1", "s2"):
                report.cmd_session(None, argparse.Namespace(path=str(self.good), add=sid))
        self.assertCrlf(self.good.read_bytes())
        self.assertIn(b'content="s1 s2">\r\n<title>', self.good.read_bytes())

    def test_lesson_tag_keeps_crlf(self):
        from tidemark.server import reports
        self.good.write_bytes(self.CRLF_PAGE)
        reports.write_kind(self.good.resolve(), "lesson")
        self.assertCrlf(self.good.read_bytes())
        reports.write_kind(self.good.resolve(), "report")
        self.assertEqual(self.good.read_bytes(), self.CRLF_PAGE)

    def test_a_lf_page_keeps_lf(self):
        from tidemark import report
        self.good.write_bytes(HEADED)
        with contextlib.redirect_stdout(io.StringIO()):
            report.cmd_session(None, argparse.Namespace(path=str(self.good), add="s1"))
        self.assertEqual(self.good.read_bytes(), HEADED.replace(
            b'<meta charset="utf-8">\n', b'<meta charset="utf-8">\n<meta name="tidemark-session" content="s1">\n'))


class EdgeAddresses(PageCase):
    BODY = '<h2 id="a">A</h2>\n<p>a</p>\n<h2 id="b">B</h2>\n<p>b</p>\n'

    def test_an_empty_address_is_refused_with_exit_2(self):
        self.use_page(self.BODY)
        before = self.snapshot()
        for argv in (("delete", str(self.good), ""), ("set", str(self.good), "", "--file", self.content("<p>x</p>")),
                     ("patch", str(self.good), "", "--old", "a", "--new", "c"),
                     ("insert", "--before", "", str(self.good), "--file", self.content("<p>x</p>")),
                     ("move", str(self.good), "sec:a", "--after", ""),
                     ("move", str(self.good), "sec:a", "--into", "", "--last")):
            code, out = self.run_cli("page", *argv)
            self.assertEqual(code, 2, (argv, out))
            self.assertNotIn("Traceback", out)
            self.assertUnchanged(before)

    def test_a_stale_move_reports_the_hash_before_a_missing_anchor(self):
        self.use_page(self.BODY)
        before = self.snapshot()
        current = self.h("sec:a")
        code, out = self.run_cli("page", "move", str(self.good), "sec:a", "--after", "sec:gone",
                                 "--if-hash", "0badc0de")
        self.assertEqual(code, 3, out)
        self.assertIn(current, out)
        self.assertUnchanged(before)


class ImplicitlyClosed(PageCase):
    BODY = '<h2 id="a">A</h2>\n<p>A note\n<h2 id="b">B</h2>\n<p>b</p>\n'

    def test_a_patch_of_a_section_ending_in_an_implicitly_closed_paragraph(self):
        self.use_page(self.BODY)
        code, out = self.run_cli("page", "patch", str(self.good), "sec:a", "--if-hash", self.h("sec:a"),
                                 "--old", "A note", "--new", "B note")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.good.read_bytes(), base.wrap(self.BODY.replace("A note", "B note")))

    def test_a_patch_that_adds_a_new_fragment_problem_is_still_refused(self):
        self.use_page(self.BODY)
        before = self.snapshot()
        code, out = self.run_cli("page", "patch", str(self.good), "sec:a", "--if-hash", self.h("sec:a"),
                                 "--old", "A note", "--new", "A <em>note")
        self.assertEqual(code, 2, out)
        self.assertUnchanged(before)


if __name__ == "__main__":
    unittest.main()
