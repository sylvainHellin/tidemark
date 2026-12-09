"""`tidemark page set|insert|delete|move|patch`: writes by part, guarded by the part's hash and by `check`.

    uv run python -m unittest discover -s tests -p test_page_write.py
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import unittest

try:
    import test_page_cli as base
except ImportError:  # run as tests.test_page_write
    from tests import test_page_cli as base

from tidemark import pagecli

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


if __name__ == "__main__":
    unittest.main()
