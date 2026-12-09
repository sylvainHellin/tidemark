"""`tidemark page outline|get|check`: parts of a page addressed by stable ids, with byte offsets and hashes.

    uv run python -m unittest tests.test_page_cli
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidemark import TEMPLATE_DIR, cli, pagecli

# Multi-byte characters sit before every section, so character offsets and byte offsets differ.
# The derived ids were computed by running report.js's slug() under node on the same heading texts.
GOOD = """<!DOCTYPE html>
<html lang="en" data-doc-id="fixture">
<head>
<meta charset="utf-8">
<title>Fixture</title>
</head>
<body>
<main>
<p class="eyebrow">Größe · Test</p>
<h1>Fixture ✓</h1>
<p class="lede">Ünïcödé text before the sections.</p>
<div class="question" data-id="top-q" data-type="text"><p class="q-text">Anything before the sections?</p></div>
<h2>Results</h2>
<p>First<br>paragraph <img src="x.png" alt="x">.</p>
<ul><li>one<li>two</ul>
<h3>Détails &amp; <code>notes</code></h3>
<p>Under the subsection
<div class="question" data-id="venue" data-type="single">
<p class="q-text">Which venue first?</p>
<ul>
<li>Hall A (recommended)</li>
<li>Hall B</li>
</ul>
</div>
<h2>Results</h2>
<p>Second results.</p>
<section class="entry" data-item-id="exp-ocr"><h3>OCR baseline</h3><p>Character error rate.</p></section>
<h2 id="kept-id">Renamed <span class="badge">new</span> heading</h2>
<table><tr><td>a<td>b<tr><td>c</table>
<div class="callout"><h2>Inside a callout</h2></div>
<h2>Straße Ölmühle</h2>
<h3>✓✓</h3>
<p>End.</p>
</main>
</body>
</html>
"""

BAD = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Bad</title></head>
<body>
<main>
<h2 id="dup">First</h2>
<p>One</p>
<h2 id="dup">Second</h2>
<div class="question" data-type="single"><p class="q-text">No id?</p><ul><li>a</li></ul></div>
<div class="question" data-id="no-list" data-type="multi"><p class="q-text">Where is the list?</p></div>
<div class="question" data-id="no-text" data-type="text"><p>Bare paragraph</p></div>
<div class="question" data-id="no-list" data-type="text"><p class="q-text">Again</p></div>
<div class="box"><span>open span</div>
<p>stray close</span></p>
<section>never closed
</main>
</body>
</html>
"""

GOOD_B = GOOD.encode("utf-8")


def between(data: bytes, start: bytes, end: bytes | None) -> bytes:
    """The bytes from the first occurrence of start up to (not including) end, found after it."""
    i = data.index(start)
    j = data.index(end, i + 1) if end is not None else len(data)
    return data[i:j]


def short_hash(source: bytes) -> str:
    text = re.sub(r"\s+", " ", source.decode("utf-8")).strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


