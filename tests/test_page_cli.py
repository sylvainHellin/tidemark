"""`tidemark page outline|get|check`: parts of a page addressed by stable ids, with byte offsets and hashes.

    uv run python -m unittest tests.test_page_cli
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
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
    """The first 8 hex digits of the SHA-256 of the exact source bytes: `set --if-hash` guards those bytes."""
    return hashlib.sha256(source).hexdigest()[:8]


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

    def test_hash_is_sha256_of_the_exact_source(self):
        for addr in ("sec:results", "q:venue", "item:exp-ocr"):
            part = self.page.resolve(addr)
            self.assertEqual(part.hash, short_hash(self.page.source(part)), addr)

    def test_a_whitespace_change_changes_the_hash(self):
        before = self.page.resolve("item:exp-ocr").hash
        self.good.write_bytes(GOOD_B.replace(b"<p>Character error", b"<p>Character  error"))
        self.assertNotEqual(pagecli.read_page(self.good).resolve("item:exp-ocr").hash, before)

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


class CliCase(PageFiles):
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


class Commands(CliCase):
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


def wrap(body: str) -> bytes:
    return f'<html data-doc-id="t"><body><main>{body}</main></body></html>'.encode("utf-8")


class Fragments(PageFiles):
    def page_of(self, body: str) -> tuple[pagecli.Page, bytes]:
        path = self.tmp / "frag.html"
        data = wrap(body)
        path.write_bytes(data)
        return pagecli.read_page(path), data

    def src(self, page, address) -> bytes:
        return page.source(page.resolve(address))


class TemplateBoundary(Fragments):
    def test_li_inside_a_template_does_not_close_the_live_item(self):
        page, _ = self.page_of('<h2>Plan</h2><ul><li data-item-id="live">Live<template>'
                               '<li data-item-id="inert">Hidden</li></template><li>Next</ul>')
        self.assertEqual(self.src(page, "item:live"),
                         b'<li data-item-id="live">Live<template><li data-item-id="inert">Hidden</li></template>')
        self.assertNotIn("item:inert", [p.address for p in page.parts])
        self.assertEqual(page.problems(), [])

    def test_end_tag_inside_a_template_does_not_close_an_outer_element(self):
        page, _ = self.page_of('<h2>Plan</h2><ul><li data-item-id="a">A<template></li></template> tail</li></ul>')
        self.assertEqual(self.src(page, "item:a"), b'<li data-item-id="a">A<template></li></template> tail</li>')

    def test_template_text_is_left_out_of_heading_ids_titles_and_cards(self):
        page, _ = self.page_of('<h2>Plan<template> hidden</template></h2><p>p</p>'
                               '<div class="question" data-id="q1" data-type="text">'
                               '<template><p class="q-text">Inert?</p></template><p>Live?</p></div>')
        self.assertEqual([(p.address, p.title) for p in page.parts], [("sec:plan", "Plan"), ("q:q1", "Live?")])
        self.assertNotIn("Inert", page.parts[0].text)
        self.assertIn('question "q1" has no p.q-text', "\n".join(page.problems()))


class Addresses(Fragments):
    def test_an_id_with_a_slash_is_addressed_as_the_outline_lists_it(self):
        page, _ = self.page_of('<h2 id="a/b">AB</h2><div class="question" data-id="x/y" data-type="text">'
                               '<p class="q-text">Q</p></div><h2 id="c">C</h2>')
        listed = [ln.split()[0] for ln in pagecli.outline_lines(page, depth=0)]
        self.assertIn("sec:a/b", listed)
        for address in listed:
            self.assertIs(page.resolve(address.rstrip("*")), page.resolve(address))
        self.assertEqual(page.resolve("sec:a/b").address, "sec:a/b")
        self.assertEqual(page.resolve("sec:a/b/q:x/y").address, "q:x/y")
        self.assertEqual(page.resolve(" sec:a/b / q:x/y ").address, "q:x/y")
        with self.assertRaises(pagecli.AddressError):
            page.resolve("sec:a/q:x")

    def test_h3s_before_the_first_h2_nest_as_the_browser_outline_does(self):
        page, _ = self.page_of("<h3>X</h3><p>x</p><h3>Y</h3><p>y</p><h2>B</h2><h3>Z</h3>")
        self.assertEqual([(p.address, p.depth) for p in page.parts],
                         [("sec:x", 0), ("sec:y", 1), ("sec:b", 0), ("sec:z", 1)])
        self.assertEqual(page.resolve("sec:x/sec:y").address, "sec:y")
        self.assertEqual(page.resolve("sec:b/sec:z").address, "sec:z")


class SectionEnds(Fragments):
    def test_a_heading_left_out_of_the_outline_still_ends_the_section(self):
        page, _ = self.page_of('<h2>First</h2><p>First body</p><h2 class="bn-notoc">Unlisted</h2>'
                               '<p>Unlisted body</p><h2>Last</h2>')
        self.assertEqual(self.src(page, "sec:first"), b"<h2>First</h2><p>First body</p>")
        self.assertEqual([p.address for p in page.parts], ["sec:first", "sec:last"])

    def test_a_wrapped_heading_ends_the_section_and_nests_like_the_browser_outline(self):
        page, _ = self.page_of('<h2>A</h2><p>a</p><section><h2>B</h2></section><div><h3>C</h3></div><h2>D</h2>')
        self.assertEqual([(p.address, p.depth) for p in page.parts],
                         [("sec:a", 0), ("sec:b", 0), ("sec:c", 1), ("sec:d", 0)])
        self.assertEqual(self.src(page, "sec:a"), b"<h2>A</h2><p>a</p>")
        self.assertEqual(self.src(page, "sec:b"), b"<h2>B</h2>")
        self.assertEqual(self.src(page, "sec:c"), b"<h3>C</h3>")
        self.assertEqual(page.resolve("sec:b/sec:c").address, "sec:c")
        self.assertIn("sec:b*", [ln.split()[0] for ln in pagecli.outline_lines(page, depth=1)])

    def test_a_wrapped_subsection_stays_in_its_section_but_ends_the_previous_subsection(self):
        page, data = self.page_of('<h2>A</h2><h3>X</h3><p>x</p><div><h3>Y</h3><p>y</p></div>')
        self.assertEqual(self.src(page, "sec:x"), b"<h3>X</h3><p>x</p>")
        self.assertEqual(self.src(page, "sec:a"), between(data, b"<h2>A</h2>", b"</main>"))
        self.assertEqual([(p.address, p.depth) for p in page.parts], [("sec:a", 0), ("sec:x", 1), ("sec:y", 1)])

    def test_a_sibling_h1_ends_a_section(self):
        page, _ = self.page_of("<h2>A</h2><p>a</p><h1>Part two</h1><p>b</p>")
        self.assertEqual(self.src(page, "sec:a"), b"<h2>A</h2><p>a</p>")


class ParagraphEnds(Fragments):
    def test_block_start_tags_from_the_html_spec_close_an_open_p(self):
        for tag in ("search", "center", "summary", "dir", "listing", "xmp"):
            page, _ = self.page_of(f'<h2>T</h2><p data-item-id="x">Abc<{tag}>In</{tag}><h2>N</h2>')
            self.assertEqual(self.src(page, "item:x"), b'<p data-item-id="x">Abc', tag)
        page, _ = self.page_of('<h2>T</h2><ul><li><p data-item-id="x">Abc<li>b</ul>')
        self.assertEqual(self.src(page, "item:x"), b'<p data-item-id="x">Abc')
        page, _ = self.page_of('<h2>T</h2><dl><dt><p data-item-id="x">Abc<dd>b</dl>')
        self.assertEqual(self.src(page, "item:x"), b'<p data-item-id="x">Abc')

    def test_a_block_inside_a_button_does_not_close_the_p_around_it(self):
        page, _ = self.page_of('<h2>T</h2><p data-item-id="x">A<button><div>b</div></button>c</p>')
        self.assertEqual(self.src(page, "item:x"), b'<p data-item-id="x">A<button><div>b</div></button>c</p>')


class ReservedIds(Fragments):
    def test_headings_avoid_the_ids_report_js_claims_first(self):
        page, _ = self.page_of("<h2>Top</h2><h2>Content</h2><h2>bn toc</h2><h2>Top</h2>")
        self.assertEqual([p.address for p in page.parts], ["sec:top-2", "sec:content-2", "sec:bn-toc-2", "sec:top-3"])

    def test_content_is_free_when_main_has_its_own_id(self):
        path = self.tmp / "m.html"
        path.write_text('<html data-doc-id="t"><body><main id="m"><h2>Content</h2></main></body></html>',
                        encoding="utf-8")
        self.assertEqual([p.address for p in pagecli.read_page(path).parts], ["sec:content"])

    def test_the_reserved_list_matches_report_js(self):
        js = (TEMPLATE_DIR / "report.js").read_text(encoding="utf-8")
        chrome = js[js.index("function buildChrome"):js.index("var used = {}")]
        ids = {a or b for a, b in re.findall(r"""\bid="([\w-]+)"|\.id = '([\w-]+)'""", chrome)}
        self.assertEqual(ids, set(pagecli.CHROME_IDS) | {"content"})


# CRLF line ends and multi-byte characters (2, 3 and 4 bytes) before and inside every part.
CRLF = ('<!DOCTYPE html>\r\n<html data-doc-id="crlf">\r\n<head><meta charset="utf-8"><title>Ça</title></head>\r\n'
        '<body>\r\n<main>\r\n<p>Ça coûte 5 € 🙂</p>\r\n<h2 id="één">Één 🙂</h2>\r\n<p>Größe\r\n'
        '<div class="question" data-id="q😀" data-type="text">\r\n<p class="q-text">Wie groß?</p>\r\n</div>\r\n'
        '<h2>Zwei ✓</h2>\r\n<p>Ende 🙂</p>\r\n</main>\r\n</body>\r\n</html>\r\n').encode("utf-8")


class JsonCommands(PageFiles):
    def setUp(self):
        super().setUp()
        self.crlf = self.tmp / "crlf.html"
        self.crlf.write_bytes(CRLF)

    def cli_json(self, *argv: str):
        res = subprocess.run([sys.executable, "-m", "tidemark.cli", "page", *argv], capture_output=True, check=True,
                             env={**os.environ, "TIDEMARK_CONFIG": str(self.tmp / "config.toml")})
        return json.loads(res.stdout.decode("utf-8"))

    def expected(self):
        een = between(CRLF, '<h2 id="één">'.encode(), "<h2>Zwei".encode())
        card = between(CRLF, b'<div class="question"', b"\r\n<h2>Zwei")
        zwei = between(CRLF, "<h2>Zwei".encode(), b"</main>")
        return {"sec:één": een, "q:q😀": card, "sec:zwei": zwei}

    def test_outline_json_gives_byte_offsets(self):
        got = self.cli_json("outline", str(self.crlf), "--json")
        want = self.expected()
        self.assertEqual([p["address"] for p in got], list(want))
        for p in got:
            src = want[p["address"]]
            self.assertEqual((p["start"], p["end"], p["size"]), (CRLF.index(src), CRLF.index(src) + len(src), len(src)))
            self.assertEqual(p["hash"], short_hash(src))
        self.assertEqual([(p["parent"], p["depth"], p["id_written"]) for p in got],
                         [(None, 0, True), ("sec:één", 1, True), (None, 0, False)])
        self.assertEqual(got[1]["title"], "Wie groß?")

    def test_get_json_gives_the_exact_source(self):
        for address, src in self.expected().items():
            got = self.cli_json("get", str(self.crlf), address, "--json")
            self.assertEqual(got["source"].encode("utf-8"), src, address)
            self.assertEqual(CRLF[got["start"]:got["end"]], src, address)
            self.assertEqual(got["hash"], short_hash(src), address)


class BadInput(CliCase):
    def test_a_page_that_is_not_utf8_is_one_line_and_exit_2(self):
        path = self.tmp / "latin1.html"
        path.write_bytes(b'<html data-doc-id="x"><body><main><h2>A\xff</h2></main></body></html>')
        for argv in (("check", str(path)), ("outline", str(path)), ("outline", str(path), "--json"),
                     ("get", str(path), "sec:a")):
            code, out = self.run_cli("page", *argv)
            self.assertEqual(code, 2, argv)
            self.assertEqual(len(out.strip().splitlines()), 1, out)
            self.assertIn("UTF-8", out)

    def test_a_bad_find_regex_is_one_line_and_exit_2(self):
        for extra in ((), ("--json",)):
            code, out = self.run_cli("page", "outline", str(self.good), "--find", "/[/", *extra)
            self.assertEqual(code, 2, extra)
            self.assertEqual(len(out.strip().splitlines()), 1, out)
            self.assertIn("regex", out)


if __name__ == "__main__":
    unittest.main()