class PageFiles(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.good = self.tmp / "good.html"
        self.good.write_bytes(GOOD_B)
        self.bad = self.tmp / "bad.html"
        self.bad.write_text(BAD, encoding="utf-8")
        self.page = pagecli.read_page(self.good)

    def tearDown(self):
        self._tmp.cleanup()


class Outline(PageFiles):
    def test_addresses_follow_report_js_slugs_in_document_order(self):
        got = [(p.address, p.derived, p.depth) for p in self.page.parts]
        self.assertEqual(got, [
            ("q:top-q", False, 0),
            ("sec:results", True, 0),
            ("sec:details-notes", True, 1),
            ("q:venue", False, 2),
            ("sec:results-2", True, 0),
            ("item:exp-ocr", False, 1),
            ("sec:kept-id", False, 0),
            ("sec:stra-e-olmuhle", True, 0),
            ("sec:section", True, 1),
        ])

    def test_titles_are_text_without_badges_or_markup(self):
        titles = {p.address: p.title for p in self.page.parts}
        self.assertEqual(titles["sec:kept-id"], "Renamed heading")
        self.assertEqual(titles["sec:details-notes"], "Détails & notes")
        self.assertEqual(titles["q:venue"], "Which venue first?")
        self.assertEqual(titles["item:exp-ocr"], "OCR baseline")

    def test_counts_of_cards_and_items(self):
        counts = {p.address: (p.cards, p.items) for p in self.page.parts}
        self.assertEqual(counts["sec:results"], (1, 0))
        self.assertEqual(counts["sec:results-2"], (0, 1))
        self.assertEqual(counts["sec:kept-id"], (0, 0))

    def test_depth_one_keeps_top_level_parts(self):
        lines = pagecli.outline_lines(self.page, depth=1)
        self.assertEqual([ln.split()[0] for ln in lines],
                         ["q:top-q", "sec:results*", "sec:results-2*", "sec:kept-id", "sec:stra-e-olmuhle*"])

    def test_find_matches_text_and_keeps_ancestors(self):
        lines = pagecli.outline_lines(self.page, find="hall b")
        self.assertEqual([ln.split()[0] for ln in lines], ["sec:results*", "sec:details-notes*", "q:venue"])
        lines = pagecli.outline_lines(self.page, find="/^Second/")
        self.assertEqual([ln.split()[0] for ln in lines], [])  # the regex runs on the whole part text
        lines = pagecli.outline_lines(self.page, find="/Second res/")
        self.assertEqual([ln.split()[0] for ln in lines], ["sec:results-2*"])


class Get(PageFiles):
    def test_section_runs_from_its_h2_to_the_next_h2_in_bytes(self):
        part = self.page.resolve("sec:results-2")
        want = between(GOOD_B, b"<h2>Results</h2>\n<p>Second", b'<h2 id="kept-id">')
        self.assertEqual(GOOD_B[part.start:part.end], want)
        self.assertEqual(self.page.source(part), want)

    def test_first_section_holds_its_subsection_and_card(self):
        part = self.page.resolve("sec:results")
        want = between(GOOD_B, b"<h2>Results</h2>\n<p>First", b"<h2>Results</h2>\n<p>Second")
        self.assertEqual(self.page.source(part), want)

    def test_subsection_ends_at_the_next_h2(self):
        part = self.page.resolve("sec:details-notes")
        self.assertEqual(self.page.source(part), between(GOOD_B, b"<h3>D", b"<h2>Results</h2>\n<p>Second"))

    def test_last_section_ends_before_the_main_close(self):
        part = self.page.resolve("sec:stra-e-olmuhle")
        self.assertEqual(self.page.source(part), between(GOOD_B, "<h2>Straße".encode(), b"</main>"))

    def test_question_card_is_its_element_after_an_open_paragraph(self):
        part = self.page.resolve("q:venue")
        want = between(GOOD_B, b'<div class="question" data-id="venue"', b"\n<h2>Results</h2>\n<p>Second")
        self.assertEqual(self.page.source(part), want)
        self.assertTrue(want.endswith(b"</ul>\n</div>"))

    def test_item(self):
        part = self.page.resolve("item:exp-ocr")
        self.assertEqual(self.page.source(part), between(GOOD_B, b'<section class="entry"', b'\n<h2 id="kept-id"'))

    def test_hash_is_sha256_of_the_whitespace_collapsed_source(self):
        for addr in ("sec:results", "q:venue", "item:exp-ocr"):
            part = self.page.resolve(addr)
            self.assertEqual(part.hash, short_hash(self.page.source(part)), addr)

    def test_path_form_narrows_to_a_part_inside_a_section(self):
        self.assertEqual(self.page.resolve("sec:results/q:venue").address, "q:venue")
        self.assertEqual(self.page.resolve("sec:results/sec:details-notes/q:venue").address, "q:venue")
        with self.assertRaises(pagecli.AddressError):
            self.page.resolve("sec:results-2/q:venue")

    def test_derived_marker_is_accepted(self):
        self.assertEqual(self.page.resolve("sec:results*").address, "sec:results")

    def test_unknown_address(self):
        with self.assertRaises(pagecli.AddressError) as e:
            self.page.resolve("sec:result")
        self.assertIn("sec:results", str(e.exception))  # the close candidates are named

    def test_ambiguous_address_names_every_candidate(self):
        page = pagecli.read_page(self.bad)
        with self.assertRaises(pagecli.AddressError) as e:
            page.resolve("sec:dup")
        self.assertIn("line 6", str(e.exception))
        self.assertIn("line 8", str(e.exception))


class Check(PageFiles):
    def test_clean_page_has_no_problem(self):
        self.assertEqual(self.page.problems(), [])

    def test_faults_are_each_named_with_their_line(self):
        problems = pagecli.read_page(self.bad).problems()
        text = "\n".join(problems)
        for want in ("line 2: <html> has no data-doc-id",
                     'line 8: duplicate id "dup"',
                     'line 12: duplicate data-id "no-list"',
                     "line 9: question card without data-id",
                     'line 10: question "no-list"',
                     'line 11: question "no-text" has no p.q-text',
                     "line 13: unclosed <span>",
                     "line 14: stray </span>",
                     "line 15: unclosed <section>"):
            self.assertIn(want, text)
        self.assertIn("ul or ol", text)
        self.assertEqual(len(problems), 9, text)

    def test_template_content_is_inert(self):
        path = self.tmp / "tpl.html"
        path.write_text('<html data-doc-id="t"><body><main>\n<h2 id="a">A</h2>\n'
                        '<div class="question" data-id="q1" data-type="text"><p class="q-text">Q?</p></div>\n'
                        '<template><h2 id="a">A again</h2>\n'
                        '<div class="question" data-id="q1" data-type="text"><p class="q-text">Q?</p></div></template>\n'
                        "</main></body></html>\n", encoding="utf-8")
        page = pagecli.read_page(path)
        self.assertEqual(page.problems(), [])
        self.assertEqual([p.address for p in page.parts], ["sec:a", "q:q1"])

    def test_template_skeletons_pass(self):
        pages = sorted(TEMPLATE_DIR.glob("*.html")) + sorted((TEMPLATE_DIR / "docs").glob("*.html"))
        self.assertTrue(pages)
        for path in pages:
            self.assertEqual(pagecli.read_page(path).problems(), [], path.name)


class Commands(PageFiles):
    def setUp(self):
        super().setUp()
        self._env = mock.patch.dict(os.environ, {"TIDEMARK_CONFIG": str(self.tmp / "config.toml")})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        super().tearDown()

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                cli.main(list(argv))
            except SystemExit as e:
                code = e.code or 0
        return code, out.getvalue()

    def test_outline_marks_ids_not_yet_written(self):
        code, out = self.run_cli("page", "outline", str(self.good))
        self.assertEqual(code, 0)
        first = {ln.split()[0] for ln in out.splitlines()}
        self.assertIn("sec:results*", first)
        self.assertIn("sec:kept-id", first)
        self.assertIn("  q:venue", out)  # nested parts are indented

    def test_get_prints_the_hash_then_the_exact_bytes_and_writes_nothing(self):
        before = self.good.read_bytes(), self.good.stat().st_mtime_ns
        env = dict(os.environ)
        res = subprocess.run([sys.executable, "-m", "tidemark.cli", "page", "get", str(self.good), "sec:results-2"],
                             capture_output=True, env=env, check=True)
        want = between(GOOD_B, b"<h2>Results</h2>\n<p>Second", b'<h2 id="kept-id">')
        self.assertEqual(res.stdout, short_hash(want).encode() + b"\n" + want)
        self.assertEqual((self.good.read_bytes(), self.good.stat().st_mtime_ns), before)

    def test_get_of_a_missing_address_exits_non_zero(self):
        code, out = self.run_cli("page", "get", str(self.bad), "sec:dup")
        self.assertNotEqual(code, 0)
        self.assertIn("line 8", out)

    def test_check_exit_codes(self):
        self.assertEqual(self.run_cli("page", "check", str(self.good))[0], 0)
        code, out = self.run_cli("page", "check", str(self.bad))
        self.assertEqual(code, 1)
        self.assertIn("unclosed <section>", out)


if __name__ == "__main__":
    unittest.main()
