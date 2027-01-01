"""The page template in real browsers (headless Chromium and WebKit through Playwright).

Before the first run on a machine: `uv run playwright install chromium-headless-shell webkit`; the tests of an engine
that is not installed skip. Before the first run in a checkout, and after a change in apps/ui: `scripts/build-ui.sh`.
Pages are built in a temporary folder, link template/report.css and report.js by file URL, and open from disk.
The App* tests run that build; with no build, or one from other sources (scripts/ui_inputs.py), the module stops on
import.
"""

from __future__ import annotations

import base64
import html
import importlib.util
import json
import mimetypes
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from tidemark import TEMPLATE_DIR, config
from tidemark.server import app, library, live, reports, rounds

_spec = importlib.util.spec_from_file_location("ui_inputs", app.REPO / "scripts" / "ui_inputs.py")
ui_inputs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ui_inputs)

try:
    from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
except ImportError:  # the dev dependencies are not installed
    sync_playwright = None

UI_DIST = app.UI


HEAD = (f'<link rel="stylesheet" href="{(TEMPLATE_DIR / "report.css").as_uri()}">'
        f'<script src="{(TEMPLATE_DIR / "report.js").as_uri()}"></script>')
FILLER = "<p>" + "Text after the table. " * 200 + "</p>"


def page_html(body: str, doc_id: str) -> str:
    return (f'<!DOCTYPE html><html lang="en" data-doc-id="{doc_id}"><head><meta charset="utf-8">'
            f'<title>T</title>{HEAD}</head><body><main><h1>T</h1>{body}</main></body></html>')


def table(rows: int = 60, cols: int = 3) -> str:
    """A table with a first row of th (report.js moves it into a sticky thead); many columns make it wider than the
    text column, so it scrolls inside its own frame."""
    head = "".join(f"<th>Column {c}</th>" for c in range(cols))
    body = "".join("<tr>" + "".join(f"<td>Cell {r}.{c}</td>" for c in range(cols)) + "</tr>" for r in range(rows))
    return f"<table><tr>{head}</tr>{body}</table>"


def sections(content: str) -> str:
    return f"<h2>First</h2><p>Intro.</p>{content}<h2>Second</h2>{FILLER}"


def check_build(dist: Path = UI_DIST):
    """Raise when the app is not built, or built from other sources than these: the App* tests would otherwise not run,
    run old code or wait 30 s each for something that build does not have. Called on import, so either test runner
    reports it once and at once."""
    index = dist / "index.html"
    if not index.exists():
        raise RuntimeError("the app is not built (no apps/ui/dist/index.html); run scripts/build-ui.sh")
    built_from = dist / ".inputs-sha256"
    if not built_from.exists() or built_from.read_text().strip() != ui_inputs.fingerprint(dist.parent):
        raise RuntimeError("the app build is stale: apps/ui or an ignore file above it has changed since, or "
                           "scripts/build-ui.sh did not make it; run scripts/build-ui.sh")


check_build()


class CheckBuild(unittest.TestCase):
    """check_build(), which this module calls on import, on a small app folder of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.ui = self.repo / "apps" / "ui"
        for name in ("index.html", "package.json", "src/main.tsx", "public/reader.css"):
            (self.ui / name).parent.mkdir(parents=True, exist_ok=True)
            (self.ui / name).write_text(f"{name}\n")

    def test_a_missing_build_stops_the_run_and_names_the_build_script(self):
        with self.assertRaisesRegex(RuntimeError, "not built.*scripts/build-ui.sh"):
            check_build(self.ui / "dist")

    def build(self):
        """What scripts/build-ui.sh leaves in dist, less the app itself: index.html and the hash of the inputs."""
        (self.ui / "dist").mkdir()
        (self.ui / "dist" / "index.html").write_text("built\n")
        self.record_inputs()

    def record_inputs(self):
        inputs = subprocess.run([sys.executable, app.REPO / "scripts" / "ui_inputs.py", self.ui],
                                check=True, capture_output=True, text=True).stdout
        (self.ui / "dist" / ".inputs-sha256").write_text(inputs)

    def test_a_changed_index_html_makes_the_build_stale(self):
        self.build()
        check_build(self.ui / "dist")
        (self.ui / "index.html").write_text("another title\n")
        with self.assertRaisesRegex(RuntimeError, "stale.*scripts/build-ui.sh"):
            check_build(self.ui / "dist")

    def test_a_changed_ignore_file_above_the_app_makes_the_build_stale(self):
        """Tailwind reads no class names from a file these name, so they decide what CSS the build has."""
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        exclude = self.repo / ".git" / "info" / "exclude"
        exclude.parent.mkdir(exist_ok=True)
        self.build()
        for path in (self.repo / ".gitignore", self.repo / "apps" / ".gitignore", self.repo.parent / ".ignore", exclude):
            with self.subTest(path.relative_to(self.repo.parent).as_posix()):
                self.record_inputs()
                check_build(self.ui / "dist")
                path.write_text("FEATURES.md\n")
                with self.assertRaisesRegex(RuntimeError, "stale.*scripts/build-ui.sh"):
                    check_build(self.ui / "dist")

    def test_a_gitignore_above_the_repository_leaves_the_build_fresh(self):
        """Git does not read it for this repository, and neither does Tailwind."""
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.build()
        (self.repo.parent / ".gitignore").write_text("FEATURES.md\n")
        check_build(self.ui / "dist")

    def test_a_build_from_a_worktree_is_fresh_in_the_checkout(self):
        """scripts/deploy.sh builds in a worktree and moves dist to the checkout; both read the checkout's info/exclude."""
        git = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        (self.repo / ".git" / "info").mkdir(exist_ok=True)
        (self.repo / ".git" / "info" / "exclude").write_text("*.local\n")
        subprocess.run([*git, "add", "."], check=True)
        subprocess.run([*git, "commit", "-qm", "app"], check=True)
        worktree = self.repo.parent / "elsewhere" / "src"
        subprocess.run([*git, "worktree", "add", "-q", "--detach", worktree], check=True)
        self.assertEqual(ui_inputs.fingerprint(worktree / "apps" / "ui"), ui_inputs.fingerprint(self.ui))

    def test_a_touched_but_unchanged_source_leaves_the_build_fresh(self):
        self.build()
        later = time.time() + 60
        os.utime(self.ui / "src" / "main.tsx", (later, later))
        check_build(self.ui / "dist")

    def test_a_build_without_the_hash_of_its_inputs_is_stale(self):
        """As `pnpm build` alone leaves it."""
        self.build()
        (self.ui / "dist" / ".inputs-sha256").unlink()
        with self.assertRaisesRegex(RuntimeError, "stale.*scripts/build-ui.sh"):
            check_build(self.ui / "dist")


def without_app(test: unittest.TestCase) -> None:
    """The server answers as with no built app until the test ends: a tab at a page's address gets the page itself, for
    tests of what the page does on its own."""
    p = mock.patch.object(app, "UI", Path("/nonexistent"))
    p.start()
    test.addCleanup(p.stop)


class Browser(unittest.TestCase):
    ENGINE, INSTALL = "chromium", "chromium-headless-shell"

    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            raise unittest.SkipTest("playwright is not installed (uv sync installs the dev dependencies)")
        cls._pw = sync_playwright().start()
        try:
            cls.browser = getattr(cls._pw, cls.ENGINE).launch()
        except PlaywrightError as e:
            cls._pw.stop()
            raise unittest.SkipTest(f"no Playwright {cls.ENGINE}; run `uv run playwright install {cls.INSTALL}` ({e})")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls._pw.stop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.ctx = self.browser.new_context(viewport={"width": 1200, "height": 800})
        self.page = self.ctx.new_page()

    def tearDown(self):
        self.ctx.close()
        self._tmp.cleanup()

    def write(self, body: str, doc_id: str, name: str = "page.html") -> Path:
        p = self.dir / name
        p.write_text(page_html(body, doc_id))
        return p

    def open(self, path: Path, query: str = "") -> None:
        self.page.goto(path.as_uri() + query)
        self.page.wait_for_selector(".bn-bar")


class Layout(Browser):
    def test_page_without_sections_uses_the_full_text_column(self):
        """No h2, so no outline: the text takes the column, not the outline's 14.5rem one."""
        self.open(self.write("<p>" + "Words. " * 300 + "</p>", "layout-no-toc"))
        s = self.page.evaluate("""() => ({ toc: document.getElementById('bn-toc').hidden,
                                           main: document.querySelector('.bn-main').getBoundingClientRect().width })""")
        self.assertTrue(s["toc"])
        self.assertGreater(s["main"], 700)

    def test_page_with_sections_keeps_its_outline(self):
        self.open(self.write(sections("<p>Body.</p>"), "layout-toc"))
        s = self.page.evaluate("""() => ({ toc: document.getElementById('bn-toc').getBoundingClientRect().width,
                                           main: document.querySelector('.bn-main').getBoundingClientRect().width })""")
        self.assertGreater(s["toc"], 150)
        self.assertGreater(s["main"], 700)


class StickyTableHeader(Browser):
    """A table's header row sticks (under the page bar, or at the top of a wide table's own frame) and hides the rows
    scrolling under it, also when the change diff marks it as new, with the changes shown or hidden, light or dark."""

    def revised(self, content: str, doc_id: str) -> Path:
        """A page read once without the table, then revised with it, so the diff marks every table row as new."""
        p = self.write(sections(""), doc_id)
        self.open(p)
        p.write_text(page_html(sections(content), doc_id))
        return p

    def header_state(self) -> dict:
        """Scroll 400 px into the table (the page, or the frame of a wide table) and describe its first header cell."""
        return self.page.evaluate("""() => {
          const t = document.querySelector('main table'), th = t.querySelector('thead th');
          const w = t.closest('.bn-table'), wide = w.classList.contains('is-wide'), se = document.scrollingElement;
          let top;
          if (wide) {
            window.scrollTo({ top: w.getBoundingClientRect().top + se.scrollTop - 80, behavior: 'instant' });
            w.scrollTop = 400;
            top = w.getBoundingClientRect().top + w.clientTop;
          } else {
            window.scrollTo({ top: t.getBoundingClientRect().top + se.scrollTop + 400, behavior: 'instant' });
            top = document.querySelector('.bn-bar').getBoundingClientRect().bottom;
          }
          const r = th.getBoundingClientRect(), bg = getComputedStyle(th).backgroundColor;
          const m = /rgba?\\(([^)]+)\\)/.exec(bg), parts = m ? m[1].split(',').map(Number) : [];
          return { wide, newRow: th.parentNode.classList.contains('bn-chg-new'), stuck: Math.abs(r.top - top) < 1.5,
                   bg, alpha: parts.length === 4 ? parts[3] : 1,
                   onTop: document.elementFromPoint(r.left + 5, r.top + r.height / 2) === th };
        }""")

    def check(self, s: dict, wide: bool, new: bool) -> None:
        self.assertEqual(s["wide"], wide)
        self.assertEqual(s["newRow"], new, "the diff marks the header row as new on a revised page")
        self.assertTrue(s["stuck"], "the header sticks")
        self.assertTrue(s["onTop"], "the header is painted above the rows")
        self.assertEqual(s["alpha"], 1, f"the header background is opaque, got {s['bg']}")

    def test_revised_page_header_stays_opaque(self):
        for wide, cols in ((False, 3), (True, 14)):
            p = self.revised(table(cols=cols), f"sticky-revised-{cols}")
            for theme in ("light", "dark"):
                for shown in (True, False):
                    with self.subTest(wide=wide, theme=theme, changes_shown=shown):
                        self.open(p, f"?theme={theme}")
                        if self.page.evaluate("bnChanges.state().on") != shown:  # the marks start off, then remembered
                            self.page.keyboard.press(" ")  # Space d: d alone is a Vim key (Vim keys are on here)
                            self.page.keyboard.press("d")
                        self.assertEqual(self.page.evaluate("document.body.classList.contains('bn-diff-off')"), not shown)
                        self.check(self.header_state(), wide=wide, new=True)

    def test_unchanged_page_header_is_opaque(self):
        for wide, cols in ((False, 3), (True, 14)):
            with self.subTest(wide=wide):
                self.open(self.write(sections(table(cols=cols)), f"sticky-plain-{cols}", f"plain-{cols}.html"))
                self.check(self.header_state(), wide=wide, new=False)


class PhoneAppTableHeader(StickyTableHeader):
    """The same sticky header in WebKit (every iPhone browser), inside the app's reader.css: WebKit makes a frame with
    overflow-x: auto scroll vertically too, where Chromium keeps it clipped and hides the bug."""

    ENGINE = INSTALL = "webkit"

    test_revised_page_header_stays_opaque = None
    test_unchanged_page_header_is_opaque = None

    def test_phone_app_header_sits_on_its_table_until_it_sticks(self):
        """In the app on a phone (reader.css, html.tl-app), a table's header starts at the top of its frame, not a
        bar's height down inside it over the first row, then sticks under the bar (a narrow table) or at the top of
        its own frame (a wide one, which scrolls sideways there and never widens the page)."""
        reader = (Path(UI_DIST).parent / "public" / "reader.css").as_uri()
        self.page.set_viewport_size({"width": 390, "height": 800})
        for wide, cols in ((False, 3), (True, 14)):
            with self.subTest(wide=wide):
                html = page_html(sections(table(cols=cols)), f"sticky-phone-{cols}").replace(
                    '<html lang="en"', '<html class="tl-app" lang="en"').replace(
                    "</head>", f'<link rel="stylesheet" href="{reader}"></head>')
                p = self.dir / f"phone-{cols}.html"
                p.write_text(html)
                self.open(p)
                self.assertEqual(self.page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bar-h').trim()"),
                                 "52px", "reader.css is loaded (it sets the phone bar height)")
                gap = self.page.evaluate("""() => { const w = document.querySelector('main .bn-table');
                  return w.querySelector('thead th').getBoundingClientRect().top - w.getBoundingClientRect().top - w.clientTop; }""")
                self.assertLess(abs(gap), 1.5, f"the header starts at the top of its table, got {gap}px below it")
                self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
                if wide:
                    self.assertTrue(self.swipes_sideways(), "a wide table's last columns are reachable in its frame")
                self.check(self.header_state(), wide=wide, new=False)

    def swipes_sideways(self) -> bool:
        """Whether the reader can swipe the first table's frame sideways (and the page stays put): it scrolls (auto or
        scroll; a hidden frame moves from code but not under a finger) and has columns past its right edge."""
        return self.page.evaluate("""() => { const w = document.querySelector('main .bn-table');
          const swipable = ['auto', 'scroll'].includes(getComputedStyle(w).overflowX);
          w.scrollLeft = 10000; const moved = w.scrollLeft > 0; w.scrollLeft = 0;
          return swipable && moved && document.documentElement.scrollWidth <= innerWidth; }""")

    def test_text_made_larger_after_load_keeps_every_column_reachable(self):
        """A+ or a pinch in the app sets --tl-fs on <html> after the page has measured its tables: a table that grows
        wider than its frame then scrolls sideways in it instead of clipping its last columns."""
        reader = (Path(UI_DIST).parent / "public" / "reader.css").as_uri()
        self.page.set_viewport_size({"width": 390, "height": 800})
        html = page_html(sections(table(cols=3)), "sticky-phone-grow").replace(
            '<html lang="en"', '<html class="tl-app" lang="en"').replace(
            "</head>", f'<link rel="stylesheet" href="{reader}"></head>')
        p = self.dir / "phone-grow.html"
        p.write_text(html)
        self.open(p)
        self.assertFalse(self.swipes_sideways(), "at the normal size the table fits its frame")
        self.page.evaluate("""() => { const h = document.documentElement;
          h.style.setProperty('--tl-fs', '2'); h.style.setProperty('--tl-fs-inv', '0.5'); }""")
        self.page.wait_for_timeout(300)
        self.assertGreater(self.page.evaluate("document.querySelector('main table').scrollWidth"),
                           self.page.evaluate("document.querySelector('main .bn-table').clientWidth"),
                           "at twice the text size the table is wider than its frame")
        self.assertTrue(self.swipes_sideways(), "its last columns are reachable in its frame")


class NarrowColumn(Browser):
    """Prose in tables and label/value lists stays inside the text column at every width."""

    PROSE = ("<table><tr><th>Change</th><th>Where it goes</th><th>Example</th></tr>"
             + "<tr><td>Subject</td><td>ocdi:hasDiscipline, or ocdi:hasScope for a kind of construction object</td>"
               "<td>Brandschutzgutachten is an ExpertOpinion with discipline FireSafetyPlanning beside it</td></tr>" * 3
             + "</table>")
    NUMBERS = ("<table><tr><th>Correction</th><th class='num'>Tonight</th><th class='num'>Week</th></tr>"
               "<tr><td>Needs context</td><td class='num'>15</td><td class='num'>4.6</td></tr></table>")
    FIELDS = ("<dl class='fields'><dt>Failing test</dt><dd><pre><code>" + "not ok 7 - a very long line " * 12
              + "</code></pre></dd><dt>Target</dt><dd>" + "~/dotfiles/pi/.config/pi/skills/writing/SKILL.md " * 3 + "</dd></dl>")

    def rows_as(self) -> list[str]:
        return self.page.evaluate("[...document.querySelectorAll('main .bn-table')].map(w => getComputedStyle(w.querySelector('tbody tr')).display)")

    def test_prose_table_turns_into_cards_only_in_a_narrow_column(self):
        p = self.write(sections(self.PROSE + self.NUMBERS + self.FIELDS), "narrow-column")
        for width, prose in ((390, "block"), (820, "table-row"), (1200, "table-row")):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.open(p)
                self.assertEqual(self.rows_as(), [prose, "table-row"], "only the prose table becomes cards")
                self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), width,
                                     "a code block in a dl.fields value scrolls in its own frame, not the page")
        self.page.set_viewport_size({"width": 390, "height": 800})
        label = self.page.evaluate("getComputedStyle(document.querySelector('main tbody td:nth-child(2)'), '::before').content")
        self.assertEqual(label, '"Where it goes"', "each card value shows its column name")

    def test_figures_and_questions_count_through_the_page(self):
        """Numbers run on across grids and other blocks (CSS counters restarted inside the size-contained column)."""
        fig = "<figure class='fig'><img src='data:image/gif;base64,R0lGODlhAQABAAAAACw=' alt=''><figcaption>c</figcaption></figure>"
        q = "<div class='question' data-id='q{0}' data-type='text'><p class='q-text'>Q{0}?</p></div>"
        body = f"<div class='grid-2'>{fig}{fig}</div>{q.format(1)}<div class='grid-2'>{fig}{fig}</div>{fig}{q.format(2)}"
        self.open(self.write(sections(body), "numbering"))
        got = self.page.evaluate("""() => [...document.querySelectorAll('main figcaption, main .q-meta')]
            .map(e => getComputedStyle(e, '::before').content.replace(/[\\s"]/g, ''))""")
        self.assertEqual(got, ["Figure1.", "Figure2.", "Question1", "Figure3.", "Figure4.", "Figure5.", "Question2"])


class CodeBlocks(Browser):
    def test_a_long_line_wraps_inside_the_block(self):
        """A code block wraps a long line instead of scrolling sideways, so the next line is in view; indentation stays."""
        long = "tidemark new ~/code/project/.sync/2026-11-30_a-page.html --title " + "a-long-argument " * 30
        p = self.write(sections(f"<pre data-lang='bash'><code>{long}\n    indented next line</code></pre>"), "code-wrap")
        for width in (390, 1200):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.open(p)
                pre = self.page.evaluate("(() => { const e = document.querySelector('main pre');"
                                         " return [e.scrollWidth, e.clientWidth, getComputedStyle(e).whiteSpace]; })()")
                self.assertLessEqual(pre[0], pre[1], "nothing to scroll sideways")
                self.assertEqual(pre[2], "pre-wrap", "line breaks and leading spaces are kept")


class QuestionCards(Browser):
    SINGLE = ("<div class='question' data-id='queue' data-type='single'><p class='q-text'>Which queue?</p>"
              "<ul><li data-value='postgres'>Postgres queue table (recommended)</li><li>RQ with Redis</li></ul></div>")
    MULTI = ("<div class='question' data-id='tools' data-type='multi'><p class='q-text'>Which tools?</p>"
             "<ul><li>Alpha</li><li data-value='Beta'>Beta (recommended)</li><li>Gamma</li></ul></div>")
    CLOSED = ("<div class='question' data-id='yesno' data-type='single' data-other='false'><p class='q-text'>Ship it?</p>"
              "<ul><li>Yes</li><li>No</li></ul></div>")

    MARKUP = ("<div class='question' data-id='docs' data-type='multi'><p class='q-text'>Which?</p>"
              "<ul><li data-value='alpha'>Use <code>alpha</code> and see <a href='#alpha-docs'>the docs</a></li>"
              "<li>Beta</li><li data-value='guide'><a href='#guide'>The guide</a></li>"
              "<li data-value='staging'>Use staging<br>Then run checks</li><li>Ship it<br>Tell the team</li></ul></div>")

    DETAIL = ("<div class='question' data-id='ds-bs' data-type='single'><p class='q-text'>Does the ruling extend to U?</p>"
              "<div class='q-detail'><p>U names a view, like DS and BS.</p>"
              "<ul><li>U: 8 files, all GC01 in p01.</li><li>UN: 14 files, all AR01 in <code>p03</code>.</li></ul></div>"
              "<ul><li>Yes: they lose Ceilings (recommended)</li><li>No: they keep Ceilings</li></ul></div>")

    def card(self, qid: str):
        return self.page.locator(f".question[data-id='{qid}']")

    def export(self) -> str:
        return self.page.evaluate("bn.review.markdown()")

    def focused(self, loc) -> bool:
        return loc.evaluate("b => b === document.activeElement")

    def search(self, scope, text: str) -> int:
        """Hits of the page search inside scope."""
        self.page.fill("#bn-q", text)
        self.page.wait_for_timeout(400)
        return scope.locator("mark.bn-hit").count()

    def test_other_is_a_free_answer_kept_across_reloads_and_exported(self):
        p = self.write(sections(self.SINGLE + self.MULTI), "q-other")
        self.open(p)
        t = self.card("tools")
        t.get_by_label("Alpha", exact=True).check()
        t.get_by_role("textbox", name="Your own option").fill("Delta")
        self.assertTrue(t.get_by_label("Other", exact=True).is_checked(), "typing in Other's row chooses Other")
        q = self.card("queue")
        box = q.get_by_role("textbox", name="Your own option")
        self.assertEqual(box.evaluate("b => !!b.closest('label')"), True, "the box sits in Other's own row")
        long = "Kafka on the old cluster, " * 12
        box.fill(long)
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.wait_for_timeout(100)
        self.assertTrue(box.evaluate("b => b.scrollHeight <= b.clientHeight + 1"), "the whole text stays in view on a narrower row")
        box.fill("Kafka on the old cluster")
        md = self.export()
        self.assertIn("Selected: Other: Kafka on the old cluster", md)
        self.assertIn("Selected:\n- Alpha\n- Delta (own option)", md, "leaving Other's row adds its text to the list")
        self.assertEqual(self.page.text_content("#bn-q-n"), "2/2")

        self.open(p)
        q = self.card("queue")
        self.assertTrue(q.get_by_label("Other", exact=True).is_checked())
        self.assertEqual(q.get_by_role("textbox", name="Your own option").input_value(), "Kafka on the old cluster")
        q.get_by_label("RQ with Redis").check()
        self.assertFalse(q.get_by_label("Other", exact=True).is_checked())
        md = self.export()
        self.assertIn("Selected: RQ with Redis", md)
        self.assertNotIn("Kafka", md, "a single choice drops the own option once another one is chosen")

    def test_own_option_typed_stays_chosen_when_its_box_is_ticked(self):
        """Typing ticks Other's checkbox; a reader who then clicks it, to tick it, unticks it. The text is still the
        reader's answer, so leaving the row adds it chosen, as on a single card, and the export gives it as the answer."""
        self.open(self.write(sections(self.MULTI), "q-own-tick"))
        t = self.card("tools")
        t.get_by_role("textbox", name="Your own option").fill("Kafka")
        t.get_by_label("Other", exact=True).click()
        t.locator(".q-text").click()
        self.page.wait_for_timeout(100)
        self.assertTrue(t.get_by_label("Kafka", exact=True).is_checked())
        md = self.export()
        self.assertIn("Selected:\n- Kafka (own option)", md)
        self.assertNotIn("not chosen", md)

    def test_export_leaves_out_questions_left_untouched(self):
        """A card with nothing saved (no choice, text, comment or edit) takes no section in the export; the header names
        the cards still unanswered, and a card with only a comment keeps its section without a "No choice" line."""
        text = "<div class='question' data-id='why' data-type='text'><p class='q-text'>Why?</p></div>"
        self.open(self.write(sections(self.SINGLE + self.MULTI + text), "q-export-open"))
        self.card("queue").get_by_label("RQ with Redis").check()
        md = self.export()
        self.assertIn("## Answer queue", md)
        self.assertNotIn("## Answer tools", md)
        self.assertNotIn("## Answer why", md)
        self.assertNotIn("No choice", md)
        self.assertNotIn("No answer", md)
        self.assertIn("1 of 3 questions answered.\nNot answered: `tools`, `why`.", md)
        t = self.card("tools")
        t.get_by_role("button", name="Comment on Gamma").click()
        t.get_by_role("textbox", name="Comment on Gamma").fill("Only if it is free")
        md = self.export()
        self.assertIn("> Which tools?\n\nComments on options:\n- Gamma: Only if it is free", md)
        self.assertIn("Not answered: `tools`, `why`.", md)

    def test_reader_adds_own_options_to_the_list(self):
        """Other's text goes into the list as an option of its own (on leaving the row, or Enter), chosen at once; the box
        clears for the next one. Own options stay on the card after another choice, survive a reload, and can be removed."""
        p = self.write(sections(self.SINGLE + self.MULTI), "q-added")
        self.open(p)
        t = self.card("tools")
        t.get_by_label("Alpha", exact=True).check()
        t.get_by_label("Other", exact=True).check()
        box = t.get_by_role("textbox", name="Your own option")
        box.fill("Delta")
        t.locator(".q-text").click()
        self.assertTrue(t.get_by_label("Delta", exact=True).is_checked(), "the added option is chosen")
        self.assertFalse(t.get_by_label("Other", exact=True).is_checked(), "Other is free again for the next one")
        self.assertEqual(box.input_value(), "")
        self.assertEqual(t.get_by_role("button", name="Add to list").count(), 0, "no button: leaving the row adds it")
        t.get_by_label("Other", exact=True).check()
        box.fill("Epsilon")
        box.press("Enter")
        self.assertTrue(t.get_by_label("Epsilon", exact=True).is_checked(), "Enter adds the option too")
        t.get_by_label("Other", exact=True).check()
        box.fill("beta")
        box.press("Enter")
        self.assertEqual(t.locator("li").count(), 6, "an option already in the list is chosen, not added twice")
        self.assertTrue(t.get_by_label("Beta (recommended)", exact=True).is_checked())

        q = self.card("queue")
        q.get_by_label("Other", exact=True).check()
        q.get_by_role("textbox", name="Your own option").fill("Kafka")
        q.get_by_role("textbox", name="Your own option").press("Enter")
        self.assertTrue(q.get_by_label("Kafka", exact=True).is_checked())
        q.get_by_label("RQ with Redis").check()
        self.assertFalse(q.get_by_label("Kafka", exact=True).is_checked(), "an own option is one choice among the others")
        md = self.export()
        self.assertIn("Selected:\n- Alpha\n- Beta (recommended) [Beta]\n- Delta (own option)\n- Epsilon (own option)", md)
        self.assertIn("Selected: RQ with Redis\n\nOwn options not chosen: Kafka", md)

        self.open(p)
        t, q = self.card("tools"), self.card("queue")
        self.assertTrue(t.get_by_label("Delta", exact=True).is_checked(), "own options survive a reload")
        self.assertFalse(q.get_by_label("Kafka", exact=True).is_checked())
        box = t.get_by_role("textbox", name="Your own option")
        box.fill("Zeta")
        t.get_by_role("button", name="Comment on Other").click()
        self.assertEqual(box.input_value(), "Zeta", "Other's Comment button keeps the text in its row")
        t.get_by_role("textbox", name="Comment on Other").fill("Cheapest")
        t.get_by_role("textbox", name="Comment on Other").press("Control+Enter")
        self.assertTrue(t.get_by_label("Zeta", exact=True).is_checked(), "leaving the row adds the text")
        self.assertEqual(t.get_by_role("textbox", name="Comment on Zeta").input_value(), "Cheapest", "its comment goes with it")
        self.assertFalse(t.get_by_role("textbox", name="Comment on Other").is_visible())
        for name in ("Delta", "Other"):
            t.get_by_role("button", name="Comment on " + name).click()
            note = t.get_by_role("textbox", name="Comment on " + name)
            edges = note.evaluate(
                "b => [b.getBoundingClientRect().right, b.parentNode.querySelector('label').getBoundingClientRect().right]")
            self.assertAlmostEqual(edges[0], edges[1], delta=0.5, msg=f"{name}'s comment box ends where its row ends")
            note.press("Control+Enter")

    def test_a_click_that_leaves_a_box_lands_where_aimed(self):
        """Leaving a box hides its Vim line and moves Other's text into the list, so rows below move; the click that
        left the box still lands on what it was aimed at."""
        self.open(self.write(sections(self.SINGLE + self.MULTI), "q-click"))
        q, t = self.card("queue"), self.card("tools")
        q.get_by_role("button", name="Comment on RQ with Redis").click()
        q.get_by_role("button", name="Comment on Other").click()
        self.assertTrue(q.get_by_role("textbox", name="Comment on Other").is_visible(), "the lower Comment button got the click")
        q.get_by_role("textbox", name="Your own option").fill("Kafka")
        t.get_by_label("Alpha", exact=True).click()
        self.assertTrue(t.get_by_label("Alpha", exact=True).is_checked(), "the option on the next card got the click")
        self.assertTrue(q.get_by_label("Kafka", exact=True).is_checked())

        q.get_by_role("textbox", name="Your own option").fill("Pulsar")
        q.get_by_text("RQ with Redis").click()
        self.assertTrue(q.get_by_label("RQ with Redis").is_checked(), "a preset clicked on the same card stays chosen")
        self.assertFalse(q.get_by_label("Pulsar", exact=True).is_checked(), "the draft is kept, not chosen")

        box = q.get_by_role("textbox", name="Your own option")
        box.fill("Zeta")
        q.get_by_role("textbox", name="Comment on Other").fill("Cheapest")  # still open from the first click
        q.get_by_role("button", name="Comment on Other").click()
        self.assertEqual(box.input_value(), "Zeta", "folding Other's comment keeps the draft in its row")
        self.assertIn("- Other: Cheapest", self.export(), "and the comment stays on Other")

        self.page.evaluate("""() => { const b = document.createElement('button'); b.id = 'probe'; b.textContent = 'Probe';
            b.onclick = () => { window.mdAtClick = bn.review.markdown(); }; document.querySelector('main').append(b); }""")
        box.fill("Yarn")
        self.page.click("#probe")
        md = self.page.evaluate("window.mdAtClick")
        self.assertIn("Yarn (own option)", md, "a click that leaves Other sees the draft already in the list")
        self.assertNotIn("Other: Yarn", md)

        tb = t.get_by_role("textbox", name="Your own option")
        tb.fill("alpha")
        t.get_by_label("Alpha", exact=True).click()
        self.page.wait_for_timeout(100)  # the move of Other's text runs just after the click
        self.assertFalse(t.get_by_label("Alpha", exact=True).is_checked(), "a click that unticks the option it names wins")
        tb.fill("beta")
        t.get_by_text("Beta", exact=False).first.click()
        self.assertTrue(t.get_by_label("Beta (recommended)", exact=True).is_checked(),
                        "text naming an option, then a click on that option: it ends up chosen")
        t.get_by_role("button", name="Comment on Other").click()
        t.get_by_role("textbox", name="Comment on Other").fill("Free tier")
        tb.fill("gamma")
        t.get_by_role("button", name="Comment on Gamma").click()
        self.page.wait_for_timeout(100)
        self.assertTrue(t.get_by_role("textbox", name="Comment on Gamma").is_visible(), "the Comment it clicked stays open")
        t.get_by_role("button", name="Comment on Other").click()
        t.get_by_role("textbox", name="Comment on Other").fill("Again")
        tb.fill("gamma")
        t.get_by_role("button", name="Comment on Gamma").click()
        self.page.wait_for_timeout(100)
        self.assertEqual(t.get_by_role("textbox", name="Comment on Gamma").count(), 0, "the Comment it clicked to fold stays folded")
        self.assertIn("Again", self.export(), "and the comment moved to Gamma")

        tb.fill("Omega")
        tb.press("Enter")
        tb.fill("Psi")
        tb.press("Enter")
        t.get_by_label("Psi", exact=True).uncheck()
        tb.fill("omega")
        t.get_by_text("Omega", exact=True).click()
        self.page.wait_for_timeout(100)
        self.assertEqual(t.locator("li.q-added").count(), 2, "Other's text names that option, not a second one")
        self.assertFalse(t.locator("input[value='Omega']").is_checked(), "and the click on its text, which unticks it, wins")
        self.assertEqual(tb.input_value(), "")
        tb.fill("alpha")
        t.get_by_label("Alpha", exact=True).hover()
        self.page.mouse.down()
        t.locator(".q-text").hover()
        self.page.mouse.up()
        self.page.wait_for_timeout(100)
        self.assertTrue(t.get_by_label("Alpha", exact=True).is_checked(), "a press that never clicks Alpha: the text chooses it")

    def test_a_link_in_the_option_the_text_names_is_not_a_toggle(self):
        card = ("<div class='question' data-id='docs' data-type='multi'><p class='q-text'>Which?</p>"
                "<ul><li>See <a href='#docs'>Alpha docs</a></li><li>Beta</li></ul></div>")
        self.open(self.write(sections(card), "q-link"))
        d = self.card("docs")
        d.get_by_role("textbox", name="Your own option").fill("see alpha docs")
        d.get_by_role("link", name="Alpha docs").click()
        self.page.wait_for_timeout(100)
        self.assertTrue(d.get_by_label("See Alpha docs").is_checked(), "the link does not tick or untick, so the text chooses it")

    def test_only_the_press_that_leaves_other_can_untick_what_it_names(self):
        """A toggle by keyboard just before (Space on Alpha), or by an earlier click, is not the reader unticking the
        option Other's text names."""
        self.open(self.write(sections(self.MULTI), "q-enter"))
        t = self.card("tools")
        t.get_by_label("Alpha", exact=True).check()
        t.evaluate("""c => { [...c.querySelectorAll('input')].find(i => i.value === 'Alpha').click();
            const b = c.querySelector('.q-other-text'); b.value = 'alpha'; b.dispatchEvent(new Event('input', {bubbles: true}));
            b.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})); }""")
        self.assertTrue(t.get_by_label("Alpha", exact=True).is_checked(), "Enter on 'alpha' chooses Alpha")

        t.get_by_role("textbox", name="Your own option").fill("alpha")  # Alpha ticked, Other's text names it
        t.evaluate("""async c => {
            const a = [...c.querySelectorAll('input')].find(i => i.value === 'Alpha'), at = {bubbles: true, composed: true};
            a.dispatchEvent(new MouseEvent('mousedown', at)); a.focus(); a.dispatchEvent(new MouseEvent('mouseup', at)); a.click();
            a.dispatchEvent(new MouseEvent('mousedown', at));  // a double click: the second press begins
            await new Promise(r => setTimeout(r, 0));          // the first press's work runs here at the latest
            a.dispatchEvent(new MouseEvent('mouseup', at)); a.click(); }""")
        self.page.wait_for_timeout(100)
        self.assertTrue(t.get_by_label("Alpha", exact=True).is_checked(), "a double click on Alpha unticks and ticks it")

    def test_clear_all_refreshes_an_open_search(self):
        self.open(self.write(sections(self.SINGLE), "q-clear-search"))
        q = self.card("queue")
        q.get_by_role("textbox", name="Your own option").fill("RQ Valkey")
        q.get_by_role("textbox", name="Your own option").press("Enter")
        self.assertEqual(self.search(q, "valkey"), 1)
        self.page.evaluate("document.getElementById('bn-clear').click()")
        self.page.get_by_role("alertdialog").get_by_role("button", name="Clear all").click()
        self.assertEqual([q.locator("mark.bn-hit").count(), self.page.text_content("#bn-count")], [0, "0"],
                         "the cleared option takes its hit with it")

    def test_leaving_a_framed_page_keeps_other_in_its_row(self):
        """Focus leaving the page's frame, as to another window, is not leaving Other's row."""
        p = self.write(sections(self.SINGLE), "q-frame")
        (p.parent / "outer.html").write_text(f"<button id='out'>Out</button><iframe src='{p.name}' width='900' height='700'></iframe>")
        self.page.goto((p.parent / "outer.html").as_uri())
        frame = self.page.frame_locator("iframe")
        frame.locator(".bn-bar").wait_for()
        frame.get_by_role("textbox", name="Your own option").fill("Nu")
        self.page.click("#out")
        self.page.wait_for_timeout(100)
        md = self.page.frames[1].evaluate("bn.review.markdown()")
        self.assertIn("Other: Nu", md)
        self.assertNotIn("Nu (own option)", md)
        frame.get_by_role("textbox", name="Your own option").press("Enter")
        self.assertIn("Nu (own option)", self.page.frames[1].evaluate("bn.review.markdown()"), "Enter does")

    def test_comment_on_any_option(self):
        """Each option, preset or own, takes a comment of its own, kept apart from the card's note and its choice."""
        p = self.write(sections(self.SINGLE + self.MULTI), "q-optnote")
        self.open(p)
        q = self.card("queue")
        box = q.get_by_role("textbox", name="Comment on RQ with Redis")
        self.assertFalse(box.is_visible(), "the comment box opens on demand")
        q.get_by_role("button", name="Comment on RQ with Redis").click()
        box.fill("Needs a Redis we do not run")
        edges = box.evaluate("b => [b.getBoundingClientRect().right, b.parentNode.querySelector('label').getBoundingClientRect().right]")
        self.assertAlmostEqual(edges[0], edges[1], delta=0.5, msg="the comment box ends where its option row ends")
        self.assertEqual(self.page.text_content("#bn-q-n"), "0/2", "a comment alone does not answer the card")
        q.get_by_label("Postgres queue table").check()
        t = self.card("tools")
        t.get_by_role("button", name="Comment on Gamma").click()
        t.get_by_role("textbox", name="Comment on Gamma").fill("Only if it is free")
        md = self.export()
        self.assertIn("Selected: Postgres queue table (recommended) [postgres]\n\nComments on options:\n"
                      "- RQ with Redis: Needs a Redis we do not run", md)
        self.assertIn("> Which tools?\n\nComments on options:\n- Gamma: Only if it is free", md)
        self.assertIn("Needs a Redis we do not run", self.page.text_content(".anno-answers"), "the answers panel lists it")

        self.open(p)
        box = self.card("queue").get_by_role("textbox", name="Comment on RQ with Redis")
        self.assertTrue(box.is_visible(), "a saved comment shows without a click")
        self.assertEqual(box.input_value(), "Needs a Redis we do not run")
        fits = "b => b.scrollHeight <= b.clientHeight + 1"
        box.fill("Needs a Redis we do not run, " * 6)
        self.assertTrue(box.evaluate(fits), "a comment box grows with its text")
        self.open(p)
        box = self.card("queue").get_by_role("textbox", name="Comment on RQ with Redis")
        self.assertTrue(box.evaluate(fits), "and fits it after a reload")
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.wait_for_timeout(100)
        self.assertTrue(box.evaluate(fits), "and on a narrower row")
        box.fill("")
        self.assertNotIn("Needs a Redis", self.export())

    def test_an_option_a_revision_rewords_keeps_its_answer(self):
        """On the first load after a revision the change view marks an option's deleted words; they stay out of its key
        and label, so a choice and a comment made then still belong to the option once the change view is gone."""
        p = self.write(sections(self.SINGLE), "q-reworded")
        self.open(p)
        p.write_text(p.read_text().replace("RQ with Redis", "RQ with Valkey"))
        self.open(p)
        row = self.card("queue").locator("li.q-opt").nth(1)
        self.assertEqual(row.locator(".bn-del").count(), 1, "the change view shows the deleted word")
        row.locator("input").check()
        row.locator(".q-opt-btn").click()
        row.locator("textarea.q-opt-note").fill("Cheaper to run")
        self.page.click("#bn-more")  # Mark read, in the More menu by default: the next load shows no change view
        self.page.click('#bn-menu [data-menu-item="changes.read"]')
        self.open(p)
        row = self.card("queue").locator("li.q-opt").nth(1)
        self.assertEqual(row.locator(".bn-del").count(), 0)
        self.assertTrue(row.locator("input").is_checked(), "the choice is still on the option")
        self.assertEqual(row.locator("textarea.q-opt-note").input_value(), "Cheaper to run", "and so is the comment")
        md = self.export()
        self.assertIn("Selected: RQ with Valkey\n\nComments on options:\n- RQ with Valkey: Cheaper to run", md)
        self.assertNotIn("Redis", md)

    def test_other_takes_a_comment_like_any_option(self):
        """Other has the same Comment button beside its row as the options, and the card has no note field below."""
        p = self.write(sections(self.SINGLE), "q-othernote")
        self.open(p)
        q = self.card("queue")
        self.assertEqual(q.get_by_placeholder("Note (optional)").count(), 0, "no note field under the list")
        q.get_by_label("Other", exact=True).check()
        q.get_by_role("textbox", name="Your own option").fill("Kafka")
        q.get_by_role("textbox", name="Your own option").press("Enter")
        q.get_by_role("button", name="Comment on Other").click()
        q.get_by_role("textbox", name="Comment on Other").fill("Anything with a dead-letter queue")
        q.get_by_label("RQ with Redis").check()
        self.assertIn("Selected: RQ with Redis\n\nOwn options not chosen: Kafka\n\nComments on options:\n"
                      "- Other: Anything with a dead-letter queue", self.export())

        self.open(p)
        q = self.card("queue")
        box = q.get_by_role("textbox", name="Comment on Other")
        self.assertEqual(box.input_value(), "Anything with a dead-letter queue", "it survives a reload")
        q.get_by_role("button", name="Comment on Other").click()
        self.assertFalse(box.is_visible(), "the button folds a box with a comment in it too")
        self.assertIn("- Other: Anything with a dead-letter queue", self.export(), "folding keeps the comment")

        for revised in (self.SINGLE.replace("data-type='single'", "data-type='single' data-other='false'"),
                        "<div class='question' data-id='queue' data-type='text'><p class='q-text'>Which queue?</p></div>"):
            with self.subTest(revised=revised[:70]):
                p.write_text(p.read_text().replace(self.SINGLE, revised))
                self.open(p)
                self.assertIn("Anything with a dead-letter queue", self.page.text_content(".anno-answers"),
                              "a revised card without Other still lists the comment")
                if "single" in revised:
                    self.card("queue").get_by_label("Postgres queue table").check()
                else:
                    self.card("queue").get_by_role("textbox", name="Answer to question queue").fill("Postgres")
                    self.open(p)
                self.assertIn("- Other: Anything with a dead-letter queue", self.export(), "a new answer keeps it")
                self.SINGLE = revised

    def test_a_click_on_an_option_text_chooses_it_and_an_old_edit_loads(self):
        """An option's text is not editable: a click on it toggles the option as the rest of the row does, a link in it
        still follows. An answer saved with `edits`, from when the text was, loads with its choice and comment."""
        p = self.write(sections(self.MARKUP), "q-markup")
        self.open(p)
        d = self.card("docs")
        d.get_by_role("link", name="the docs").click()
        self.assertEqual(self.page.evaluate("location.hash"), "#alpha-docs", "a link in an option still follows")
        d.locator("code").click()
        self.assertTrue(d.locator("input[value='alpha']").is_checked())
        self.assertEqual(d.locator("textarea:visible").count(), 1, "Other's box alone")
        d.locator("code").click()
        self.assertFalse(d.locator("input[value='alpha']").is_checked(), "a second click on a checkbox's text unticks it")

        errors = []
        self.page.on("pageerror", lambda e: errors.append(str(e)))
        self.page.evaluate("""() => { localStorage.setItem('anno:q-markup:answers', JSON.stringify({docs: {at: 1, choice: ['alpha'], optNotes: {guide: 'Too long'},
                edits: {alpha: 'Use beta', guide: 'Guide v2', gone: 'Was here'}}})); }""")
        self.open(p)
        d = self.card("docs")
        self.assertTrue(d.locator("input[value='alpha']").is_checked())
        self.assertTrue(d.locator("code").is_visible(), "the option shows its own text")
        md = self.export()
        self.assertIn("Selected:\n- Use alpha and see the docs [alpha]\n\nComments on options:\n- The guide [guide]: Too long", md)
        d.locator("input[value='guide']").check()
        self.assertIn("- The guide [guide]\n", self.export(), "and the card still saves")
        self.assertEqual(errors, [])

    def test_a_sent_answer_with_an_old_edit_is_cleared_by_the_revision(self):
        """The round an export recorded before options lost their text boxes holds the edits in the answer's signature:
        the unchanged answer still matches it, one whose choice changed since does not."""
        p = self.write(sections(self.MULTI + self.SINGLE), "q-sent-edit")
        self.open(p)
        self.page.evaluate("""() => {
          localStorage.setItem('anno:q-sent-edit:answers', JSON.stringify({
            tools: {at: 1, choice: ['Alpha'], edits: {Gamma: 'Gamma  two', Alpha: 'Alpha one'}},
            queue: {at: 1, choice: ['postgres'], edits: {postgres: 'Postgres 17'}}}));
          localStorage.setItem('anno:q-sent-edit:round', JSON.stringify({rev: 'before', sent: {c: {}, n: '', a: {
            tools: '[["Alpha"],"","",["edits",["Alpha","Alpha one"],["Gamma","Gamma two"]]]',
            queue: '[["RQ with Redis"],"","",["edits",["postgres","Postgres 17"]]]'}}})); }""")
        self.open(p)
        self.assertEqual(list(self.page.evaluate("bn.review.answers()")), ["queue"])
        self.assertFalse(self.card("tools").get_by_label("Alpha", exact=True).is_checked())

    def test_an_old_edit_survives_a_change_and_its_undo(self):
        """A sent answer with an old edit whose comment is changed and changed back is the answer that was sent, also
        when the comment was all it held: the revision clears it. The edit shows nowhere meanwhile."""
        p = self.write(sections(self.MULTI + self.SINGLE), "q-undo-edit")
        self.open(p)
        self.page.evaluate("""() => localStorage.setItem('anno:q-undo-edit:answers', JSON.stringify({
            tools: {at: 1, choice: ['Alpha'], optNotes: {Beta: 'Slow'}, edits: {Alpha: 'Alpha one'}},
            queue: {at: 1, choice: [], optNotes: {postgres: 'Which version?'}, edits: {postgres: 'Postgres 17'}}}))""")
        self.open(p)
        self.page.evaluate("bn.review.sent()")
        for qid, option, text in (("tools", "Beta", "Slow"), ("queue", "Postgres queue table", "Which version?")):
            note = self.card(qid).get_by_role("textbox", name=f"Comment on {option}")
            note.fill("")
            note.fill(text)
        shown = self.export() + self.page.locator("body").inner_text()
        self.assertIn("Which version?", shown)
        for edit in ("Alpha one", "Postgres 17"):
            self.assertNotIn(edit, shown)
        p.write_text(page_html(sections(self.MULTI + self.SINGLE + "<p>Revised.</p>"), "q-undo-edit"))
        self.open(p)
        self.assertEqual(self.page.evaluate("bn.review.answers()"), {}, "both were sent as they are")

    def test_an_own_option_has_a_remove_button(self):
        """Remove takes an own option out of the list with its choice and comment; to reword one, remove it and type it anew."""
        p = self.write(sections(self.MULTI), "q-remove")
        self.open(p)
        t = self.card("tools")
        ob = t.get_by_role("textbox", name="Your own option")
        for text in ("Delta", "Epsilon"):
            ob.fill(text)
            ob.press("Enter")
        t.get_by_role("button", name="Comment on Delta").click()
        t.get_by_role("textbox", name="Comment on Delta").fill("Mine")
        self.assertEqual(t.locator("button[title^='Remove ']").count(), 2, "own options only")
        widths = t.evaluate("c => [...c.querySelectorAll('li > label')].map(l => Math.round(l.getBoundingClientRect().width))")
        self.assertEqual(len(set(widths)), 1, f"preset, own and Other rows are as wide as each other, got {widths}")
        t.get_by_role("button", name="Remove Delta").click()
        self.assertEqual(t.locator("li.q-added").count(), 1)
        self.assertTrue(self.focused(t.get_by_label("Epsilon", exact=True)), "focus stays in the list")
        self.open(p)
        md = self.export()
        self.assertIn("Selected:\n- Epsilon (own option)", md)
        self.assertNotIn("Delta", md)
        self.assertNotIn("Mine", md)
        self.page.evaluate("bn.review.vim(true)")
        self.card("tools").get_by_role("button", name="Remove Epsilon").focus()
        self.page.keyboard.press("Enter")
        self.assertEqual(self.card("tools").locator("li.q-added").count(), 0, "from the keyboard, with Vim keys on")
        self.assertTrue(self.focused(self.card("tools").get_by_label("Other", exact=True)))

    def test_a_comment_on_an_option_the_revision_removed_stays(self):
        p = self.write(sections(self.MULTI), "q-gone")
        self.open(p)
        t = self.card("tools")
        t.get_by_role("button", name="Comment on Gamma").click()
        t.get_by_role("textbox", name="Comment on Gamma").fill("Only if it is free")
        p.write_text(p.read_text().replace("<li>Gamma</li>", ""))
        self.open(p)
        t = self.card("tools")
        t.get_by_label("Alpha", exact=True).check()
        self.assertIn("Comments on options:\n- Gamma: Only if it is free", self.export(), "also after a new choice")
        ob = t.get_by_role("textbox", name="Your own option")
        ob.fill("Gamma")
        ob.press("Enter")
        self.assertNotIn("Only if it is free", self.export(), "an own option taking its key is another option")

    def test_a_line_break_in_an_option_is_a_space_in_its_key(self):
        p = self.write(sections(self.MARKUP), "q-break")
        self.open(p)
        d = self.card("docs")
        self.assertEqual(d.locator("li.q-opt").nth(3).locator(".q-opt-btn").get_attribute("title"),
                         "Comment on Use staging Then run checks")
        ship = d.locator("li.q-opt").nth(4)  # a line break and no data-value: the key has the space too
        ship.locator("input").check()
        ship.locator(".q-opt-btn").click()
        ship.locator("textarea.q-opt-note").fill("Friday")
        self.open(p)
        ship = self.card("docs").locator("li.q-opt").nth(4)
        self.assertTrue(ship.locator("input").is_checked(), "the choice survives a reload")
        self.assertEqual(ship.locator("textarea.q-opt-note").input_value(), "Friday", "and the comment")
        md = self.export()
        self.assertIn("- Ship it Tell the team\n", md)
        self.assertIn("- Ship it Tell the team: Friday", md)

    def test_other_can_be_switched_off_per_card(self):
        self.open(self.write(sections(self.CLOSED), "q-closed"))
        self.assertEqual(self.card("yesno").locator("input").count(), 2)
        self.assertEqual(self.card("yesno").locator("textarea").count(), 0, "no free-text field at all")

    def test_recommended_option_is_marked_in_the_accent_colour(self):
        self.open(self.write(sections(self.SINGLE + self.MULTI), "q-rec"))
        marks = self.page.evaluate("""() => {
            const probe = document.createElement('span'); probe.style.color = 'var(--accent)'; document.body.append(probe);
            const accent = getComputedStyle(probe).color;
            return [...document.querySelectorAll('main .question li')].map(li => {
                const m = li.querySelector('.q-rec-tag');
                return m ? (getComputedStyle(m).color === accent ? m.textContent.trim() : 'wrong colour') : null; });
        }""")
        self.assertEqual(marks, ["(recommended)", None, None, None, "(recommended)", None, None])
        edges = self.page.evaluate("""() => [...document.querySelectorAll('main .question li > label')].map(l => {
            const s = getComputedStyle(l); return [s.borderLeftWidth, s.borderLeftColor] + '' === [s.borderRightWidth, s.borderRightColor] + ''; })""")
        self.assertNotIn(False, edges, "no row has a coloured edge on one side")
        self.card("tools").get_by_label("Beta").check()
        self.assertIn("- Beta (recommended)", self.export(), "the export says the reader took the recommended option")

        p = self.write(sections(self.MULTI), "q-rec-dropped", "dropped.html")
        self.open(p)
        p.write_text(page_html(sections(self.MULTI.replace("Beta (recommended)", "Beta")), "q-rec-dropped"))
        self.open(p)
        beta = self.card("tools").locator("li.q-opt").nth(1)
        self.assertEqual(beta.locator(".bn-del").count(), 1, "the change view shows the deleted marker")
        self.assertEqual(beta.locator(".q-rec-tag").count(), 0, "a deleted marker marks nothing")
        self.assertEqual(beta.locator(".q-opt-btn").get_attribute("title"), "Comment on Beta")
        beta.locator("input").check()
        self.assertIn("- Beta", self.export())
        self.assertNotIn("(recommended)", self.export())

    def test_details_under_the_question_read_as_quiet_body_text(self):
        """div.q-detail under the bold question: regular weight, the body font, the muted colour, smaller than the
        question, and close to the question above and the options below, in both themes."""
        p = self.write(sections(self.DETAIL), "q-detail-look")
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                self.open(p, f"?theme={theme}")
                s = self.page.evaluate("""() => {
                    const c = document.querySelector('.question'), q = c.querySelector('.q-text'), d = c.querySelector('.q-detail');
                    const opts = c.querySelector(':scope > ul'), items = d.querySelectorAll('li');
                    const probe = document.createElement('span'); probe.className = 'muted'; document.querySelector('main').append(probe);
                    const st = getComputedStyle(d), qs = getComputedStyle(q), r = e => e.getBoundingClientRect();
                    return { weight: st.fontWeight, font: st.fontFamily === getComputedStyle(document.body).fontFamily,
                             muted: st.color === getComputedStyle(probe).color, size: parseFloat(st.fontSize) / parseFloat(qs.fontSize),
                             above: r(d).top - r(q).bottom, below: r(opts).top - r(d).bottom,
                             between: r(items[1]).top - r(items[0]).bottom };
                }""")
                self.assertEqual(s["weight"], "400")
                self.assertTrue(s["font"], "the body font, not the display font of the question")
                self.assertTrue(s["muted"], "the muted text colour")
                self.assertLess(s["size"], 0.95)
                self.assertGreater(s["size"], 0.8)
                self.assertLessEqual(s["above"], 6, "the details sit right under the question")
                self.assertLessEqual(s["below"], 13, "and the options right under the details")
                self.assertLessEqual(s["between"], 4, "a list in the details stays compact")

    def test_details_are_searched_but_left_out_of_the_export(self):
        """The export quotes the question line alone; the page search finds words in the details, and its filter keeps
        the card; a list in the details is never taken for the options."""
        self.open(self.write(sections(self.DETAIL), "q-detail-use"))
        q = self.card("ds-bs")
        self.assertEqual(q.locator("input").count(), 3, "two options and Other, none from the list in the details")
        q.get_by_label("No: they keep Ceilings").check()
        md = self.export()
        self.assertIn("> Does the ruling extend to U?\n", md)
        self.assertNotIn("GC01", md)
        self.assertEqual(self.page.text_content(".anno-answers .quote"), "Does the ruling extend to U?",
                         "the Answers panel quotes the question line alone")
        self.assertEqual(self.search(q, "AR01"), 1)
        self.page.evaluate("bnSearch.filter(true)")
        self.assertTrue(q.is_visible(), "the filter keeps a card whose details match")

    def test_question_moved_into_details_is_quoted_without_the_deleted_words(self):
        """A revision that moves the evidence out of the question into the details: on the first visit after it, the
        change view shows the removed words struck through in the question, and the quote leaves them out."""
        p = self.write(sections(self.DETAIL.replace("Does the ruling extend to U?",
                                                     "Does the ruling extend to U, which has 8 files, all GC01 in p01?")),
                       "q-detail-moved")
        self.open(p)
        p.write_text(page_html(sections(self.DETAIL), "q-detail-moved"))
        self.open(p)
        q = self.card("ds-bs")
        self.assertGreater(q.locator(".q-text .bn-del").count(), 0, "the change view shows the removed words")
        self.assertEqual(self.page.text_content(".anno-answers .anno-open .q"), "Does the ruling extend to U?")
        q.get_by_label("No: they keep Ceilings").check()
        self.assertEqual(self.page.text_content(".anno-answers .quote"), "Does the ruling extend to U?")
        self.assertIn("> Does the ruling extend to U?\n", self.export())


class HighlightMode(Browser):
    """Highlight in the bar: a drag with a pen or a mouse selects whole words and opens the comment box at once; a
    finger still scrolls, and the mode ends with the highlight, as pick mode ends with its pick."""

    BODY = "<p id='a'>Alpha bravo charlie delta echo foxtrot.</p><p id='b'>Golf hotel india.</p>"

    def point(self, needle: str, i: int) -> tuple[float, float]:
        """Middle of character i of needle in the first text node that holds it."""
        return self.page.evaluate("""([needle, i]) => {
            const w = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT); let n;
            while ((n = w.nextNode()) && n.nodeValue.indexOf(needle) === -1) {}
            const k = n.nodeValue.indexOf(needle) + i, r = document.createRange();
            r.setStart(n, k); r.setEnd(n, k + 1);
            const b = r.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2];
        }""", [needle, i])

    def mouse_drag(self, a: tuple[float, float], b: tuple[float, float]) -> None:
        m = self.page.mouse
        m.move(*a)
        m.down()
        m.move((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        m.move(*b)
        m.up()

    def pointer_drag(self, kind: str, a: tuple[float, float], b: tuple[float, float]) -> dict:
        """A drag by a pen or a finger as pointer and touch events; says which events had their default prevented."""
        return self.page.evaluate("""([kind, a, b]) => {
            const out = {}, at = p => document.elementFromPoint(p[0], p[1]);
            const ptr = (type, p) => { const e = new PointerEvent(type, { pointerType: kind, pointerId: 7, isPrimary: true,
                clientX: p[0], clientY: p[1], button: type === 'pointermove' ? -1 : 0, buttons: type === 'pointerup' ? 0 : 1,
                bubbles: true, cancelable: true, composed: true });
              at(p).dispatchEvent(e); out[type] = e.defaultPrevented; };
            const touch = (type, p) => { let e;
              try { const t = new Touch({ identifier: 7, target: at(p), clientX: p[0], clientY: p[1] });
                    e = new TouchEvent(type, { touches: type === 'touchend' ? [] : [t], changedTouches: [t], bubbles: true, cancelable: true }); }
              catch (x) { return; }
              at(p).dispatchEvent(e); out[type] = e.defaultPrevented; };
            ptr('pointerdown', a); touch('touchstart', a);
            const m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
            ptr('pointermove', m); touch('touchmove', m); ptr('pointermove', b);
            ptr('pointerup', b); touch('touchend', b);
            return out;
        }""", [kind, a, b])

    def quote(self) -> str:
        return self.page.locator(".anno-pop .quote").text_content()

    def test_a_mouse_drag_selects_whole_words_and_opens_the_comment_box(self):
        self.open(self.write(sections(self.BODY), "hl-mouse"))
        self.page.evaluate("bn.review.vim(false)")
        self.page.click("#bn-hl")
        self.assertEqual(self.page.get_attribute("#bn-hl", "aria-pressed"), "true")
        self.mouse_drag(self.point("bravo", 2), self.point("delta", 1))
        self.page.wait_for_selector(".anno-pop textarea")
        self.assertEqual(self.quote(), "bravo charlie delta", "both ends widen to the whole word")
        self.assertTrue(self.page.evaluate("document.activeElement === document.querySelector('.anno-pop textarea')"))
        self.page.keyboard.type("note one")
        self.page.keyboard.press("Control+Enter")
        self.assertEqual(self.page.evaluate("bn.review.comments().map(c => [c.quote, c.body])"),
                         [["bravo charlie delta", "note one"]])
        self.assertEqual(self.page.get_attribute("#bn-hl", "aria-pressed"), "false", "one highlight ends the mode")

        self.page.click("#bn-hl")
        self.mouse_drag(self.point("india", 3), self.point("Golf", 1))
        self.page.wait_for_selector(".anno-pop textarea")
        self.assertEqual(self.quote(), "Golf hotel india", "a drag backwards gives the same words in reading order")
        self.page.keyboard.press("Escape")
        self.assertFalse(self.page.locator(".anno-pop").count())
        self.page.click("#bn-hl")
        self.assertEqual(self.page.get_attribute("#bn-hl", "aria-pressed"), "true")
        self.page.keyboard.press("Escape")
        self.assertEqual(self.page.get_attribute("#bn-hl", "aria-pressed"), "false", "Esc with nothing open leaves the mode")
        self.mouse_drag(self.point("echo", 1), self.point("foxtrot", 2))
        self.page.wait_for_timeout(100)
        self.assertFalse(self.page.locator(".anno-pop").count(), "without the mode a drag only selects")

    def test_a_pen_drag_highlights_and_a_finger_drag_scrolls(self):
        self.open(self.write(sections(self.BODY), "hl-pen"))
        self.page.evaluate("bn.review.highlight(true)")
        finger = self.pointer_drag("touch", self.point("Alpha", 1), self.point("charlie", 1))
        self.assertIn("touchstart", finger, "the browser builds touch events")
        self.assertFalse(finger["touchstart"] or finger["touchmove"], "a finger keeps its scroll")
        self.assertFalse(self.page.locator(".anno-pop").count())
        pen = self.pointer_drag("pen", self.point("Alpha", 1), self.point("charlie", 1))
        self.assertTrue(pen["touchstart"] and pen["touchmove"], "a pen's touch does not scroll the page")
        self.page.wait_for_selector(".anno-pop textarea")
        self.assertEqual(self.quote(), "Alpha bravo charlie")

    def test_a_pen_highlight_ends_the_mode_and_the_pen_scrolls_again(self):
        self.open(self.write(sections(self.BODY), "hl-once"))
        a, b = self.point("Alpha", 1), self.point("charlie", 1)
        pressed = "document.getElementById('bn-hl').getAttribute('aria-pressed')"
        for close in ("save", "cancel"):
            with self.subTest(close=close):
                self.page.click("#bn-hl")
                self.assertEqual(self.page.evaluate(pressed), "true")
                self.pointer_drag("pen", a, b)
                self.page.wait_for_selector(".anno-pop textarea")
                self.assertEqual(self.quote(), "Alpha bravo charlie")
                self.assertEqual(self.page.evaluate(pressed), "false", "off as soon as the comment box opens, as with Pick")
                if close == "save":
                    self.page.fill(".anno-pop textarea", "note")
                    self.page.get_by_role("button", name="Save", exact=True).click()
                else:
                    self.page.get_by_role("button", name="Cancel", exact=True).click()
                self.assertEqual(self.page.evaluate(pressed), "false")
                pen = self.pointer_drag("pen", a, b)
                self.assertFalse(any(pen.values()), "the browser gets every event of the next pen drag, so it scrolls")
                self.assertFalse(self.page.locator(".anno-pop").count(), "and it starts no comment")
        self.assertEqual(self.page.evaluate("bn.review.comments().map(c => c.quote)"), ["Alpha bravo charlie"])

    def test_a_pen_drag_that_highlights_nothing_leaves_the_mode_on(self):
        self.open(self.write(sections(self.BODY + "<p id='c'>\u00a7</p>"), "hl-nothing"))
        self.page.click("#bn-hl")
        x, y = self.point("\u00a7", 0)
        self.pointer_drag("pen", (x - 2, y - 4), (x - 2, y + 4))
        self.assertFalse(self.page.locator(".anno-pop").count(), "no text between the two ends")
        self.assertTrue(self.page.evaluate("bn.review.highlighting()"), "a drag that selects nothing")
        self.pointer_drag("pen", self.point("echo", 1), self.point("echo", 1))
        self.assertTrue(self.page.evaluate("bn.review.highlighting()"), "a tap")
        self.page.evaluate("""([a, b]) => { const ptr = (type, p) => document.getElementById('a').dispatchEvent(
            new PointerEvent(type, { pointerType: 'pen', pointerId: 7, isPrimary: true, button: type === 'pointermove' ? -1 : 0,
              buttons: 1, clientX: p[0], clientY: p[1], bubbles: true, cancelable: true }));
          ptr('pointerdown', a); ptr('pointermove', b); ptr('pointercancel', b); }""",
                           [self.point("Alpha", 1), self.point("charlie", 1)])
        self.assertFalse(self.page.locator(".anno-pop").count())
        self.assertTrue(self.page.evaluate("bn.review.highlighting()"), "a drag the system cancelled")
        self.pointer_drag("pen", self.point("Alpha", 1), self.point("charlie", 1))
        self.page.wait_for_selector(".anno-pop textarea")
        self.assertEqual(self.quote(), "Alpha bravo charlie", "the mode still highlights")

    def test_a_tap_opens_a_comment_instead_of_starting_one(self):
        self.open(self.write(sections(self.BODY), "hl-tap"))
        self.page.evaluate("""() => { const t = document.getElementById('a').firstChild, r = document.createRange();
          r.setStart(t, 6); r.setEnd(t, 11); bn.review.addForRange(r, 'kept'); bn.review.vim(false); }""")
        self.page.evaluate("bn.review.highlight(true)")
        p = self.point("bravo", 2)
        self.pointer_drag("pen", p, p)
        self.page.wait_for_selector(".anno-pop textarea")
        self.assertEqual(self.page.input_value(".anno-pop textarea"), "kept", "a tap on a highlight opens its comment")
        self.page.keyboard.press("Escape")
        p = self.point("echo", 1)
        self.pointer_drag("pen", p, p)
        self.page.wait_for_timeout(100)
        self.assertFalse(self.page.locator(".anno-pop").count(), "a tap on plain text starts nothing")

    def test_a_drag_inside_a_link_or_a_highlight_keeps_the_new_box(self):
        body = self.BODY + "<p><a id='l' href='#zz'>kilo lima mike november</a></p>"
        self.open(self.write(sections(body), "hl-inside"))
        self.page.evaluate("""() => { const t = document.getElementById('a').firstChild, r = document.createRange();
          r.setStart(t, 6); r.setEnd(t, 25); bn.review.addForRange(r, 'kept'); bn.review.vim(false); }""")
        self.page.evaluate("bn.review.highlight(true)")
        self.mouse_drag(self.point("lima", 1), self.point("mike", 2))
        self.page.wait_for_selector(".anno-pop textarea")
        self.page.wait_for_timeout(100)
        self.assertEqual(self.page.evaluate("location.hash"), "", "the drag's click does not follow the link")
        self.assertEqual(self.quote(), "lima mike")
        self.page.keyboard.press("Escape")
        self.page.evaluate("bn.review.highlight(true)")
        self.mouse_drag(self.point("charlie", 1), self.point("delta", 2))
        self.page.wait_for_timeout(100)
        self.assertEqual(self.quote(), "charlie delta", "the drag's click does not open the highlight under it")
        self.assertEqual(self.page.input_value(".anno-pop textarea"), "")
        self.page.keyboard.press("Escape")
        self.page.evaluate("bn.review.highlight(true)")
        p = self.point("kilo", 1)
        self.pointer_drag("pen", p, p)
        self.assertEqual(self.page.evaluate("location.hash"), "#zz", "a pen's tap follows the link")

    def test_a_finger_still_selects_and_esc_closes_the_outline_first(self):
        self.open(self.write(sections(self.BODY), "hl-finger"))
        self.page.evaluate("bn.review.highlight(true)")
        sel = "getComputedStyle(document.getElementById('a')).userSelect"
        self.assertNotEqual(self.page.evaluate(sel), "none", "a finger's long press can still select")
        self.page.mouse.move(*self.point("Alpha", 1))
        self.page.mouse.down()
        self.assertEqual(self.page.evaluate(sel), "none", "no selection of the browser's own during a drag")
        self.page.mouse.up()
        self.assertNotEqual(self.page.evaluate(sel), "none")
        self.page.set_viewport_size({"width": 700, "height": 800})  # the outline is a panel below 1100 px
        self.page.evaluate("bn.commands.find(c => c.id === 'toc').run()")
        self.assertTrue(self.page.evaluate("document.body.classList.contains('bn-toc-open')"))
        self.page.keyboard.press("Escape")
        self.assertFalse(self.page.evaluate("document.body.classList.contains('bn-toc-open')"))
        self.assertTrue(self.page.evaluate("bn.review.highlighting()"), "Esc closes the outline, not the mode")
        self.page.keyboard.press("Escape")
        self.assertFalse(self.page.evaluate("bn.review.highlighting()"))

    def test_highlight_and_pick_exclude_each_other(self):
        self.open(self.write(sections(self.BODY), "hl-pick"))
        self.page.click("#bn-hl")
        self.page.click("#bn-pick")
        self.assertTrue(self.page.evaluate("bn.review.picking()"))
        self.assertFalse(self.page.evaluate("bn.review.highlighting()"))
        self.page.click("#bn-hl")
        self.assertFalse(self.page.evaluate("bn.review.picking()"))
        self.assertTrue(self.page.evaluate("bn.review.highlighting()"))

    def test_the_panel_button_shows_the_answered_count_alone(self):
        self.open(self.write(sections(self.BODY), "hl-bar-plain"))
        btn = self.page.locator("#bn-comments")
        self.assertEqual(btn.inner_text().strip(), "", "no comment count in the bar")
        self.assertTrue(btn.locator("svg.i").first.is_visible(), "the comment symbol opens the panel on a page without questions")
        self.open(self.write(sections(self.BODY + QuestionCards.SINGLE), "hl-bar-q"))
        btn = self.page.locator("#bn-comments")
        self.assertEqual(btn.inner_text().strip(), "0/1")
        self.assertEqual(btn.locator("svg.i:visible").count(), 1, "the question symbol alone")


class FullStorage(Browser):
    """A write the browser's storage refuses (quota, or storage blocked) shows a notice while what is typed is unsaved."""

    BODY = "<div class='question' data-id='why' data-type='text'><p class='q-text'>Why?</p></div>"
    FULL = """() => { window.storageSet = Storage.prototype.setItem;
        Storage.prototype.setItem = () => { throw new DOMException('full', 'QuotaExceededError'); }; }"""

    def notice(self):
        return self.page.get_by_role("alert").filter(has_text="cannot save")

    def test_a_refused_write_shows_a_notice_until_the_text_is_saved(self):
        self.open(self.write(sections(self.BODY), "full"))
        self.assertEqual(self.notice().count(), 0)
        self.page.evaluate(self.FULL)
        box = self.page.locator(".q-input")
        box.fill("Because")
        self.assertTrue(self.notice().is_visible())
        self.page.evaluate("bn.review.openNotes()")
        self.page.evaluate("bn.review.setNotes('A note')")
        self.page.evaluate("bn.review.notesBox().focus()")
        self.page.keyboard.press("Control+Enter")
        self.assertFalse(self.page.get_by_text("Notes saved.").is_visible(), "no message claims the notes are saved")
        self.assertTrue(self.notice().is_visible(), "nor does one cover the notice")
        self.page.evaluate("() => { Storage.prototype.setItem = window.storageSet; }")
        box.fill("Because it is")
        self.assertTrue(self.notice().is_visible(), "the notes are still unsaved")
        self.page.evaluate("bn.review.setNotes('A note.')")
        self.assertEqual(self.notice().count(), 0, "everything is saved again")

    def test_a_refused_write_of_a_setting_shows_no_notice(self):
        """The Vim switch is not something typed: a write of it that failed neither shows the notice nor keeps it up
        once the answer is saved."""
        self.open(self.write(sections(self.BODY), "full-setting"))
        self.page.evaluate(self.FULL)
        self.page.evaluate("bn.review.vim(!bn.review.vim())")
        self.assertEqual(self.notice().count(), 0, "nothing typed is unsaved")
        box = self.page.locator(".q-input")
        box.fill("Because")
        self.assertTrue(self.notice().is_visible())
        self.page.evaluate("() => { Storage.prototype.setItem = window.storageSet; }")
        box.fill("Because it is")
        self.assertEqual(self.notice().count(), 0, "the answer is saved, the setting alone is not")

    def test_a_browser_that_blocks_storage_says_so_when_the_page_opens(self):
        self.page.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked'); } })")
        self.open(self.write(sections(self.BODY), "blocked"))
        self.assertTrue(self.notice().is_visible())


class PageStorage(Browser):
    def test_the_oldest_page_loses_its_folds_with_its_baseline(self):
        """40 pages keep their baseline and their folds; opening one more drops both of the page opened longest ago."""
        self.page.add_init_script("""if (!localStorage.getItem('bn-read-lru')) {
            const lru = {};
            for (let i = 1; i <= 40; i++) {
                lru['page-' + i] = i;
                localStorage.setItem('bn-read:page-' + i, '{}');
                localStorage.setItem('bn-fold:page-' + i, '{"ids": ["x"]}');
            }
            localStorage.setItem('bn-read-lru', JSON.stringify(lru)); }""")
        self.open(self.write(sections(""), "one-more"))
        kept = self.page.evaluate("Object.keys(localStorage)")
        for kind in ("bn-read:", "bn-fold:"):
            self.assertNotIn(kind + "page-1", kept)
            self.assertIn(kind + "page-2", kept)


class ItemState(Browser):
    """An element with data-item-id gets Read (folds it to its title line) and Archive (hides it, with Undo); the state
    is kept under the item id, so it survives a revision of the page."""

    ITEM = ("<section class='entry' data-item-id='{id}'><h3>{title}</h3><p>Body of {title}.</p>"
            "<p class='src'>Source {title}</p></section>")

    def items(self, *ids: str) -> str:
        return "".join(self.ITEM.format(id=i, title=f"Item {i}") for i in ids)

    def item(self, iid: str):
        return self.page.locator(f"main [data-item-id='{iid}']")

    def state(self) -> dict:
        return self.page.evaluate("bn.items.state()")

    def test_read_folds_to_the_title_and_survives_a_revision(self):
        p = self.write(sections(self.items("a", "b")), "items-read")
        self.open(p)
        a = self.item("a")
        self.assertTrue(a.get_by_text("Body of Item a.").is_visible())
        a.get_by_role("button", name="Mark as read").click()
        self.assertFalse(a.get_by_text("Body of Item a.").is_visible(), "read folds the item")
        self.assertTrue(a.get_by_role("heading", name="Item a").is_visible(), "its title line stays")
        self.assertTrue(self.item("b").get_by_text("Body of Item b.").is_visible())
        self.assertEqual(self.state(), {"a": "read"})
        # the agent rewrites the page with a new item on top: the read item stays folded
        p.write_text(page_html(sections(self.items("c", "a", "b")), "items-read"))
        self.open(p)
        self.assertFalse(self.item("a").get_by_text("Body of Item a.").is_visible())
        self.assertTrue(self.item("c").get_by_text("Body of Item c.").is_visible())
        self.item("a").get_by_role("button", name="Mark as unread").click()
        self.assertTrue(self.item("a").get_by_text("Body of Item a.").is_visible())
        self.assertEqual(self.state(), {})

    def test_archive_hides_the_item_with_undo_and_a_way_back(self):
        p = self.write(sections(self.items("a", "b")), "items-archive")
        self.open(p)
        self.item("b").get_by_role("button", name="Archive").click()
        self.assertFalse(self.item("b").is_visible())
        self.assertEqual(self.state(), {"b": "archived"})
        self.page.locator(".bn-toast").get_by_role("button", name="Undo").click()
        self.assertTrue(self.item("b").is_visible())
        self.assertEqual(self.state(), {})
        self.item("b").get_by_role("button", name="Archive").click()
        self.open(p)
        self.assertFalse(self.item("b").is_visible(), "archived stays hidden after a reload")
        shown = self.page.get_by_role("button", name="Show 1 archived item")
        shown.click()
        self.assertTrue(self.item("b").is_visible())
        self.item("b").get_by_role("button", name="Unarchive").click()
        self.assertEqual(self.state(), {})
        self.open(p)
        self.assertTrue(self.item("b").is_visible(), "unarchived stays visible after a reload")
        self.assertEqual(self.page.get_by_role("button", name="Show 1 archived item").count(), 0)

    def cursor_in(self, text: str) -> bool:
        """Whether the page cursor sits in a text node holding the text."""
        return text in self.page.evaluate("bnCursor.range().startContainer.nodeValue")

    def test_mark_as_read_by_key_folds_the_item_under_the_cursor(self):
        """Space m r and the palette's Mark as read do what the item's Read button does, on the item the cursor is in,
        also while the page has change marks, which they leave alone."""
        p = self.write(sections("<p id='lede'>Lede.</p>" + self.items("a", "b")), "items-key")
        self.open(p)
        p.write_text(page_html(sections("<p id='lede'>Lede, revised.</p>" + self.items("a", "b")), "items-key"))
        self.open(p)
        self.page.evaluate("bn.review.vim(true)")
        changes = self.page.evaluate("bnChanges.state().stops")
        self.assertTrue(changes, "the page has changes since the last read")
        kb = self.page.keyboard
        self.item("a").get_by_text("Body of Item a.").click()
        for k in (" ", "m", "r"):
            kb.press(k)
        self.assertEqual(self.state(), {"a": "read"})
        self.assertFalse(self.item("a").get_by_text("Body of Item a.").is_visible())
        self.assertTrue(self.cursor_in("Item a"), "the cursor goes to the title line, not into the folded text")
        for k in (" ", "m", "r"):
            kb.press(k)
        self.assertEqual(self.state(), {}, "the same keys open it again, as the button does")
        self.item("b").get_by_text("Body of Item b.").click()
        kb.press("Control+k")
        kb.type("mark as read")
        kb.press("Enter")
        self.assertEqual(self.state(), {"b": "read"})
        self.assertEqual(self.page.evaluate("bnChanges.state().stops"), changes, "the change marks stay")

    def test_mark_as_read_outside_an_item_never_clears_the_change_marks(self):
        """On a page with items the change view's own command carries a name of its own, and no key."""
        p = self.write(sections("<p id='lede'>Lede.</p>" + self.items("a")), "items-key-out")
        self.open(p)
        p.write_text(page_html(sections("<p id='lede'>Lede, revised.</p>" + self.items("a")), "items-key-out"))
        self.open(p)
        self.page.evaluate("bn.review.vim(true)")
        changes = self.page.evaluate("bnChanges.state().stops")
        self.page.click("#lede")
        for k in (" ", "m", "r", "Escape"):
            self.page.keyboard.press(k)
        self.assertEqual(self.state(), {})
        self.assertEqual(self.page.evaluate("bnChanges.state().stops"), changes)
        self.page.click("#bn-more")
        self.page.get_by_role("menuitem", name="Mark changes as read").click()
        self.assertEqual(self.page.evaluate("bnChanges.state().stops"), [])

    def test_item_buttons_leave_the_revision_and_comments_alone(self):
        p = self.write(sections(self.items("a")), "items-rev")
        self.open(p)
        rev = self.page.evaluate("bn.review.rev()")
        self.item("a").get_by_role("button", name="Mark as read").click()
        self.open(p)
        self.assertEqual(self.page.evaluate("bn.review.rev()"), rev)
        self.assertEqual(self.page.evaluate("bn.review.counts()"), {"answers": 0, "comments": 0, "notes": 0})


class Commands(Browser):
    """bn.commands lists every page command; its keys run them and the ? dialog is built from it."""

    def revised(self, doc_id: str) -> Path:
        """A page read once, then revised with two changed paragraphs, so the change view has two stops."""
        p = self.write(sections("<p>Alpha one.</p><p>Beta two.</p>"), doc_id)
        self.open(p)
        p.write_text(page_html(sections("<p>Alpha one changed.</p><p>Beta two changed.</p>"), doc_id))
        self.open(p)
        return p

    def test_shortcut_dialog_lists_each_command_with_its_keys(self):
        self.revised("commands-dialog")
        self.page.evaluate("bn.review.vim(false)")  # with Vim keys n, c, ? and d are Vim's; Space and the key run these
        self.page.keyboard.press("?")
        rows = self.page.evaluate("""() => [...document.querySelectorAll('.bn-keys dt')].map(dt =>
          [dt.textContent.replace(/\\s+/g, ' ').trim(), dt.nextElementSibling.textContent.trim()])""")
        keys = dict(rows)
        # the rows of the hand-written dialog before the command list (git show ec8ce0f^:template/report.js), in order
        self.assertEqual([k for k, _ in rows],
                         ["n", "c", "/", "?", "Cmd Shift M", "Cmd Shift E", "Cmd Shift X", "Cmd Enter", "Ctrl S",
                          "Alt click", "] [", "d", "Esc"], "the dialog keeps its rows and their order")
        self.assertEqual(keys["] ["], "Next or previous change since your last read")
        self.assertEqual(keys["Cmd Enter"], "Save a comment, or leave the general notes or an answer box")
        self.assertEqual(keys["Ctrl S"], "Save a comment")
        self.assertEqual(keys["Alt click"], "On a section chevron: collapse or expand every section at that level")
        self.assertIn("Export", keys["Cmd Shift X"])
        listed = self.page.evaluate("""() => bn.commands.filter(c => c.keys.length).map(c =>
          c.keys.map(k => k.replace(/Mod/g, 'Cmd').replace(/\\+/g, ' ')).join(' or '))""")
        self.assertEqual(listed, ["n", "c", "/", "?", "Cmd Shift M", "Cmd Shift E", "Cmd Shift X",
                                  "Cmd Enter or Ctrl S", "]", "[", "d", "Esc"], "bn.commands is in the dialog's order")
        self.page.keyboard.press("?")
        self.assertIsNone(self.page.evaluate("bn.review.dialog()"), "? closes the dialog again")

    def test_a_command_without_a_key_runs_from_the_list(self):
        self.revised("commands-run")
        cmds = self.page.evaluate("bn.commands.map(c => [c.id, c.keys.length])")
        keyless = [i for i, n in cmds if n == 0]
        for i in ["toc", "top", "search.filter", "changes.read", "send", "send.again", "clear", "theme", "vim",
                  "download", "restore"]:
            self.assertIn(i, keyless)
        self.assertEqual(self.page.locator("main .bn-chg-mod").count(), 2)
        self.page.evaluate("bn.commands.find(c => c.id === 'changes.read').run()")
        self.assertEqual(self.page.locator("main .bn-chg-mod").count(), 0, "mark as read removes the change marks")
        self.assertTrue(self.page.locator("#bn-chg").is_hidden())
        self.assertFalse(self.page.evaluate("bn.commands.find(c => c.id === 'changes.read').when()"))
        self.page.set_viewport_size({"width": 700, "height": 800})
        self.assertFalse(self.page.locator("#bn-toc").is_visible())
        self.page.evaluate("bn.commands.find(c => c.id === 'toc').run()")
        self.assertTrue(self.page.locator("#bn-toc").is_visible(), "contents opens the outline")

    def test_keys_run_their_commands_but_not_while_typing(self):
        self.revised("commands-keys")
        self.page.evaluate("bn.review.vim(false)")
        kb = self.page.keyboard
        kb.press("]")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), 0)
        kb.press("[")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), 1)
        kb.press("d")
        self.assertFalse(self.page.evaluate("bnChanges.state().on"))
        kb.press("c")
        self.assertTrue(self.page.evaluate("bn.review.isOpen()"))
        kb.press("c")
        self.assertFalse(self.page.evaluate("bn.review.isOpen()"))
        kb.press("n")
        self.assertTrue(self.page.evaluate("document.activeElement.id === 'bn-notes'"))
        kb.type("c d ]n?/")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "c d ]n?/", "keys typed in a box stay text")
        self.assertTrue(self.page.get_by_role("dialog", name="General notes").is_visible(), "n opens the notes dialog")
        self.assertFalse(self.page.evaluate("bn.review.isOpen()"), "and leaves the panel closed")
        self.assertFalse(self.page.evaluate("bnChanges.state().on"))
        kb.press("Control+Shift+E")
        self.assertFalse(self.page.evaluate("bn.review.picking()"), "Cmd+Shift+E does nothing from the notes dialog")
        self.assertTrue(self.page.get_by_role("dialog", name="General notes").is_visible())
        kb.press("Escape")
        self.assertIsNone(self.page.evaluate("bn.review.dialog()"))
        self.page.focus("#bn-q")
        kb.press("Control+Shift+E")
        self.assertTrue(self.page.evaluate("bn.review.picking()"), "Cmd+Shift+E works from a text box too")
        self.page.evaluate("document.activeElement.blur()")
        kb.press("Escape")
        self.assertFalse(self.page.evaluate("bn.review.picking()"))
        kb.press("/")
        self.assertTrue(self.page.evaluate("document.activeElement.id === 'bn-q'"))

    def cmd(self, i: str, call: str = "run") -> object:
        return self.page.evaluate(f"bn.commands.find(c => c.id === '{i}').{call}()")

    def key(self, key: str, composing: bool = False) -> None:
        self.page.evaluate("([key, composing]) => document.body.dispatchEvent(new KeyboardEvent('keydown', "
                           "{key, isComposing: composing, bubbles: true, cancelable: true}))", [key, composing])

    def test_slash_searches_while_an_ime_composes_as_before(self):
        self.open(self.write(sections("<p>Alpha one.</p>"), "commands-ime"))
        self.key("n", composing=True)
        self.assertFalse(self.page.evaluate("bn.review.isOpen()"), "a composing n stays ignored")
        self.key("/", composing=True)
        self.assertTrue(self.page.evaluate("document.activeElement.id === 'bn-q'"), "a composing / still searches")

    def test_availability_follows_the_controls(self):
        self.revised("commands-when")
        self.assertFalse(self.cmd("toc", "when"), "the outline is always shown on a wide screen, no Contents button")
        self.assertTrue(self.cmd("changes.read", "when"))
        self.assertFalse(self.cmd("search.filter", "when"), "no filter button before a search")
        self.assertFalse(self.cmd("search.next", "when"))
        self.page.keyboard.press("/")
        self.page.keyboard.type("Alpha")
        self.page.wait_for_function("document.querySelector('#bn-filter').getClientRects().length > 0")
        self.assertTrue(self.cmd("search.filter", "when"))
        self.assertTrue(self.cmd("search.next", "when"))
        self.page.keyboard.press("Escape")
        self.page.set_viewport_size({"width": 500, "height": 800})
        self.assertTrue(self.cmd("toc", "when"))
        self.assertTrue(self.cmd("changes.read", "when"), "a phone screen keeps Mark as read, in the More menu")

    def test_close_and_save_take_the_path_of_esc_and_cmd_enter(self):
        self.open(self.write(sections("<p>Alpha one.</p>"), "commands-close"))
        kb = self.page.keyboard
        kb.press("/")
        kb.type("Alpha")
        self.cmd("close")
        self.assertEqual(self.page.input_value("#bn-q"), "", "close clears the search")
        self.assertNotEqual(self.page.evaluate("document.activeElement.id"), "bn-q", "close leaves the search")
        kb.press(" ")
        kb.press("c")
        kb.press("Control+Shift+E")
        self.cmd("close")
        self.assertFalse(self.page.evaluate("bn.review.picking()"))
        self.assertTrue(self.page.evaluate("bn.review.isOpen()"), "in pick mode close leaves only pick mode")
        self.page.evaluate("""() => { const t = document.querySelector('main p').firstChild, r = document.createRange();
          r.setStart(t, 0); r.setEnd(t, 5); getSelection().removeAllRanges(); getSelection().addRange(r); }""")
        kb.press("Control+Shift+M")
        self.page.wait_for_selector(".anno-pop textarea")
        kb.type("draft")
        self.assertEqual(self.page.input_value(".anno-pop textarea"), "draft")
        self.cmd("close")
        self.cmd("close")
        self.assertEqual(self.page.input_value(".anno-pop textarea"), "draft", "a changed Vim draft survives close")
        self.assertTrue(self.cmd("comment.save", "when"))
        self.cmd("comment.save")
        self.assertEqual(self.page.locator(".anno-pop").count(), 0)
        self.assertEqual(self.page.evaluate("bn.review.counts().comments"), 1)
        self.assertFalse(self.cmd("comment.save", "when"), "nothing to save outside a box")
        kb.press(" ")
        kb.press("n")
        self.assertTrue(self.cmd("comment.save", "when"), "Cmd+Enter leaves the general notes")
        self.cmd("comment.save")
        self.assertNotEqual(self.page.evaluate("document.activeElement.id"), "bn-notes")

    def send_page(self, doc_id: str, answer) -> None:
        """A page that can send to an agent session through http://tidemark.test/api/, whose requests go to answer."""
        send = (TEMPLATE_DIR / "agent-send.js").as_uri()
        p = self.dir / f"{doc_id}.html"
        p.write_text(f'<!DOCTYPE html><html lang="en" data-doc-id="{doc_id}"><head><meta charset="utf-8">'
                     f'<title>T</title><script src="{send}"></script>'
                     "<script>AgentSend.page({api: 'http://tidemark.test/api/', page: 'p1', new: true})</script>"
                     f'{HEAD}</head><body><main><h1>T</h1><p>Alpha one.</p></main></body></html>')
        self.page.route("http://tidemark.test/api/**", answer)
        self.open(p)

    def test_send_commands_follow_the_send_buttons(self):
        posts, held = [], []
        self.send_page("commands-send", lambda route: (posts.append(route.request.post_data), held.append(route)))
        self.page.evaluate("bn.review.setNotes('a note')")
        self.assertTrue(self.cmd("send", "when"))
        self.assertFalse(self.cmd("send.again", "when"), "Start a new agent is hidden on an idle page")
        self.cmd("send.again")
        self.page.wait_for_timeout(200)
        self.assertEqual(posts, [], "a hidden Start a new agent posts nothing")
        self.cmd("send")
        self.page.wait_for_function("document.querySelector('#bn-send').disabled")
        self.assertEqual(len(posts), 1)
        self.assertFalse(self.cmd("send", "when"), "no send while the Send button is disabled")
        self.assertFalse(self.cmd("send.again", "when"))


    def test_start_a_new_agent_needs_a_shown_start_button(self):
        posts = []

        def answer(route):
            posts.append(route.request.post_data)
            # a send waiting for a pi that is away offers Start a new agent on its line
            route.fulfill(status=200, content_type="application/json", body='{"route": "pending", "state": "pending", "harness": "pi", "host": "mac", "where": ""}')
        self.send_page("commands-again", answer)
        self.page.evaluate("bn.review.setNotes('a note')")
        self.cmd("send")
        self.page.wait_for_selector(".bn-send-st .anno-btn:text-is('Start a new agent')", state="visible")
        self.assertTrue(self.cmd("send.again", "when"), "the status line offers Start a new agent")
        self.page.click(".bn-send-st .x")
        self.assertFalse(self.cmd("send.again", "when"), "the line is hidden and the panel closed: no Start button")
        self.cmd("send.again")
        self.page.wait_for_timeout(200)
        self.assertEqual(len([p for p in posts if p]), 1, "a hidden Start a new agent posts nothing")
        self.page.keyboard.press(" ")
        self.page.keyboard.press("c")
        self.assertFalse(self.cmd("send.again", "when"), "the open panel has no Start button of its own")

    def test_the_send_line_and_a_toast_stack_without_covering_each_other(self):
        self.send_page("commands-stack", lambda route: route.fulfill(
            status=200, content_type="application/json", body='{"route": "pending", "state": "pending", "harness": "pi", "host": "mac", "where": ""}'))
        self.page.evaluate("bn.review.setNotes('a note')")
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        self.cmd("send")
        self.page.wait_for_selector(".bn-send-st .anno-btn:text-is('Start a new agent')", state="visible")
        for panel in (False, True):
            self.page.evaluate(f"bn.review.open({'true' if panel else 'false'})")
            self.page.wait_for_timeout(300)
            self.cmd("export")
            self.page.wait_for_selector(".bn-toast:not(.bn-item-toast)", state="visible")
            s = self.page.locator(".bn-send-st").bounding_box()
            t = self.page.locator(".bn-toast:not(.bn-item-toast)").bounding_box()
            self.assertTrue(s["y"] + s["height"] <= t["y"] or t["y"] + t["height"] <= s["y"],
                            f"panel open: {panel}; send line {s}, toast {t}")

    def test_no_live_session_asks_no_copies_and_yes_starts_a_new_agent(self):
        posts = []

        def answer(route):
            if route.request.method != "POST":  # the polls of a send not final
                return route.fulfill(status=200, content_type="application/json", body='{"sends": []}')
            if route.request.url.endswith("/sent"):  # No's copy lists the page as sent
                return route.fulfill(status=200, content_type="application/json", body='{"status": "sent"}')
            body = json.loads(route.request.post_data)
            posts.append(body)
            reply = {"route": "new", "state": "claimed", "harness": "amp", "where": "new agent"} if body.get("new") \
                else {"route": "confirm", "state": None}
            route.fulfill(status=200, content_type="application/json", body=json.dumps(reply))
        self.send_page("send-confirm", answer)
        self.page.evaluate("bn.review.setNotes('a note')")
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        dlg = ".bn-modal [role=alertdialog]"
        for width, close in ((1200, "Escape"), (390, "Enter")):  # desktop and phone; Esc and the default button say no
            self.page.set_viewport_size({"width": width, "height": 800})
            self.page.evaluate("window.copied = null")
            self.cmd("send")
            self.page.wait_for_selector(dlg, state="visible")
            self.assertEqual(self.page.text_content(dlg + " h2"), "No live session holds this page")
            self.assertEqual(self.page.evaluate("document.activeElement.textContent"), "No, copy the export",
                             "No is the default button")
            box = self.page.locator(dlg).bounding_box()
            self.assertTrue(0 <= box["x"] and box["x"] + box["width"] <= width, f"the dialog fits {width} px: {box}")
            self.page.keyboard.press(close)
            self.page.wait_for_selector(".bn-modal", state="detached")
            self.page.wait_for_function("window.copied")
            self.assertIn("a note", self.page.evaluate("window.copied"))
            self.assertEqual(self.page.text_content(".bn-send-st .txt"), "Export copied: paste it into your session")
            self.assertTrue(all(not p.get("new") for p in posts), "No starts nothing")
        self.page.set_viewport_size({"width": 1200, "height": 800})
        self.page.evaluate("window.copied = null")
        self.cmd("send")
        self.page.click(dlg + " button:has-text('Start a new one')")
        self.page.wait_for_function("document.querySelector('.bn-send-st .txt').textContent === 'Starting a new agent'")
        self.assertEqual(len(posts), 4)
        self.assertEqual(posts[-1]["new"], True)
        self.assertIn("a note", posts[-1]["markdown"])
        self.assertIsNone(self.page.evaluate("window.copied"), "Yes copies nothing")

    def test_an_export_that_went_out_lists_the_page_as_sent(self):
        marks, sends = [], []

        def answer(route):
            url, method = route.request.url, route.request.method
            if url.endswith("/api/items/p1/sent") and method == "POST":
                marks.append(url)
                return route.fulfill(status=200, content_type="application/json", body='{"status": "sent"}')
            if method == "POST":  # POST /api/send
                sends.append(route.request.post_data)
                return route.fulfill(status=200, content_type="application/json", body='{"route": "confirm", "state": null}')
            route.fulfill(status=200, content_type="application/json", body='{"sends": []}')
        self.send_page("export-marks-sent", answer)
        self.page.evaluate("""window.events = 0; addEventListener('tidemark:item', () => window.events++);
            navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }""")
        self.cmd("export")
        self.page.wait_for_timeout(300)
        self.assertEqual(marks, [], "nothing to export marks nothing")
        self.page.evaluate("bn.review.setNotes('a note')")
        self.cmd("export")  # Export Markdown
        self.page.wait_for_function("window.events === 1")
        self.assertEqual(len(marks), 1)
        with self.page.expect_download():
            self.cmd("download")  # Download Markdown
        self.page.wait_for_function("window.events === 2")
        self.assertEqual(len(marks), 2)
        self.cmd("send")  # no live session holds the page: No copies the export
        self.page.wait_for_selector(".bn-modal [role=alertdialog]", state="visible")
        self.page.keyboard.press("Escape")
        self.page.wait_for_function("window.events === 3")
        self.assertEqual((len(marks), len(sends)), (3, 1), "the confirm itself marks nothing, the copy does")
        self.page.evaluate("""Object.defineProperty(navigator, 'clipboard', {configurable: true, value:
            {writeText: () => Promise.reject(new DOMException('denied', 'NotAllowedError'))}});
            document.execCommand = () => false""")
        self.cmd("send")
        self.page.wait_for_selector(".bn-modal [role=alertdialog]", state="visible")
        self.page.keyboard.press("Escape")
        self.page.wait_for_function(
            "document.querySelector('.bn-send-st .txt').textContent === 'Copy blocked: use Download .md'")
        self.page.wait_for_timeout(300)
        self.assertEqual(len(marks), 3, "a blocked copy marks nothing")

    def test_a_delivered_send_leaves_the_mark_to_the_server(self):
        marks = []

        def answer(route):
            if route.request.url.endswith("/sent"):
                marks.append(route.request.url)
            route.fulfill(status=200, content_type="application/json",
                          body='{"route": "live", "state": "started", "harness": "pi", "host": "mac", "where": ""}')
        self.send_page("send-delivered", answer)
        self.page.evaluate("window.events = 0; addEventListener('tidemark:item', () => window.events++)")
        self.page.evaluate("bn.review.setNotes('a note')")
        self.cmd("send")
        self.page.wait_for_function("document.querySelector('.bn-send-st .txt').textContent === 'Sent'")
        self.page.wait_for_function("window.events === 1")  # the server marked it when the delivery started
        self.assertEqual(marks, [], "the server stamps a delivery with its start, the page posts no mark of its own")

    def test_a_live_send_that_starts_later_tells_the_app_once(self):
        polls, summary = [], {"route": "live", "harness": "pi", "host": "mac", "where": ""}

        def answer(route):
            if route.request.method == "POST":  # the pi's queue has it, not started yet
                summary["id"] = json.loads(route.request.post_data)["id"]
                return route.fulfill(status=200, content_type="application/json",
                                     body=json.dumps({**summary, "state": "pending"}))
            polls.append(route.request.url)
            state = "claimed" if len(polls) == 1 else "started"
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"sends": [{**summary, "state": state}]}))
        self.send_page("send-live-later", answer)
        self.page.evaluate("window.events = 0; addEventListener('tidemark:item', () => window.events++)")
        self.page.evaluate("bn.review.setNotes('a note')")
        self.cmd("send")
        self.page.wait_for_function("window.events === 1", timeout=15000)  # the delivery started on a later poll
        self.page.wait_for_timeout(500)
        self.assertEqual(self.page.evaluate("window.events"), 1, "the start tells the app once")

    def test_no_with_a_blocked_clipboard_says_so_and_marks_nothing_sent(self):
        self.send_page("send-confirm-blocked", lambda route: route.fulfill(
            status=200, content_type="application/json", body='{"route": "confirm", "state": null}'))
        self.page.evaluate("bn.review.setNotes('a note')")
        self.page.evaluate("document.execCommand = () => false")  # the textarea fallback fails too
        sent = """Object.keys(localStorage).filter(k => k.endsWith(':round'))
                  .some(k => (JSON.parse(localStorage.getItem(k)) || {}).sent)"""
        dlg = ".bn-modal [role=alertdialog]"
        blocks = ("delete navigator.clipboard; delete Navigator.prototype.clipboard",  # no Clipboard API
                  "Object.defineProperty(navigator, 'clipboard', {configurable: true, value: "
                  "{writeText: () => Promise.reject(new DOMException('denied', 'NotAllowedError'))}})")
        for width in (1200, 390):  # desktop and phone
            for block in blocks:
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.evaluate(block)
                self.cmd("send")
                self.page.wait_for_selector(dlg, state="visible")
                self.page.mouse.click(3, 3)  # No by a click on the backdrop
                self.page.wait_for_selector(".bn-modal", state="detached")
                self.page.wait_for_function(
                    "document.querySelector('.bn-send-st .txt').textContent === 'Copy blocked: use Download .md'")
                self.assertFalse(self.page.evaluate(sent), f"{width} px, {block[:30]}: a failed copy marks nothing sent")
        self.page.evaluate("""Object.defineProperty(navigator, 'clipboard', {configurable: true, value:
                              {writeText: t => { window.copied = t; return Promise.resolve(); }}})""")
        self.cmd("send")
        self.page.wait_for_selector(dlg, state="visible")
        self.page.mouse.click(3, 3)
        self.page.wait_for_function("window.copied")
        self.assertTrue(self.page.evaluate(sent), "a copy that went through marks the review sent")

    def test_after_a_blocked_copy_copy_on_the_line_copies_the_export(self):
        self.send_page("send-confirm-copy", lambda route: route.fulfill(
            status=200, content_type="application/json", body='{"route": "confirm", "state": null}'))
        self.page.evaluate("bn.review.setNotes('a note')")
        self.page.evaluate("document.execCommand = () => false")
        copy = ".bn-send-st button:text-is('Copy')"
        dlg = ".bn-modal [role=alertdialog]"
        for width in (1200, 390):  # desktop and phone
            self.page.set_viewport_size({"width": width, "height": 800})
            # No by Esc, which Safari and Firefox do not count as user activation: the clipboard refuses
            self.page.evaluate("""window.copied = null; Object.defineProperty(navigator, 'clipboard', {configurable: true,
                value: {writeText: () => Promise.reject(new DOMException('denied', 'NotAllowedError'))}})""")
            self.cmd("send")
            self.page.wait_for_selector(dlg, state="visible")
            self.page.keyboard.press("Escape")
            self.page.wait_for_selector(copy, state="visible")
            self.assertEqual(self.page.text_content(".bn-send-st .txt"), "Copy blocked: use Download .md")
            box = self.page.locator(copy).bounding_box()
            self.assertTrue(0 <= box["x"] and box["x"] + box["width"] <= width, f"Copy fits {width} px: {box}")
            # a click is user activation: the clipboard takes it
            self.page.evaluate("""Object.defineProperty(navigator, 'clipboard', {configurable: true, value:
                {writeText: t => { window.copied = t; return Promise.resolve(); }}})""")
            self.page.click(copy)
            self.page.wait_for_function("window.copied")
            self.assertIn("a note", self.page.evaluate("window.copied"))
            self.assertEqual(self.page.text_content(".bn-send-st .txt"), "Export copied: paste it into your session")
            self.assertFalse(self.page.is_visible(copy), "Copy goes once the copy went through")

    def test_filter_waits_for_a_query_and_a_dialog_covers_the_bar(self):
        self.revised("commands-filter")
        kb = self.page.keyboard
        self.cmd("search.filter")
        self.assertEqual(self.page.get_attribute("#bn-filter", "aria-pressed"), "false", "no filter before a search")
        kb.press("/")
        kb.type("Alpha")
        self.page.wait_for_function("document.querySelector('#bn-filter').getClientRects().length > 0")
        self.assertEqual(self.page.get_attribute("#bn-filter", "aria-pressed"), "false", "a first search filters nothing")
        self.assertTrue(self.cmd("search.filter", "when"))
        self.assertTrue(self.cmd("changes.read", "when"))
        self.cmd("keys")
        self.assertFalse(self.cmd("search.filter", "when"), "the shortcuts dialog covers Filter")
        self.assertFalse(self.cmd("changes.read", "when"), "the shortcuts dialog covers Mark as read")
        self.cmd("changes.read")
        self.assertEqual(self.page.locator("main .bn-chg-mod").count(), 2, "a covered Mark as read does nothing")

    def test_close_is_offered_only_when_esc_has_something_to_close(self):
        self.open(self.write(sections("<p>Alpha one.</p>"), "commands-close-when"))
        kb = self.page.keyboard
        self.assertFalse(self.cmd("close", "when"), "nothing to close on an idle page")
        kb.press("/")
        self.assertTrue(self.cmd("close", "when"), "a focused search")
        kb.press("Escape")
        self.assertFalse(self.cmd("close", "when"))
        kb.press(" ")
        kb.press("c")
        self.assertTrue(self.cmd("close", "when"), "the panel")
        kb.press(" ")
        kb.press("c")
        kb.press("Control+Shift+E")
        self.assertTrue(self.cmd("close", "when"), "pick mode")
        kb.press("Escape")
        self.assertFalse(self.cmd("close", "when"))
        self.cmd("keys")
        self.assertTrue(self.cmd("close", "when"), "the shortcuts dialog")
        self.cmd("close")
        self.assertIsNone(self.page.evaluate("bn.review.dialog()"), "close closes the dialog")
        self.assertFalse(self.cmd("close", "when"))
        self.page.click("#bn-more")
        self.assertTrue(self.cmd("close", "when"), "the open More menu")
        self.cmd("close")
        self.assertTrue(self.page.evaluate("document.getElementById('bn-menu').hidden"), "close closes the More menu")


class BarConfig(Browser):
    """The top bar's actions are chosen per browser (localStorage bn-bar) in the Customize bar dialog, with defaults
    that follow the screen; what does not fit moves into the More menu, which stays on screen at every width. The
    change marks start off and the toggle is remembered for every page."""

    ALL = ["progress", "search", "changes", "changes.prev", "changes.next", "changes.read", "pick", "highlight", "panel", "notes",
           "send", "export", "download", "clear", "theme", "vim"]

    def use(self, width: int, height: int, bar: dict | None = None) -> None:
        """A fresh browser context (empty storage, window.screen as big as the viewport), bn-bar set before each load."""
        self.ctx.close()
        self.ctx = self.browser.new_context(viewport={"width": width, "height": height})
        if bar is not None:
            self.ctx.add_init_script(f"localStorage.setItem('bn-bar', {json.dumps(json.dumps(bar))})")
        self.page = self.ctx.new_page()

    def full_page(self, doc_id: str, name: str = "") -> Path:
        """A page with every bar item available: a send route (Send to agent) and two changes since the last read."""
        send = (TEMPLATE_DIR / "agent-send.js").as_uri()
        p = self.dir / f"{name or doc_id}.html"

        def html(body: str) -> str:
            return (f'<!DOCTYPE html><html lang="en" data-doc-id="{doc_id}"><head><meta charset="utf-8">'
                    f'<title>A page title long enough to need truncating in the bar</title><script src="{send}"></script>'
                    "<script>AgentSend.page({api: 'http://tidemark.test/api/', page: 'p1', new: true})</script>"
                    f'{HEAD}</head><body><main><h1>T</h1>{sections(body)}</main></body></html>')
        self.page.route("http://tidemark.test/api/**", lambda route: route.fulfill(
            status=200, content_type="application/json", body='{"route": "none", "state": "none"}'))
        p.write_text(html("<p>Alpha one.</p><p>Beta two.</p>"))
        self.open(p)
        # The baseline to compare to, put back before the next load when missing: headless Chromium can drop a
        # localStorage write made just before the tab navigates away, even after the page saw it, and the next load
        # would then store the revision as a first read.
        key = f"bn-read:{doc_id}"
        self.page.wait_for_function(f"localStorage.getItem('{key}') !== null")
        base = self.page.evaluate(f"localStorage.getItem('{key}')")
        self.page.add_init_script(f"if (location.href === {json.dumps(p.as_uri())} && "
                                  f"localStorage.getItem({json.dumps(key)}) === null) "
                                  f"localStorage.setItem({json.dumps(key)}, {json.dumps(base)})")
        p.write_text(html("<p>Alpha one changed.</p><p>Beta two changed.</p>"))
        self.open(p)
        self.page.wait_for_selector("#bn-chg:not([hidden])", state="attached")
        return p

    def carry(self) -> None:
        """The same browser later: a new context whose tab starts with this page's localStorage. Headless Chromium
        under load can lose a localStorage write before a reload or another tab sees it, even after the writing page
        read it back, so the stored settings move over explicitly (once per tab, later writes then stand)."""
        stored, size = self.page.evaluate("JSON.stringify(Object.assign({}, localStorage))"), self.page.viewport_size
        self.ctx.close()
        self.ctx = self.browser.new_context(viewport=size)
        self.ctx.add_init_script(f"if (!sessionStorage.getItem('bn-test-seeded')) {{"
                                 f" const s = JSON.parse({json.dumps(stored)});"
                                 f" for (const k in s) localStorage.setItem(k, s[k]);"
                                 f" sessionStorage.setItem('bn-test-seeded', '1'); }}")
        self.page = self.ctx.new_page()

    def reopen(self, p: Path) -> None:
        """Loads the page again, in the same browser later (carry)."""
        self.carry()
        self.page.route("http://tidemark.test/api/**", lambda route: route.fulfill(
            status=200, content_type="application/json", body='{"route": "none", "state": "none"}'))
        self.open(p)

    def app_items(self) -> None:
        """What the library app puts in the bar: Back first, a separator and its status button before More."""
        self.page.evaluate("""() => {
          const bar = document.querySelector('.bn-bar-in'), more = document.getElementById('bn-more-wrap');
          const mk = (cls, w) => { const b = document.createElement('a'); b.className = 'bn-btn ' + cls;
            b.setAttribute('data-app-ui', ''); b.style.width = w + 'px'; return b; };
          bar.insertBefore(mk('bn-app-back', 34), bar.firstChild);
          bar.insertBefore(mk('bn-app-status', 104), more);
        }""")

    def state(self) -> dict:
        return self.page.evaluate("bn.bar.state()")

    def fits(self) -> dict:
        return self.page.evaluate("""() => {
          const inner = document.querySelector('.bn-bar-in'), b = inner.getBoundingClientRect();
          const more = document.getElementById('bn-more').getBoundingClientRect();
          const out = [...inner.children].filter(c => c.getClientRects().length)
            .filter(c => { const r = c.getBoundingClientRect(); return r.right > b.right + .5 || r.left < b.left - .5; })
            .map(c => c.id || c.className);
          return { more: more.width > 0 && more.left >= 0 && more.right <= innerWidth, out,
                   title: document.querySelector('.bn-doc').getBoundingClientRect().width };
        }""")

    def test_more_stays_on_screen_and_nothing_overflows_at_every_width(self):
        for w, h in ((1180, 820), (820, 1180), (390, 844)):
            with self.subTest(width=w):
                self.use(w, h, {"order": self.ALL, "bar": self.ALL})
                self.full_page(f"bar-fit-{w}")
                self.app_items()
                self.page.wait_for_timeout(100)
                f = self.fits()
                self.assertTrue(f["more"], "the More button is inside the viewport")
                self.assertEqual(f["out"], [], "no bar child sticks out of the bar")
                self.assertGreaterEqual(f["title"], 40, "the title truncates only down to its minimum")
                s = self.state()
                self.assertIn("vim", s["menu"], "the last items in the order move into the More menu")
                self.assertEqual(sorted(s["bar"] + s["menu"]), sorted(self.ALL), "each item sits in one place")
                self.page.click("#bn-more")
                self.assertTrue(self.page.locator('#bn-menu [data-menu-item="vim"]').is_visible())
        self.page.set_viewport_size({"width": 1180, "height": 820})
        self.page.wait_for_timeout(100)
        self.assertNotIn("search", self.state()["menu"], "a wider window takes items back into the bar")

    def test_customize_dialog_moves_and_orders_items_and_remembers_them(self):
        p = self.full_page("bar-dialog")
        self.assertIn("vim", self.state()["menu"])
        self.page.click("#bn-more")
        self.page.click("#bn-customize")
        dlg = self.page.get_by_role("dialog", name="Customize bar")
        self.assertTrue(dlg.is_visible())
        dlg.get_by_role("checkbox", name="Vim keys on the bar").check()
        self.assertIn("vim", self.state()["bar"], "a ticked item moves to the bar at once")
        self.assertTrue(self.page.locator('.bn-bar-in [data-bar-item="vim"]').is_visible())
        before = self.state()["order"].index("vim")
        dlg.get_by_role("button", name="Move Vim keys up").click()
        dlg.get_by_role("button", name="Move Vim keys up").click()
        self.assertEqual(self.state()["order"].index("vim"), before - 2)
        dlg.get_by_role("button", name="Move Highlight down").click()
        order = self.state()["order"]
        self.assertGreater(order.index("highlight"), order.index("panel"), "Down moves Highlight after the panel")
        self.page.keyboard.press("Escape")
        self.assertEqual(self.page.get_by_role("dialog").count(), 0, "Esc closes the dialog")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "bn-more", "focus goes back to More")
        self.reopen(p)
        s = self.state()
        self.assertIn("vim", s["bar"], "the choice survives a reload")
        self.assertEqual(s["order"], order)
        bar = s["bar"]
        self.assertGreater(bar.index("highlight"), bar.index("panel"), "the bar follows the chosen order")
        self.page.evaluate("bn.commands.find(c => c.id === 'bar.customize').run()")
        dlg = self.page.get_by_role("dialog", name="Customize bar")
        box = dlg.get_by_role("checkbox", name="Vim keys on the bar")
        box.focus()
        self.page.keyboard.press("Space")
        self.assertIn("vim", self.state()["menu"], "Space unticks it: back into the menu")
        self.page.keyboard.press("Tab")
        self.assertTrue(self.page.evaluate("document.querySelector('.bn-modal').contains(document.activeElement)"),
                        "Tab stays in the dialog")
        dlg.get_by_role("button", name="Reset to default").click()
        self.assertEqual(self.state()["bar"], ["progress", "search", "changes", "pick", "highlight", "panel"])
        dlg.get_by_role("button", name="Done").click()
        self.assertEqual(self.page.get_by_role("dialog").count(), 0)

    def test_defaults_follow_the_screen(self):
        expect_bar = {390: ["progress", "highlight", "panel"],
                      820: ["progress", "search", "changes", "highlight", "panel"],
                      1180: ["progress", "search", "changes", "pick", "highlight", "panel"]}
        for w, h in ((390, 844), (820, 1180), (1180, 820)):
            with self.subTest(width=w):
                self.use(w, h)
                self.full_page(f"bar-default-{w}")
                self.page.wait_for_timeout(100)
                s = self.state()
                self.assertEqual(s["bar"], expect_bar[w])
                rest = [i for i in ["search", "changes", "pick", "highlight", "panel", "notes", "send", "export",
                                    "download", "clear", "changes.prev", "changes.next", "changes.read", "theme", "vim"]
                        if i not in expect_bar[w]]
                self.assertEqual(s["menu"], rest)
                self.assertIsNone(self.page.evaluate("localStorage.getItem('bn-bar')"), "a default is not stored")

    def test_change_steps_and_mark_read_sit_in_the_more_menu(self):
        self.full_page("bar-steps")
        for i in ("bn-chg-prev", "bn-chg-next", "bn-chg-read"):
            self.assertFalse(self.page.locator(f"#{i}").is_visible(), f"{i} is not on the bar by default")
        self.page.click("#bn-more")
        names = self.page.evaluate("""() => [...document.querySelectorAll('#bn-menu .bn-mi')]
          .filter(b => b.getClientRects().length).map(b => b.querySelector('.t').textContent)""")
        self.assertEqual(names[names.index("Clear all\u2026") + 1:names.index("Clear all\u2026") + 4],
                         ["Previous change", "Next change", "Mark as read"])
        self.assertEqual(names[-1], "Customize bar\u2026")
        self.page.click('#bn-menu [data-menu-item="changes.next"]')
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), 0, "Next change from the menu")
        self.assertTrue(self.page.evaluate("bnChanges.state().on"), "stepping turns the marks on")
        self.assertTrue(self.page.evaluate("bn.commands.find(c => c.id === 'changes.read').when()"),
                        "Mark as read runs from the palette although it sits in the menu")
        self.page.click("#bn-more")
        self.page.click('#bn-menu [data-menu-item="changes.read"]')
        self.assertEqual(self.page.locator("main .bn-chg-mod").count(), 0, "Mark as read from the menu")

    def test_change_marks_start_off_and_the_toggle_carries_to_other_pages(self):
        a = self.full_page("bar-marks-a", "a")
        self.assertFalse(self.page.evaluate("bnChanges.state().on"), "marks are off on a first load")
        self.assertTrue(self.page.evaluate("document.body.classList.contains('bn-diff-off')"))
        self.assertEqual(self.page.get_attribute("#bn-chg-tog", "aria-pressed"), "false")
        self.assertEqual(self.page.text_content("#bn-chg-n"), "2", "the toggle still counts the changes")
        self.page.click("#bn-chg-tog")
        self.assertTrue(self.page.evaluate("bnChanges.state().on"))
        self.assertEqual(self.page.evaluate("localStorage.getItem('bn-chg-on')"), "1", "the choice is stored")
        self.reopen(a)
        self.assertTrue(self.page.evaluate("bnChanges.state().on"), "the same page opens with the marks on again")
        self.carry()
        self.full_page("bar-marks-b", "b")
        self.assertTrue(self.page.evaluate("bnChanges.state().on"), "turned on once, pages open with marks on")
        self.page.keyboard.press(" ")
        self.page.keyboard.press("d")
        self.assertFalse(self.page.evaluate("bnChanges.state().on"))
        self.assertEqual(self.page.evaluate("localStorage.getItem('bn-chg-on')"), "0", "the choice is stored")
        self.carry()
        self.full_page("bar-marks-c", "c")
        self.assertFalse(self.page.evaluate("bnChanges.state().on"), "turned off again, the next page opens without")

    def test_change_steps_are_absent_on_a_page_without_changes(self):
        steps = ["changes", "changes.prev", "changes.next", "changes.read"]
        self.use(1180, 820, {"order": self.ALL, "bar": ["search", *steps]})
        p = self.write("<p>Alpha one.</p>", "bar-nochange")
        for visit in ("no baseline", "nothing changed"):
            with self.subTest(visit=visit):
                self.open(p)
                self.page.wait_for_timeout(100)
                s = self.state()
                for i in steps:
                    self.assertNotIn(i, s["order"], f"{i} is not offered")
                    self.assertFalse(self.page.locator(f'.bn-bar-in [data-bar-item="{i}"]').is_visible(), f"{i} bar")
                self.page.click("#bn-more")
                for i in steps:
                    self.assertFalse(self.page.locator(f'#bn-menu [data-menu-item="{i}"]').is_visible(), f"{i} menu")
                self.page.keyboard.press("Escape")
                self.page.keyboard.press("Control+K")
                names = self.page.evaluate(
                    "[...document.querySelectorAll('.bn-pal-opt .bn-pal-name')].map(n => n.textContent)")
                self.assertIn("Comments panel", names)
                for n in ("Previous change", "Next change", "Mark as read"):
                    self.assertNotIn(n, names, f"the palette does not offer {n}")
                self.page.keyboard.press("Escape")

    def test_stored_ids_that_name_object_properties_are_ignored(self):
        self.use(1180, 820, {"order": ["constructor", "toString", "search"], "bar": ["constructor", "search"]})
        self.open(self.write("<p>Alpha one.</p>", "bar-proto"))
        self.assertEqual(self.page.evaluate("typeof (window.bn && window.bn.bar)"), "object", "the page set up")
        s = self.state()
        self.assertEqual(s["bar"], ["progress", "search"])
        self.assertNotIn("constructor", s["order"] + s["menu"])
        self.assertTrue(self.page.locator('.bn-bar-in [data-bar-item="search"]').is_visible())

    def frames(self, n: int = 2) -> None:
        self.page.evaluate(f"""() => new Promise(r => {{ let n = {n};
          const f = () => (--n ? requestAnimationFrame(f) : r()); requestAnimationFrame(f); }})""")

    def test_a_wider_panel_count_moves_the_last_items_into_the_menu_without_a_resize(self):
        self.use(1180, 820, {"order": self.ALL, "bar": self.ALL})
        self.full_page("bar-grow")
        self.page.wait_for_timeout(100)
        self.assertEqual(self.fits()["out"], [])
        before = self.state()["bar"]
        self.assertIn("panel", before)
        # The title has shrunk to leave only less than one item's width to spare: the count grows by more than that.
        self.page.evaluate("""() => {
          const doc = document.querySelector('.bn-doc'), n = document.getElementById('bn-q-n');
          const spare = doc.getBoundingClientRect().width - parseFloat(getComputedStyle(doc).minWidth);
          document.getElementById('bn-q-wrap').hidden = false;
          n.textContent = '9/12';
          n.style.display = 'inline-block';
          n.style.minWidth = (n.getBoundingClientRect().width + spare + 12) + 'px';
          n.textContent = '10/12';
        }""")
        self.frames(2)
        f = self.fits()
        self.assertTrue(f["more"], "the More button is inside the viewport")
        self.assertEqual(f["out"], [], "no bar child sticks out of the bar")
        after = self.state()["bar"]
        self.assertLess(len(after), len(before), "the last item moved into the menu")
        self.assertIn("panel", after)
        # Settled: no item moves back and forth in the frames after
        self.page.evaluate("""() => { window.__moves = 0;
          new MutationObserver(r => { window.__moves += r.length; }).observe(document.querySelector('.bn-bar-in'),
            { attributes: true, attributeFilter: ['class'], subtree: true }); }""")
        self.frames(10)
        self.assertEqual(self.page.evaluate("window.__moves"), 0, "the layout does not oscillate")
        self.assertEqual(self.state()["bar"], after)

    def test_bar_buttons_show_their_icon_without_their_name(self):
        """At every width the bar has icons only (a count may stand beside one); the name is the button's label for a
        screen reader, and the More menu writes it out."""
        for w in (1180, 800):
            with self.subTest(width=w):
                self.use(w, 820, {"order": self.ALL, "bar": ["changes", "pick", "highlight", "panel"]})
                self.full_page(f"bar-icons-{w}")
                got = self.page.evaluate("""() => Object.fromEntries([...document.querySelectorAll('#bn-acts [data-bar-item]')]
                  .filter(b => b.getClientRects().length).map(b => [b.dataset.barItem, b.innerText.trim()]))""")
                self.assertEqual({k: got.get(k) for k in ("changes", "pick", "highlight", "panel")},
                                 {"changes": "2", "pick": "", "highlight": "", "panel": ""})
                for name in ("Pick", "Highlight"):
                    self.assertTrue(self.page.get_by_role("button", name=name, exact=True).is_visible(), name)

    def progress(self) -> tuple[int, str]:
        """The ring on the bar: how much of it is filled, in percent, and the button's label."""
        self.frames(3)
        fill = self.page.evaluate("parseFloat(document.querySelector('#bn-progress .bn-ring').getAttribute('stroke-dasharray'))")
        return fill, self.page.get_attribute("#bn-progress", "aria-label")

    def scroll(self, part: float) -> None:
        self.page.evaluate("p => scrollTo({top: p * (document.documentElement.scrollHeight - innerHeight), behavior: 'instant'})", part)

    def press_ring(self) -> None:
        """A click where the ring is: Playwright's own click scrolls the page first to bring the sticky bar into view."""
        r = self.page.locator("#bn-progress").bounding_box()
        self.page.mouse.click(r["x"] + r["width"] / 2, r["y"] + r["height"] / 2)

    def test_the_ring_shows_how_much_of_the_page_is_behind_the_reader(self):
        """3000 words are 15 minutes at 200 words a minute: nearly all of it is left at the top, half in the middle."""
        self.use(390, 844)
        self.open(self.write("".join(f"<p>{'word ' * 100}</p>" for _ in range(30)), "ring-long"))
        self.assertTrue(self.page.locator("#bn-progress").is_visible(), "on the bar by default")
        fill, label = self.progress()
        self.assertTrue(0 < fill < 15, fill)
        self.assertRegex(label, r"about 1[345] min left")
        self.scroll(0.5)
        fill, label = self.progress()
        self.assertTrue(45 <= fill <= 58, fill)
        self.assertRegex(label, r"about [78] min left")
        self.press_ring()
        self.assertRegex(self.page.inner_text(".bn-toast:visible"), r"^About [78] min left, \d\d % read$")
        self.scroll(1)
        fill, label = self.progress()
        self.assertEqual(fill, 100)
        self.press_ring()
        self.assertEqual(self.page.inner_text(".bn-toast:visible"), "You are at the end of the page")
        self.scroll(0)
        self.assertLess(self.progress()[0], 15, "the ring follows the place on the page, back up too")

    def test_the_ring_is_full_when_the_whole_page_is_on_the_screen(self):
        self.open(self.write("<p>Alpha one.</p>", "ring-short"))
        self.assertEqual(self.progress()[0], 100)

    def test_the_ring_follows_a_page_that_grows(self):
        self.open(self.write("<p>Alpha one.</p><details><summary>More</summary>" + f"<p>{'word ' * 400}</p>" * 10
                             + "</details>", "ring-fold"))
        self.assertEqual(self.progress()[0], 100)
        self.page.evaluate("document.querySelector('main details').open = true")
        self.page.wait_for_timeout(100)
        fill, label = self.progress()
        self.assertLess(fill, 60)
        self.assertRegex(label, r"about 1\d min left", "the words that came into view count")

    def test_the_ring_is_full_only_at_the_end(self):
        """20 px short of the end of a 10000 px page rounds to 100 %, and is not the end."""
        self.open(self.write('<div style="height:10000px"></div><p>Last line.</p>', "ring-almost"))
        self.page.evaluate("""() => { const r = document.querySelector('main').getBoundingClientRect();
          scrollTo({top: scrollY + r.bottom - innerHeight - 20, behavior: 'instant'}) }""")
        fill, label = self.progress()
        self.assertEqual(fill, 99)
        self.assertIn("less than a minute left", label)

    def test_the_minutes_follow_a_fold_that_leaves_the_page_as_long(self):
        box = '<details{}><summary>{}</summary><div style="height:3000px;overflow:hidden">{}</div></details>'
        self.open(self.write(box.format(" open", "Short", "word " * 200) + box.format("", "Long", "word " * 3000), "ring-swap"))
        self.assertRegex(self.progress()[1], r"about 1 min left|less than a minute left")
        self.page.evaluate("""() => { const d = document.querySelectorAll('main details'); d[0].open = false; d[1].open = true }""")
        self.page.wait_for_timeout(100)
        self.assertRegex(self.progress()[1], r"about 1\d min left")

    def test_the_ring_follows_a_page_that_moves_without_growing(self):
        """The app's text size changes the space above a page whose own content keeps its size."""
        self.open(self.write('<div style="height:3000px"></div>', "ring-moved"))
        before = self.progress()[0]
        self.page.evaluate("document.querySelector('main').style.marginTop = '300px'")
        self.page.wait_for_timeout(100)
        self.assertLess(self.progress()[0], before - 5)

    def test_the_ring_counts_to_the_lower_edge_of_a_pinched_screen(self):
        self.use(390, 844)
        self.open(self.write('<div style="height:3000px"></div>', "ring-pinch"))
        before = self.progress()[0]
        self.page.context.new_cdp_session(self.page).send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
        self.page.wait_for_timeout(200)
        self.assertEqual(self.page.evaluate("visualViewport.scale"), 2)
        self.assertLess(self.progress()[0], before * 0.6)

    def test_a_bar_chosen_before_the_ring_existed_gets_it_first_and_can_drop_it(self):
        p = self.write("<p>Alpha one.</p>", "ring-stored")
        self.open(p)
        self.page.evaluate("""localStorage.setItem('bn-bar', JSON.stringify({order: ['highlight', 'panel'], bar: ['highlight']}))""")
        self.reopen(p)
        self.assertEqual(self.state()["bar"], ["progress", "highlight"])
        self.page.evaluate("bn.bar.open()")
        self.page.get_by_role("checkbox", name="Reading progress on the bar").uncheck()
        self.reopen(p)
        self.assertEqual(self.state()["bar"], ["highlight"], "taken off the bar, it stays off")
        self.page.click("#bn-more")
        self.page.click('#bn-menu [data-menu-item="progress"]')
        self.assertEqual(self.page.inner_text(".bn-toast:visible"), "You are at the end of the page")

    def test_every_command_is_listed_wherever_its_button_sits(self):
        self.full_page("bar-commands")
        ids = self.page.evaluate("bn.commands.map(c => c.id)")
        for i in ("bar.customize", "changes.next", "changes.prev", "changes.toggle", "changes.read", "pick",
                  "highlight", "panel", "notes", "send", "export", "download", "clear", "theme", "vim", "search", "progress"):
            self.assertIn(i, ids)


class Panel(Browser):
    """The panel holds the questions and the comments, as two collapsible sections; it scrolls as one piece and never
    scrolls the page behind it. The general notes open in a centred dialog; every command sits in the More menu."""

    def page_with(self, doc_id: str, questions: bool = True) -> Path:
        body = sections((QuestionCards.SINGLE if questions else "") + "<p>Alpha one.</p>")
        return self.write(body, doc_id)

    def add_comment(self) -> None:
        self.page.evaluate("""() => { const t = [...document.querySelectorAll('main p')].find(p => p.textContent === 'Alpha one.')
          .firstChild, r = document.createRange(); r.setStart(t, 0); r.setEnd(t, 5); bn.review.addForRange(r, 'A remark'); }""")

    def open_panel(self) -> None:
        self.page.evaluate("bn.review.open(true)")
        self.page.wait_for_timeout(300)  # the slide-in transition

    def wheel_at(self, x: float, y: float) -> int:
        self.page.evaluate("window.scrollTo(0, 0)")
        self.page.mouse.move(x, y)
        self.page.mouse.wheel(0, 400)
        self.page.wait_for_timeout(300)
        return self.page.evaluate("window.scrollY")

    def test_a_wheel_over_the_panel_never_scrolls_the_page(self):
        self.open(self.page_with("panel-wheel"))
        self.open_panel()
        head = self.page.locator(".anno-head").bounding_box()
        drawer = self.page.locator(".anno-drawer").bounding_box()
        self.assertEqual(self.wheel_at(head["x"] + 40, head["y"] + head["height"] / 2), 0, "a wheel over the head")
        self.assertEqual(self.wheel_at(drawer["x"] + 40, drawer["y"] + drawer["height"] - 30), 0,
                         "a wheel over the short lists")
        self.assertGreater(self.wheel_at(200, 400), 0, "a wheel outside the panel scrolls the page")

    def test_the_panel_holds_only_questions_and_comments(self):
        self.open(self.page_with("panel-contents"))
        self.add_comment()
        self.open_panel()
        d = self.page.locator(".anno-drawer")
        self.assertEqual(d.get_attribute("aria-label"), "Questions and comments")
        self.assertEqual(self.page.get_attribute("#bn-comments", "title"), "Questions and comments (c)")
        text = d.inner_text()
        for word in ("Export", "Send to agent", "Download", "Clear all", "Vim keys", "Shortcuts", "Restore"):
            self.assertNotIn(word, text)
        self.assertEqual(d.locator("textarea, input").count(), 0, "no notes box and no Vim keys checkbox")
        self.assertEqual(d.locator(".anno-head button").count(), 2, "the head holds General notes and Close only")
        self.assertEqual(d.locator(".anno-sec-h").evaluate_all("hs => hs.map(h => h.textContent)"),
                         ["Questions0/1", "Comments1"])

    def test_sections_collapse_and_stay_collapsed_on_every_page(self):
        p = self.page_with("panel-collapse")
        self.open(p)
        self.add_comment()
        self.open_panel()
        qh, ch = self.page.locator(".anno-sec-h").all()
        self.assertEqual([qh.get_attribute("aria-expanded"), ch.get_attribute("aria-expanded")], ["true", "true"])
        ch.click()
        self.assertEqual(ch.get_attribute("aria-expanded"), "false")
        self.assertTrue(self.page.locator(".anno-list:not(.anno-answers)").is_hidden(), "the comment list folds away")
        self.assertTrue(self.page.locator(".anno-answers").is_visible())
        self.open(p)
        self.open_panel()
        self.assertEqual(self.page.locator(".anno-sec-h").evaluate_all("hs => hs.map(h => h.getAttribute('aria-expanded'))"),
                         ["true", "false"], "the folded state survives a reload")
        self.open(self.page_with("panel-collapse-other"))
        self.open_panel()
        self.assertEqual(self.page.locator(".anno-sec-h").evaluate_all("hs => hs.map(h => h.getAttribute('aria-expanded'))"),
                         ["true", "false"], "one setting for every page")
        self.page.locator(".anno-sec-h").nth(1).click()
        self.assertTrue(self.page.locator(".anno-list:not(.anno-answers)").is_visible())

    def dialog_box(self):
        return self.page.get_by_role("dialog", name="General notes")

    def test_general_notes_open_in_a_centred_dialog(self):
        p = self.page_with("panel-notes")
        self.open(p)
        self.page.evaluate("bn.review.vim(false)")
        self.open_panel()
        btn = self.page.locator(".anno-head").get_by_role("button", name="General notes")
        btn.click()
        dlg = self.dialog_box()
        self.assertTrue(dlg.is_visible())
        box, vw, vh = dlg.bounding_box(), 1200, 800
        self.assertAlmostEqual(box["x"] + box["width"] / 2, vw / 2, delta=2, msg="centred across")
        self.assertAlmostEqual(box["y"] + box["height"] / 2, vh / 2, delta=2, msg="centred down")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "bn-notes")
        self.page.keyboard.type("First note")
        self.page.keyboard.press("Escape")
        self.assertEqual(dlg.count(), 0, "Esc closes the dialog")
        self.assertEqual(self.page.evaluate("document.activeElement.textContent.trim()"), "General notes",
                         "the focus goes back to the button")
        self.assertIn("has-notes", btn.get_attribute("class"), "the button marks notes that are not empty")
        self.open(p)
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "First note", "the notes persist")
        self.assertFalse(self.page.evaluate("bn.review.isOpen()"))
        self.page.keyboard.press("n")
        self.assertTrue(dlg.is_visible(), "n opens the dialog with the panel closed")
        self.assertFalse(self.page.evaluate("bn.review.isOpen()"), "and leaves the panel closed")
        self.assertEqual(self.page.evaluate("[document.activeElement.id, document.activeElement.selectionStart]"),
                         ["bn-notes", len("First note")], "the cursor at the end of the notes")
        self.page.keyboard.press("Control+Enter")
        self.assertEqual(dlg.count(), 0, "Cmd+Enter closes the dialog")
        self.page.keyboard.press("n")
        dlg.get_by_role("button", name="Done").click()
        self.assertEqual(dlg.count(), 0, "Done closes the dialog")
        self.page.keyboard.press("n")
        self.page.mouse.click(10, 790)
        self.assertEqual(dlg.count(), 0, "a click on the backdrop closes the dialog")

    def test_the_more_menu_holds_the_commands(self):
        p = self.page_with("panel-menu", questions=False)
        self.open(p)
        self.add_comment()
        self.page.click("#bn-more")
        menu = self.page.locator("#bn-menu")
        names = [n.strip() for n in menu.get_by_role("menuitem").all_inner_texts()]
        for want in ("General notes", "Download Markdown", "Export Markdown", "Clear all\u2026"):
            self.assertTrue(any(n.startswith(want) for n in names), f"{want} in {names}")
        self.assertFalse(any("Restore" in n for n in names), "no Restore without a cleared round")
        with self.page.expect_download() as dl:
            menu.get_by_role("menuitem", name="Download Markdown").click()
        self.assertEqual(dl.value.suggested_filename, "page-comments.md")
        self.page.click("#bn-more")
        menu.get_by_role("menuitem", name="General notes").click()
        self.assertTrue(self.dialog_box().is_visible())
        self.page.keyboard.press("Escape")
        self.page.evaluate("""localStorage.setItem('anno:panel-menu:prev',
          JSON.stringify({comments: [], answers: {}, notes: 'Old notes'}))""")
        self.open(p)
        self.page.click("#bn-more")
        menu.get_by_role("menuitem", name="Restore cleared round").click()
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "Old notes")
        self.page.click("#bn-more")
        self.assertFalse(menu.get_by_role("menuitem", name="Restore cleared round").is_visible())

    def test_messages_show_as_a_toast_with_the_panel_open(self):
        self.open(self.page_with("panel-toast", questions=False))
        self.open_panel()
        self.page.evaluate("bn.commands.find(c => c.id === 'export').run()")
        self.assertTrue(self.page.is_visible(".bn-toast"))
        self.assertEqual(self.page.inner_text(".bn-toast"), "Nothing to export yet.")

    def open_notes(self, p: Path, text: str = "") -> None:
        self.open(p)
        self.page.evaluate("bn.review.vim(false)")
        self.page.keyboard.press("n")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "bn-notes")
        if text:
            self.page.keyboard.type(text)

    def test_mod_k_from_the_notes_types_into_the_palette(self):
        self.open_notes(self.page_with("panel-notes-pal", questions=False), "Kept")
        self.page.keyboard.press("Control+k")
        self.page.keyboard.type("clear all")
        self.assertEqual(self.page.input_value(".bn-pal-q"), "clear all", "the palette takes the typing")
        self.assertTrue(self.page.get_by_role("option").first.inner_text().startswith("Clear all"), "and filters")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "Kept", "the notes stay as they were")

    def test_mod_shift_x_exports_from_the_notes(self):
        self.open_notes(self.page_with("panel-notes-export", questions=False))
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        self.page.keyboard.type("From the dialog")
        self.page.keyboard.press("Control+Shift+X")
        self.page.wait_for_function("window.copied")
        self.assertIn("From the dialog", self.page.evaluate("window.copied"))
        self.assertTrue(self.dialog_box().is_visible(), "the dialog stays open")

    def test_the_notes_mark_shows_after_a_reload(self):
        p = self.page_with("panel-notes-mark", questions=False)
        self.open_notes(p, "Saved")
        self.page.keyboard.press("Escape")
        self.open(p)
        self.assertIn("has-notes", self.page.get_attribute(".anno-notes-btn", "class"),
                      "the mark shows before the dialog opens")

    def test_mod_enter_closes_the_notes_from_the_done_button(self):
        p = self.page_with("panel-notes-done", questions=False)
        self.open_notes(p, "Done text")
        self.dialog_box().get_by_role("button", name="Done").focus()
        self.page.keyboard.press("Control+Enter")
        self.assertEqual(self.dialog_box().count(), 0, "Cmd+Enter closes the dialog from Done too")
        self.open(p)
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "Done text")

    def test_no_questions_section_on_a_page_without_question_cards(self):
        p = self.page_with("panel-stale", questions=False)
        self.open(p)
        self.page.evaluate("localStorage.setItem('anno:panel-stale:answers', JSON.stringify({'q-gone': {note: 'kept'}}))")
        self.open(p)
        self.open_panel()
        self.assertTrue(self.page.locator(".anno-sec-h", has_text="Questions").is_hidden())
        stale = self.page.locator(".anno-drawer .anno-stale")
        self.assertTrue(stale.is_visible(), "the stale answer is still mentioned")
        self.assertEqual(stale.inner_text(), "1 saved answer belongs to a question no longer on the page.")

    def test_clear_all_takes_restore_out_of_the_more_menu(self):
        p = self.page_with("panel-clear-restore", questions=False)
        self.open(p)
        self.page.evaluate("""localStorage.setItem('anno:panel-clear-restore:prev',
          JSON.stringify({comments: [], answers: {}, notes: 'Old notes'}))""")
        self.open(p)
        self.add_comment()
        self.page.click("#bn-more")
        menu = self.page.locator("#bn-menu")
        self.assertTrue(menu.get_by_role("menuitem", name="Restore cleared round").is_visible())
        menu.get_by_role("menuitem", name="Clear all").click()
        self.page.get_by_role("alertdialog").get_by_role("button", name="Clear all").click()
        self.page.click("#bn-more")
        self.assertFalse(menu.get_by_role("menuitem", name="Restore cleared round").is_visible())
        self.assertFalse(self.page.evaluate("bn.commands.find(c => c.id === 'restore').when()"))

    def test_the_notes_dialog_fits_the_visible_part_above_a_keyboard(self):
        """An on-screen keyboard shrinks the visual viewport, not the layout one: the dialog, Done included, stays in
        the part the reader sees, also when that part scrolls down the layout viewport."""
        self.open(self.page_with("panel-notes-vv", questions=False))
        self.page.evaluate("""() => { const vv = new EventTarget();
          Object.assign(vv, { width: 1200, height: 360, offsetTop: 0, offsetLeft: 0, pageTop: 0, pageLeft: 0, scale: 1 });
          Object.defineProperty(window, 'visualViewport', { configurable: true, get: () => vv }); window.fakeVV = vv; }""")
        self.page.evaluate("bn.review.vim(false)")
        self.page.keyboard.press("n")
        self.page.keyboard.type("line\n" * 40)
        done = self.dialog_box().get_by_role("button", name="Done")

        def inside(top: float, bottom: float, msg: str) -> None:
            d, b = done.bounding_box(), self.dialog_box().bounding_box()
            self.assertGreaterEqual(b["y"], top - 1, msg)
            self.assertLessEqual(d["y"] + d["height"], bottom + 1, msg)
        inside(0, 360, "Done above the keyboard")
        self.page.evaluate("Object.assign(fakeVV, { height: 300, offsetTop: 120 }); "
                           "fakeVV.dispatchEvent(new Event('resize')); fakeVV.dispatchEvent(new Event('scroll'))")
        inside(120, 420, "the dialog follows the visual viewport")


class FigureLightbox(Browser):
    def test_pinch_zooms_the_figure_not_the_page(self):
        """A trackpad pinch (a wheel with ctrlKey) in the lightbox zooms the figure around the pointer and leaves the
        page alone; a drag then pans the figure without closing the lightbox."""
        img = ('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1000">'
               '<rect width="1600" height="1000" fill="%23ccd"/></svg>')
        self.open(self.write(sections(f'<figure class="fig"><img src="{img}" alt=""><figcaption>C.</figcaption></figure>'),
                             "lightbox-zoom"))
        self.page.evaluate("window.scrollTo(0, 50)")
        self.page.click("figure.fig img")
        box = "() => { const r = document.querySelector('#bn-lightbox .lb-media').getBoundingClientRect(); return [r.left, r.top, r.width]; }"
        l0, t0, w0 = self.page.evaluate(box)
        # a point off the figure's centre, so zooming around the centre or the corner would move it
        px, py = l0 + w0 * 0.7, t0 + w0 * 0.15
        self.page.mouse.move(px, py)
        self.page.keyboard.down("Control")
        for _ in range(12):
            self.page.mouse.wheel(0, -10)
        self.page.keyboard.up("Control")
        l1, t1, w1 = self.page.evaluate(box)
        self.assertGreater(w1 / w0, 2.5)
        self.assertAlmostEqual(l1 + (px - l0) * w1 / w0, px, delta=4, msg="the point under the pointer stays")
        self.assertAlmostEqual(t1 + (py - t0) * w1 / w0, py, delta=4)
        self.assertEqual(self.page.evaluate("[scrollY, visualViewport.scale]"), [50, 1])
        self.page.mouse.move(600, 400)
        self.page.mouse.down()
        self.page.mouse.move(500, 350, steps=4)
        self.page.mouse.up()
        l2, t2, _ = self.page.evaluate(box)
        self.assertEqual((round(l2 - l1), round(t2 - t1)), (-100, -50))
        self.assertTrue(self.page.is_visible("#bn-lightbox"), "the click that ends a drag does not close the lightbox")


class Leader(Browser):
    """With Vim keys on, Space outside a text box starts a leader key: a hint lists the next keys of the commands the
    page offers now (the `leader` field of bn.commands), the key runs its command, Esc or an unbound key cancels."""

    LIVE = "() => { const h = document.querySelector('.bn-lead'); return !!h && h.getClientRects().length > 0; }"

    def page_with(self, doc_id: str, revised: bool = False) -> Path:
        """Three sections; revised: read once, then two paragraphs changed, so the change view and Mark as read show."""
        body = "<h2>First</h2><p>Alpha one.</p><h2>Second</h2>" + FILLER + "<h2>Third</h2>" + FILLER
        p = self.write(body, doc_id)
        self.open(p)
        if revised:
            p.write_text(page_html(body.replace("Alpha one.", "Alpha one changed.") + "<p>Added.</p>", doc_id))
            self.open(p)
        self.page.evaluate("bn.review.vim(true)")
        return p

    def hint(self) -> dict[str, str]:
        """The hint's items, key to name, once it shows."""
        self.page.wait_for_function(self.LIVE)
        return dict(self.page.evaluate("""() => [...document.querySelectorAll('.bn-lead-item')].map(i =>
          [i.querySelector('kbd').textContent, i.querySelector('.bn-lead-name').textContent.trim()])"""))

    def hint_shown(self) -> bool:
        self.page.wait_for_timeout(400)
        return self.page.evaluate(self.LIVE)

    def marks(self) -> int:
        return self.page.locator("main .bn-chg-mod, main .bn-chg-add").count()

    def test_space_and_a_key_run_the_command_once(self):
        self.page_with("leader-run", revised=True)
        kb = self.page.keyboard
        kb.press(" ")
        kb.press("c")
        self.assertTrue(self.page.evaluate("bn.review.isOpen()"), "Space c opens the panel (and only toggles it once)")
        self.assertEqual(self.page.evaluate("window.scrollY"), 0, "Space does not scroll with Vim keys")
        kb.press(" ")
        kb.press("c")
        self.assertFalse(self.page.evaluate("bn.review.isOpen()"))
        kb.press(" ")
        kb.press("d")
        self.assertTrue(self.page.evaluate("bnChanges.state().on"), "Space d shows the changes, which start off")
        theme = self.page.evaluate("document.documentElement.getAttribute('data-theme')")
        kb.press(" ")
        kb.press("t")
        self.assertNotEqual(self.page.evaluate("document.documentElement.getAttribute('data-theme')"), theme)
        kb.press(" ")
        kb.press("n")
        self.assertTrue(self.page.evaluate("document.activeElement.id === 'bn-notes'"))
        kb.type("ok")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "ok", "Space n leaves the cursor in insert mode")
        self.page.evaluate("document.activeElement.blur()")
        kb.press(" ")
        kb.press("?")
        self.assertIsNotNone(self.page.evaluate("bn.review.dialog()"), "Space ? opens the shortcuts dialog")

    def test_hint_lists_only_what_the_page_offers(self):
        self.page_with("leader-hint")
        self.page.evaluate("""() => bn.addCommand({ id: 'test.q', name: 'Paint it', leader: 'q',
          when: () => document.body.dataset.ok === '1', run: () => { document.body.dataset.paint = 'yes'; } })""")
        self.page.keyboard.press(" ")
        items = self.hint()
        self.assertEqual(items["c"], "Comments panel")
        self.assertEqual(items["n"], "General notes")
        self.assertEqual(items["o"], "Outline")
        for k in ("r", "d", "f", "u", "m", "q"):
            self.assertNotIn(k, items, f"Space {k} is not offered on a first read without a search")
        self.page.keyboard.press("q")
        self.assertFalse(self.page.evaluate(self.LIVE), "an unavailable key closes the hint")
        self.assertIsNone(self.page.evaluate("document.body.dataset.paint || null"), "and does not run")
        self.page.evaluate("document.body.dataset.ok = '1'")
        self.page.keyboard.press(" ")
        self.assertEqual(self.hint()["q"], "Paint it")
        self.page.keyboard.press("q")
        self.assertEqual(self.page.evaluate("document.body.dataset.paint || null"), "yes")
        self.assertFalse(self.page.evaluate(self.LIVE))

    def test_revised_page_offers_its_change_keys(self):
        self.page_with("leader-revised", revised=True)
        self.page.keyboard.press(" ")
        items = self.hint()
        self.assertNotIn("r", items, "Space r is the app's reading list, not the page's")
        self.assertEqual(items["d"], "Show or hide changes")
        self.assertIn("Mark", items["m"])
        self.assertGreater(self.marks(), 0)
        self.page.keyboard.press("m")
        self.assertEqual(self.hint(), {"r": "Mark as read"}, "outside the app the group m holds Mark as read alone")
        self.page.keyboard.press("r")
        self.assertEqual(self.marks(), 0, "Space m r marks the page read")

    def test_a_page_command_keeps_its_key_from_an_added_one(self):
        self.page_with("leader-clash", revised=True)
        # order 2000 puts them after the page's own in the list, where the later of two on one key used to win
        self.page.evaluate("""() => ['c', 'mr'].forEach(l => bn.addCommand({ id: 'test.' + l, name: 'Clash ' + l,
          leader: l, order: 2000, run: () => { document.body.dataset.clash = l; } }))""")
        self.page.keyboard.press(" ")
        self.assertEqual(self.hint()["c"], "Comments panel")
        self.page.keyboard.press("m")
        self.assertEqual(self.hint()["r"], "Mark as read")
        self.page.keyboard.press("r")
        self.assertEqual(self.marks(), 0, "Space m r stays Mark as read")
        self.page.keyboard.press(" ")
        self.page.keyboard.press("c")
        self.assertIsNone(self.page.evaluate("document.body.dataset.clash || null"), "an added command on a taken key never runs")

    def test_a_group_shows_only_when_the_app_commands_are_there(self):
        self.page_with("leader-group")
        self.page.keyboard.press(" ")
        self.assertNotIn("m", self.hint(), "a page outside the app has no status keys")
        self.page.keyboard.press("Escape")
        self.page.evaluate("""() => ['open', 'done', 'archived'].forEach(s => bn.addCommand({ id: 'app.status.' + s,
          name: 'Status: ' + s, leader: 'm' + s[0], when: () => s !== 'open',
          run: () => { document.body.dataset.status = s; } }))""")
        self.page.keyboard.press(" ")
        group = self.hint()["m"]
        self.assertIn("Mark", group)
        self.assertEqual(self.page.evaluate("""() => [...document.querySelectorAll('.bn-lead-item')]
          .find(i => i.querySelector('kbd').textContent === 'm').querySelectorAll('.bn-lead-sub kbd').length"""), 2,
                         "the group shows its two available sub-keys")
        self.page.keyboard.press("m")
        self.assertEqual(self.hint(), {"d": "Status: done", "a": "Status: archived"}, "m lists its own keys")
        self.page.keyboard.press("o")
        self.assertIsNone(self.page.evaluate("document.body.dataset.status || null"), "Space m o is not offered")
        self.page.keyboard.press(" ")
        self.page.keyboard.press("m")
        self.page.keyboard.press("a")
        self.assertEqual(self.page.evaluate("document.body.dataset.status || null"), "archived")

    def test_esc_or_an_unbound_key_cancels(self):
        self.page_with("leader-cancel", revised=True)
        kb = self.page.keyboard
        kb.press(" ")
        self.hint()
        kb.press("Escape")
        self.assertFalse(self.page.evaluate(self.LIVE), "Esc closes the hint")
        kb.press("m")
        kb.press("r")
        self.assertGreater(self.marks(), 0, "a key after Esc is no leader key")
        kb.press(" ")
        kb.press("z")
        self.assertFalse(self.hint_shown(), "an unbound key closes the hint")
        kb.press("m")
        kb.press("r")
        self.assertGreater(self.marks(), 0)
        kb.press(" ")
        kb.press("m")
        kb.press("r")
        self.assertEqual(self.marks(), 0)

    def test_a_held_key_that_cancels_does_not_repeat_into_its_own_command(self):
        self.page_with("leader-hold", revised=True)
        kb = self.page.keyboard
        cur = self.page.evaluate("bnChanges.state().cur")
        kb.press(" ")
        kb.down("]")
        kb.down("]")  # Playwright sends a second down of a held key as an auto-repeat
        kb.down("]")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), cur, "the repeats of ] are swallowed too")
        kb.up("]")
        kb.press("]")
        kb.press("d")
        self.assertNotEqual(self.page.evaluate("bnChanges.state().cur"), cur, "after its keyup ]d is Next change again")

    def test_space_then_ctrl_d_or_f_ends_the_sequence_and_scrolls(self):
        # report.js stops the keydown on window in the capture phase, so the listener that keeps it for the
        # defaultPrevented check runs first, before report.js loads
        self.page.add_init_script("addEventListener('keydown', e => { window.lastKey = e; }, true)")
        self.page_with("leader-ctrl")
        kb = self.page.keyboard
        for key in ("d", "f"):
            self.page.evaluate("window.scrollTo(0, 0)")
            kb.press(" ")
            kb.press("Control+" + key)
            self.assertFalse(self.hint_shown(), key)
            self.assertGreater(self.page.evaluate("window.scrollY"), 0, "Ctrl+%s goes on to the Vim scroll" % key)
            self.assertTrue(self.page.evaluate("lastKey.key === '%s' && lastKey.defaultPrevented" % key),
                            "and the browser's own Ctrl+%s does not run" % key)

    def test_space_in_a_text_box_or_an_input_method_stays_text(self):
        self.page_with("leader-text", revised=True)
        kb = self.page.keyboard
        kb.press(" ")
        kb.press("n")
        kb.type(" mr")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), " mr")
        self.assertGreater(self.marks(), 0)
        self.page.evaluate("bn.review.closeNotes()")
        self.page.evaluate("""() => [[' ', true], ['m', false], ['r', false]].forEach(([key, isComposing]) =>
          document.body.dispatchEvent(new KeyboardEvent('keydown', { key, isComposing, bubbles: true, cancelable: true })))""")
        self.assertGreater(self.marks(), 0, "a Space an input method composes starts nothing")
        self.assertFalse(self.hint_shown())
        kb.press(" ")
        kb.press("m")
        kb.press("r")
        self.assertEqual(self.marks(), 0, "the same keys outside the box and the input method run Mark as read")

    def test_vim_keys_off_leave_space_to_the_browser(self):
        self.page_with("leader-off")
        kb = self.page.keyboard
        kb.press("Control+d")
        half = self.page.evaluate("window.scrollY")
        self.assertGreater(half, 300, "Ctrl+d scrolls half a page with Vim keys")
        kb.press("Control+f")
        self.assertGreater(self.page.evaluate("window.scrollY") - half, 600, "Ctrl+f scrolls a page")
        self.page.evaluate("window.scrollTo(0, 0); bn.review.vim(false)")
        kb.press(" ")
        self.page.wait_for_function("window.scrollY > 0")
        self.assertFalse(self.hint_shown(), "no hint with Vim keys off")
        kb.press("c")
        self.assertTrue(self.page.evaluate("bn.review.isOpen()"), "c alone opens the panel as before")
        y = self.page.evaluate("window.scrollY")
        kb.press("Control+d")
        self.assertEqual(self.page.evaluate("window.scrollY"), y, "Ctrl+d scrolls nothing with Vim keys off")

    def test_space_o_focuses_the_outline_to_jump(self):
        self.page_with("leader-outline")
        kb = self.page.keyboard
        in_toc = "() => !!document.activeElement.closest('#bn-toc')"
        kb.press(" ")
        kb.press("o")
        self.assertEqual(self.page.evaluate("document.activeElement.textContent"), "First")
        kb.press("j")
        kb.press("j")
        kb.press("k")
        self.assertEqual(self.page.evaluate("document.activeElement.textContent"), "Second")
        kb.press("Enter")
        self.page.wait_for_function("() => Math.abs(document.querySelectorAll('main h2')[1].getBoundingClientRect().top"
                                    " - document.querySelector('.bn-bar').offsetHeight) < 60")
        self.assertFalse(self.page.evaluate(in_toc), "Enter jumps and leaves the outline")
        self.page.set_viewport_size({"width": 700, "height": 800})
        kb.press(" ")
        kb.press("o")
        self.assertTrue(self.page.locator("#bn-toc").is_visible(), "a narrow page opens its outline")
        self.assertTrue(self.page.evaluate(in_toc))
        kb.press("Escape")
        self.assertFalse(self.page.evaluate(in_toc), "Esc leaves the outline")
        self.assertFalse(self.page.locator("#bn-toc").is_visible())

    def test_dialog_and_palette_show_the_leader_keys(self):
        self.page_with("leader-lists")
        kb = self.page.keyboard
        kb.press(" ")
        kb.press("?")
        rows = dict(self.page.evaluate("""() => [...document.querySelectorAll('.bn-keys-lead dt')].map(dt =>
          [dt.textContent.replace(/\\s+/g, ' ').trim(), dt.nextElementSibling.textContent.trim()])"""))
        self.assertEqual(rows["Space c"], "Open or close the panel")
        self.assertEqual(rows["Space ?"], "This list")
        self.assertIn("Ctrl d", rows)
        self.assertIn("Ctrl f", rows)
        kb.press("Escape")
        pal_keys = """() => { const o = [...document.querySelectorAll('.bn-pal-opt')]
          .find(o => o.querySelector('.bn-pal-name').textContent === 'Comments panel');
          return o.querySelector('.bn-pal-keys').textContent.replace(/\\s+/g, ' ').trim(); }"""
        kb.press("Control+K")
        self.assertEqual(self.page.evaluate(pal_keys), "Space c", "c alone is a Vim key with Vim keys")
        kb.press("Escape")
        self.page.evaluate("bn.review.vim(false)")
        kb.press("?")
        self.assertEqual(self.page.locator(".bn-keys-lead").count(), 0, "no leader keys without Vim keys")
        kb.press("Escape")
        kb.press("Control+K")
        self.assertEqual(self.page.evaluate(pal_keys), "c")


CURSOR_BODY = ("<h2>First</h2><p>Alpha one, two-three four.</p><p>Beta <b>bold</b>word end.</p>"
               "<ul><li>Item gamma</li><li>Item delta</li></ul>"
               "<p>Before.</p><details><summary>More</summary><p>Hidden text.</p></details><p>After.</p>"
               "<table><tr><th>Key</th><th>Value</th></tr><tr><td>Row one</td><td>x</td></tr></table>"
               "<h2>Second</h2>" + FILLER + "<p>Omega last line.</p>")
# the text before the cursor and from the cursor on, whitespace collapsed, across text nodes
CURSOR_AT = """() => { const r = bnCursor.range(); if (!r) return null;
  const all = document.createRange(); all.selectNodeContents(document.querySelector('main'));
  const a = all.cloneRange(), b = all.cloneRange(); a.setEnd(r.startContainer, r.startOffset);
  b.setStart(r.startContainer, r.startOffset);
  const t = x => x.toString().replace(/\\s+/g, ' ');
  return [t(a).slice(-30), t(b).slice(0, 30)]; }"""
PLACE = """(text) => { const w = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) { const i = n.nodeValue.indexOf(text); if (i !== -1) return bnCursor.place(n, i); }
  throw new Error('no ' + text); }"""


class PageCursor(Browser):
    """With Vim keys on, a cursor sits in main's text: h l j k w b e 0 ^ $ { } gg G and Ctrl+d Ctrl+u move it,
    / Enter puts it on a match and n N step from it, a click places it; with Vim keys off nothing of it shows."""

    def setUp(self):
        super().setUp()
        self.open(self.write(CURSOR_BODY, "cursor"))
        self.page.evaluate("bn.review.vim(true)")

    def at(self, text: str) -> None:
        self.page.evaluate(PLACE, text)

    def after(self) -> str:
        return self.page.evaluate(CURSOR_AT)[1]

    def before(self) -> str:
        return self.page.evaluate(CURSOR_AT)[0]

    def keys(self, *keys: str) -> None:
        for k in keys:
            self.page.keyboard.press(k)

    def drawn(self) -> dict:
        """The cursor element's box and the box of the character it sits on."""
        return self.page.evaluate("""() => { const c = document.querySelector('.bn-cursor'), r = bnCursor.range();
          const x = r.cloneRange(); x.setEnd(r.startContainer, r.startOffset + 1);
          const a = c.getBoundingClientRect(), b = x.getClientRects()[0];
          return {shown: c.getClientRects().length > 0 && getComputedStyle(c).visibility !== 'hidden',
                  left: a.left, top: a.top, bottom: a.bottom, charLeft: b.left, charTop: b.top}; }""")

    def test_word_motions_and_line_edges(self):
        self.at("Alpha")
        self.keys("w")
        self.assertTrue(self.after().startswith("one, two"), self.after())
        self.keys("w")
        self.assertTrue(self.after().startswith(", two"), "punctuation is a word of its own")
        self.keys("w")
        self.assertTrue(self.after().startswith("two-three"))
        self.keys("b", "b")
        self.assertTrue(self.after().startswith("one,"), self.after())
        self.keys("e")
        self.assertTrue(self.before().endswith("on") and self.after().startswith("e,"), "e stops on the last letter")
        self.keys("$")
        self.assertTrue(self.before().endswith("four") and self.after().startswith(".Beta"), "$ goes to the full stop")
        self.keys("0")
        self.assertTrue(self.after().startswith("Alpha"))
        self.keys("^", "l", "l")
        self.assertTrue(self.after().startswith("pha"), "l moves by a character")
        self.keys("h")
        self.assertTrue(self.after().startswith("lpha"))
        self.keys("3", "w")
        self.assertTrue(self.after().startswith("two-three"), "a count repeats the motion")
        self.at("Beta")
        self.keys("w")
        self.assertTrue(self.after().startswith("boldword"), self.after())
        self.keys("w")
        self.assertTrue(self.after().startswith("end."), "a bold run inside a word is part of it")
        self.keys("w", "w")
        self.assertTrue(self.after().startswith("Item gamma"), "w goes on into the next block")

    def test_lines_and_blocks(self):
        self.at("Alpha")
        self.keys("j")
        self.assertTrue(self.after().startswith("Beta"), self.after())
        self.keys("j")
        self.assertTrue(self.after().startswith("Item gamma"), self.after())
        self.keys("k", "k")
        self.assertTrue(self.after().startswith("Alpha"))
        self.at("two")
        self.keys("}")
        self.assertTrue(self.after().startswith("Beta"), self.after())
        self.keys("}", "}")
        self.assertTrue(self.after().startswith("Item delta"), "each list item is a block")
        self.keys("}", "}")
        self.assertTrue(self.after().startswith("More"), "the closed details' summary")
        self.keys("}")
        self.assertTrue(self.after().startswith("After."), "the folded text is skipped")
        self.keys("}", "}")
        self.assertTrue(self.after().startswith("Row one"), "each table row is a block")
        self.keys("{")
        self.assertTrue(self.after().startswith("Key"), self.after())
        self.at("Before")
        self.keys("j")
        self.assertTrue(self.after().startswith("More"))
        self.keys("j")
        self.assertTrue(self.after().startswith("After."), "j skips the folded text")
        self.keys("G")
        self.assertTrue(self.after().startswith("Omega last line."), self.after())
        self.assertGreater(self.page.evaluate("window.scrollY"), 1000, "the view follows the cursor down")
        d = self.drawn()
        self.assertTrue(d["shown"])
        self.assertTrue(60 < d["top"] < 800, d)
        self.keys("g", "g")
        self.assertEqual(self.after()[:2], "TF", "gg goes to the page's first text, the title")
        self.assertLess(self.page.evaluate("window.scrollY"), 50)

    def test_cursor_is_drawn_on_its_character_and_survives_a_resize(self):
        self.at("two")
        d = self.drawn()
        self.assertTrue(d["shown"])
        self.assertLess(abs(d["left"] - d["charLeft"]), 2, d)
        self.assertLess(abs(d["top"] - d["charTop"]), 4, d)
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.wait_for_timeout(100)
        d = self.drawn()
        self.assertLess(abs(d["left"] - d["charLeft"]), 2, "the cursor follows its character after a resize")
        self.assertLess(abs(d["top"] - d["charTop"]), 4, d)
        self.assertTrue(self.after().startswith("two"))

    def test_search_puts_the_cursor_on_a_match_and_n_steps_from_it(self):
        kb = self.page.keyboard
        kb.press("/")
        kb.type("item")
        kb.press("Enter")
        self.assertNotEqual(self.page.evaluate("document.activeElement.id"), "bn-q", "Enter goes back to the page")
        self.assertTrue(self.after().startswith("Item gamma"), self.after())
        cur = "document.querySelector('mark.bn-hit.current').parentNode.textContent"
        kb.press("n")
        self.assertTrue(self.after().startswith("Item delta"), self.after())
        self.assertEqual(self.page.evaluate(cur), "Item delta", "the match is the current one")
        kb.press("N")
        self.assertTrue(self.after().startswith("Item gamma"))
        self.at("Row one")
        kb.press("N")
        self.assertTrue(self.after().startswith("Item delta"), "N steps back from the cursor, not from the last match")
        self.assertEqual(self.page.evaluate(cur), "Item delta")

    def test_the_cursor_darkens_on_the_current_match_and_has_no_edge(self):
        kb = self.page.keyboard
        kb.press("/")
        kb.type("item")
        kb.press("Enter")
        cursor = self.page.locator(".bn-cursor")
        expect(cursor).to_have_class(re.compile(r"\bon-hit\b"))
        self.assertEqual(cursor.evaluate("c => getComputedStyle(c).boxShadow"), "none", "no bar on the left edge")
        self.at("Row one")
        expect(cursor).not_to_have_class(re.compile(r"\bon-hit\b"))

    def test_a_click_places_the_cursor(self):
        box = self.page.evaluate("""() => { const t = document.querySelectorAll('main p')[1].lastChild;
          const r = document.createRange(), i = t.nodeValue.indexOf('end'); r.setStart(t, i); r.setEnd(t, i + 1);
          const b = r.getBoundingClientRect(); return [b.left, b.top + b.height / 2]; }""")
        self.page.mouse.click(box[0] + 1, box[1])
        self.assertTrue(self.after().startswith("end."), self.after())
        self.keys("b")
        self.assertTrue(self.after().startswith("boldword"))

    def test_ctrl_d_and_ctrl_u_carry_the_cursor(self):
        self.at("Alpha")
        top = self.drawn()["top"]
        self.keys("Control+d")
        y = self.page.evaluate("window.scrollY")
        self.assertGreater(y, 300, "Ctrl+d still scrolls half a page")
        d = self.drawn()
        self.assertTrue(d["shown"] and 60 < d["top"] < 800, d)
        self.assertLess(abs(d["top"] - top), 40, "the cursor keeps its place on the screen")
        self.assertFalse(self.after().startswith("Alpha"), "and so moves down the text")
        self.keys("Control+u")
        self.assertLess(self.page.evaluate("window.scrollY"), y - 300, "Ctrl+u scrolls back up")
        self.assertTrue(self.after().startswith("Alpha"), self.after())

    def test_the_cursor_stays_out_of_text_boxes(self):
        kb = self.page.keyboard
        self.at("Beta")
        kb.press("c")
        self.assertFalse(self.page.evaluate("bn.review.isOpen()"), "c alone no longer opens the panel")
        kb.press("?")
        self.assertIsNone(self.page.evaluate("bn.review.dialog()"), "nor ? the shortcuts")
        kb.press(" ")
        kb.press("n")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "bn-notes", "Space n goes to the notes")
        kb.type("jjw")
        self.assertTrue(self.after().startswith("Beta"), "keys in a box leave the cursor alone")
        for _ in range(3):
            if self.page.evaluate("document.activeElement.id") != "bn-notes":
                break
            kb.press("Escape")
        self.assertNotEqual(self.page.evaluate("document.activeElement.id"), "bn-notes")
        self.assertTrue(self.after().startswith("Beta"), "Esc gives the page back with the cursor where it was")
        kb.press("w")
        self.assertTrue(self.after().startswith("boldword"))
        kb.press(" ")
        kb.press("?")
        rows = self.page.evaluate("""() => [...document.querySelectorAll('.bn-dialog-keys dt')].map(dt =>
          dt.textContent.replace(/\\s+/g, ' ').trim())""")
        for k in ["n", "c", "?", "d"]:
            self.assertNotIn(k, rows, "a bare key that Vim keys take is not listed")
        for k in ["Space c", "Ctrl u", "w b e", "{ }", "n N"]:
            self.assertIn(k, rows)

    def test_vim_keys_off_leave_the_page_as_before(self):
        p = self.write(sections("<p>Alpha one.</p><p>Beta two.</p>"), "cursor-off")
        self.open(p)
        p.write_text(page_html(sections("<p>Alpha one changed.</p><p>Beta two changed.</p>"), "cursor-off"))
        self.open(p)
        self.page.evaluate("bn.review.vim(false)")
        kb = self.page.keyboard
        self.assertEqual(self.page.locator(".bn-cursor:visible").count(), 0, "no cursor without Vim keys")
        kb.press("j")
        kb.press("k")
        self.assertEqual(self.page.evaluate("window.scrollY"), 0, "j and k do nothing")
        self.assertEqual(self.page.locator(".bn-cursor:visible").count(), 0)
        kb.press("d")
        self.assertTrue(self.page.evaluate("bnChanges.state().on"), "d shows the changes, which start off")
        kb.press("c")
        self.assertTrue(self.page.evaluate("bn.review.isOpen()"), "c opens the panel")
        kb.press("n")
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "bn-notes", "n goes to the notes")
        self.page.evaluate("document.activeElement.blur()")
        kb.press("?")
        self.assertIsNotNone(self.page.evaluate("bn.review.dialog()"), "? shows the shortcuts")
        self.page.evaluate("bn.review.vim(true)")
        self.assertEqual(self.page.locator(".bn-cursor:visible").count(), 1, "the cursor shows with Vim keys")

    def spot(self) -> list:
        """The cursor's text node and offset in it."""
        return self.page.evaluate("() => { const r = bnCursor.range(); return [r.startContainer.nodeValue, r.startOffset]; }")

    def test_after_a_wheel_scroll_the_keys_start_from_the_screen(self):
        self.open(self.write(CURSOR_BODY + FILLER * 3, "cursor-long", "long.html"))
        self.page.evaluate("bn.review.vim(true)")
        self.at("Alpha")
        self.page.mouse.move(600, 400)
        self.page.mouse.wheel(0, 2500)
        self.page.wait_for_function("window.scrollY > 2000")
        self.page.wait_for_timeout(200)
        y = self.page.evaluate("window.scrollY")
        self.keys("Control+d")
        self.assertGreater(self.page.evaluate("window.scrollY"), y + 200, "Ctrl+d goes on down from where the reader is")
        d = self.drawn()
        self.assertTrue(d["shown"] and 60 < d["top"] < 800, d)
        self.page.mouse.wheel(0, 1500)
        self.page.wait_for_timeout(300)
        y = self.page.evaluate("window.scrollY")
        self.keys("j")
        self.assertEqual(self.page.evaluate("window.scrollY"), y, "j moves within the visible text")
        d = self.drawn()
        self.assertTrue(d["shown"] and 60 < d["top"] < 800, d)

    def test_a_wide_table_scrolls_itself_to_show_the_cursor(self):
        def cells(r: int) -> str:
            return "".join(f"<td>r{r}c{c}</td>" for c in range(13))

        head = "<tr>" + "".join(f"<th>H{c}</th>" for c in range(13)) + "</tr>"
        body = "<p>Before.</p><table>" + head + "".join(f"<tr>{cells(r)}</tr>" for r in range(45)) + "</table><p>After.</p>"
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.open(self.write(body, "cursor-table", "table.html"))
        self.page.evaluate("bn.review.vim(true)")
        pane = "document.querySelector('.bn-table')"
        self.assertTrue(self.page.evaluate(pane + ".scrollWidth > " + pane + ".clientWidth"), "the table scrolls sideways")
        self.at("r0c0")
        self.keys("1", "2", "w")
        self.assertTrue(self.after().startswith("r0c12"), self.after())
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390, "the page does not widen")
        self.assertGreater(self.page.evaluate(pane + ".scrollLeft"), 0, "the table scrolls to the cursor")
        box = self.page.evaluate(pane + ".getBoundingClientRect().toJSON()")
        d = self.drawn()
        self.assertTrue(d["shown"] and box["left"] <= d["left"] < box["right"], [d, box])
        self.keys(*["}"] * 40)
        self.assertTrue(self.after().startswith("r40c0"), self.after())
        self.assertGreater(self.page.evaluate(pane + ".scrollTop"), 0, "the table scrolls down to the cursor")
        box = self.page.evaluate(pane + ".getBoundingClientRect().toJSON()")
        d = self.drawn()
        self.assertTrue(d["shown"] and box["top"] < d["top"] < box["bottom"], [d, box])
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)

    def test_spaces_code_lines_counts_and_hidden_text(self):
        self.open(self.write("<p>a b</p><pre>  abc  </pre><pre>abcd\nwxyz\nqrst</pre><p>x\U0001F9EAy</p>"
                             "<p>shown <span style='visibility:hidden'>secret</span> "
                             "<span contenteditable>typed</span> tail</p>", "cursor-spaces", "spaces.html"))
        self.page.evaluate("bn.review.vim(true)")
        self.at("a b")
        self.keys("l")
        self.assertEqual(self.spot(), ["a b", 1], "a space is a place for the cursor")
        self.keys("l", "h")
        self.assertEqual(self.spot(), ["a b", 1], "h from b stops on the space")
        self.at("abc")
        self.keys("0")
        self.assertEqual(self.spot(), ["  abc  ", 0], "0 goes to column 0 of a code line")
        self.keys("^")
        self.assertEqual(self.spot(), ["  abc  ", 2], "^ skips the indentation")
        self.keys("$")
        self.assertEqual(self.spot(), ["  abc  ", 6], "$ goes to the line's last character")
        code = "abcd\nwxyz\nqrst"
        self.at("abcd")
        self.keys("l", "l", "j")
        self.assertEqual(self.spot(), [code, 7], "j keeps the column")
        self.keys("j", "k")
        self.assertEqual(self.spot(), [code, 7], "j then k comes back to the same column")
        self.keys("k", "2", "$")
        self.assertEqual(self.spot(), [code, 8], "2$ goes to the end of the next line")
        self.at("x\U0001F9EA")
        self.keys("l")
        self.assertEqual(self.spot()[1], 1)
        self.keys("l")
        self.assertEqual(self.spot()[1], 3, "l steps over the whole emoji")
        self.keys("h")
        self.assertEqual(self.spot()[1], 1)
        self.at("shown")
        self.keys("w")
        self.assertTrue(self.after().startswith("tail"), "w skips invisible and editable text: " + self.after())
        self.keys("g", "g", "3", "G")
        self.assertEqual(self.spot(), ["  abc  ", 2], "3G goes to the third block")


FIG = ('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200">'
       '<rect width="400" height="200" fill="%23ccd"/></svg>')
VISUAL_BODY = ("<h2>First</h2><p>Alpha one, two-three four.</p><p>Beta <b>bold</b>word end.</p>"
               "<p>See <a href='#target'>the link</a> here.</p>"
               f"<figure class='fig'><img src='{FIG}' alt=''><figcaption>Figure caption.</figcaption></figure>"
               "<p>Gamma five six.</p><p id='target'>Target paragraph.</p>"
               "<h2>Second</h2>" + FILLER + "<p>Omega last line.</p>")
# a comment on the first occurrence of text, through the same anchor code as a selection
ADD = """([text, body]) => { const w = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) { const i = n.nodeValue.indexOf(text); if (i === -1) continue;
    const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + text.length);
    return bn.review.addForRange(r, body).id; }
  throw new Error('no ' + text); }"""
SELECTED = "() => getSelection().toString().replace(/\\s+/g, ' ').trim()"
NEW_KEYS = ["visual", "visual.block", "visual.comment", "visual.copy", "comment.next", "comment.prev", "cursor.open",
            "comment.delete", "comment.undo"]


class PageVisual(Browser):
    """With Vim keys on, v and V select from the page cursor, c or Enter comments on the selection like a mouse
    selection, y copies it, ]c [c step through the comments, Enter acts on what the cursor is on, dd deletes the
    comment under the cursor and u brings it back."""

    at, keys, after = PageCursor.at, PageCursor.keys, PageCursor.after

    def setUp(self):
        super().setUp()
        self.open(self.write(VISUAL_BODY, "visual"))
        self.page.evaluate("bn.review.vim(true)")

    def comments(self) -> list:
        return self.page.evaluate("bn.review.comments()")

    def when(self) -> dict:
        return self.page.evaluate("ids => Object.fromEntries(bn.commands.filter(c => ids.includes(c.id))"
                                  ".map(c => [c.id, c.when()]))", NEW_KEYS)

    def test_v_w_c_comments_like_a_mouse_selection(self):
        # the mouse: from the left half of A in Alpha to the right half of the o in one
        box = """([text, i]) => { const w = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
          let n; while ((n = w.nextNode())) { const j = n.nodeValue.indexOf(text); if (j === -1) continue;
            const r = document.createRange(); r.setStart(n, j + i); r.setEnd(n, j + i + 1); return r.getBoundingClientRect().toJSON(); } }"""
        a, o = self.page.evaluate(box, ["Alpha", 0]), self.page.evaluate(box, ["Alpha one", 6])
        y = (a["top"] + a["bottom"]) / 2
        self.page.mouse.move(a["left"] + 1, y)
        self.page.mouse.down()
        self.page.mouse.move(o["right"] - 1, y, steps=5)
        self.page.mouse.up()
        self.assertEqual(self.page.evaluate(SELECTED), "Alpha o")
        self.page.click(".anno-add")
        self.page.keyboard.type("Note")
        self.page.keyboard.press("Control+Enter")
        mouse = self.comments()
        export = self.page.evaluate("bn.review.markdown()")
        self.assertEqual(len(mouse), 1)
        self.page.click("mark.anno")
        self.page.click(".anno-pop .danger")
        self.assertEqual(self.comments(), [])

        self.at("Alpha")
        self.keys("v", "w")
        self.assertEqual(self.page.evaluate(SELECTED), "Alpha o", "v selects from the cursor to the character it moved to")
        self.assertTrue(self.when()["visual.comment"])
        self.keys("c")
        self.assertTrue(self.page.evaluate("document.activeElement === bn.review.editor().querySelector('textarea')"),
                        "the comment box opens with the focus")
        self.assertEqual(self.page.evaluate("bn.review.editor().querySelector('textarea').value"), "",
                         "the c that opened it is not typed into it")
        self.page.keyboard.type("Note")
        self.page.keyboard.press("Control+Enter")
        keyed = self.comments()

        def drop(c: dict) -> dict:
            return {k: v for k, v in c.items() if k not in ("id", "created")}

        self.assertEqual([drop(c) for c in keyed], [drop(c) for c in mouse], "the same anchor and quote")
        self.assertEqual(self.page.evaluate("bn.review.markdown()"), export, "the same export")
        self.assertFalse(self.when()["visual.comment"], "commenting leaves visual mode")

    def test_V_selects_whole_blocks_and_y_copies(self):
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        self.at("two-three")
        self.keys("V")
        self.assertEqual(self.page.evaluate(SELECTED), "Alpha one, two-three four.", "V takes the whole block")
        self.keys("j")
        self.assertEqual(self.page.evaluate(SELECTED), "Alpha one, two-three four. Beta boldword end.")
        self.keys("Enter")
        self.assertIsNotNone(self.page.evaluate("bn.review.editor()"), "Enter comments too")
        self.page.keyboard.type("Both")
        self.page.keyboard.press("Control+Enter")
        quote = self.comments()[0]["quote"]
        self.assertTrue(quote.startswith("Alpha one") and quote.endswith("word end."), quote)
        self.at("Gamma")
        self.keys("v", "e", "y")
        self.assertEqual(self.page.evaluate("window.copied"), "Gamma")
        self.assertEqual(self.page.evaluate(SELECTED), "", "y leaves visual mode")
        self.keys("v", "l")
        self.assertEqual(self.page.evaluate(SELECTED), "Ga")
        self.keys("Escape")
        self.assertEqual(self.page.evaluate(SELECTED), "", "Esc leaves visual mode")
        self.keys("V", "V")
        self.assertEqual(self.page.evaluate(SELECTED), "", "a second V leaves too")
        self.keys("l")
        self.assertTrue(self.after().startswith("mma"), "the cursor moves on its own again")

    def test_mod_shift_m_in_visual_mode_leaves_it(self):
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        self.at("Gamma")
        self.keys("v", "e", "Control+Shift+M")
        self.assertIsNotNone(self.page.evaluate("bn.review.editor()"), "the comment box opens")
        self.keys("Escape", "Escape")  # Vim's normal mode in the box, then the box closes
        self.assertIsNone(self.page.evaluate("bn.review.editor()"))
        self.assertFalse(self.when()["visual.copy"], "commenting left visual mode")
        self.keys("y")
        self.assertIsNone(self.page.evaluate("window.copied"))
        self.assertNotIn("Copied", self.page.evaluate("document.querySelector('.bn-toast').textContent"))

    def test_the_palette_offers_comment_on_the_selection_once_in_visual_mode(self):
        self.at("Gamma")
        self.keys("v", "e", "Control+k")
        names = self.page.evaluate("[...document.querySelectorAll('.bn-pal-opt .bn-pal-name')].map(n => n.textContent)")
        self.assertEqual(names.count("Comment on the selection"), 1, names)

    def test_bracket_c_steps_through_comments_in_page_order(self):
        for text in ["Omega", "Beta", "Gamma five"]:  # stored out of page order
            self.page.evaluate(ADD, [text, "x"])
        self.at("Alpha")
        self.keys("]", "c")
        self.assertTrue(self.after().startswith("Beta"), self.after())
        self.keys("]", "c")
        self.assertTrue(self.after().startswith("Gamma"), self.after())
        self.keys("]", "c")
        self.assertTrue(self.after().startswith("Omega"), self.after())
        self.assertTrue(self.page.evaluate("""() => { const r = [...document.querySelectorAll('mark.anno')]
          .find(m => m.textContent === 'Omega').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }"""),
                        "the page scrolls to it")
        self.keys("[", "c")
        self.assertTrue(self.after().startswith("Gamma"), self.after())
        self.at("five")
        self.keys("[", "c")
        self.assertTrue(self.after().startswith("Gamma"), "[c inside a passage goes to its start")
        self.keys("[", "c")
        self.assertTrue(self.after().startswith("Beta"), self.after())
        self.assertFalse(self.when()["comment.prev"], "no comment before the first one")

    def test_bracket_c_opens_a_folded_section_and_back(self):
        self.page.evaluate(ADD, ["Beta", "x"])
        self.page.evaluate(ADD, ["Omega", "y"])
        omega = "[...document.querySelectorAll('mark.anno')].find(m => m.textContent === 'Omega').getClientRects().length > 0"
        self.page.evaluate("document.querySelectorAll('main .bn-fold')[1].click()")  # folds Second; focus stays on body
        self.assertFalse(self.page.evaluate(omega))
        self.at("Gamma")
        self.keys("]", "c")
        self.assertTrue(self.after().startswith("Omega"), self.after())
        self.assertTrue(self.page.evaluate(omega), "the section opens")
        self.keys("[", "c")
        self.assertTrue(self.after().startswith("Beta"), self.after())

    def test_bracket_c_opens_closed_details_and_back(self):
        self.open(self.write("<h2>First</h2><p>Alpha one.</p><p>Beta two.</p><details><summary>More</summary>"
                             "<p>Delta inside.</p></details><p>Text after the details.</p>", "visual-details"))
        self.page.evaluate("bn.review.vim(true)")
        self.page.evaluate(ADD, ["Beta", "x"])
        self.page.evaluate(ADD, ["Delta", "y"])
        self.at("Alpha")
        self.keys("]", "c", "]", "c")
        self.assertTrue(self.page.evaluate("document.querySelector('details').open"), "the details open")
        self.assertTrue(self.after().startswith("Delta"), self.after())
        self.keys("[", "c")
        self.assertTrue(self.after().startswith("Beta"), self.after())

    def test_keys_work_after_a_click_on_a_fold_chevron_or_a_link(self):
        self.page.evaluate(ADD, ["Beta", "x"])
        self.page.focus("main a[href='#target']")
        self.at("Alpha")
        self.keys("]", "c")
        self.assertTrue(self.after().startswith("Beta"), "]c goes to the comment with the focus on a link")
        self.page.click("main .bn-fold")
        self.page.click("main .bn-fold")  # folds First and opens it again; the chevron keeps the focus
        self.assertTrue(self.page.evaluate("document.activeElement.matches('main .bn-fold')"))
        self.at("Gamma")
        self.keys("v", "l")
        self.assertEqual(self.page.evaluate(SELECTED), "Ga", "v selects with the focus on the chevron")

    def test_enter_on_a_focused_link_or_chevron_keeps_its_default(self):
        self.page.evaluate(ADD, ["Beta", "x"])
        self.at("Beta")
        self.page.focus("main a[href='#target']")
        self.keys("Enter")
        self.assertIsNone(self.page.evaluate("bn.review.editor()"), "the comment under the cursor stays closed")
        self.assertEqual(self.page.evaluate("location.hash"), "#target", "Enter follows the focused link")
        beta = "document.querySelector('mark.anno').getClientRects().length > 0"
        self.assertTrue(self.page.evaluate(beta))
        self.at("Beta")
        self.page.focus("main .bn-fold")
        self.keys("Enter")
        self.assertIsNone(self.page.evaluate("bn.review.editor()"))
        self.assertFalse(self.page.evaluate(beta), "Enter folds the section of the focused chevron")

    def revised(self, doc_id: str) -> None:
        """VISUAL_BODY read once, then revised in Alpha and Omega, with Vim keys and a comment on Gamma ahead."""
        p = self.write(VISUAL_BODY, doc_id)
        self.open(p)
        changed = VISUAL_BODY.replace("Alpha one,", "Alpha one changed,").replace("Omega last", "Omega changed last")
        p.write_text(page_html(changed, doc_id))
        self.open(p)
        self.page.evaluate("bn.review.vim(true)")
        self.page.evaluate(ADD, ["Gamma five", "x"])
        self.at("Alpha")

    def test_bracket_d_steps_through_the_changes_at_once(self):
        self.revised("visual-changes")
        self.keys("]", "d")
        self.page.wait_for_function("bnChanges.state().cur === 0", timeout=200)
        self.keys("]", "d")
        self.page.wait_for_function("bnChanges.state().cur === 1", timeout=200)
        self.keys("[", "d")
        self.page.wait_for_function("bnChanges.state().cur === 0", timeout=200)
        self.keys("]")
        self.page.wait_for_timeout(1200)
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), 0, "a lone ] waits for its second key")
        keys = "Object.fromEntries(bn.commands.map(c => [c.id, c.keys]))"
        self.assertEqual([self.page.evaluate(keys)[i] for i in ["changes.next", "changes.prev"]], [["]d"], ["[d"]])
        self.keys("Escape", " ", "?")
        rows = dict(self.page.evaluate("""() => [...document.querySelectorAll('.bn-keys dt')].map(dt =>
          [dt.textContent.replace(/\\s+/g, ' ').trim(), dt.nextElementSibling.textContent.trim()])"""))
        self.assertEqual(rows["]d [d"], "Next or previous change since your last read")
        self.assertNotIn("] [", rows)
        self.keys("Escape", "Control+K")
        self.page.keyboard.type("next change")
        self.assertEqual(self.page.evaluate("""() => [...document.querySelectorAll('.bn-pal-opt')]
          .find(o => o.querySelector('.bn-pal-name').textContent === 'Next change')
          .querySelector('.bn-pal-keys').textContent.trim()"""), "]d")
        self.keys("Escape")
        self.page.evaluate("bn.review.vim(false)")
        self.assertEqual(self.page.evaluate(keys)["changes.next"], ["]"])

    def test_a_bracket_then_another_key_steps_no_change(self):
        self.revised("visual-bracket-j")
        self.keys("]", "j")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), -1)
        self.keys("[", "j")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), -1)

    def test_with_vim_keys_off_a_bracket_steps_at_once(self):
        self.revised("visual-bracket-off")
        self.page.evaluate("bn.review.vim(false)")
        self.keys("]")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), 0)
        self.keys("]")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), 1)
        self.keys("[")
        self.assertEqual(self.page.evaluate("bnChanges.state().cur"), 0)

    def test_dd_deletes_the_comment_and_u_restores_it(self):
        self.page.evaluate(ADD, ["Beta", "first"])
        self.page.evaluate(ADD, ["Gamma five", "Keep me"])
        before = self.comments()
        self.at("Alpha")
        self.keys("d", "d")
        self.assertEqual(self.comments(), before, "dd off a comment deletes nothing")
        self.at("five")
        self.assertTrue(self.when()["comment.delete"])
        self.assertFalse(self.when()["comment.undo"])
        self.keys("d", "d")
        self.assertEqual([c["body"] for c in self.comments()], ["first"])
        self.assertEqual(self.page.locator("mark.anno").count(), 1)
        self.assertTrue(self.when()["comment.undo"])
        self.keys("u")
        self.assertEqual(self.comments(), before, "u brings back the comment with its text and anchor")
        self.assertEqual(self.page.locator("mark.anno").count(), 2)
        self.assertFalse(self.when()["comment.undo"])

    def test_u_restores_a_comment_deleted_with_the_mouse(self):
        self.page.evaluate(ADD, ["Beta", "first"])
        self.page.evaluate(ADD, ["Gamma five", "Keep me"])
        before = self.comments()
        self.page.click("mark.anno >> text=Gamma five")
        self.page.click(".anno-pop .danger")
        self.assertEqual([c["body"] for c in self.comments()], ["first"])
        self.assertTrue(self.when()["comment.undo"])
        self.keys("u")
        self.assertEqual(self.comments(), before, "u brings back the comment the popover's Delete removed")
        self.assertEqual(self.page.locator("mark.anno").count(), 2)

    def test_enter_follows_a_link_opens_a_comment_and_enlarges_a_figure(self):
        self.page.evaluate(ADD, ["Beta", "Note B"])
        self.at("the link")
        self.keys("Enter")
        self.assertEqual(self.page.evaluate("location.hash"), "#target")
        self.at("Beta")
        self.keys("Enter")
        self.assertTrue(self.page.evaluate("""() => { const t = bn.review.editor().querySelector('textarea');
          return document.activeElement === t && t.value === 'Note B'; }"""), "the comment opens for editing")
        self.keys("Escape", "Escape")  # the box starts in insert mode: Esc to normal, then Esc closes it
        self.assertIsNone(self.page.evaluate("bn.review.editor()"))
        self.at("Figure caption")
        self.keys("Enter")
        self.assertTrue(self.page.is_visible("#bn-lightbox .lb-media"), "the figure opens as on a click")
        self.keys("Escape")
        self.at("Gamma")
        self.assertFalse(self.when()["cursor.open"], "plain text has nothing to open")

    def test_typing_in_the_comment_box_keeps_the_keys(self):
        self.page.evaluate(ADD, ["Beta", "B"])
        self.at("Beta")
        self.keys("Enter")
        self.page.keyboard.type(" v V y c dd u ]c [c")
        self.page.keyboard.press("Enter")
        self.assertEqual(self.page.evaluate("bn.review.editor().querySelector('textarea').value"), "B v V y c dd u ]c [c\n")
        self.assertEqual([c["body"] for c in self.comments()], ["B"])
        self.assertEqual(self.page.evaluate(SELECTED), "")

    def test_new_keys_are_commands_with_their_keys(self):
        self.page.evaluate(ADD, ["Beta", "B"])
        self.at("Beta")
        w = self.when()
        self.assertTrue(w["visual"] and w["visual.block"] and w["cursor.open"] and w["comment.delete"])
        self.assertFalse(w["visual.comment"] or w["visual.copy"] or w["comment.undo"] or w["comment.next"])
        keys = self.page.evaluate("Object.fromEntries(bn.commands.map(c => [c.id, c.keys]))")
        self.assertEqual([keys[i] for i in NEW_KEYS],
                         [["v"], ["V"], ["c", "Enter"], ["y"], ["]c"], ["[c"], ["Enter"], ["dd"], ["u"]])
        self.keys(" ", "?")
        rows = self.page.evaluate("[...document.querySelectorAll('.bn-keys dt')].map(dt => dt.textContent.replace(/\\s+/g, ' ').trim())")
        for k in ["v", "V", "c or Enter", "y", "]c [c", "Enter", "dd", "u"]:
            self.assertIn(k, rows)

    def test_with_vim_keys_off_the_keys_do_nothing(self):
        self.page.evaluate("bn.review.vim(false)")
        self.page.evaluate(ADD, ["Beta", "B"])
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        for k in ["v", "w", "V", "y", "Enter", "d", "d", "u", "]"]:
            self.page.keyboard.press(k)
        self.assertEqual(self.page.evaluate(SELECTED), "")
        self.assertIsNone(self.page.evaluate("bn.review.editor()"))
        self.assertIsNone(self.page.evaluate("window.copied"))
        self.assertEqual(len(self.comments()), 1)
        self.assertFalse(any(self.when().values()))
        keyed = self.page.evaluate("bn.commands.filter(c => c.keys.length).map(c => c.id)")
        self.assertFalse(set(keyed) & set(NEW_KEYS), "no new key in bn.commands")
        self.page.keyboard.press("?")
        rows = self.page.evaluate("[...document.querySelectorAll('.bn-keys dt')].map(dt => dt.textContent.trim())")
        self.assertNotIn("v", rows)
        self.assertNotIn("dd", rows)


SECTIONS_BODY = ("<h2>Alpha</h2><p>Alpha body one.</p><h3>Alpha sub</h3><p>Sub body.</p>"
                 "<h2>Beta</h2><p>Beta body.</p>" + QuestionCards.SINGLE + "<p>Between cards.</p>" + QuestionCards.MULTI +
                 "<div class='question' data-id='free' data-type='text'><p class='q-text'>Anything else?</p></div>"
                 + FILLER + "<h2>Gamma</h2><p>Gamma end.</p>")
# the block the page cursor sits in, as its text
WHERE = """() => { const r = bnCursor.range(); if (!r) return null;
  const e = r.startContainer.parentElement.closest('h2, h3, p, li'); return e && e.textContent.trim(); }"""
# what has the focus: its tag and its option value or class
FOCUS = """() => { const a = document.activeElement;
  return a.tagName === 'INPUT' ? 'input ' + a.value : a.tagName.toLowerCase() + (a.className ? '.' + a.className : ''); }"""
SECTION_KEYS = ["section.next", "section.prev", "fold.toggle", "fold.all", "unfold.all", "question.next", "question.prev",
                "question.enter", "question.down", "question.up", "question.choose", "question.other", "question.comment",
                "question.leave"]


class PageSections(Browser):
    """With Vim keys on, [[ ]] go to the previous or next section heading, za folds the cursor's section, zM and zR
    fold or open them all, [q ]q go to the question cards, i or Enter enters one, and in it j k move between the
    options, Space chooses, i types an own one, gc comments and Esc gives the keys back to the page cursor."""

    at, keys, after = PageCursor.at, PageCursor.keys, PageCursor.after

    def setUp(self):
        super().setUp()
        self.open(self.write(SECTIONS_BODY, "sections"))
        self.page.evaluate("bn.review.vim(true)")

    def where(self) -> str:
        return self.page.evaluate(WHERE)

    def focus(self) -> str:
        return self.page.evaluate(FOCUS)

    def folded(self) -> list:
        return self.page.evaluate("bnFold.state()")

    def answers(self) -> dict:
        return self.page.evaluate("bn.review.answers()")

    def when(self) -> dict:
        return self.page.evaluate("ids => Object.fromEntries(bn.commands.filter(c => ids.includes(c.id))"
                                  ".map(c => [c.id, c.when()]))", SECTION_KEYS)

    def test_brackets_step_through_the_headings_and_skip_a_folded_body(self):
        self.at("Alpha body")
        self.keys("]", "]")
        self.assertEqual(self.where(), "Alpha sub")
        self.keys("]", "]")
        self.assertEqual(self.where(), "Beta")
        self.keys("]", "]")
        self.assertEqual(self.where(), "Gamma", "past the cards and the long paragraph")
        top = self.page.evaluate("document.getElementById('gamma').getBoundingClientRect().top")
        self.assertTrue(0 <= top < self.page.viewport_size["height"], "the page scrolled to the heading")
        self.keys("[", "[")
        self.assertEqual(self.where(), "Beta")
        self.at("Sub body")
        self.keys("[", "[")
        self.assertEqual(self.where(), "Alpha sub", "from a body, [[ goes to its own heading first")
        self.page.evaluate("document.querySelector('#alpha .bn-fold').click()")
        self.at("Gamma end")
        for want in ["Gamma", "Beta", "Alpha", "Alpha"]:
            self.keys("[", "[")
            self.assertEqual(self.where(), want, "a folded heading counts, its hidden subsection does not")
        self.keys("]", "]")
        self.assertEqual(self.where(), "Beta")

    def test_za_folds_the_section_and_takes_the_cursor_out_of_its_body(self):
        self.at("Sub body")
        self.keys("z", "a")
        self.assertEqual(self.folded(), ["alpha-sub"], "the innermost section, as its chevron")
        self.assertEqual(self.page.get_attribute("#alpha-sub .bn-fold", "aria-expanded"), "false")
        self.assertEqual(self.where(), "Alpha sub", "the cursor moved to the heading, not on to the next text")
        self.keys("z", "a")
        self.assertEqual(self.folded(), [])
        self.assertEqual(self.where(), "Alpha sub")
        self.at("Beta body")
        self.keys("z", "a")
        self.assertEqual(self.folded(), ["beta"])
        self.assertEqual(self.where(), "Beta")
        self.keys("j")
        self.assertEqual(self.where(), "Gamma", "the folded body is out of the cursor's way")

    def test_zM_folds_every_section_and_zR_opens_them(self):
        self.at("Sub body")
        self.keys("z", "M")
        self.assertEqual(sorted(self.folded()), ["alpha", "alpha-sub", "beta", "gamma"])
        self.assertEqual(self.where(), "Alpha", "to the outermost folded heading: Alpha sub is hidden too")
        self.keys("]", "]")
        self.assertEqual(self.where(), "Beta")
        self.keys("z", "R")
        self.assertEqual(self.folded(), [])
        self.assertEqual(self.where(), "Beta")
        self.keys("[", "[")
        self.assertEqual(self.where(), "Alpha sub")

    def test_q_brackets_enter_a_card_and_choose_by_keyboard(self):
        self.at("Beta body")
        self.assertFalse(self.when()["question.down"])
        self.keys("]", "q")
        self.assertEqual(self.where(), "Which queue?")
        self.assertTrue(self.when()["question.enter"])
        self.keys("i")
        self.assertEqual(self.focus(), "input postgres")
        self.assertTrue(self.when()["question.down"])
        self.assertFalse(self.when()["question.next"], "the page keys wait while a card has the keys")
        self.keys("j")
        self.assertEqual(self.focus(), "input RQ with Redis")
        self.assertEqual(self.answers(), {}, "j moves, it does not choose as an arrow key would")
        self.keys("Space")
        self.assertEqual(self.answers()["queue"]["choice"], ["RQ with Redis"])
        self.keys("k", "Space")
        self.assertEqual(self.answers()["queue"]["choice"], ["postgres"], "a radio selects")
        self.keys("Escape", "]", "q")
        self.assertEqual(self.where(), "Which tools?")
        self.keys("Enter")
        self.assertEqual(self.focus(), "input Alpha")
        self.keys("Space", "j", "j", "Space", "k", "Space", "Space")
        self.assertEqual(self.answers()["tools"]["choice"], ["Alpha", "Gamma"], "a checkbox toggles")
        self.keys("Escape", "[", "q")
        self.assertEqual(self.where(), "Which queue?")

    def test_q_brackets_open_the_fold_that_hides_the_card(self):
        for width in (1280, 390):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.reload()
                self.page.wait_for_selector(".bn-bar")
                self.page.evaluate("bn.review.vim(true)")
                self.page.evaluate("document.querySelector('#beta .bn-fold').click()")
                self.assertEqual(self.folded(), ["beta"])
                self.at("Sub body")
                self.keys("]", "q")
                self.assertEqual(self.folded(), [])
                self.assertEqual(self.where(), "Which queue?", "on the card, not the next text past it")
                self.page.evaluate("document.querySelector('#beta .bn-fold').click()")
                self.at("Gamma end")
                self.keys("[", "q")
                self.assertEqual(self.folded(), [])
                self.assertEqual(self.where(), "Anything else?")

    def test_i_types_an_own_option_and_gc_comments_on_the_option(self):
        self.at("Beta body")
        self.keys("]", "q", "i", "j", "g", "c")
        self.assertEqual(self.focus(), "textarea.q-opt-note")
        self.page.keyboard.type("Needs ops")
        self.keys("Escape", "Escape")
        self.assertEqual(self.answers()["queue"]["optNotes"], {"RQ with Redis": "Needs ops"})
        self.assertEqual(self.focus(), "body", "Esc still leaves the box")
        self.keys("i", "i")
        self.assertEqual(self.focus(), "textarea.q-other-text", "i on any option goes to Other")
        self.page.keyboard.type("Kafka")
        self.keys("Enter")
        self.assertEqual(self.answers()["queue"]["choice"], ["Kafka"])
        self.keys("Escape")
        self.assertEqual(self.focus(), "body")
        self.assertEqual(self.where(), "Which queue?", "the page cursor is back on the card")
        self.keys("]", "]")
        self.assertEqual(self.where(), "Gamma", "and the page keys work again")

    def test_the_card_keys_work_from_remove_and_space_and_enter_press_it(self):
        tools = self.page.locator(".question[data-id='tools']")
        ob = tools.get_by_role("textbox", name="Your own option")
        for text in ("Delta", "Epsilon", "Zeta"):
            ob.fill(text)
            ob.press("Enter")

        def remove(text: str):
            return tools.get_by_role("button", name=f"Remove {text}")

        remove("Delta").focus()
        self.assertTrue(self.when()["question.down"])
        self.keys("j")
        self.assertEqual(self.focus(), "input Epsilon")
        remove("Delta").focus()
        self.keys("k")
        self.assertEqual(self.focus(), "input Gamma")
        remove("Delta").focus()
        self.keys("Escape")
        self.assertEqual(self.focus(), "body")
        self.assertEqual(self.where(), "Which tools?", "Esc gives the keys back to the page cursor, on the card")
        self.assertEqual(self.answers()["tools"]["added"], ["Delta", "Epsilon", "Zeta"])
        remove("Delta").focus()
        self.keys("Space")
        self.assertEqual(self.answers()["tools"]["added"], ["Epsilon", "Zeta"], "Space presses the button, it does not choose")
        remove("Zeta").focus()
        self.keys("Enter")
        self.assertEqual(self.answers()["tools"]["added"], ["Epsilon"])

    def test_a_text_card_types_its_keys_into_the_box(self):
        self.at("Beta body")
        self.keys("]", "q", "]", "q", "]", "q")
        self.assertEqual(self.where(), "Anything else?")
        self.keys("i")
        self.assertEqual(self.focus(), "textarea.q-input")
        self.page.keyboard.type("j k i")
        self.keys("Control+Enter")
        self.assertEqual(self.answers()["free"]["text"], "j k i")
        self.assertEqual(self.focus(), "body", "Ctrl+Enter still leaves the box")

    def test_the_dialog_and_palette_offer_the_keys_where_they_apply(self):
        self.at("Beta body")
        self.keys("Space", "?")
        rows = self.page.evaluate("[...document.querySelectorAll('.bn-keys dt')].map(dt => dt.textContent.trim())")
        self.assertIn("]] [[", rows)
        self.assertIn("za", rows)
        self.assertIn("gc", rows)
        self.keys("Escape", "]", "q", "i")
        self.page.keyboard.press("Control+k")
        names = self.page.evaluate("[...document.querySelectorAll('.bn-pal-name')].map(n => n.textContent)")
        self.assertIn("Comment on the option", names)
        self.assertNotIn("Next section", names)
        self.page.keyboard.type("comment on the option")
        self.keys("Enter")
        self.assertEqual(self.focus(), "textarea.q-opt-note", "run from the palette, on the option that had the focus")

    def test_with_vim_keys_off_the_cards_keep_their_keys(self):
        self.page.evaluate("bn.review.vim(false)")
        keyed = self.page.evaluate("bn.commands.filter(c => c.keys.length).map(c => c.id)")
        self.assertFalse(set(keyed) & set(SECTION_KEYS), "no new key in bn.commands")
        first = self.page.locator(".question[data-id='queue'] input").first
        first.focus()
        self.keys("j", "i", "g", "c")
        self.assertEqual(self.focus(), "input postgres")
        self.keys("Space")
        self.assertEqual(self.answers()["queue"]["choice"], ["postgres"])
        self.keys("ArrowDown")
        self.assertEqual(self.answers()["queue"]["choice"], ["RQ with Redis"], "the arrow keys choose a radio, as before")
        self.keys("Escape")
        self.assertEqual(self.focus(), "input RQ with Redis")
        self.page.evaluate("document.activeElement.blur()")
        self.keys("z", "M", "]", "]")
        self.assertEqual(self.folded(), [])


class InApp(Browser):
    """A page in the built app (apps/ui/dist) served by `tidemark serve` against a temporary roots and lessons
    folder; DOC_ID names the page, EXTRA adds pages (file name: html) to the same root."""

    DOC_ID = "in-app"
    EXTRA: dict[str, str] = {}

    def setUp(self):
        super().setUp()
        docs = self.dir / "docs"
        docs.mkdir()
        (docs / "page.html").write_text(
            f'<!DOCTYPE html><html lang="en" data-doc-id="{self.DOC_ID}"><head><meta charset="utf-8"><title>Page</title>'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            '</head><body><main><h1>Page</h1><p>Text.</p></main></body></html>')
        for name, html in self.EXTRA.items():
            (docs / name).write_text(html)
        self.lessons = self.dir / "lessons"
        self._env = mock.patch.dict(os.environ, {"HOME": str(self.dir)})
        self._env.start()
        self._quiet = mock.patch.object(app.Handler, "log_message", lambda *a: None)
        self._quiet.start()
        cfg = config.Config(path=self.dir / "config.toml", exists=False, roots={"documents": docs}, lessons_dir=self.lessons)
        self.srv, _ = app.build(cfg, "127.0.0.1", 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self._quiet.stop()
        self._env.stop()
        super().tearDown()

    def open_app(self):
        """Open the page in the app and wait for the status button the app puts into its bar."""
        self.page.goto(self.base + "/#/r/documents%2Fpage.html")
        self.frame = self.page.frame_locator("iframe")
        self.status = self.frame.locator(".bn-app-status")
        self.status.wait_for()


class AppReaderCss(InApp):
    """The app's reader.css on a phone, in WebKit (every iPhone browser)."""

    DOC_ID = "reader-css"

    ENGINE = INSTALL = "webkit"

    def setUp(self):
        super().setUp()
        rows = "".join(f"<tr><td>Author {r}, <em>A title</em></td><td>Publisher paperback</td>"
                       f'<td class="num">{100 + r}</td><td class="num">{10 + r} €</td></tr>' for r in range(4))
        (self.dir / "docs" / "page.html").write_text(
            f'<!DOCTYPE html><html lang="en" data-doc-id="{self.DOC_ID}"><head><meta charset="utf-8"><title>Page</title>'
            '<script src="/hold.js"></script>'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            '</head><body><main><h1>Page</h1><h2>Books</h2><table><tr><th>Book</th><th>Format</th>'
            f'<th class="num">Pages</th><th class="num">Price</th></tr>{rows}</table>{FILLER}</main></body></html>')
        self.ctx.close()
        self.ctx = self.browser.new_context(viewport={"width": 393, "height": 852}, is_mobile=True, has_touch=True)
        self.page = self.ctx.new_page()

    def test_reader_css_comes_after_the_page_styles(self):
        """reader.css overrides the page's own rules of the same weight (a phone's smaller table text, among others),
        so it comes after every stylesheet of the page, even when the app dresses the page while it is still being
        parsed, before the page's own stylesheet links."""
        held = []
        self.page.route("**/hold.js", lambda route: held.append(route))
        # the held script can keep the app's own load event back, so goto must not wait for it
        self.page.goto(self.base + "/#/r/documents%2Fpage.html", wait_until="commit")
        frame = None
        for _ in range(200):  # the parser waits on hold.js, above the page's stylesheet, until the app dresses the head
            frame = next((f for f in self.page.frames if f.url.endswith("/page.html")), None)
            if held and frame and frame.evaluate("() => !!document.getElementById('tutor-app-css')"):
                break
            self.page.wait_for_timeout(50)
        else:
            self.fail("the app dresses the page's head before the page's stylesheet is parsed")
        held[0].fulfill(content_type="text/javascript", body="")
        self.frame = self.page.frame_locator("iframe")
        self.frame.locator(".bn-app-status").wait_for()
        order = frame.evaluate("""() => [...document.querySelectorAll('link[rel~=stylesheet]')]
          .map(l => l.id === 'tutor-app-css' ? 'reader' : l.getAttribute('href'))""")
        self.assertEqual(order[-1], "reader", f"reader.css is the page's last stylesheet, got {order}")
        size = frame.evaluate("""() => parseFloat(getComputedStyle(document.querySelector('main table')).fontSize)
          / parseFloat(getComputedStyle(document.documentElement).fontSize)""")
        self.assertAlmostEqual(size, 0.82, places=2, msg="a table's text takes reader.css's phone size")

    # what the bar shows, left to right: each button's icon (the status dot for the status button)
    BAR_ICONS = """() => [...document.querySelectorAll('.bn-bar-in .bn-btn, .bn-bar-in .bn-search')]
      .filter(b => b.getClientRects().length && !b.parentElement.closest('.bn-search'))
      .map(b => { const i = b.querySelector('.bn-app-dot, svg.i'), r = i.getBoundingClientRect();
        return {id: b.id || b.className, x: r.left + r.width / 2, w: r.width, right: r.right, color: getComputedStyle(b).color}; })"""

    def test_the_bar_on_a_phone_is_one_even_row(self):
        """The icons sit at equal distances, the default bar and a chosen one alike, in one colour, and the status dot
        is near the icons in size."""
        self.page.goto(self.base + "/#/r/documents%2Fpage.html")
        chosen = {"order": ["search", "highlight", "panel", "notes"], "bar": ["search", "highlight", "panel", "notes"]}
        for bar, count in ((None, 7), (chosen, 9)):
            for width in (393, 375):
                with self.subTest(bar="chosen" if bar else "default", width=width):
                    self.page.set_viewport_size({"width": width, "height": 852})
                    self.page.evaluate("b => b ? localStorage.setItem('bn-bar', JSON.stringify(b)) : localStorage.removeItem('bn-bar')", bar)
                    self.page.reload()
                    self.page.frame_locator("iframe").locator(".bn-app-status").wait_for()
                    self.page.wait_for_timeout(200)
                    frame = next(f for f in self.page.frames if f.url.endswith("/page.html"))
                    icons = frame.evaluate(self.BAR_ICONS)
                    self.assertEqual(len(icons), count, icons)
                    gaps = [round(b["x"] - a["x"], 1) for a, b in zip(icons, icons[1:])]
                    self.assertLessEqual(max(gaps) - min(gaps), 6, f"gaps between the icons: {gaps}")
                    self.assertLessEqual(icons[-1]["right"], width - 8, "the More button stays on the screen")
                    self.assertEqual(len({i["color"] for i in icons}), 1, icons)
                    dot = next(i for i in icons if "bn-app-status" in i["id"])
                    self.assertGreaterEqual(dot["w"], 11, "the status dot reads as one of the icons")

    def test_the_bar_keeps_its_actions_at_every_text_size(self):
        """The bar keeps its size when the text grows or shrinks, so the same actions stay on it."""
        for width in (393, 820):
            self.page.set_viewport_size({"width": width, "height": 852})
            self.open_app()
            frame = next(f for f in self.page.frames if f.url.endswith("/page.html"))
            self.page.wait_for_timeout(200)
            want = frame.evaluate(self.BAR_ICONS)
            self.assertIn("bn-hl", [i["id"] for i in want])
            for size in (0.8, 1.1, 2):
                with self.subTest(width=width, size=size):
                    frame.evaluate("""s => { const h = document.documentElement.style;
                      h.setProperty('--tl-fs', s); h.setProperty('--tl-fs-inv', +(1 / s).toFixed(4));
                      window.dispatchEvent(new Event('resize')); }""", size)
                    self.page.wait_for_timeout(200)
                    got = frame.evaluate(self.BAR_ICONS)
                    self.assertEqual([i["id"] for i in got], [i["id"] for i in want])
                    if width == 393:
                        for a, b in zip(got, want):
                            self.assertAlmostEqual(a["x"], b["x"], delta=1.5, msg=a["id"])
                            self.assertAlmostEqual(a["w"], b["w"], delta=0.5, msg=a["id"])


class AppStatusMenu(InApp):
    """The status button the app puts into a page's bar."""

    DOC_ID = "status-menu"

    def items(self) -> list[str]:
        return [t.strip() for t in self.frame.get_by_role("menu", name="Status").get_by_role("menuitem").all_inner_texts()]

    def stored(self) -> str:
        """The status the server now gives the page (GET /api/items)."""
        with urllib.request.urlopen(self.base + "/api/items") as r:
            items = json.loads(r.read())["items"]
        return next(i["status"] for i in items if i["url"] == "/documents/page.html")

    def test_status_button_offers_the_other_statuses_and_sets_one(self):
        self.open_app()
        self.assertEqual(self.status.get_attribute("aria-haspopup"), "menu")
        self.status.click()
        self.assertEqual(self.status.get_attribute("aria-expanded"), "true")
        self.assertEqual(self.items(), ["Done", "Archived", "Tags and projects…"])
        self.assertFalse(self.page.get_by_role("dialog").is_visible(), "a click on the status opens no dialog")
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url):
            self.frame.get_by_role("menuitem", name="Archived").click()
        expect(self.status).to_have_attribute("aria-label", "Status: Archived")
        self.assertEqual(self.stored(), "archived")
        self.assertFalse(self.frame.get_by_role("menu", name="Status").is_visible(), "choosing closes the menu")
        self.status.click()
        self.assertEqual(self.items(), ["Open", "Done", "Tags and projects…"])

    def test_tags_and_projects_open_the_dialog(self):
        self.open_app()
        self.status.click()
        self.frame.get_by_role("menuitem", name="Tags and projects…").click()
        expect(self.page.get_by_role("dialog", name="Status and tags")).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(self.page.get_by_role("dialog")).to_have_count(0)
        self.frame.locator("#bn-more").click()
        self.frame.locator("#bn-menu").get_by_role("menuitem", name="Tags and projects…").click()
        expect(self.page.get_by_role("dialog", name="Status and tags")).to_be_visible()

    def test_the_status_button_is_its_dot_alone_and_as_big_at_every_width(self):
        for w in (390, 700, 1180):
            with self.subTest(width=w):
                self.page.set_viewport_size({"width": w, "height": 820})
                self.open_app()
                self.assertEqual(self.status.inner_text().strip(), "")
                self.assertEqual(self.status.locator(".bn-app-dot").bounding_box()["width"], 12)
                self.assertEqual(self.status.get_attribute("title"), "Status: Open. Change it, tags and projects")

    def test_status_menu_works_from_the_keyboard(self):
        self.open_app()
        focused = "() => document.querySelector('iframe').contentDocument.activeElement?.textContent.trim()"
        self.status.focus()
        self.page.keyboard.press("ArrowDown")
        self.assertEqual(self.page.evaluate(focused), "Done")
        self.page.keyboard.press("ArrowUp")
        self.assertEqual(self.page.evaluate(focused), "Tags and projects…", "up from the first item wraps to the last")
        self.page.keyboard.press("Escape")
        self.assertEqual(self.status.get_attribute("aria-expanded"), "false")
        expect(self.status).to_be_focused()  # Esc gives the focus back to the button
        expect(self.status).to_have_attribute("aria-label", "Status: Open")
        self.assertFalse(self.page.evaluate("document.querySelector('iframe').contentDocument.documentElement"
                                            ".classList.contains('tl-focus')"), "Esc in the menu leaves the bar shown")
        self.page.keyboard.press("Enter")
        expect(self.frame.get_by_role("menu", name="Status")).to_be_visible()
        self.frame.locator("main p").click()
        expect(self.frame.get_by_role("menu", name="Status")).to_be_hidden()
        self.status.focus()
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("Enter")
        expect(self.status).to_have_attribute("aria-label", "Status: Done")
        expect(self.status).to_be_focused()  # the focus stays on the status button

    def test_status_menu_closes_when_the_focus_leaves_it(self):
        self.open_app()
        self.status.focus()
        self.page.keyboard.press("Enter")
        expect(self.frame.get_by_role("menu", name="Status")).to_be_visible()
        self.page.keyboard.press("Shift+Tab")
        expect(self.frame.get_by_role("menu", name="Status")).to_be_hidden()
        self.assertEqual(self.status.get_attribute("aria-expanded"), "false")

    def test_one_menu_open_at_a_time(self):
        self.open_app()
        more, more_menu, status_menu = self.frame.locator("#bn-more"), self.frame.locator("#bn-menu"), self.frame.get_by_role("menu", name="Status")
        more.focus()
        self.page.keyboard.press("Enter")
        expect(more_menu).to_be_visible()
        self.page.keyboard.press("Shift+Tab")
        self.assertEqual(self.page.evaluate("() => document.querySelector('iframe').contentDocument.activeElement"
                                            "?.classList.contains('bn-app-status')"), True)
        self.page.keyboard.press("ArrowDown")
        expect(status_menu).to_be_visible()
        expect(more_menu).to_be_hidden()
        self.assertEqual(more.get_attribute("aria-expanded"), "false")
        self.page.keyboard.press("Escape")
        more.focus()
        self.status.dispatch_event("click")  # a click that leaves the focus where it was, as on a Mac
        expect(status_menu).to_be_visible()
        self.page.keyboard.press("ArrowDown")
        expect(more_menu).to_be_visible()
        expect(status_menu).to_be_hidden()

    def test_esc_closes_the_status_menu_whatever_has_the_focus(self):
        self.open_app()
        self.status.click()
        self.page.evaluate("() => document.querySelector('iframe').contentDocument.activeElement?.blur()")
        expect(self.frame.get_by_role("menu", name="Status")).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(self.frame.get_by_role("menu", name="Status")).to_be_hidden()
        self.assertFalse(self.page.evaluate("document.querySelector('iframe').contentDocument.documentElement"
                                            ".classList.contains('tl-focus')"), "Esc that closes the menu leaves the bar shown")


class AppStatusFollowsExport(InApp):
    """The status in the app's bar follows an export (Sent) and the agent's revision of the page (Open again)."""

    DOC_ID = "status-export"

    def test_export_shows_sent_and_a_revision_shows_open(self):
        self.addCleanup(live.close_all)
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("""bn.review.setNotes('a note');
            navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }""")
        inner.evaluate("bn.commands.find(c => c.id === 'export').run()")
        expect(self.status).to_have_attribute("aria-label", "Status: Sent")
        page = self.dir / "docs" / "page.html"
        st = page.stat()
        page.write_text(page.read_text().replace("Text.", "Revised text."))  # the agent answers in the page
        os.utime(page, ns=(st.st_atime_ns, time.time_ns() + 1_000_000_000))
        expect(self.status).to_have_attribute("aria-label", "Status: Open", timeout=8000)  # the live stream saw it


class AppPermalink(InApp):
    """A page opened by its permanent link (/p/<id>, which the server answers with a 302 to the app's reader,
    #/r/<url>) gets the same bar as at its own route: the status button and Send to agent."""

    DOC_ID = "perma-other"
    EXTRA = {"send.html": '<!DOCTYPE html><html lang="en" data-doc-id="perma-send"><head><meta charset="utf-8">'
                          '<meta name="tidemark-session" content="sess-1"><title>Send</title>'
                          '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
                          '</head><body><main><h1>Send</h1><p>Text.</p></main></body></html>'}

    def bar_of(self, path: str):
        self.page.goto(self.base + "/" + path)
        frame = self.page.frame_locator("iframe")
        status = frame.locator(".bn-app-status")
        status.wait_for(timeout=8000)
        expect(status).to_have_attribute("aria-label", "Status: Open")
        send = frame.locator("#bn-send")
        expect(send).to_be_attached()
        self.assertFalse(send.evaluate("b => b.hidden"), "the page offers Send to agent")
        self.assertEqual(frame.locator("h1").inner_text(), "Send")

    def test_the_page_at_its_own_route_has_the_status_and_send(self):
        self.bar_of("#/r/documents%2Fsend.html")

    def test_the_page_at_its_permanent_link_has_the_status_and_send(self):
        self.bar_of("p/perma-send")
        self.assertEqual(self.page.url, self.base + "/#/r/documents%2Fsend.html", "the link lands on the page's own route")


def served_page(doc_id: str, title: str, body: str) -> str:
    return (f'<!DOCTYPE html><html lang="en" data-doc-id="{doc_id}"><head><meta charset="utf-8"><title>{title}</title>'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            f'</head><body><main><h1>{title}</h1>{body}</main></body></html>')


class AppPermalinkInPage(InApp):
    """A permanent link (/p/<id>) clicked in a page in the app's reader opens its page in the same reader, online and
    offline: the app's route becomes the page's, the frame shows the page with the app's buttons in its bar, and
    never the app itself."""

    DOC_ID = "perma-page"
    EXTRA = {"from.html": served_page("perma-from", "From", '<p><a id="to" href="/p/perma-to">To</a> '
                                                            '<a id="self" href="/p/perma-from">Here</a></p>'),
             "to.html": served_page("perma-to", "To", "<p>Target.</p>")}
    FROM, TO = "/#/r/documents%2Ffrom.html", "/#/r/documents%2Fto.html"
    APP_FROM, APP_TO = "/app" + FROM, "/app" + TO  # the same routes from the phone entry point /app/

    def open_from(self, route: str = FROM):
        self.page.goto(self.base + route)
        self.frame = self.page.frame_locator("iframe")
        self.frame.locator(".bn-app-status").wait_for()

    def save_offline(self, shell: str = "/"):
        """Register the worker from shell, which then saves that shell and the pages the reader opens."""
        self.page.goto(self.base + shell + self.TO[1:])
        self.page.wait_for_function("navigator.serviceWorker.controller !== null", timeout=10000)
        self.page.reload()
        self.page.frame_locator("iframe").locator(".bn-app-status").wait_for()

    @contextmanager
    def click_offline(self, link: str):
        """Click link in the frame with no connection; the worker answers it, never the server."""
        self.ctx.set_offline(True)
        asked, real = [], app.Handler._permalink
        with mock.patch.object(app.Handler, "_permalink", lambda h, raw, query: asked.append(raw) or real(h, raw, query)):
            self.frame.locator(link).click()
            yield
        self.assertEqual(asked, [], "the worker answered the link, not the server")

    def shows(self, title: str, route: str):
        """The app is at route and its one frame shows the page titled title, with the app's status in its bar."""
        expect(self.page).to_have_url(self.base + route)
        frame = self.page.frame_locator("iframe")
        expect(frame.locator("main h1")).to_have_text(title, timeout=8000)
        expect(frame.locator(".bn-app-status")).to_have_attribute("aria-label", "Status: Open")
        self.assertEqual(frame.locator("#root").count(), 0, "the app does not open inside its own reader")
        self.assertEqual(len(self.page.frames), 2, "one frame, the page's")

    def test_a_permanent_link_opens_its_page_in_the_reader(self):
        self.open_from()
        self.frame.locator("#to").click()
        self.shows("To", self.TO)
        self.page.go_back()
        self.shows("From", self.FROM)

    def test_from_the_phone_entry_point_a_permanent_link_opens_its_page_in_the_reader(self):
        self.open_from(self.APP_FROM)
        self.frame.locator("#to").click()
        self.shows("To", self.APP_TO)
        self.page.go_back()
        self.shows("From", self.APP_FROM)

    def test_a_permanent_link_to_the_page_itself_shows_it_again(self):
        self.open_from()
        self.frame.locator("#self").click()
        self.page.wait_for_timeout(1000)  # the link's redirect and whatever follows it
        self.shows("From", self.FROM)

    def test_back_after_a_permanent_link_to_the_page_itself_leaves_the_page(self):
        self.page.goto(self.base + "/#/")
        self.page.locator("main").first.wait_for()
        self.open_from()
        self.frame.locator("#self").click()
        self.page.wait_for_timeout(1000)
        self.shows("From", self.FROM)
        self.page.evaluate("history.back()")  # not go_back, which waits for the app's own document to navigate
        expect(self.page).to_have_url(self.base + "/#/")

    def test_offline_a_permanent_link_opens_its_saved_page_in_the_reader(self):
        self.save_offline()
        self.open_from()
        with self.click_offline("#to"):
            self.shows("To", self.TO)

    def test_offline_from_the_phone_entry_point_a_permanent_link_opens_its_saved_page_in_the_reader(self):
        self.save_offline("/app/")  # the Web Clip: the worker saves /app/, never the root's shell
        self.open_from(self.APP_FROM)
        with self.click_offline("#to"):
            self.shows("To", self.APP_TO)


class AppRouteFollowsFrame(InApp):
    """An ordinary link in a page in the app's reader (a relative link to another page of the library) moves the
    app with the frame: its route, title, Copy link and the status in the page's bar become the other page's, in the
    same frame, which loads it once; Back and Forward move the route with the frame, and a link within the page
    leaves the route alone."""

    DOC_ID = "follow-page"
    EXTRA = {"from.html": served_page("follow-from", "From", '<p><a id="to" href="to.html">To</a> '
                                                             '<a id="frag" href="#far">Far</a></p>'
                                                             '<div style="height:3000px"></div><h2 id="far">Far</h2>'),
             "to.html": served_page("follow-to", "To", "<p>Target.</p>")}
    FROM, TO = "/#/r/documents%2Ffrom.html", "/#/r/documents%2Fto.html"

    def setUp(self):
        super().setUp()
        with urllib.request.urlopen(self.base + "/api/items") as r:
            rid = next(i["id"] for i in json.loads(r.read())["items"] if i["url"] == "/documents/to.html")
        req = urllib.request.Request(f"{self.base}/api/items/{rid}", method="PATCH", data=b'{"status": "done"}',
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req).close()  # the target page has a status of its own, Done; the first page is Open
        self.loads: list[str] = []
        self.page.on("request", lambda r: r.url.endswith(("/from.html", "/to.html")) and self.loads.append(r.url.rsplit("/", 1)[1]))
        self.page.goto(self.base + self.FROM)
        self.frame = self.page.frame_locator("iframe")
        expect(self.frame.locator(".bn-app-status")).to_have_attribute("aria-label", "Status: Open")
        self.page.evaluate("document.querySelector('iframe').dataset.first = '1'")  # gone if the frame is made again

    def shows(self, title: str, route: str, status: str):
        """The app is at route, titled after the page, and its first frame shows that page with its status."""
        expect(self.page).to_have_url(self.base + route)
        expect(self.frame.locator("main h1")).to_have_text(title)
        expect(self.page).to_have_title(f"{title} · Tidemark")
        expect(self.frame.locator(".bn-app-status")).to_have_attribute("aria-label", f"Status: {status}")
        self.assertEqual(self.page.evaluate("document.querySelector('iframe').dataset.first"), "1", "the same frame")
        self.assertEqual(len(self.page.frames), 2, "one frame, the page's")

    def test_a_link_to_another_page_moves_the_route_title_and_bar_with_the_frame(self):
        self.frame.locator("#to").click()
        self.shows("To", self.TO, "Done")
        self.page.wait_for_timeout(500)  # a second load of the page would come now
        self.assertEqual(self.loads, ["from.html", "to.html"], "each page loads once")
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        self.frame.locator("#bn-more").click()
        self.frame.locator("#bn-menu .bn-app-copy").click()
        self.page.wait_for_function("window.copied")
        self.assertEqual(self.page.evaluate("window.copied"), self.base + self.TO)

    def test_back_and_forward_move_the_route_with_the_frame(self):
        self.frame.locator("#to").click()
        self.shows("To", self.TO, "Done")
        length = self.page.evaluate("history.length")
        self.page.evaluate("history.back()")  # not go_back, which waits for the app's own document to navigate
        self.shows("From", self.FROM, "Open")
        self.page.evaluate("history.forward()")
        self.shows("To", self.TO, "Done")
        self.page.wait_for_timeout(500)
        self.assertEqual(self.page.url, self.base + self.TO, "the route stays put: no loop between the app and the frame")
        self.assertEqual(self.page.evaluate("history.length"), length, "the route that follows makes no entry")
        self.page.evaluate("history.back()")
        self.shows("From", self.FROM, "Open")

    def test_a_link_within_the_page_leaves_the_route_alone(self):
        self.frame.locator("#frag").click()
        self.page.wait_for_timeout(500)
        self.assertEqual(self.page.url, self.base + self.FROM)
        self.shows("From", self.FROM, "Open")
        self.assertEqual(self.loads, ["from.html"])


class AppRowStatus(InApp):
    """The status mark at the left of a row in the list is a button: its menu sets the page's status there."""

    DOC_ID = "row-status"
    TWIN = ('<!DOCTYPE html><html lang="en" data-doc-id="twin"><head><meta charset="utf-8"><title>Twin</title>'
            '</head><body><main><h1>Twin</h1></main></body></html>')
    EXTRA = {"twin-a.html": TWIN, "twin-b.html": TWIN}  # one data-doc-id for two pages: their status cannot be set
    PAGE = re.compile(r"^Page\b")  # the row's link, not the Pages tab

    def setUp(self):
        quiet = mock.patch("sys.stderr")  # the server warns about the shared data-doc-id
        quiet.start()
        self.addCleanup(quiet.stop)
        super().setUp()

    def stored(self) -> str:
        with urllib.request.urlopen(self.base + "/api/items") as r:
            items = json.loads(r.read())["items"]
        return next(i["status"] for i in items if i["url"] == "/documents/page.html")

    def open_list(self):
        self.page.goto(self.base + "/#/")
        self.row = self.page.locator("li", has=self.page.get_by_role("link", name=self.PAGE))
        self.mark = self.row.get_by_role("button", name="Status: Open")
        self.mark.wait_for()

    def test_row_mark_sets_the_status_without_opening_the_page(self):
        self.open_list()
        self.mark.click()
        menu = self.page.get_by_role("menu")
        expect(menu).to_be_visible()
        self.assertEqual([t.strip() for t in menu.get_by_role("menuitemradio").all_inner_texts()], ["Open", "Done", "Archived"])
        expect(menu.get_by_role("menuitemradio", name="Open")).to_be_checked()
        self.assertTrue(self.page.url.endswith("/#/"), "a click on the mark does not open the page")
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url):
            menu.get_by_role("menuitemradio", name="Done").click()
        expect(self.page.get_by_text("Marked Done")).to_be_visible()
        self.assertEqual(self.stored(), "done")
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(0)  # it left the Open tab
        self.assertTrue(self.page.url.endswith("/#/"), "choosing a status does not open the page")
        self.assertEqual(self.page.locator("iframe").count(), 0)
        self.page.get_by_role("button", name="Undo").click()
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(1)
        self.assertEqual(self.stored(), "open")

    def test_row_mark_from_the_keyboard(self):
        self.open_list()
        self.mark.focus()
        self.page.keyboard.press("Enter")
        menu = self.page.get_by_role("menu")
        expect(menu).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(menu).to_be_hidden()
        self.assertEqual(self.page.evaluate("document.activeElement.getAttribute('aria-label')"), "Status: Open")
        self.assertNotEqual(self.mark.evaluate("b => getComputedStyle(b.firstElementChild).boxShadow"), "none", "a focus ring shows")
        self.assertTrue(self.page.url.endswith("/#/"))

    def test_shared_pages_keep_a_plain_mark(self):
        self.open_list()
        twins = self.page.locator("li", has=self.page.get_by_role("link", name="Twin"))
        expect(twins).to_have_count(2)
        self.assertEqual(twins.get_by_role("button").count(), 0)

    def test_mark_opens_on_a_click_alone(self):
        """Assistive tech may send a click with no pointer event before it."""
        self.open_list()
        self.mark.dispatch_event("click")
        expect(self.page.get_by_role("menu")).to_be_visible()
        self.assertTrue(self.page.url.endswith("/#/"))

    def test_undo_is_offered_only_for_a_status_the_app_can_set_again(self):
        library.mark_sent(self.DOC_ID)
        self.page.goto(self.base + "/#/")
        self.page.get_by_role("radio", name=re.compile("^Sent")).click()
        mark = self.page.locator("li", has=self.page.get_by_role("link", name=self.PAGE)).get_by_role("button", name="Status: Sent")
        mark.click()
        menu = self.page.get_by_role("menu")
        expect(menu.get_by_text("Sent to an agent")).to_be_visible()
        menu.get_by_role("menuitemradio", name="Done").click()
        expect(self.page.get_by_text("Marked Done")).to_be_visible()
        self.assertEqual(self.stored(), "done")
        toast = self.page.locator("[data-sonner-toast]", has_text="Marked Done")
        self.assertEqual(toast.get_by_role("button").all_inner_texts(), [""], "only the close button: Undo would send Sent, which the server refuses")

    def test_timestamp_keeps_its_own_tooltip(self):
        self.open_list()
        when = self.row.locator("span[title*='changed']")
        b = when.bounding_box()
        title = self.page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('[title]')?.title",
                                   [b["x"] + b["width"] / 2, b["y"] + b["height"] / 2])
        self.assertTrue(title.startswith("Open · changed"), title)

    def target(self, width: int):
        """The mark's hit area: the row's left edge up to the title, the row's whole height, nothing beyond."""
        self.page.set_viewport_size({"width": width, "height": 852 if width < 600 else 900})
        self.open_list()
        li, b = self.row.bounding_box(), self.mark.bounding_box()
        title = self.row.get_by_text("Page", exact=True).bounding_box()
        top, bottom, left, x0, mid = li["y"] + 1, li["y"] + li["height"] - 1, li["x"] + 1, title["x"], title["y"] + title["height"] / 2
        hits = self.page.evaluate("""([pts]) => pts.map(([x, y]) => !!document.elementFromPoint(x, y)?.closest('button[aria-label^="Status"]'))""",
                                  [[[left, top], [x0 - 1, top], [left, bottom], [x0 - 1, bottom], [x0 + 2, mid], [left, li["y"] - 2], [left, li["y"] + li["height"] + 2]]])
        self.assertEqual(hits, [True, True, True, True, False, False, False], f"{width} px: up to the title, the row's height, and no more")
        self.assertLess(b["width"], 12, "the mark itself keeps its size")
        self.page.mouse.click(x0 + 2, mid)
        self.page.wait_for_url(re.compile(r"#/r/documents%2Fpage\.html"))

    def test_desktop_click_at_the_titles_left_edge_opens_the_page(self):
        self.target(1440)

    def test_phone_click_at_the_titles_left_edge_opens_the_page(self):
        self.target(393)


class AppPageIcon(InApp):
    """An app page's entry shows the icon the page names, in the sidebar and in the phone's menu; any name that is not
    registered shows the window."""

    DOC_ID = "page-icon"
    EXTRA = {f"{name.lower()}.html": f'<!DOCTYPE html><html data-doc-id="icon-{name.lower()}"><head><meta charset="utf-8">'
             f'<meta name="tidemark-kind" content="app"><meta name="tidemark-icon" content="{icon}"><title>{name}</title>'
             '</head><body></body></html>' for name, icon in (("Stories", "book-open"), ("Other", "constructor"))}

    def test_sidebar_and_phone_menu(self):
        self.page.set_viewport_size({"width": 1180, "height": 820})
        self.page.goto(self.base + "/")
        nav = self.page.locator("aside")
        expect(nav.get_by_role("link", name="Stories").locator("svg.lucide-book-open")).to_be_visible()
        expect(nav.get_by_role("link", name="Other").locator("svg.lucide-app-window")).to_be_visible()
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.get_by_role("button", name="All pages").click()
        expect(self.page.get_by_role("menuitem", name="Stories").locator("svg.lucide-book-open")).to_be_visible()
        expect(self.page.get_by_role("menuitem", name="Other").locator("svg.lucide-app-window")).to_be_visible()


class AppReadingList(InApp):
    """The reading list: the pages with the tag reading-list, at #/reading below All pages; a page's More menu and a
    row's status menu put the page on it and take it off."""

    DOC_ID = "reading-list"
    PAGE = re.compile(r"^Page\b")

    def tags(self) -> list[str]:
        with urllib.request.urlopen(self.base + "/api/items") as r:
            items = json.loads(r.read())["items"]
        return next(i["tags"] for i in items if i["url"] == "/documents/page.html")

    def more_item(self):
        self.frame.locator("#bn-more").click()
        return self.frame.locator(".bn-app-reading")

    def test_more_menu_adds_the_page_and_the_list_shows_it(self):
        self.page.goto(self.base + "/#/reading")
        expect(self.page.get_by_text("Nothing on the reading list")).to_be_visible()
        self.assertEqual(self.page.title(), "Reading list · Tidemark")
        nav = self.page.locator("aside").get_by_role("link", name=re.compile("^Reading list"))
        expect(nav).to_have_attribute("aria-current", "page")
        self.open_app()
        item = self.more_item()
        expect(item).to_have_text("Add to reading list")
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url):
            item.click()
        expect(self.page.get_by_text("Added to reading list")).to_be_visible()
        self.assertIn("reading-list", self.tags())
        expect(self.more_item()).to_have_text("Remove from reading list")
        self.page.goto(self.base + "/#/reading")
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(1)
        expect(self.page.locator("aside").get_by_role("link", name=re.compile("^Reading list"))).to_have_text(re.compile(r"Reading list\s*1"))

    def test_row_menu_takes_the_page_off_and_undo_puts_it_back(self):
        self.page.goto(self.base + "/#/reading")
        expect(self.page.get_by_text("Nothing on the reading list")).to_be_visible()
        self.page.goto(self.base + "/#/")
        row = self.page.locator("li", has=self.page.get_by_role("link", name=self.PAGE))
        row.get_by_role("button", name="Status: Open").click()
        self.page.get_by_role("menuitem", name="Add to reading list").click()
        expect(self.page.get_by_text("Added to reading list")).to_be_visible()
        self.assertEqual(self.tags(), ["reading-list"])
        self.page.goto(self.base + "/#/reading")
        row = self.page.locator("li", has=self.page.get_by_role("link", name=self.PAGE))
        row.get_by_role("button", name="Status: Open").click()
        self.page.get_by_role("menuitem", name="Remove from reading list").click()
        expect(self.page.get_by_text("Removed from reading list")).to_be_visible()
        expect(self.page.get_by_text("Nothing on the reading list")).to_be_visible()
        self.assertEqual(self.tags(), [])
        self.page.locator("[data-sonner-toast]", has_text="Removed from reading list").get_by_role("button", name="Undo").click()
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(1)
        self.assertEqual(self.tags(), ["reading-list"])

    def test_phone_header_picks_the_reading_list(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.base + "/#/")
        self.page.get_by_role("button", name="All pages").click()
        self.page.get_by_role("menuitem", name=re.compile("^Reading list")).click()
        self.page.wait_for_url(re.compile(r"#/reading$"))
        expect(self.page.get_by_role("button", name="Reading list")).to_be_visible()

    def test_undo_held_back_keeps_a_tag_added_meanwhile(self):
        """Tag edits on one page run in turn, each from the tags the one before left: an Undo the network holds back,
        then Tag as lesson, ends with the lesson tag and its marker in the file, off the reading list."""
        self.open_app()
        self.more_item().click()
        expect(self.page.get_by_text("Added to reading list")).to_be_visible()
        self.assertEqual(self.tags(), ["reading-list"])
        held, patches = [], []

        def hold(route):  # the first PATCH waits, the others go through
            if route.request.method == "PATCH":
                patches.append(route.request.post_data)
                if len(patches) == 1:
                    return held.append(route)
            route.continue_()

        self.ctx.route(lambda url: "/api/items/" in url, hold)
        # no expect_request: a change goes through the service worker, and Playwright reports the page's request only once
        # the worker has answered it, which here waits for the held one
        self.page.locator("[data-sonner-toast]", has_text="Added to reading list").get_by_role("button", name="Undo").click()
        for _ in range(250):
            if held:
                break
            self.page.wait_for_timeout(20)
        self.assertEqual(len(held), 1, "the Undo is held back")
        self.frame.locator("#bn-more").click()
        self.frame.locator(".bn-app-tags").click()
        self.page.get_by_role("button", name=re.compile("^Tag as lesson")).click()
        self.page.wait_for_timeout(300)
        held.pop().continue_()
        deadline = time.time() + 5
        while time.time() < deadline and self.tags() != ["lesson"]:
            self.page.wait_for_timeout(100)
        self.assertEqual(self.tags(), ["lesson"], "the Undo took reading-list off and kept lesson")
        self.assertIn('name="tidemark-kind" content="lesson"', (self.dir / "docs" / "page.html").read_text(), "the marker stays")


class AppReadingListLesson(InApp):
    """A page with the lesson marker goes on the reading list and off it with its lesson tag and its marker kept."""

    DOC_ID = "reading-lesson"
    MARKER = '<meta name="tidemark-kind" content="lesson">'
    EXTRA = {"page.html": f'<!DOCTYPE html><html lang="en" data-doc-id="{DOC_ID}"><head><meta charset="utf-8">\n{MARKER}'
             '<title>Page</title><link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
             '</head><body><main><h1>Page</h1><p>Text.</p></main></body></html>'}  # the page with the marker, before the server scans

    def tags(self) -> list[str]:
        with urllib.request.urlopen(self.base + "/api/items") as r:
            items = json.loads(r.read())["items"]
        return sorted(next(i["tags"] for i in items if i["url"] == "/documents/page.html"))

    def test_add_and_remove_keep_the_lesson_tag_and_the_marker(self):
        self.assertEqual(self.tags(), ["lesson"])
        self.page.goto(self.base + "/#/")
        row = self.page.locator("li", has=self.page.get_by_role("link", name=re.compile(r"^Page\b")))
        row.get_by_role("button", name="Status: Open").click()
        self.page.get_by_role("menuitem", name="Add to reading list").click()
        expect(self.page.get_by_text("Added to reading list")).to_be_visible()
        self.assertEqual(self.tags(), ["lesson", "reading-list"])
        self.assertIn(self.MARKER, (self.dir / "docs" / "page.html").read_text())
        row.get_by_role("button", name="Status: Open").click()
        self.page.get_by_role("menuitem", name="Remove from reading list").click()
        expect(self.page.get_by_text("Removed from reading list")).to_be_visible()
        self.assertEqual(self.tags(), ["lesson"])
        self.assertIn(self.MARKER, (self.dir / "docs" / "page.html").read_text())


class AppApps(InApp):
    """A page with the app marker has its own entry below the lists and opens at #/app/<url> under a bar with its title
    and no path; no list shows it, and the installed app saves it for offline as it does the Open pages."""

    DOC_ID = "beside-an-app"
    EXTRA = {"stories.html": '<!DOCTYPE html><html lang="en" data-doc-id="stories"><head><meta charset="utf-8">'
             '<meta name="tidemark-kind" content="app"><title>Stories</title></head><body><h1>Once upon a time</h1><a href="near.html">Near</a></body></html>',
             "near.html": served_page("near-the-app", "Near", '<p><a href="stories.html">To the stories</a></p>')}
    HASH = "#/app/documents%2Fstories.html"

    def opened(self):
        self.page.wait_for_url(re.compile(re.escape(self.HASH)))
        expect(self.page.frame_locator("iframe").get_by_role("heading", name="Once upon a time")).to_be_visible()
        expect(self.page.locator("header")).to_have_text("Stories")
        expect(self.page).to_have_title("Stories · Tidemark")

    def test_the_sidebar_entry_opens_it_and_the_bar_leads_back_to_the_list(self):
        self.page.goto(self.base + "/#/unlinked")
        expect(self.page.locator("main a[href^='#/r/']")).to_have_count(2)
        expect(self.page.locator("main").get_by_text("Stories")).to_have_count(0)
        self.page.locator("aside").get_by_role("link", name="Stories").click()
        self.opened()
        self.page.get_by_role("link", name="Back to the list").click()
        self.page.wait_for_url(re.compile("#/unlinked$"))

    def test_the_house_steps_back_inside_the_app_before_it_leaves_it(self):
        self.page.goto(self.base + "/#/unlinked")
        self.page.locator("aside").get_by_role("link", name="Stories").click()
        self.opened()
        self.page.locator("iframe").element_handle().content_frame().evaluate("""() => {
            let open = true  // a story is open: the app goes back to its own start first
            addEventListener('tidemark:home', e => { if (open) { open = false; e.preventDefault(); document.querySelector('h1').textContent = 'All stories' } })
        }""")
        self.assertTrue(self.page.locator("iframe").element_handle().content_frame().evaluate("frameElement.hasAttribute('data-tidemark-home')"))
        house = self.page.get_by_role("link", name="Back to the list")
        house.click()
        expect(self.page.frame_locator("iframe").get_by_role("heading", name="All stories")).to_be_visible()
        self.assertIn(self.HASH, self.page.url)
        house.click()
        self.page.wait_for_url(re.compile("#/unlinked$"))

    def test_the_phone_header_and_the_palette_offer_it(self):
        self.page.set_viewport_size({"width": 393, "height": 852})
        self.page.goto(self.base + "/#/")
        self.page.locator("header").get_by_role("button", name="All pages").click()
        self.page.get_by_role("menuitem", name="Stories").click()
        self.opened()
        self.page.goto(self.base + "/#/")
        self.page.locator("main a[href^='#/r/']").first.wait_for()
        self.page.keyboard.press("ControlOrMeta+k")
        self.page.get_by_placeholder("Type a command").fill("Stories")
        self.page.keyboard.press("Enter")
        self.opened()

    def test_a_link_to_the_page_in_the_reader_goes_on_to_the_app(self):
        self.page.goto(self.base + "/#/r/documents%2Fstories.html")
        self.opened()

    def test_a_link_to_an_app_that_is_a_page_again_opens_the_page_reader(self):
        self.page.goto(self.base + "/#/app/documents%2Fnear.html")
        self.page.wait_for_url(re.compile(re.escape("#/r/documents%2Fnear.html")))

    def test_a_link_between_an_app_and_a_page_changes_the_reader(self):
        self.page.goto(self.base + "/#/r/documents%2Fnear.html")
        self.page.frame_locator("iframe").get_by_role("link", name="To the stories").click()
        self.opened()
        self.page.frame_locator("iframe").get_by_role("link", name="Near").click()
        self.page.wait_for_url(re.compile(re.escape("#/r/documents%2Fnear.html")))
        expect(self.page.frame_locator("iframe").locator(".bn-app-status")).to_have_attribute("aria-label", "Status: Open")


class AppLessons(InApp):
    """Lessons, at #/lessons: the pages with the lesson tag, from the sidebar's book entry; the
    phone's tab bar offers Pages, Reading list and Task list, and the routes of the screens that are gone show the list."""

    DOC_ID = "a-report"
    EXTRA = {"tides.html": '<!DOCTYPE html><html lang="en" data-doc-id="tides"><head><meta charset="utf-8">'
             '<meta name="tidemark-kind" content="lesson"><title>Tide tables</title></head><body><main><h1>Tide tables</h1></main></body></html>'}

    def setUp(self):
        lesson = self.folder_lesson
        build = app.build

        def with_lesson(cfg, *a):  # in place before the server's first scan
            lesson()
            return build(cfg, *a)

        with mock.patch.object(app, "build", with_lesson):
            super().setUp()

    KNOTS, SAILS = "2026-12-01_how-knots-hold", "2026-12-02_how-sails-pull"

    def folder_lesson(self):
        for slug, title, other in ((self.KNOTS, "How knots hold", self.SAILS), (self.SAILS, "How sails pull", self.KNOTS)):
            page = self.dir / "docs" / "lessons" / slug / "index.html"
            page.parent.mkdir(parents=True)
            tag = '<meta name="tidemark-kind" content="lesson">' if slug == self.KNOTS else ""
            page.write_text(f'<!DOCTYPE html><html lang="en" data-doc-id="{slug}"><head><meta charset="utf-8">{tag}<title>{title}</title>'
                            '<script src="/_template/report.js"></script></head>'
                            f'<body><main><h1>{title}</h1><p><a href="../{other}/">the other one</a></p></main></body></html>')

    def test_an_old_lesson_link_opens_the_page_at_its_one_address(self):
        reader = "**/#/r/documents%2Flessons%2F{}%2Findex.html"
        frame = self.page.frame_locator("iframe")
        for old in (f"/#/l/{self.KNOTS}", f"/#/r/lessons%2F{self.KNOTS}%2F",
                    "/#/l/" + reports.inplace_slug(f"/documents/lessons/{self.KNOTS}/index.html")):
            with self.subTest(old):
                self.page.goto("about:blank")
                self.page.goto(self.base + old)
                self.page.wait_for_url(reader.format(self.KNOTS))
                expect(frame.get_by_role("heading", name="How knots hold")).to_be_visible()
        # the query stays, and the lesson tag is not asked for (How sails pull has none)
        self.page.goto(self.base + f"/#/l/{self.SAILS}?theme=dark")
        self.page.wait_for_url(reader.format(self.SAILS) + "%3Ftheme%3Ddark")
        expect(frame.get_by_role("heading", name="How sails pull")).to_be_visible()
        # and from page to page by the folder, as lessons link to each other
        self.page.goto(self.base + f"/#/l/{self.KNOTS}")
        self.page.wait_for_url(reader.format(self.KNOTS))
        frame.get_by_role("link", name="the other one").click()
        self.page.wait_for_url(reader.format(self.SAILS))
        expect(frame.get_by_role("heading", name="How sails pull")).to_be_visible()

    def test_a_link_to_a_folder_named_lessons_elsewhere_goes_there_and_not_to_the_lesson_of_that_name(self):
        notes = self.dir / "docs" / "notes"
        there = notes / "lessons" / self.KNOTS / "index.html"
        there.parent.mkdir(parents=True)
        there.write_text('<!DOCTYPE html><html data-doc-id="notes-knots"><head><title>Notes</title><script src="/_template/report.js"></script>'
                         '</head><body><main><h1>Notes on knots</h1></main></body></html>')
        (notes / "from.html").write_text('<!DOCTYPE html><html data-doc-id="from"><head><title>From</title><script src="/_template/report.js"></script>'
                                         f'</head><body><main><h1>From</h1><a href="lessons/{self.KNOTS}/">there</a></main></body></html>')
        self.page.goto(self.base + "/#/r/documents%2Fnotes%2Ffrom.html")
        frame = self.page.frame_locator("iframe")
        frame.get_by_role("link", name="there").click()
        expect(frame.get_by_role("heading", name="Notes on knots")).to_be_visible()

    def row(self, title: str):
        return self.page.locator("main").get_by_role("link", name=re.compile(f"^{title}"))

    def test_the_sidebar_entry_lists_the_lessons_only(self):
        self.page.goto(self.base + "/#/")
        nav = self.page.locator("aside nav").first.get_by_role("link")
        expect(nav).to_have_text([re.compile("^All pages"), re.compile("^Reading list"), re.compile("^Task list"),
                                  re.compile(r"^Lessons\s*2$")])
        entry = nav.last
        expect(entry.locator("svg.lucide-book")).to_have_count(1)
        expect(nav.first.locator("svg.lucide-files")).to_have_count(1)
        entry.click()
        self.page.wait_for_url("**/#/lessons")
        expect(entry).to_have_attribute("aria-current", "page")
        expect(self.row("Tide tables")).to_have_count(1)
        expect(self.row("How knots hold")).to_have_count(1)
        expect(self.row("Page")).to_have_count(0)
        self.assertEqual(self.page.title(), "Lessons · Tidemark")

    def test_the_phone_tab_bar_is_pages_reading_list_task_list(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.base + "/#/")
        tabs = self.page.locator("nav:visible").get_by_role("link")
        expect(tabs).to_have_text(["Pages", "Reading list", "Task list"])
        expect(tabs.first.locator("svg.lucide-files")).to_have_count(1)
        for hash, name in (("#/reading", "Reading list"), ("#/tasks", "Task list"), ("#/", "Pages")):
            tabs.filter(has_text=name).click()
            self.page.wait_for_url("**/" + hash)
            expect(self.page.locator('nav:visible a[aria-current="page"]')).to_have_text([name])

    def test_phone_header_and_palette_go_to_the_lessons_and_back(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.base + "/#/")
        header = self.page.locator("header:visible")
        tab = self.page.locator('nav:visible a[aria-current="page"]')
        palette = self.page.get_by_role("dialog", name="Commands")

        def shows(name: str, report: int):  # the header names the view first, then its rows
            expect(header.get_by_role("button", name=name, exact=True)).to_be_visible()
            expect(self.row("Tide tables")).to_have_count(1)
            expect(self.row("How knots hold")).to_have_count(1)
            expect(self.row("Page")).to_have_count(report)
            expect(tab).to_have_text(["Pages"])

        def run(name: str):
            self.page.keyboard.press("Control+K")
            palette.get_by_role("option", name=name, exact=True).click()
            expect(palette).to_have_count(0)

        shows("All pages", 1)
        header.get_by_role("button", name="All pages").click()
        expect(self.page.get_by_role("menuitem", name=re.compile("^All pages")).locator("svg.lucide-files")).to_have_count(1)
        self.page.get_by_role("menuitem", name=re.compile(r"^Lessons\s*2$")).click()
        self.page.wait_for_url("**/#/lessons")
        shows("Lessons", 0)
        self.page.reload()
        shows("Lessons", 0)
        run("All pages")
        shows("All pages", 1)
        run("Lessons")
        shows("Lessons", 0)

    def test_the_routes_of_the_screens_that_are_gone_show_the_list(self):
        asked = []
        self.ctx.on("request", lambda r: asked.append(r.url) if re.search(r"/api/(inbox|jobs)", r.url) else None)
        for hash in ("#/new", "#/links", "#/jobs", "#/add?u=https%3A%2F%2Fexample.com&n=x"):
            with self.subTest(hash=hash):
                self.page.goto("about:blank")
                self.page.goto(self.base + "/" + hash)
                expect(self.row("Page")).to_have_count(1)
                expect(self.page.locator("aside").get_by_role("link", name=re.compile("^All pages"))).to_have_attribute("aria-current", "page")
                self.assertEqual(self.page.title(), "Tidemark")
        self.assertEqual(asked, [], "the app asks nothing of the link inbox or the jobs")


class AppTaskList(InApp):
    """The task list: the pages with the tag task-list, at #/tasks below the reading list; the page's More menu, a row's
    status menu and the palette reach it as they reach the reading list."""

    DOC_ID = "task-list"
    PAGE = re.compile(r"^Page\b")

    def item(self) -> dict:
        with urllib.request.urlopen(self.base + "/api/items") as r:
            items = json.loads(r.read())["items"]
        return next(i for i in items if i["url"] == "/documents/page.html")

    def tags(self) -> list[str]:
        return self.item()["tags"]

    def patch(self, body: dict):
        req = urllib.request.Request(self.base + "/api/items/" + self.item()["id"], method="PATCH",
                                     data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req).close()

    def more_item(self):
        self.frame.locator("#bn-more").click()
        return self.frame.locator(".bn-app-tasks")

    def test_sidebar_lists_the_task_list_below_the_reading_list(self):
        self.page.goto(self.base + "/#/tasks")
        expect(self.page.get_by_text("Nothing on the task list")).to_be_visible()
        expect(self.page.get_by_text("Add to task list").first).to_be_visible()
        self.assertEqual(self.page.title(), "Task list · Tidemark")
        nav = self.page.locator("aside nav").first.get_by_role("link")
        expect(nav).to_have_text([re.compile("^All pages"), re.compile("^Reading list"), re.compile("^Task list"),
                                  re.compile("^Lessons")])
        expect(self.page.locator("aside").get_by_role("link", name=re.compile("^Task list"))).to_have_attribute("aria-current", "page")

    def test_more_menu_adds_the_page_and_the_list_shows_it(self):
        self.open_app()
        item = self.more_item()
        expect(item).to_have_text("Add to task list")
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url):
            item.click()
        expect(self.page.get_by_text("Added to task list")).to_be_visible()
        self.assertEqual(self.tags(), ["task-list"])
        expect(self.more_item()).to_have_text("Remove from task list")
        self.page.goto(self.base + "/#/tasks")
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(1)
        expect(self.page.locator("aside").get_by_role("link", name=re.compile("^Task list"))).to_have_text(re.compile(r"Task list\s*1"))
        expect(self.page.locator("aside").get_by_role("link", name=re.compile("^Reading list"))).to_have_text("Reading list")

    def test_row_menu_offers_it_below_the_reading_list_and_undo_puts_the_page_back(self):
        self.page.goto(self.base + "/#/")
        row = self.page.locator("li", has=self.page.get_by_role("link", name=self.PAGE))
        row.get_by_role("button", name="Status: Open").click()
        names = self.page.get_by_role("menuitem").all_inner_texts()
        self.assertEqual([n.strip() for n in names][-2:], ["Add to reading list", "Add to task list"])
        self.page.get_by_role("menuitem", name="Add to task list").click()
        expect(self.page.get_by_text("Added to task list")).to_be_visible()
        self.assertEqual(self.tags(), ["task-list"])
        self.page.goto(self.base + "/#/tasks")
        row = self.page.locator("li", has=self.page.get_by_role("link", name=self.PAGE))
        row.get_by_role("button", name="Status: Open").click()
        self.page.get_by_role("menuitem", name="Remove from task list").click()
        expect(self.page.get_by_text("Removed from task list")).to_be_visible()
        expect(self.page.get_by_text("Nothing on the task list")).to_be_visible()
        self.assertEqual(self.tags(), [])
        self.page.locator("[data-sonner-toast]", has_text="Removed from task list").get_by_role("button", name="Undo").click()
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(1)
        self.assertEqual(self.tags(), ["task-list"])

    def test_toggling_keeps_tags_set_on_the_server_after_the_app_loaded(self):
        self.page.goto(self.base + "/#/")
        row = self.page.locator("li", has=self.page.get_by_role("link", name=self.PAGE))
        expect(row).to_have_count(1)
        self.patch({"tags": ["from-agent"]})  # say `tidemark tags`, after the app loaded its list
        row.get_by_role("button", name="Status: Open").click()
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url) as req:
            self.page.get_by_role("menuitem", name="Add to task list").click()
        self.assertEqual(json.loads(req.value.post_data), {"add_tags": ["task-list"]})
        expect(self.page.get_by_text("Added to task list")).to_be_visible()
        self.assertEqual(self.tags(), ["from-agent", "task-list"])
        self.patch({"tags": ["from-agent", "task-list", "second"]})
        with self.page.expect_response(lambda r: r.request.method == "PATCH" and "/api/items/" in r.url) as res:
            self.page.locator("[data-sonner-toast]", has_text="Added to task list").get_by_role("button", name="Undo").click()
        self.assertEqual(json.loads(res.value.request.post_data), {"remove_tags": ["task-list"]})
        self.assertEqual(self.tags(), ["from-agent", "second"])

    def test_a_done_page_keeps_its_tag_and_drops_out_of_the_open_tab(self):
        self.patch({"tags": ["task-list"], "status": "done"})
        self.page.goto(self.base + "/#/tasks")
        expect(self.page.get_by_role("heading", name="Task list")).to_be_visible()
        expect(self.page.get_by_text("Nothing open here")).to_be_visible()
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(0)
        self.page.get_by_role("radiogroup", name="Status").get_by_role("radio", name=re.compile("^Done")).click()
        expect(self.page.get_by_role("link", name=self.PAGE)).to_have_count(1)
        self.assertEqual(self.tags(), ["task-list"])

    def test_phone_header_picks_the_task_list_after_the_reading_list(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.base + "/#/")
        self.page.get_by_role("button", name="All pages").click()
        names = [n.strip() for n in self.page.get_by_role("menuitem").all_inner_texts()]
        self.assertEqual([re.sub(r"\s*\d+$", "", n) for n in names[:3]], ["All pages", "Reading list", "Task list"])
        self.page.get_by_role("menuitem", name=re.compile("^Task list")).click()
        self.page.wait_for_url(re.compile(r"#/tasks$"))
        expect(self.page.get_by_role("button", name="Task list")).to_be_visible()

    def test_palette_finds_the_task_list_as_todo(self):
        self.page.goto(self.base + "/#/")
        self.page.get_by_role("link", name=self.PAGE).first.wait_for()
        self.page.keyboard.press("Control+K")
        palette = self.page.get_by_role("dialog", name="Commands")
        palette.get_by_role("combobox").fill("todo")
        option = palette.get_by_role("option", name="Task list", exact=True)
        expect(option).to_have_count(1)
        option.click()
        self.page.wait_for_url(re.compile(r"#/tasks$"))


class Palette(Browser):
    """Cmd+K (Ctrl+K) or, with Vim keys, `:` opens a palette of the commands the page offers now; bn.addCommand adds
    commands to the same list (the app adds its page-bar actions this way)."""

    PAINT = """() => {
      bn.addCommand({ id: 'test.red', name: 'Paint red', run: () => { document.body.dataset.paint = 'red'; } });
      bn.addCommand({ id: 'test.blue', name: 'Paint blue', run: () => { document.body.dataset.paint = 'blue'; } });
    }"""

    def setUp(self):
        super().setUp()
        self.open(self.write(sections("<p>Alpha one.</p>"), "palette"))
        self.page.evaluate(self.PAINT)

    def is_open(self) -> bool:
        return self.page.evaluate("bn.palette.isOpen()")

    def names(self) -> list[str]:
        return self.page.evaluate("[...document.querySelectorAll('.bn-pal-opt .bn-pal-name')].map(n => n.textContent)")

    def paint(self) -> str | None:
        return self.page.evaluate("document.body.dataset.paint || null")

    def test_mod_k_opens_and_closes_it_also_from_a_text_box(self):
        kb = self.page.keyboard
        kb.press("Control+K")
        self.assertTrue(self.is_open())
        self.assertTrue(self.page.evaluate("document.activeElement.classList.contains('bn-pal-q')"))
        self.assertIn("Comments panel", self.names())
        kb.press("Meta+K")
        self.assertFalse(self.is_open(), "Cmd+K again closes it")
        kb.press(" ")
        kb.press("n")
        kb.press("Meta+K")
        self.assertTrue(self.is_open(), "Cmd+K works while a text box has focus")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "")

    def test_colon_opens_it_with_vim_keys_outside_a_text_box(self):
        kb = self.page.keyboard
        self.page.evaluate("bn.review.vim(true)")
        kb.press(":")
        self.assertTrue(self.is_open())
        kb.press("Escape")
        kb.press(" ")
        kb.press("n")
        kb.type("a:b")
        self.assertFalse(self.is_open(), "`:` typed in a box stays text")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "a:b")
        self.page.evaluate("document.activeElement.blur(); bn.review.vim(false)")
        kb.press(":")
        self.assertFalse(self.is_open(), "without Vim keys `:` opens nothing")

    def test_typing_filters_fuzzily_on_name_id_and_help(self):
        kb = self.page.keyboard
        kb.press("Control+K")
        kb.type("ldm")
        self.assertEqual(self.names()[0], "Light or dark mode", "letters in order, not a substring")
        self.assertNotIn("Comments panel", self.names())
        self.page.fill(".bn-pal-q", "clipboard")
        self.assertEqual(self.names()[0], "Export Markdown", "the help text matches too")
        self.page.fill(".bn-pal-q", "test.blue")
        self.assertEqual(self.names()[0], "Paint blue", "the id matches too")
        self.page.fill(".bn-pal-q", "zzqx")
        self.assertEqual(self.names(), [])

    def run_after(self, moves: list[str]) -> tuple[list[str], str | None]:
        """Open the palette on the two Paint commands, press the moves and Enter: the names listed, the colour painted."""
        kb = self.page.keyboard
        kb.press("Meta+K")
        kb.type("paint")
        names = self.names()
        for m in moves:
            kb.press(m)
        kb.press("Enter")
        return names, self.paint()

    def test_enter_runs_the_selected_command_after_moving(self):
        kb = self.page.keyboard
        kb.press("Control+K")
        kb.type("comments panel")
        kb.press("Enter")
        self.assertFalse(self.is_open())
        self.assertTrue(self.page.evaluate("bn.review.isOpen()"), "Enter ran Comments panel")
        for moves, i in [([], 0), (["ArrowDown"], 1), (["ArrowDown", "ArrowUp"], 0), (["ArrowUp"], 1),
                         (["Control+n"], 1), (["Control+n", "Control+p"], 0)]:
            names, painted = self.run_after(moves)
            self.assertEqual(sorted(names), ["Paint blue", "Paint red"])
            self.assertEqual(painted, names[i].split()[1], f"{moves} runs {names[i]}")

    def test_vim_moves_with_ctrl_j_and_ctrl_k_only_when_on(self):
        self.page.evaluate("bn.review.vim(false)")
        names, painted = self.run_after(["Control+j"])
        self.assertEqual(painted, names[0].split()[1], "Ctrl+j does not move without Vim keys")
        self.page.evaluate("bn.review.vim(true)")
        names, painted = self.run_after(["Control+j"])
        self.assertEqual(painted, names[1].split()[1])
        names, painted = self.run_after(["Control+j", "Control+k"])
        self.assertEqual(painted, names[0].split()[1], "with Vim keys Ctrl+K moves up, it does not close")

    def test_a_command_the_page_does_not_offer_is_not_listed(self):
        self.page.evaluate("""() => { window.ready = false;
          bn.addCommand({ id: 'test.later', name: 'Only when ready', when: () => window.ready,
                          run: () => { document.body.dataset.paint = 'ran'; } }); }""")
        kb = self.page.keyboard
        kb.press("Control+K")
        names = self.names()
        self.assertNotIn("Only when ready", names)
        self.assertNotIn("Mark as read", names, "no change marks on a first read")
        self.assertNotIn("Next match", names, "no search yet")
        self.assertIn("Paint red", names)
        kb.press("Escape")
        self.page.evaluate("window.ready = true")
        kb.press("Control+K")
        self.assertIn("Only when ready", self.names())

    def test_recent_commands_come_first_also_after_a_reload(self):
        kb = self.page.keyboard
        for name in ["Paint blue", "Paint red"]:
            kb.press("Control+K")
            kb.type(name)
            kb.press("Enter")
        kb.press("Control+K")
        self.assertEqual(self.names()[:2], ["Paint red", "Paint blue"], "the last run first")
        kb.press("Escape")
        self.page.reload()
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(self.PAINT)
        kb.press("Control+K")
        self.assertEqual(self.names()[:2], ["Paint red", "Paint blue"])

    def test_esc_closes_it_and_returns_focus_where_it_was(self):
        kb = self.page.keyboard
        kb.press(" ")
        kb.press("n")
        kb.type("draft")
        kb.press("Meta+K")
        self.assertTrue(self.is_open())
        kb.press("Escape")
        self.assertFalse(self.is_open())
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "bn-notes")
        self.assertTrue(self.page.get_by_role("dialog", name="General notes").is_visible(), "Esc closed only the palette")
        kb.type(" more")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "draft more")

    def test_add_command_replaces_by_id_and_returns_a_remover(self):
        def ids() -> list[str]:
            return self.page.evaluate("bn.commands.map(c => c.id)")

        self.assertEqual(ids().count("test.red"), 1)
        self.page.evaluate("""() => { window.undo = bn.addCommand({ id: 'test.red', name: 'Paint crimson',
          help: 'Paint the page crimson', run: () => { document.body.dataset.paint = 'crimson'; } }); }""")
        self.assertEqual(ids().count("test.red"), 1, "the same id replaces the entry")
        self.assertEqual(self.page.evaluate("bn.commands.find(c => c.id === 'test.red').name"), "Paint crimson")
        self.assertTrue(self.page.evaluate("Object.isFrozen(bn.commands)"))
        self.page.evaluate("bn.commands.find(c => c.id === 'test.red').run()")
        self.assertEqual(self.paint(), "crimson")
        self.page.evaluate("undo()")
        self.assertNotIn("test.red", ids())
        self.page.keyboard.press("Control+K")
        self.assertNotIn("Paint crimson", self.names())

    def test_comment_on_the_selection_comments_on_the_text_selected_before_it_opened(self):
        self.page.evaluate("""() => { const t = [...document.querySelectorAll('main p')]
            .find(p => p.textContent.startsWith('Alpha')).firstChild;
          const r = document.createRange(); r.setStart(t, 0); r.setEnd(t, 9);
          getSelection().removeAllRanges(); getSelection().addRange(r); }""")
        kb = self.page.keyboard
        kb.press("Control+K")
        kb.type("comment on the selection")
        self.assertEqual(self.names()[0], "Comment on the selection")
        kb.press("Enter")
        self.assertFalse(self.is_open())
        self.page.wait_for_selector(".anno-pop textarea", timeout=2000)
        self.assertEqual(self.page.text_content(".anno-pop .quote"), "Alpha one")

    def test_it_does_not_open_over_the_figure_viewer(self):
        img = 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300"/>'
        self.open(self.write(sections(f'<figure class="fig"><img src="{img}" alt=""><figcaption>C.</figcaption></figure>'),
                             "palette-lightbox"))
        self.page.click("figure.fig img")
        self.assertTrue(self.page.is_visible("#bn-lightbox"))
        self.page.keyboard.press("Control+K")
        self.assertFalse(self.is_open(), "Cmd+K over the figure viewer opens nothing")
        self.assertFalse(self.page.evaluate("bn.palette.open()"))

    def test_keys_an_input_method_composes_with_reach_it(self):
        self.page.keyboard.press("Control+K")
        compose = """k => document.activeElement.dispatchEvent(new KeyboardEvent('keydown',
          { key: k, isComposing: true, bubbles: true, cancelable: true }))"""
        self.page.evaluate(compose, "Escape")
        self.assertTrue(self.is_open(), "Esc while composing cancels the composition, not the palette")
        self.page.evaluate(compose, "ArrowDown")
        self.assertEqual(self.page.evaluate("document.querySelector('.bn-pal-opt[aria-selected=true]').id.endsWith('-0')"),
                         True, "an arrow while composing does not move the selection")


class AppPalette(InApp):
    """Cmd+K in the app opens the page's palette, which lists the app's page-bar commands."""

    DOC_ID = "app-palette"

    def test_mod_k_in_the_app_opens_the_page_palette_and_esc_gives_focus_back(self):
        self.open_app()
        inner = self.page.frames[1]
        is_open = "() => bn.palette.isOpen()"
        self.page.evaluate("document.activeElement && document.activeElement.blur()")
        self.assertEqual(self.page.evaluate("document.activeElement.tagName"), "BODY", "focus starts in the app")
        self.page.evaluate("""() => window.dispatchEvent(new KeyboardEvent('keydown',
          { key: 'k', code: 'KeyK', ctrlKey: true, isComposing: true, bubbles: true, cancelable: true }))""")
        self.assertFalse(inner.evaluate(is_open), "Cmd+K while an input method composes opens nothing")
        self.page.keyboard.press("Control+K")
        self.assertTrue(inner.evaluate(is_open))
        names = inner.evaluate("[...document.querySelectorAll('.bn-pal-opt .bn-pal-name')].map(n => n.textContent)")
        self.assertIn("Status: Done", names)
        self.page.keyboard.press("Escape")
        self.assertFalse(inner.evaluate(is_open))
        self.assertEqual(self.page.evaluate("document.activeElement.tagName"), "BODY", "Esc gives the focus back to the app")
        self.assertFalse(inner.evaluate("document.hasFocus()"))


class AppViewPalette(InApp):
    """Cmd+K (Ctrl+K) outside a page opens the app's palette: the commands the view offers now, and the library's pages."""

    DOC_ID = "app-view-palette"

    def setUp(self):
        build = app.build

        def with_tides(cfg, *a):  # a second page, in place before the server scans its roots
            (cfg.roots["documents"] / "tides.html").write_text(
                '<!DOCTYPE html><html lang="en" data-doc-id="tides"><head><meta charset="utf-8"><title>Tide tables</title>'
                '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
                '</head><body><main><h1>Tide tables</h1></main></body></html>')
            return build(cfg, *a)

        with mock.patch.object(app, "build", with_tides):
            super().setUp()

    def open_list(self, hash="#/"):
        self.page.goto(self.base + "/" + hash)
        self.page.get_by_role("link", name="Tide tables").first.wait_for()

    def palette(self):
        return self.page.get_by_role("dialog", name="Commands")

    def option(self, name):
        return self.palette().get_by_role("option", name=name, exact=True)

    def test_mod_k_opens_the_palette_in_the_library(self):
        self.open_list()
        self.page.evaluate("""() => window.dispatchEvent(new KeyboardEvent('keydown',
          { key: 'k', code: 'KeyK', ctrlKey: true, isComposing: true, bubbles: true, cancelable: true }))""")
        self.page.wait_for_timeout(150)
        self.assertEqual(self.page.get_by_role("dialog").count(), 0, "Cmd+K while an input method composes opens nothing")
        self.page.evaluate("() => { const d = document.createElement('div'); d.id = 'other'; d.setAttribute('role', 'dialog'); document.body.append(d) }")
        self.page.keyboard.press("Control+K")
        self.page.wait_for_timeout(150)
        self.assertEqual(self.palette().count(), 0, "Cmd+K over another dialog opens nothing")
        self.page.evaluate("() => document.getElementById('other').remove()")
        self.page.keyboard.press("Control+K")
        expect(self.palette()).to_be_visible()
        expect(self.palette().get_by_role("combobox")).to_be_focused()

    def test_lists_only_the_actions_the_view_offers(self):
        self.open_list()
        self.page.keyboard.press("Control+K")
        for name in ("Show Done", "Show All", "Month view", "Search", "Task list", "Lessons", "Dark mode"):
            expect(self.option(name)).to_have_count(1)
        for name in ("Show Open", "List view", "All pages", "Previous month", "New lesson", "Jobs", "Light mode"):
            expect(self.option(name)).to_have_count(0)
        self.page.keyboard.press("Escape")
        self.page.get_by_role("radio", name="Month").click()
        self.page.keyboard.press("Control+K")
        for name in ("List view", "Previous month", "Next month"):
            expect(self.option(name)).to_have_count(1)
        expect(self.option("Month view")).to_have_count(0)
        self.page.keyboard.press("Escape")
        self.page.goto(self.base + "/#/lessons")
        expect(self.page.locator("aside").get_by_role("link", name="Lessons")).to_have_attribute("aria-current", "page")
        self.page.keyboard.press("Control+K")
        expect(self.option("All pages")).to_have_count(1)
        for name in ("Month view", "Lessons"):
            expect(self.option(name)).to_have_count(0)

    def test_a_command_does_what_its_button_does(self):
        self.open_list()
        done = self.page.get_by_role("radiogroup", name="Status").get_by_role("radio", name="Done")
        self.page.keyboard.press("Control+K")
        self.page.keyboard.type("show done")
        self.page.keyboard.press("Enter")
        expect(self.palette()).to_have_count(0)
        expect(done).to_have_attribute("aria-checked", "true")
        self.page.keyboard.press("Control+K")
        self.option("Month view").click()
        expect(self.page.get_by_role("radio", name="Month")).to_have_attribute("aria-checked", "true")
        self.page.keyboard.press("Control+K")
        self.page.keyboard.type("search")
        self.page.keyboard.press("Enter")
        expect(self.page.locator('input[data-slot="search"]')).to_be_focused()

    def test_recent_commands_come_first(self):
        self.open_list()
        self.page.keyboard.press("Control+K")
        self.option("Show Archived").click()
        self.page.keyboard.press("Control+K")
        self.option("Show Open").click()
        self.page.keyboard.press("Control+K")
        expect(self.palette().get_by_role("option").first).to_have_text("Show Archived")
        self.page.keyboard.press("Enter")
        expect(self.page.get_by_role("radio", name="Archived")).to_have_attribute("aria-checked", "true")

    def test_opens_a_page_by_name(self):
        self.open_list()
        self.page.keyboard.press("Control+K")
        expect(self.option("Tide tables")).to_have_count(0)
        self.page.keyboard.type("tide tab")
        self.page.keyboard.press("Enter")
        self.page.wait_for_url("**/#/r/documents%2Ftides.html")

    def test_esc_closes_it_and_gives_the_focus_back(self):
        self.open_list()
        search = self.page.locator('input[data-slot="search"]')
        search.focus()
        self.page.keyboard.press("Control+K")
        expect(self.palette()).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(self.palette()).to_have_count(0)
        expect(search).to_be_focused()

    def test_a_command_the_view_no_longer_offers_does_not_run(self):
        self.page.goto(self.base + "/#/reading")
        self.page.evaluate("() => { location.hash = '#/' }")
        self.page.get_by_role("link", name="Tide tables").first.wait_for()
        self.page.keyboard.press("Control+K")
        self.option("Select pages").click()
        self.page.get_by_label("Select Tide tables").check()
        self.page.keyboard.press("Control+K")
        expect(self.option("Mark selected Archived")).to_have_count(1)
        self.page.go_back()
        self.page.wait_for_url("**/#/reading")
        patches = []
        self.page.on("request", lambda r: patches.append(r.url) if r.method == "PATCH" else None)
        self.option("Mark selected Archived").click()
        expect(self.palette()).to_have_count(0)
        self.page.wait_for_timeout(300)
        self.assertEqual(patches, [], "the empty reading list has no selected page to archive")
        with urllib.request.urlopen(self.base + "/api/items") as r:
            tides = next(i for i in json.loads(r.read())["items"] if i["url"] == "/documents/tides.html")
        self.assertEqual(tides["status"], "open")

    def test_mod_k_leaves_an_open_tags_menu_alone(self):
        with urllib.request.urlopen(self.base + "/api/items") as r:
            rid = json.loads(r.read())["items"][0]["id"]
        urllib.request.urlopen(urllib.request.Request(f"{self.base}/api/items/{rid}", method="PATCH", data=b'{"tags": ["sea"]}',
                                                      headers={"Content-Type": "application/json"})).close()
        self.open_list()
        self.page.get_by_role("button", name="Tags").click()
        listbox = self.page.get_by_role("listbox")
        expect(listbox).to_be_visible()
        self.page.keyboard.press("Control+K")
        self.page.wait_for_timeout(150)
        expect(self.palette()).to_have_count(0)
        expect(listbox).to_be_visible()

    def test_refresh_runs_once_at_a_time_on_a_phone(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.open_list()
        held = []
        self.ctx.route(lambda url: url.split("?")[0].endswith("/api/items"), lambda route: held.append(route))  # the context also sees the service worker's requests
        button = self.page.locator("header").get_by_role("button", name="Refresh")
        button.click()
        expect(button).to_be_disabled()
        self.page.keyboard.press("Control+K")
        expect(self.palette()).to_be_visible()
        expect(self.option("Refresh")).to_have_count(0)
        self.page.keyboard.press("Escape")
        self.assertEqual(len(held), 1)
        held.pop().continue_()
        expect(button).to_be_enabled()
        self.page.keyboard.press("Control+K")
        self.option("Refresh").click()
        expect(button).to_be_disabled()
        self.assertEqual(len(held), 1)
        held.pop().continue_()
        expect(button).to_be_enabled()


# A paste into a box: an image drawn on a canvas, or plain text; answers whether the page took over the paste.
PASTE = """async ([sel, kind]) => {
  const box = document.querySelector(sel), dt = new DataTransfer();
  if (kind === 'image') {
    const c = document.createElement('canvas'); c.width = 240; c.height = 150;
    const g = c.getContext('2d'); g.fillStyle = '#2a6f97'; g.fillRect(0, 0, 240, 150);
    g.fillStyle = '#fff'; g.font = '28px sans-serif'; g.fillText('screenshot', 40, 85);
    const blob = await new Promise(r => c.toBlob(r, 'image/png'));
    dt.items.add(new File([blob], 'image.png', { type: 'image/png' }));
  } else dt.setData('text/plain', 'pasted words');
  const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
  box.dispatchEvent(ev);
  return ev.defaultPrevented;
}"""
# A paste or a drop of an image labelled with the given text, so two images differ; answers whether the page took it.
CLIP = """async ([sel, how, label]) => {
  const box = document.querySelector(sel), dt = new DataTransfer();
  const c = document.createElement('canvas'); c.width = 240; c.height = 150;
  const g = c.getContext('2d'); g.fillStyle = '#2a6f97'; g.fillRect(0, 0, 240, 150);
  g.fillStyle = '#fff'; g.font = '28px sans-serif'; g.fillText(label, 40, 85);
  const blob = await new Promise(r => c.toBlob(r, 'image/png'));
  dt.items.add(new File([blob], 'image.png', { type: 'image/png' }));
  const o = { bubbles: true, cancelable: true };
  const ev = how === 'drop' ? new DragEvent('drop', { dataTransfer: dt, ...o }) : new ClipboardEvent('paste', { clipboardData: dt, ...o });
  box.dispatchEvent(ev);
  return ev.defaultPrevented;
}"""
# Holds the page's image uploads until release(i) lets the i-th held one (the oldest by default) through,
# or fail(i) answers it with a server error.
HOLD = """() => {
  const f = window.fetch, held = [];
  window.fetch = (u, o) => String(u).includes('/api/assets') ? new Promise(r => held.push(x => r(x || f(u, o)))) : f(u, o);
  window.release = i => held.splice(i || 0, 1)[0]();
  window.fail = i => held.splice(i || 0, 1)[0](new Response('{"error": "disk full"}', { status: 500 }));
}"""
SERVED_HEAD = '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
PASTE_BODY = "<h2>Budget</h2><p id='p1'>The budget grows by ten percent next year.</p>"
ANSWER_BODY = (PASTE_BODY + "<div class='question' data-id='name' data-type='text'><p class='q-text'>Which name?</p></div>"
               "<h2>Later</h2><div class='question' data-id='when' data-type='text'><p class='q-text'>When?</p></div>")
ANSWER = ".question[data-id='name'] textarea.q-input"
OPTION_BODY = (PASTE_BODY + "<div class='question' data-id='queue' data-type='single'><p class='q-text'>Which queue?</p>"
               "<ul><li data-value='pg'>Postgres</li><li data-value='redis'>Redis</li></ul></div>")
OPT_NOTE = ".question textarea.q-opt-note"


class PasteImage(Browser):
    """An image pasted into a comment box or the general notes goes to the server, beside the page."""

    def serve(self, body: str = PASTE_BODY) -> str:
        home = self.dir.resolve()
        docs = home / "docs"
        docs.mkdir()
        (docs / "review.html").write_text(
            '<!DOCTYPE html><html lang="en" data-doc-id="paste-image"><head><meta charset="utf-8"><title>T</title>'
            f'{SERVED_HEAD}</head><body><main><h1>T</h1>{body}</main></body></html>')
        for p in (mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch.object(app.Handler, "log_message", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        cfg = config.Config(path=home / "config.toml", exists=False, roots={"documents": docs}, lessons_dir=home / "lessons")
        srv, _ = app.build(cfg, "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.docs = docs
        without_app(self)
        return "http://127.0.0.1:%d/documents/review.html" % srv.server_address[1]

    def comment_box(self):
        self.page.click("#p1", click_count=3)
        self.page.click(".anno-add")
        return self.page.wait_for_selector(".anno-pop textarea")

    def open_notes(self) -> None:
        """Opens the general notes the reader's way, the panel button then General notes."""
        self.page.click("#bn-comments")
        self.page.locator(".anno-head").get_by_role("button", name="General notes").click()
        self.assertTrue(self.page.get_by_role("dialog", name="General notes").is_visible())
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "bn-notes")

    def test_pasted_image_in_a_comment_shows_and_exports_its_path(self):
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        self.comment_box()
        self.assertTrue(self.page.evaluate(PASTE, [".anno-pop textarea", "image"]))
        thumb = self.page.wait_for_selector(".anno-pop .anno-shots img")
        self.page.wait_for_function("() => document.querySelector('.anno-pop .anno-shots img').naturalWidth > 0")
        files = list((self.docs / "review.assets").iterdir())
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].suffix, ".png")
        self.assertIn(f"![image]({files[0]})", self.page.input_value(".anno-pop textarea"))
        self.assertTrue(thumb.is_visible())
        # text still pastes the browser's way
        self.assertFalse(self.page.evaluate(PASTE, [".anno-pop textarea", "text"]))
        self.page.fill(".anno-pop textarea", self.page.input_value(".anno-pop textarea") + "\nThe chart is cut off here.")
        self.page.click(".anno-pop .anno-btn.primary")
        md = self.page.evaluate("bn.review.markdown()")
        self.assertIn(f"![image]({files[0]})", md)
        self.assertIn("The chart is cut off here.", md)
        # the saved comment keeps its image: reopening it shows the thumbnail again
        self.page.reload()
        self.page.wait_for_selector(".bn-bar")
        self.page.click("mark.anno")
        self.page.wait_for_function("() => { const i = document.querySelector('.anno-pop .anno-shots img'); return i && i.naturalWidth > 0; }")

    def test_pasted_image_in_the_general_notes(self):
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate("bn.review.setNotes('Overall fine.\\n')")
        self.open_notes()
        self.assertTrue(self.page.evaluate(PASTE, ["#bn-notes", "image"]))
        self.page.wait_for_function("() => { const i = document.querySelector('.anno-notes-wrap .anno-shots img'); return i && i.naturalWidth > 0; }")
        (shot,) = (self.docs / "review.assets").iterdir()
        self.assertIn(f"![image]({shot})", self.page.evaluate("bn.review.notes()"))
        self.assertIn(f"![image]({shot})", self.page.evaluate("bn.review.markdown()"))

    def test_standalone_page_leaves_an_image_paste_alone(self):
        errors = []
        self.page.on("pageerror", lambda e: errors.append(str(e)))
        self.open(self.write(PASTE_BODY, "paste-standalone"))
        box = self.comment_box()
        box.fill("Kept text")
        self.assertFalse(self.page.evaluate(PASTE, [".anno-pop textarea", "image"]))
        self.assertFalse(self.page.evaluate(PASTE, [".anno-pop textarea", "text"]))
        self.assertEqual(self.page.input_value(".anno-pop textarea"), "Kept text")
        self.assertEqual(self.page.query_selector_all(".anno-pop .anno-shots img"), [])
        self.assertEqual(errors, [])

    def shots(self, n: int) -> list:
        """Waits for n thumbnails in the comment box; the pasted files, oldest name first."""
        self.page.wait_for_function("n => document.querySelectorAll('.anno-pop .anno-shots img').length === n", arg=n)
        return sorted((self.docs / "review.assets").iterdir())

    def test_save_waits_for_a_pending_upload(self):
        """Ctrl+S or Save while an image uploads keeps the box open, says so, and saves once the path is in."""
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        box = self.comment_box()
        box.type("See:")
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "one"])
        self.page.keyboard.press("Control+s")
        self.assertTrue(self.page.is_visible(".anno-pop"), "the box waits for the upload")
        self.assertIn("Uploading", self.page.inner_text(".anno-pop .anno-btn.primary"))
        self.page.evaluate("release()")
        self.page.wait_for_selector(".anno-pop", state="hidden")
        (one,) = (self.docs / "review.assets").iterdir()
        self.assertIn(f"![image]({one})", self.page.evaluate("bn.review.markdown()"))
        # reopened, a second image, the Save button
        self.page.click("mark.anno")
        self.page.wait_for_selector(".anno-pop textarea")
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "two"])
        self.page.click(".anno-pop .anno-btn.primary")
        self.assertTrue(self.page.is_visible(".anno-pop"), "the box waits for the upload")
        self.page.evaluate("release()")
        self.page.wait_for_selector(".anno-pop", state="hidden")
        md = self.page.evaluate("bn.review.markdown()")
        for f in (self.docs / "review.assets").iterdir():
            self.assertIn(f"![image]({f})", md)
        self.assertNotIn("uploading", md)

    def test_upload_lands_where_it_was_pasted(self):
        """Each image fills its own place in the text, whatever the reader selects or pastes while it uploads."""
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        box = self.comment_box()
        box.fill("alpha beta gamma")
        select = "([a, b]) => document.querySelector('.anno-pop textarea').setSelectionRange(a, b)"
        self.page.evaluate(select, [0, 0])
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "one"])
        end = len(box.input_value())
        self.page.evaluate(select, [end, end])
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "two"])
        i = box.input_value().index("beta")
        self.page.evaluate(select, [i, i + 4])
        self.page.evaluate("release(1)")  # the second paste answers first
        (two,) = self.shots(1)
        self.page.evaluate("release()")
        (one,) = [f for f in self.shots(2) if f != two]
        v = box.input_value()
        self.assertIn("alpha beta gamma", v)
        self.assertLess(v.index(f"![image]({one})"), v.index("alpha"))
        self.assertLess(v.index("gamma"), v.index(f"![image]({two})"))
        self.assertNotIn("uploading", v)
        s, e = self.page.evaluate("() => { const t = document.querySelector('.anno-pop textarea'); return [t.selectionStart, t.selectionEnd]; }")
        self.assertEqual(v[s:e], "beta", "the reader's selection stays")

    def test_one_undo_takes_the_image_out(self):
        """Ctrl+Z (Cmd+Z on a Mac) after an upload removes the whole image reference and leaves nothing in its place."""
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        box = self.comment_box()
        box.type("See:")
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "one"])
        (one,) = self.shots(1)
        self.assertEqual(box.input_value(), f"See:\n![image]({one})\n")
        self.page.keyboard.press("ControlOrMeta+z")
        self.assertEqual(box.input_value(), "See:")
        self.page.keyboard.press("Control+s")
        self.page.wait_for_selector(".anno-pop", state="hidden")
        md = self.page.evaluate("bn.review.markdown()")
        self.assertIn("See:", md)
        self.assertNotIn("](", md)

    def test_notes_change_only_by_the_image_while_it_uploads(self):
        """The general notes are read-only during an upload, so nothing half-done is saved or survives a reload."""
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        self.page.evaluate("bn.review.setNotes('Overall fine.\\n')")
        self.open_notes()
        self.page.evaluate(CLIP, ["#bn-notes", "paste", "one"])
        self.page.keyboard.type("More")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "Overall fine.\n")
        self.assertEqual(self.page.get_attribute("#bn-notes", "aria-busy"), "true", "the box shows the upload")
        self.page.reload()
        self.page.wait_for_selector(".bn-bar")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "Overall fine.\n")

    def server_notes(self, want: str) -> str:
        """The general notes the server holds, once they equal want or after five seconds."""
        deadline, notes = time.time() + 5, None
        while time.time() < deadline:
            for f in self.dir.glob("lessons/_data/review/pages/*.json"):
                notes = json.loads(f.read_text()).get("data", {}).get("notes")
            if notes == want:
                break
            time.sleep(0.1)
        return notes

    def test_restore_during_an_upload_drops_the_image(self):
        """Restore rewrites the notes while an image uploads: the notes keep exactly the restored text."""
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        self.page.evaluate("bn.review.setNotes('abc def')")
        self.open_notes()
        self.page.evaluate("document.querySelector('#bn-notes').setSelectionRange(4, 7)")
        self.page.evaluate(CLIP, ["#bn-notes", "paste", "one"])
        self.page.evaluate("localStorage.setItem('anno:paste-image:prev', JSON.stringify({at: 1, comments: [], answers: {}, notes: 'Prior round notes'}))")
        self.page.evaluate("bn.review.restore()")
        want = "Prior round notes\n\nabc def"
        with self.page.expect_response(lambda r: "/api/assets" in r.url):
            self.page.evaluate("release()")
        self.page.wait_for_timeout(300)  # the answer is read and would land
        self.assertEqual(self.page.input_value("#bn-notes"), want)
        self.assertEqual(self.page.evaluate("bn.review.notes()"), want)
        self.assertFalse(self.page.evaluate("document.querySelector('#bn-notes').readOnly"))
        self.assertIsNone(self.page.get_attribute("#bn-notes", "aria-busy"))
        self.assertEqual(self.server_notes(want), want)

    def test_failed_upload_leaves_the_text_as_it_was(self):
        """A failed upload unlocks the box with its text and selection untouched, also when Save waited for it."""
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        box = self.comment_box()
        box.fill("alpha beta gamma")
        sel = "() => { const t = document.querySelector('.anno-pop textarea'); return [t.selectionStart, t.selectionEnd]; }"
        self.page.evaluate("document.querySelector('.anno-pop textarea').setSelectionRange(6, 10)")
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "one"])
        self.page.evaluate("fail()")
        self.page.wait_for_function("() => document.querySelector('.bn-toast').textContent.includes('did not upload')")
        self.assertEqual(box.input_value(), "alpha beta gamma")
        self.assertEqual(self.page.evaluate(sel), [6, 10])
        self.assertFalse(self.page.evaluate("document.querySelector('.anno-pop textarea').readOnly"))
        # the same paste over "beta", then Save, then the upload fails
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "two"])
        self.page.click(".anno-pop .anno-btn.primary")
        self.page.evaluate("fail()")
        self.page.wait_for_selector(".anno-pop", state="hidden")
        self.assertIn("alpha beta gamma", self.page.evaluate("bn.review.markdown()"))

    def test_vim_normal_mode_keeps_the_character_under_the_cursor(self):
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        box = self.comment_box()
        box.type("alpha")
        self.page.keyboard.press("Escape")
        self.assertEqual(self.page.inner_text(".anno-pop .vim-mode"), "NORMAL")
        self.page.evaluate(CLIP, [".anno-pop textarea", "paste", "one"])
        (one,) = self.shots(1)
        self.assertEqual(box.input_value(), f"alpha\n![image]({one})\n")

    def test_dropped_image_uploads_like_a_paste(self):
        self.page.goto(self.serve())
        self.page.wait_for_selector(".bn-bar")
        box = self.comment_box()
        box.fill("Dropped:")
        self.assertTrue(self.page.evaluate(CLIP, [".anno-pop textarea", "drop", "one"]))
        (one,) = self.shots(1)
        self.assertIn(f"![image]({one})", box.input_value())

    def answer_shot(self) -> None:
        """Waits for a loaded thumbnail under the name card's answer box."""
        self.page.wait_for_function(
            "() => { const i = document.querySelector(\".question[data-id='name'] .anno-shots img\"); return i && i.naturalWidth > 0; }")

    def test_pasted_image_in_an_answer_shows_and_exports_under_it(self):
        """An image pasted into a free-text answer is stored beside the page and exported under that answer."""
        self.page.goto(self.serve(ANSWER_BODY))
        self.page.wait_for_selector(".bn-bar")
        box = self.page.locator(ANSWER)
        box.fill("Blind name, as in this screenshot:")
        self.assertTrue(self.page.evaluate(PASTE, [ANSWER, "image"]))
        self.answer_shot()
        (shot,) = (self.docs / "review.assets").iterdir()
        self.assertEqual(shot.suffix, ".png")
        self.assertEqual(box.input_value(), f"Blind name, as in this screenshot:\n![image]({shot})\n")
        self.assertEqual(self.page.evaluate("bn.review.answers().name.text"), box.input_value(), "the answer is saved with its image")
        # the thumbnail sits under the box, after the Vim line, and the next card shows none
        order = self.page.evaluate("""() => [].map.call(document.querySelector(".question[data-id='name']").children,
                                       c => c.className.split(' ')[0])""")
        self.assertLess(order.index("q-input"), order.index("anno-shots"))
        self.assertEqual(order.index("q-input") + 1, order.index("anno-foot"), "the Vim line stays right under the box")
        self.assertEqual(self.page.query_selector_all(".question[data-id='when'] .anno-shots img"), [])
        md = self.page.evaluate("bn.review.markdown()")
        self.assertNotIn("## Answer when", md, "the next card, left unanswered, takes no section")
        part = md[md.index("## Answer name"):]
        self.assertIn(f"![image]({shot})", part, "the image is exported under its own answer")
        self.assertIn("Blind name", part)
        # a reload shows the saved answer's thumbnail again
        self.page.reload()
        self.page.wait_for_selector(".bn-bar")
        self.answer_shot()
        self.assertIn(f"![image]({shot})", self.page.input_value(ANSWER))

    def test_pasted_image_in_an_option_comment_shows_and_exports_with_it(self):
        """The comment under an option of a choice card takes an image as every other comment box does."""
        self.page.goto(self.serve(OPTION_BODY))
        self.page.wait_for_selector(".bn-bar")
        self.page.get_by_title("Comment on Redis").click()
        box = self.page.locator(OPT_NOTE)
        box.fill("See the chart:")
        self.assertTrue(self.page.evaluate(PASTE, [OPT_NOTE, "image"]), "the page takes the paste")
        thumb = self.page.locator(".question li.q-opt .anno-shots img")
        expect(thumb).to_be_visible()
        (shot,) = (self.docs / "review.assets").iterdir()
        want = f"See the chart:\n![image]({shot})\n"
        self.assertEqual(box.input_value(), want)
        self.assertEqual(self.page.evaluate("bn.review.answers().queue.optNotes"), {"redis": want})
        self.assertIn(f"![image]({shot})", self.page.evaluate("bn.review.markdown()"))
        # folding the comment takes its thumbnail along; a reload brings both back
        self.page.get_by_title("Comment on Redis").and_(self.page.locator("button")).click()
        expect(thumb).to_be_hidden()
        self.page.reload()
        self.page.wait_for_selector(".bn-bar")
        expect(thumb).to_be_visible()

    def test_image_still_uploading_moves_with_the_comment_on_other(self):
        """Leaving Other's row moves its comment to the new option; an image on its way lands there too."""
        self.page.goto(self.serve(OPTION_BODY))
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        self.page.fill(".question textarea.q-other-text", "Kafka")
        self.page.get_by_title("Comment on Other").click()
        self.page.fill(OPT_NOTE, "Why:")
        self.assertTrue(self.page.evaluate(CLIP, [OPT_NOTE, "paste", "one"]))
        self.page.click("#p1")
        self.page.wait_for_function("() => (bn.review.answers().queue.added || [])[0] === 'Kafka'")
        self.page.evaluate("release()")
        self.page.wait_for_function("() => ((bn.review.answers().queue.optNotes || {}).Kafka || '').includes('![image]')")
        (one,) = (self.docs / "review.assets").iterdir()
        a = self.page.evaluate("bn.review.answers().queue")
        self.assertEqual(a["optNotes"], {"Kafka": f"Why:\n![image]({one})\n"})
        self.assertNotIn("otherNote", a)

    def test_image_still_uploading_goes_with_the_removed_option(self):
        """An own option removed before its comment's image is in takes the comment along: the next one starts empty."""
        self.page.goto(self.serve(OPTION_BODY))
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        other = ".question textarea.q-other-text"
        self.page.fill(other, "Kafka")
        self.page.get_by_title("Comment on Other").click()
        self.page.fill(OPT_NOTE, "Why:")
        self.assertTrue(self.page.evaluate(CLIP, [OPT_NOTE, "paste", "one"]))
        self.page.click("#p1")
        self.page.get_by_title("Remove Kafka").click()
        self.page.evaluate("release()")
        self.page.wait_for_function(f"() => !document.querySelector(\"{OPT_NOTE}[aria-busy]\")")
        self.page.wait_for_timeout(300)  # the comment would move or stay
        self.page.fill(other, "Pulsar")
        self.page.click("#p1")
        self.page.wait_for_function("() => ((bn.review.answers().queue || {}).added || [])[0] === 'Pulsar'")
        a = self.page.evaluate("bn.review.answers().queue")
        self.assertNotIn("otherNote", a)
        self.assertNotIn("optNotes", a)

    def test_clear_all_empties_the_option_comment_in_focus(self):
        """The dialog gives the focus back to the comment box; the box is cleared all the same, its upload dropped."""
        self.page.goto(self.serve(OPTION_BODY))
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        self.page.get_by_title("Comment on Redis").click()
        box = self.page.locator(OPT_NOTE)
        box.fill("See the chart:")
        self.assertTrue(self.page.evaluate(CLIP, [OPT_NOTE, "paste", "one"]))
        box.focus()
        self.page.keyboard.press("ControlOrMeta+k")
        self.page.keyboard.type("clear all")
        self.page.keyboard.press("Enter")
        self.page.get_by_role("alertdialog").get_by_role("button", name="Clear all").click()
        expect(box).to_be_focused()
        with self.page.expect_response(lambda r: "/api/assets" in r.url):
            self.page.evaluate("release()")
        self.page.wait_for_timeout(300)  # the answer is read and would land
        self.assertEqual(box.input_value(), "")
        self.assertEqual(self.page.evaluate("bn.review.answers()"), {})
        self.assertFalse(box.evaluate("b => b.readOnly"))

    def test_dropped_image_in_an_answer_uploads_like_a_paste(self):
        self.page.goto(self.serve(ANSWER_BODY))
        self.page.wait_for_selector(".bn-bar")
        self.assertTrue(self.page.evaluate(CLIP, [ANSWER, "drop", "one"]))
        self.answer_shot()
        (one,) = (self.docs / "review.assets").iterdir()
        self.assertEqual(self.page.evaluate("bn.review.answers().name.text"), f"![image]({one})\n")

    def test_answer_changes_only_by_the_image_while_it_uploads(self):
        """The answer box is read-only during an upload, so nothing half-done is saved or survives a reload."""
        self.page.goto(self.serve(ANSWER_BODY))
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        self.page.locator(ANSWER).fill("Blind")
        self.page.evaluate(CLIP, [ANSWER, "paste", "one"])
        self.page.keyboard.type("More")
        self.assertEqual(self.page.evaluate("bn.review.answers().name.text"), "Blind")
        self.assertEqual(self.page.get_attribute(ANSWER, "aria-busy"), "true", "the box shows the upload")
        self.page.evaluate("release()")
        self.answer_shot()
        (one,) = (self.docs / "review.assets").iterdir()
        self.assertEqual(self.page.evaluate("bn.review.answers().name.text"), f"Blind\n![image]({one})\n")
        self.assertIsNone(self.page.get_attribute(ANSWER, "aria-busy"))

    def test_clear_all_during_an_upload_leaves_the_answer_empty(self):
        """Clear all while an image uploads into an answer: the answer stays cleared and the box unlocks."""
        self.page.goto(self.serve(ANSWER_BODY))
        self.page.wait_for_selector(".bn-bar")
        self.page.evaluate(HOLD)
        self.page.locator(ANSWER).fill("Blind")
        self.page.evaluate(CLIP, [ANSWER, "paste", "one"])
        self.page.evaluate("document.getElementById('bn-clear').click()")
        self.page.get_by_role("alertdialog").get_by_role("button", name="Clear all").click()
        with self.page.expect_response(lambda r: "/api/assets" in r.url):
            self.page.evaluate("release()")
        self.page.wait_for_timeout(300)  # the answer is read and would land
        self.assertEqual(self.page.input_value(ANSWER), "")
        self.assertEqual(self.page.evaluate("bn.review.answers()"), {})
        self.assertFalse(self.page.evaluate(f"document.querySelector(\"{ANSWER}\").readOnly"))
        self.assertEqual(self.page.query_selector_all(".question[data-id='name'] .anno-shots img"), [])

    def test_standalone_page_says_images_need_the_server(self):
        self.open(self.write(PASTE_BODY, "paste-notice"))
        box = self.comment_box()
        box.fill("Kept")
        for how in ("paste", "drop"):
            self.page.evaluate("() => { const t = document.querySelector('.bn-toast'); t.hidden = true; t.textContent = ''; }")
            self.page.evaluate(CLIP, [".anno-pop textarea", how, "one"])
            self.assertTrue(self.page.is_visible(".bn-toast"), how)
            self.assertEqual(self.page.inner_text(".bn-toast"), "Images paste into the server copy of this page only.")
        self.assertEqual(box.input_value(), "Kept")


class LiveTabs(Browser):
    """Live reload over plain HTTP/1.1: the browser has six connections per host, so the open pages' event streams
    must leave room for the pages themselves and their requests."""

    def serve(self) -> str:
        home = self.dir.resolve()
        docs = self.docs = home / "docs"
        docs.mkdir()
        (docs / "page.html").write_text(
            '<!DOCTYPE html><html lang="en" data-doc-id="live-tabs"><head><meta charset="utf-8"><title>T</title>'
            f'{SERVED_HEAD}</head><body><main><h1>T</h1><p>First.</p></main></body></html>')
        for p in (mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch.object(app.Handler, "log_message", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        cfg = config.Config(path=home / "config.toml", exists=False, roots={"documents": docs}, lessons_dir=home / "lessons")
        srv, _ = app.build(cfg, "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(live.close_all)
        return "http://127.0.0.1:%d/documents/page.html" % srv.server_address[1]

    def test_eight_tabs_of_pages_all_load_and_still_reach_the_server(self):
        url = self.serve()
        tabs = [self.page] + [self.ctx.new_page() for _ in range(7)]
        for i, tab in enumerate(tabs):
            t0 = time.monotonic()
            tab.goto(url, timeout=8000)  # in the app's reader, as every tab
            tab.frame_locator("iframe").locator(".bn-bar").wait_for(timeout=8000)
            self.assertLess(time.monotonic() - t0, 4, f"tab {i} waited for a connection")
        ok = tabs[0].evaluate("() => fetch('/healthz', {cache: 'no-store'}).then(r => r.ok)")
        self.assertTrue(ok)
        self.assertLessEqual(sum(live.watches().values()), 4, "more streams than the cap leave free connections")
        # a tab holding a stream still updates: the edit reaches its bn.liveUpdate
        held = tabs[0].frames[1]
        held.evaluate("() => { window.__live = []; window.bn.liveUpdate = (h) => { window.__live.push(h) } }")
        page = self.docs / "page.html"
        st = page.stat()
        page.write_text(page.read_text().replace("First.", "Second."))
        os.utime(page, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        held.wait_for_function("() => window.__live.length > 0 && window.__live[0].includes('Second.')", timeout=5000)


def live_body(n: int = 3, extra: str = "") -> str:
    """Three long sections, a free-text question card in the second and a details block in the third."""
    out = []
    for s in range(1, n + 1):
        out.append(f"<h2>Section {s}</h2>")
        for i in range(12):
            out.append(f"<p id='s{s}p{i}'>Section {s} paragraph {i}. " + "Words about the topic. " * 12 + "</p>")
        if s == 2:
            out.append('<div class="question" data-id="why" data-type="text"><p class="q-text">Why?</p></div>')
        if s == 3:
            out.append("<details><summary>More detail</summary><p>Hidden detail text.</p></details>")
    return extra + "".join(out)


# Net count of the listeners on window and document (added minus removed), so a second boot that keeps the first
# one's listeners shows as a higher count.
COUNT_LISTENERS = """(() => {
  window.__listeners = 0;
  const add = EventTarget.prototype.addEventListener, rm = EventTarget.prototype.removeEventListener;
  const seen = new Set();
  const key = (t, type, fn, o) => [t === window ? 'w' : 'd', type, !!(o === true || (o && o.capture))].join(':');
  const ids = new WeakMap(); let n = 0;
  const id = (fn) => { if (!ids.has(fn)) ids.set(fn, ++n); return ids.get(fn); };
  EventTarget.prototype.addEventListener = function (type, fn, o) {
    if ((this === window || this === document) && fn) {
      const k = key(this, type, fn, o) + ':' + id(fn);
      if (!seen.has(k)) { seen.add(k); window.__listeners++; }
    }
    return add.call(this, type, fn, o);
  };
  EventTarget.prototype.removeEventListener = function (type, fn, o) {
    if ((this === window || this === document) && fn) {
      const k = key(this, type, fn, o) + ':' + id(fn);
      if (seen.delete(k)) window.__listeners--;
    }
    return rm.call(this, type, fn, o);
  };
})()"""


class LiveMorph(Browser):
    """bn.liveUpdate: an edit to the page's file shows in the open tab in place, and what the reader was doing
    (scroll, focus and caret, a typed comment, an answer, folded sections, the panel) stays as it was."""

    def serve(self, body: str, head: str = "") -> str:
        home = self.dir.resolve()
        docs = self.docs = home / "docs"
        docs.mkdir()
        self.file = docs / "page.html"
        self.file.write_text(
            '<!DOCTYPE html><html lang="en" data-doc-id="live-morph"><head><meta charset="utf-8"><title>Before</title>'
            f'{head}{SERVED_HEAD}</head><body><main><h1>Live</h1>{body}</main></body></html>')
        for p in (mock.patch.dict(os.environ, {"HOME": str(home)}), mock.patch.object(app.Handler, "log_message", lambda *a: None)):
            p.start()
            self.addCleanup(p.stop)
        cfg = config.Config(path=home / "config.toml", exists=False, roots={"documents": docs}, lessons_dir=home / "lessons")
        srv, _ = app.build(cfg, "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(live.close_all)
        without_app(self)
        self.page.add_init_script(COUNT_LISTENERS)
        self.page.goto("http://127.0.0.1:%d/documents/page.html" % srv.server_address[1])
        self.page.wait_for_selector(".bn-bar")
        self.page.wait_for_timeout(300)  # the event stream says hello before the edit
        return self.page.url

    def edit(self, *pairs: tuple[str, str]) -> None:
        st = self.file.stat()
        text = self.file.read_text()
        for old, new in pairs:
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.file.write_text(text)
        os.utime(self.file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

    def shows(self, text: str) -> None:
        # the text as read: the change marks keep the deleted words in the page as <del class="bn-del">
        self.page.wait_for_function("""(t) => { const m = document.querySelector('main').cloneNode(true);
          m.querySelectorAll('.bn-del').forEach((d) => d.remove()); return m.textContent.includes(t); }""",
                                    arg=text, timeout=8000)
        self.page.wait_for_timeout(100)

    def draft(self, pid: str, words: str):
        """A comment typed on a paragraph, not saved."""
        self.page.evaluate("(id) => document.getElementById(id).scrollIntoView({block: 'center'})", pid)
        self.page.click("#" + pid, click_count=3)
        self.page.click(".anno-add")
        box = self.page.wait_for_selector(".anno-pop textarea")
        box.type(words)
        return box

    def test_an_edit_shows_in_place_and_keeps_scroll_focus_and_the_typed_comment(self):
        self.serve(live_body())
        self.draft("s2p5", "Draft words here")
        self.page.evaluate("() => { const t = document.querySelector('.anno-pop textarea'); t.setSelectionRange(5, 5); }")
        self.page.evaluate("() => window.scrollTo(0, (document.documentElement.scrollHeight - innerHeight) / 2)")
        self.page.wait_for_timeout(200)
        before = self.page.evaluate("""() => ({
          y: scrollY, top: document.getElementById('s2p5').getBoundingClientRect().top,
          listeners: window.__listeners, commands: bn.commands.length,
          outline: bn.outline().length, rev: bn.review.rev() })""")
        self.assertGreater(before["y"], 500, "scrolled to the middle")
        # a paragraph inserted above the reader's place and a revised one below it
        self.edit(("<h2>Section 1</h2>", "<h2>Section 1</h2><p>A new opening paragraph. " + "More. " * 60 + "</p>"),
                  ("Section 3 paragraph 4.", "Section 3 paragraph four, revised."))
        self.shows("Section 3 paragraph four, revised.")
        after = self.page.evaluate("""() => {
          const t = document.activeElement;
          return { top: document.getElementById('s2p5').getBoundingClientRect().top, y: scrollY,
            tag: t.tagName, inPop: !!t.closest('.anno-pop'), value: t.value, caret: t.selectionStart,
            pops: document.querySelectorAll('.anno-pop').length, bars: document.querySelectorAll('.bn-bar').length,
            tocs: document.querySelectorAll('#bn-toc').length, layouts: document.querySelectorAll('.bn-layout').length,
            mains: document.querySelectorAll('main').length, listeners: window.__listeners,
            commands: bn.commands.length, outline: bn.outline().length, rev: bn.review.rev(),
            title: document.title, opening: document.querySelector('main').textContent.includes('A new opening') }; }""")
        self.assertTrue(after["opening"], "the new text shows")
        self.assertNotEqual(after["rev"], before["rev"], "the review layer knows the new revision")
        self.assertAlmostEqual(after["top"], before["top"], delta=2, msg="the paragraph in view stays where it was")
        self.assertGreater(after["y"], before["y"], "the page scrolled by the inserted paragraph")
        self.assertEqual((after["tag"], after["inPop"]), ("TEXTAREA", True), "the focus stays in the comment box")
        self.assertEqual(after["value"], "Draft words here", "the typed comment stays")
        self.assertEqual(after["caret"], 5, "and so does the caret")
        self.assertEqual((after["pops"], after["bars"], after["tocs"], after["layouts"], after["mains"]), (1, 1, 1, 1, 1))
        self.assertEqual(after["listeners"], before["listeners"], "no listener left behind or added twice")
        self.assertEqual(after["commands"], before["commands"])
        self.assertEqual(after["outline"], before["outline"])
        # the rebuilt page still works: the typed comment saves on the paragraph
        self.page.keyboard.press("Control+Enter")
        comments = self.page.evaluate("bn.review.comments()")
        self.assertEqual([c["body"] for c in comments], ["Draft words here"])
        self.assertEqual(self.page.locator("[aria-controls='bn-panel-comments'] .sum").text_content(), "1")

    def test_a_second_edit_still_shows_and_keeps_the_listeners_level(self):
        self.serve(live_body())
        n = self.page.evaluate("window.__listeners")
        self.edit(("Section 1 paragraph 1.", "Edit one."))
        self.shows("Edit one.")
        self.edit(("Edit one.", "Edit two."))
        self.shows("Edit two.")
        self.assertEqual(self.page.evaluate("window.__listeners"), n)
        self.assertEqual(self.page.locator(".bn-toc a").count(), 3)
        # one press of c opens the panel: a doubled handler would open and close it again (with Vim keys a bare c
        # belongs to the page cursor)
        self.page.evaluate("bn.review.vim(false)")
        self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        self.page.keyboard.press("c")
        self.assertTrue(self.page.evaluate("bn.review.isOpen()"))

    def test_a_removed_section_keeps_the_draft_and_says_where(self):
        self.serve(live_body())
        self.draft("s3p2", "Keep me")
        start = self.file.read_text().index("<h2>Section 3</h2>")
        end = self.file.read_text().index("</main>")
        self.edit((self.file.read_text()[start:end], "<h2>Section 4</h2><p>Replacement section.</p>"))
        self.shows("Replacement section.")
        got = self.page.evaluate("""() => { const t = document.querySelector('.anno-pop textarea');
          return { value: t && t.value, focus: document.activeElement === t,
                   note: (document.querySelector('.anno-pop .anno-gone') || {}).textContent || '',
                   toast: document.querySelector('.bn-toast').textContent }; }""")
        self.assertEqual(got["value"], "Keep me")
        self.assertTrue(got["focus"])
        self.assertIn("no longer on the page", got["note"])
        self.assertIn("comment box", got["toast"])

    def test_folds_panel_search_and_an_answer_stay(self):
        self.serve(live_body())
        self.page.evaluate("bn.review.open(true)")
        self.page.fill("#bn-q", "topic")
        self.page.keyboard.press("Enter")
        # folded after the search, whose first hit in section 1 would open it again
        self.page.evaluate("document.querySelector('#section-1 .bn-fold').click()")
        self.assertEqual(self.page.evaluate("bnFold.state()"), ["section-1"])
        box = self.page.locator(".question[data-id='why'] textarea").first
        box.click()
        box.type("Because")
        self.page.evaluate("() => document.activeElement.setSelectionRange(3, 3)")
        self.edit(("Section 2 paragraph 3.", "Section 2 paragraph three."))
        self.shows("Section 2 paragraph three.")
        got = self.page.evaluate("""() => { const t = document.activeElement;
          return { folds: bnFold.state(), open: bn.review.isOpen(), q: document.getElementById('bn-q').value,
                   hits: bnSearch.state().n, inCard: !!t.closest(".question[data-id='why']"), value: t.value,
                   caret: t.selectionStart, answer: bn.review.answers().why }; }""")
        self.assertEqual(got["folds"], ["section-1"])
        self.assertTrue(got["open"], "the panel stays open")
        self.assertEqual(got["q"], "topic")
        self.assertGreater(got["hits"], 0, "the search ran again on the new text")
        self.assertTrue(got["inCard"], "the focus stays in the answer")
        self.assertEqual((got["value"], got["caret"]), ("Because", 3))
        self.assertIn("Because", json.dumps(got["answer"]))

    def test_an_answer_in_vim_normal_mode_stays_in_normal_mode(self):
        self.serve(live_body())
        box = self.page.locator(".question[data-id='why'] textarea").first
        box.click()
        box.type("Because")
        self.page.keyboard.press("Escape")
        card = self.page.locator(".question[data-id='why']")
        self.assertIn("NORMAL", card.inner_text())
        self.edit(("Section 2 paragraph 3.", "Section 2 paragraph three."))
        self.shows("Section 2 paragraph three.")
        self.assertIn("NORMAL", self.page.locator(".question[data-id='why']").inner_text())
        # x deletes the character under the block cursor instead of typing an x
        self.page.keyboard.press("x")
        self.assertEqual(self.page.evaluate("document.activeElement.value"), "Becaus")

    def test_details_stay_open_and_the_title_follows(self):
        self.serve(live_body())
        self.page.evaluate("document.querySelector('main details').open = true")
        self.edit(("<title>Before</title>", "<title>After</title>"), ("Hidden detail text.", "Shown detail text."))
        self.shows("Shown detail text.")
        self.assertTrue(self.page.evaluate("document.querySelector('main details').open"))
        self.assertEqual(self.page.title(), "After")

    def test_the_send_controller_keeps_only_the_current_builds_views(self):
        # the page's one Send to agent controller, caught as agent-send.js defines it
        self.page.add_init_script("""(() => { let v;
          Object.defineProperty(window, 'AgentSend', { configurable: true, get: () => v, set: (a) => {
            const make = a.controller; a.controller = (h) => (window.__sendCtl = make(h)); v = a; } }); })()""")
        self.serve(live_body(), head='<meta name="tidemark-session" content="aaaaaaaa-0000-4000-8000-000000000001">')
        self.assertEqual(self.page.evaluate("window.__sendCtl.views()"), 1)
        for i in range(3):
            self.edit((f"Section 1 paragraph {i}.", f"Edit {i}."))
            self.shows(f"Edit {i}.")
        self.assertEqual(self.page.evaluate("window.__sendCtl.views()"), 1, "the old builds' views are gone")

    def test_an_update_waits_while_a_dialog_is_open(self):
        self.serve(live_body())
        self.page.evaluate("bn.review.vim(false)")
        self.page.keyboard.press("?")
        self.page.wait_for_selector(".bn-modal")
        self.edit(("Section 1 paragraph 2.", "Waited edit."))
        self.page.wait_for_timeout(1500)
        self.assertNotIn("Waited edit.", self.page.inner_text("main"), "nothing moves under an open dialog")
        self.page.keyboard.press("Escape")
        self.shows("Waited edit.")

    def not_yet(self, text: str) -> None:
        self.page.wait_for_timeout(1500)
        self.assertFalse(text in self.page.inner_text("main"), "the update waits")

    def test_highlight_mode_stays_on(self):
        self.serve(live_body())
        self.page.click("#bn-hl")
        self.edit(("Section 1 paragraph 2.", "Highlight edit."))
        self.shows("Highlight edit.")
        got = self.page.evaluate("""() => ({ pressed: document.getElementById('bn-hl').getAttribute('aria-pressed'),
          body: document.body.classList.contains('bn-highlighting') })""")
        self.assertEqual(got, {"pressed": "true", "body": True})
        # still a working mode of the new build: one click turns it off
        self.page.click("#bn-hl")
        self.assertEqual(self.page.get_attribute("#bn-hl", "aria-pressed"), "false")
        self.assertFalse(self.page.evaluate("document.body.classList.contains('bn-highlighting')"))

    def test_highlight_mode_stays_off_once_its_comment_box_is_open(self):
        self.serve(live_body())
        self.page.click("#bn-hl")
        b = self.page.locator("#s1p1").bounding_box()
        self.page.mouse.move(b["x"] + 5, b["y"] + 8)
        self.page.mouse.down()
        self.page.mouse.move(b["x"] + 90, b["y"] + 8, steps=4)
        self.page.mouse.up()
        self.page.fill(".anno-pop textarea", "draft")
        self.edit(("Section 1 paragraph 3.", "Box edit."))
        self.shows("Box edit.")
        self.assertEqual(self.page.input_value(".anno-pop textarea"), "draft", "the box comes back with its text")
        self.assertEqual(self.page.get_attribute("#bn-hl", "aria-pressed"), "false", "and the mode stays off")

    def test_an_update_waits_for_a_pen_highlight_drag(self):
        self.serve(live_body())
        self.page.click("#bn-hl")
        # a pen down on a paragraph: highlight mode holds back its mouse events, so only the drag says it is busy
        self.page.evaluate("""() => { const p = document.getElementById('s1p1'), b = p.getBoundingClientRect();
          window.__at = [b.left + 20, b.top + 8];
          p.dispatchEvent(new PointerEvent('pointerdown', { pointerType: 'pen', pointerId: 9, isPrimary: true, button: 0,
            buttons: 1, clientX: __at[0], clientY: __at[1], bubbles: true, cancelable: true })); }""")
        self.edit(("Section 1 paragraph 3.", "Pen edit."))
        self.not_yet("Pen edit.")
        self.page.evaluate("""() => document.getElementById('s1p1').dispatchEvent(new PointerEvent('pointerup', {
          pointerType: 'pen', pointerId: 9, isPrimary: true, button: 0, buttons: 0, clientX: __at[0], clientY: __at[1],
          bubbles: true, cancelable: true }))""")
        self.shows("Pen edit.")

    def test_an_update_after_dragging_a_link_shows_without_a_click(self):
        # a native drag of a link ends with dragend and no mouseup: the update waits for the drag, then shows
        self.serve(live_body(extra='<p><a id="drag-me" href="#s3p4">A link to drag</a></p>'))
        self.page.evaluate("""() => { window.__drag = [];
          for (const t of ['dragstart', 'dragend', 'mouseup']) addEventListener(t, () => __drag.push(t), true); }""")
        a = self.page.locator("#drag-me").bounding_box()
        self.page.mouse.move(a["x"] + 10, a["y"] + a["height"] / 2)
        self.page.mouse.down()
        self.page.mouse.move(a["x"] + 60, a["y"] + 120, steps=8)
        self.edit(("Section 1 paragraph 3.", "Drag edit."))
        self.not_yet("Drag edit.")
        self.page.mouse.up()  # the drop: the page hears dragend, not mouseup
        self.shows("Drag edit.")
        self.assertEqual(self.page.evaluate("__drag"), ["dragstart", "dragend"], "a native drag, ended without mouseup")

    def test_an_update_waits_for_an_image_uploading_into_an_answer(self):
        self.serve(live_body())
        self.page.evaluate(HOLD)
        box = self.page.locator(".question[data-id='why'] textarea").first
        box.click()
        box.type("See:")
        self.page.evaluate(CLIP, [".question[data-id='why'] textarea", "paste", "one"])
        self.edit(("Section 1 paragraph 2.", "Upload edit."))
        self.not_yet("Upload edit.")
        self.page.evaluate("release()")
        self.shows("Upload edit.")
        (shot,) = (self.docs / "page.assets").iterdir()
        got = self.page.evaluate("""() => ({ value: document.querySelector(".question[data-id='why'] textarea").value,
          answer: JSON.stringify(bn.review.answers().why) })""")
        self.assertIn(f"![image]({shot})", got["value"], "the image landed in the answer")
        self.assertIn("See:", got["value"])
        self.assertIn(str(shot), got["answer"], "and is saved with it")

    def test_the_earlier_rounds_item_stays_and_its_dialog_holds_the_update(self):
        self.serve(live_body(), head='<meta name="tidemark-session" content="aaaaaaaa-0000-4000-8000-000000000001">')
        self.page.wait_for_selector("#bn-menu #bn-rounds", state="attached")
        self.edit(("Section 1 paragraph 2.", "Rounds edit one."))
        self.shows("Rounds edit one.")
        self.assertEqual(self.page.locator("#bn-menu #bn-rounds").count(), 1, "the item is in the new More menu")
        self.assertEqual(self.page.locator("#bn-rounds").count(), 1)
        # its dialog (a native one, opened even with no round yet) holds the next update back, and opens again after it
        self.page.evaluate("document.getElementById('bn-rounds').click()")
        self.page.wait_for_selector("dialog.tm-rounds[open]")
        self.edit(("Rounds edit one.", "Rounds edit two."))
        self.not_yet("Rounds edit two.")
        self.page.keyboard.press("Escape")
        self.shows("Rounds edit two.")
        self.page.evaluate("document.getElementById('bn-rounds').click()")
        self.page.wait_for_selector("dialog.tm-rounds[open]")

    def test_the_customized_bar_stays(self):
        self.serve(live_body())
        self.page.evaluate("bn.bar.open()")
        self.page.get_by_role("checkbox", name="General notes on the bar").check()
        self.page.get_by_role("checkbox", name="Search on the bar").uncheck()
        self.page.get_by_role("button", name="Done").click()
        before = self.page.evaluate("bn.bar.state()")
        self.assertIn("notes", before["bar"])
        self.assertNotIn("search", before["bar"])
        self.edit(("Section 1 paragraph 2.", "Bar edit."))
        self.shows("Bar edit.")
        self.page.wait_for_timeout(200)  # the bar's layout runs on the next frame
        after = self.page.evaluate("bn.bar.state()")
        self.assertIn("notes", after["bar"])
        self.assertNotIn("search", after["bar"])
        # the same order; Changes may join it, as the edit gives the change marks something to show
        self.assertEqual([i for i in after["order"] if i in before["order"]], before["order"])
        self.assertTrue(self.page.is_visible("#bn-acts [data-bar-item='notes']"))
        self.assertFalse(self.page.is_visible("#bn-acts [data-bar-item='search']"))
        self.assertEqual(self.page.locator("#bn-acts").count(), 1)

    def test_an_open_notes_dialog_holds_the_update_and_the_typed_note_stays(self):
        self.serve(live_body())
        self.page.evaluate("bn.review.vim(false)")
        self.page.click("#bn-comments")
        self.page.locator(".anno-head").get_by_role("button", name="General notes").click()
        self.page.keyboard.type("A note on the whole page")
        self.edit(("Section 1 paragraph 2.", "Notes edit."))
        self.not_yet("Notes edit.")
        self.assertEqual(self.page.input_value("#bn-notes"), "A note on the whole page")
        self.page.keyboard.press("Escape")
        self.shows("Notes edit.")
        self.assertEqual(self.page.evaluate("bn.review.notes()"), "A note on the whole page")
        self.assertEqual(self.page.input_value("#bn-notes"), "A note on the whole page")


class AppLiveUpdate(InApp):
    """In the app, a live update of the page puts the app's buttons into the page's new bar."""

    DOC_ID = "app-live"

    def test_the_status_button_comes_back_once_after_an_edit(self):
        self.open_app()
        f = self.dir / "docs" / "page.html"
        st = f.stat()
        f.write_text(f.read_text().replace("<p>Text.</p>", "<p>Edited text.</p>"))
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        self.frame.locator("main p", has_text="Edited text.").wait_for(timeout=8000)
        self.status.wait_for()
        self.assertEqual(self.frame.locator(".bn-app-status").count(), 1)
        self.assertEqual(self.frame.locator(".bn-app-back").count(), 1)
        self.assertEqual(self.frame.locator(".bn-bar").count(), 1)


class AppOffline(InApp):
    """What the app's offline worker opens for a page it saved: the server's version, asked for each time, and the saved
    copy when the server does not answer within 3 s or cannot be reached. In a browser tab it saves only what is
    opened, and Reset offline data deletes all of it."""

    DOC_ID = "app-offline"
    PLAIN = '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Plain</title></head><body><main><h1>Plain</h1><p>Plain text.</p></main></body></html>'
    EXTRA = {"plain.html": PLAIN, "stories.html": PLAIN.replace("<title>", '<meta name="tidemark-kind" content="app"><title>')}

    def saved(self, name: str, wait_for) -> None:
        """Open the page in the app and wait until the worker controls the app and has saved the page."""
        self.page.goto(self.base + "/#/r/documents%2F" + name)
        self.frame = self.page.frame_locator("iframe")
        wait_for()
        self.page.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=10000)
        self.wait_cached(self.page, f"{self.base}/documents/{name}")

    @staticmethod
    def wait_cached(page, url: str) -> None:
        """Wait until the worker's caches hold url (asked from page, which must have cache storage)."""
        for _ in range(100):
            if page.evaluate("async (u) => !!(await caches.match(u))", url):
                return
            page.wait_for_timeout(100)
        raise AssertionError(f"{url} never cached")

    def until(self, js: str, arg=None, within: float = 5, where=None) -> None:
        """Wait until the async function js is true in the app, or in the worker given as where (wait_for_function takes a
        promise itself for true)."""
        end = time.monotonic() + within
        while not (where or self.page).evaluate(js, arg):
            self.assertLess(time.monotonic(), end, js)
            self.page.wait_for_timeout(100)

    def edit_while_closed(self, name: str, old: str, new: str) -> None:
        """Close the app, edit the page's file, and open the app again on the page."""
        self.page.close()
        f = self.dir / "docs" / name
        st = f.stat()
        f.write_text(f.read_text().replace(old, new))
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/r/documents%2F" + name)
        self.frame = self.page.frame_locator("iframe")

    def stall(self, path: str = "/") -> threading.Event:
        """From now on the server takes every GET request (those for paths that start with path) and answers none, until
        the event returned is set or the test ends."""
        go = threading.Event()
        get = app.Handler.do_GET

        def held(handler):
            if handler.path.startswith(path):
                go.wait(30)
            get(handler)

        patch = mock.patch.object(app.Handler, "do_GET", held)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(go.set)
        return go

    def save_plain(self) -> None:
        self.saved("plain.html", lambda: self.frame.locator("main p", has_text="Plain text.").wait_for())

    def test_the_first_open_after_an_edit_shows_the_new_version(self):
        self.save_plain()
        self.edit_while_closed("plain.html", "<p>Plain text.</p>", "<p>Revised plain text.</p>")
        self.frame.locator("main p").wait_for(timeout=10000)
        self.assertEqual(self.frame.locator("main p").inner_text(), "Revised plain text.")  # the first text it shows

    def test_a_stalled_server_gives_the_saved_page_within_3_5_s(self):
        self.save_plain()
        self.page.close()
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/")
        self.page.locator("main").get_by_role("link", name="Plain").first.wait_for()
        self.stall()
        start = time.monotonic()
        self.page.evaluate("location.hash = '#/r/documents%2Fplain.html'")
        self.page.frame_locator("iframe").locator("main p", has_text="Plain text.").wait_for(timeout=10000)
        took = time.monotonic() - start
        self.assertGreater(took, 2.5, "the server was not asked first")
        self.assertLess(took, 3.5)

    def sent_after_the_worker_took_over(self, name: str) -> None:
        """Open the page in the app for the first time: it is asked for before the worker is there, and sent once the
        worker controls the app, so its frame loads without the worker. Returns once the page is saved."""
        asked, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        get = app.Handler.do_GET

        def held(handler):
            if handler.path == "/sw.js":
                asked.wait(10)
            if handler.path == "/documents/" + name and not asked.is_set():
                asked.set()
                go.wait(10)
            get(handler)

        with mock.patch.object(app.Handler, "do_GET", held):
            self.page.goto(self.base + "/#/r/documents%2F" + name, wait_until="commit")
            self.page.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=10000)
            self.wait_cached(self.page, self.base + "/api/items")  # what the app loaded is saved by now
            go.set()
            self.wait_cached(self.page, f"{self.base}/documents/{name}")

    def test_a_page_the_server_sends_after_the_worker_took_over_is_saved_on_the_first_visit(self):
        self.sent_after_the_worker_took_over("plain.html")

    def test_a_page_saved_on_the_first_visit_opens_from_the_saved_copy_while_the_server_is_silent(self):
        """Its scripts and stylesheet are saved with it: a script in its head that the server never sends would keep
        the page blank."""
        self.addCleanup(live.close_all)
        self.sent_after_the_worker_took_over("page.html")
        self.stall()
        self.page.close()
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/r/documents%2Fpage.html", wait_until="commit")
        self.frame = self.page.frame_locator("iframe")
        self.frame.locator("main p", has_text="Text.").wait_for(timeout=10000)
        self.frame.locator(".bn-app-status").wait_for(timeout=5000)  # report.js runs

    def test_a_stalled_server_gives_the_saved_page_in_the_app_after_3_s_for_the_app_and_3_s_for_the_page(self):
        self.save_plain()
        for path in ("/", "/api/theme.css"):
            self.wait_cached(self.page, self.base + path)
        self.page.close()
        self.page = self.ctx.new_page()
        self.stall()
        start = time.monotonic()
        self.page.goto(self.base + "/#/r/documents%2Fplain.html", wait_until="commit")
        self.page.frame_locator("iframe").locator("main p", has_text="Plain text.").wait_for(timeout=20000)
        self.assertLess(time.monotonic() - start, 7.5, "more than the app and the page waited, 3 s each")

    def test_a_page_opened_from_the_saved_copy_updates_in_place_once_the_server_answers(self):
        self.addCleanup(live.close_all)
        self.saved("page.html", lambda: self.frame.locator(".bn-app-status").wait_for())
        self.updates_in_place()

    def test_a_page_saved_on_the_first_visit_updates_in_place_once_the_server_answers(self):
        """Its frame loaded without the worker, and sends its review state as it closes."""
        self.addCleanup(live.close_all)
        self.sent_after_the_worker_took_over("page.html")
        self.page.frame_locator("iframe").locator(".bn-app-status").wait_for()
        self.updates_in_place()

    def updates_in_place(self) -> None:
        go = self.stall()
        self.edit_while_closed("page.html", "<p>Text.</p>", "<p>Edited text.</p>")
        self.frame.locator("main p").wait_for(timeout=20000)
        self.assertEqual(self.frame.locator("main p").inner_text(), "Text.", "the saved copy, the server still silent")
        self.page.evaluate("() => { window.same = document.querySelector('iframe').contentWindow.same = true }")
        go.set()
        self.frame.locator("main p", has_text="Edited text.").wait_for(timeout=10000)  # no click
        self.assertTrue(self.page.evaluate("() => window.same && document.querySelector('iframe').contentWindow.same"),
                        "the app or the page was loaded again")

    def open_status(self) -> None:
        """Open the page in the app, its list saved, and note every status its button shows from then on."""
        self.saved("page.html", lambda: self.frame.locator(".bn-app-status").wait_for())
        self.wait_cached(self.page, self.base + "/api/items")
        self.status = self.frame.locator(".bn-app-status")

    def mark_done(self) -> None:
        with self.page.expect_response(lambda r: r.request.method == "PATCH" and "/api/items/" in r.url):
            self.status.click()
            self.frame.get_by_role("menuitem", name="Done").click()
        expect(self.status).to_have_attribute("aria-label", "Status: Done")
        self.page.evaluate("""() => {
          window.seen = []
          setInterval(() => {
            const b = document.querySelector('iframe').contentDocument.querySelector('.bn-app-status')
            const label = b && b.getAttribute('aria-label')
            if (!seen.includes(label)) seen.push(label)
          }, 20)
        }""")

    def test_a_status_just_set_stays_while_the_slow_server_is_asked_for_the_list(self):
        self.open_status()
        self.mark_done()
        go = self.stall("/api/items")
        self.page.evaluate("window.dispatchEvent(new Event('online'))")  # the app loads its lists again
        self.page.wait_for_timeout(4000)  # past the 3 s after which a saved list would be shown
        go.set()
        self.page.wait_for_timeout(1000)
        self.assertEqual(self.page.evaluate("seen"), ["Status: Done"])

    def test_a_status_set_while_a_list_is_on_its_way_stays_when_the_list_comes(self):
        self.open_status()
        got = threading.Event()
        items = app.Handler._json

        def late(handler, obj, *a):  # the list as it was before the change, sent after it
            if handler.command == "GET" and handler.path == "/api/items" and not got.is_set():
                got.set()
                threading.Event().wait(2)
            items(handler, obj, *a)

        with mock.patch.object(app.Handler, "_json", late):
            self.page.evaluate("window.dispatchEvent(new Event('online'))")
            self.assertTrue(got.wait(5))
            self.mark_done()
            self.page.wait_for_timeout(4000)
        self.assertEqual(self.page.evaluate("seen"), ["Status: Done"])

    def test_an_export_from_a_page_opened_by_its_address_is_in_the_saved_list_offline(self):
        self.save_plain()
        self.wait_cached(self.page, self.base + "/api/items")
        self.page.goto(self.base + "/documents/page.html")
        self.frame.locator(".bn-app-status").wait_for()
        with self.page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/sent")) as sent:
            self.page.frames[1].evaluate("AgentSend.exported()")  # what Export, Download and Send to agent call
        self.assertEqual(sent.value.status, 200)
        self.ctx.set_offline(True)
        self.page.goto(self.base + "/#/")
        main = self.page.locator("main")
        main.get_by_role("link", name="Plain").wait_for(timeout=10000)
        expect(main.get_by_role("link", name="Page")).to_have_count(0)  # Sent: not in the Open list

    def test_a_status_set_while_the_projects_are_on_their_way_stays_when_they_come(self):
        self.open_status()
        with self.page.expect_response(lambda r: r.url.endswith("/api/items")):
            go = self.stall("/api/projects")
            self.page.evaluate("window.dispatchEvent(new Event('online'))")  # asks for the pages and the projects
        self.mark_done()
        go.set()
        self.page.wait_for_timeout(1000)
        self.assertEqual(self.page.evaluate("seen"), ["Status: Done"])

    def test_after_a_status_change_the_saved_list_still_opens_and_shows_the_status_just_set(self):
        self.open_status()
        self.mark_done()
        self.page.wait_for_timeout(300)
        self.page.close()
        self.page = self.ctx.new_page()
        self.stall("/api/items")
        self.page.goto(self.base + "/#/", wait_until="commit")
        start = time.monotonic()
        self.page.locator("main").get_by_role("link", name="Plain").wait_for(timeout=10000)
        self.assertLess(time.monotonic() - start, 4.5)
        expect(self.page.locator("main").get_by_role("link", name="Page")).to_have_count(0)  # Done: not in the Open list
        self.page.goto(self.base + "/#/r/documents%2Fpage.html")
        expect(self.page.frame_locator("iframe").locator(".bn-app-status")).to_have_attribute("aria-label", "Status: Done")

    def test_a_later_change_on_another_device_shows_on_a_page_dated_in_the_future_too(self):
        f = self.dir / "docs" / "page.html"
        os.utime(f, (time.time() + 86400,) * 2)
        library._pages.scan()  # its change time stays the file's from now on, whoever changes the page
        self.open_status()
        self.mark_done()
        rid = next(i["id"] for i in library.list_items() if i["url"] == "/documents/page.html")
        library.update_item(rid, {"status": "open"})  # on another device
        self.page.evaluate("window.dispatchEvent(new Event('online'))")  # the app loads its lists again
        expect(self.status).to_have_attribute("aria-label", "Status: Open")

    def test_a_status_set_while_a_saved_list_is_shown_does_not_keep_the_newer_list_away(self):
        self.open_status()
        self.page.wait_for_timeout(500)
        plain = next(i["id"] for i in library.list_items() if i["url"] == "/documents/plain.html")
        get = app.Handler.do_GET

        def slow(handler):
            if handler.path == "/api/items":
                threading.Event().wait(5)
            get(handler)

        with mock.patch.object(app.Handler, "do_GET", slow):
            self.page.evaluate("window.dispatchEvent(new Event('online'))")  # the app loads its lists again
            library.update_items({"ids": [plain], "status": "archived"})  # on another device
            self.page.wait_for_timeout(3400)  # the saved list is shown
            self.mark_done()
            self.page.evaluate("location.hash = '#/'")
            self.page.get_by_role("button", name="Reset offline data").wait_for()
            expect(self.page.locator("main").get_by_role("link", name="Plain")).to_have_count(0, timeout=9000)

    def test_a_list_that_always_takes_more_than_3_s_is_not_asked_for_again_and_again(self):
        self.open_status()
        self.page.wait_for_timeout(500)
        asked = []
        get = app.Handler.do_GET

        def slow(handler):
            if handler.path == "/api/items":
                asked.append(time.monotonic())
                threading.Event().wait(3.4)
            get(handler)

        with mock.patch.object(app.Handler, "do_GET", slow):
            self.page.evaluate("window.dispatchEvent(new Event('online'))")
            self.page.wait_for_timeout(8000)
        self.assertEqual(len(asked), 1)

    def test_a_request_never_answered_does_not_leave_an_idle_app_offline(self):
        self.save_plain()
        self.page.goto(self.base + "/#/")
        go = self.stall("/documents/plain.html")  # this page only: the server answers everything else
        self.page.evaluate("() => { fetch('/documents/plain.html') }")
        badge = self.page.get_by_text("Offline: saved copies")
        badge.wait_for(timeout=8000)
        expect(badge).to_have_count(0, timeout=10000)  # with nothing done in the app
        self.assertFalse(go.is_set())

    def test_the_browser_back_online_does_not_hide_that_the_server_still_does_not_answer(self):
        self.save_plain()
        self.page.goto(self.base + "/#/")
        self.page.wait_for_timeout(500)
        go = self.stall()
        self.page.evaluate("() => { fetch('/documents/plain.html') }")
        badge = self.page.get_by_text("Offline: saved copies")
        badge.wait_for(timeout=8000)
        self.page.evaluate("""() => {
            window.shown = true
            new MutationObserver(() => { window.shown &&= document.body.innerText.includes('Offline: saved copies') })
              .observe(document.body, { subtree: true, childList: true, characterData: true })
            window.dispatchEvent(new Event('online')) }""")
        self.page.wait_for_timeout(6000)
        self.assertTrue(self.page.evaluate("() => window.shown"), "the offline badge went while the server did not answer")
        go.set()
        expect(badge).to_have_count(0, timeout=9000)

    def test_with_the_network_cut_the_saved_page_opens(self):
        self.save_plain()
        self.ctx.set_offline(True)
        self.page.close()
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/r/documents%2Fplain.html")
        self.page.frame_locator("iframe").locator("main p", has_text="Plain text.").wait_for(timeout=10000)

    def test_a_browser_tab_saves_only_the_pages_opened_and_the_installed_app_all_open_ones(self):
        page_url = f"{self.base}/documents/page.html"
        self.save_plain()
        self.page.wait_for_timeout(2000)
        self.assertFalse(self.page.evaluate("async (u) => !!(await caches.match(u))", page_url))
        self.assertEqual(self.page.get_by_text("Save Open pages offline").count(), 0)
        self.ctx.add_init_script("""const mm = window.matchMedia.bind(window)
            window.matchMedia = (q) => q === '(display-mode: standalone)' ? { matches: true } : mm(q)""")
        self.page.goto(self.base + "/#/")
        self.page.reload()
        self.wait_cached(self.page, page_url)
        self.wait_cached(self.page, f"{self.base}/documents/stories.html")  # an app, in no list
        expect(self.page.get_by_text("Save Open pages offline")).to_be_visible()

    def test_reset_offline_data_deletes_the_saved_pages_and_the_worker(self):
        self.save_plain()
        self.page.goto(self.base + "/#/")
        self.page.evaluate("async () => { window.before = true; await caches.open('tidemark-left-over') }")
        # the app that loads again would set up a new worker at once: kept out, so what the reset left can be seen
        self.ctx.add_init_script("navigator.serviceWorker.register = () => new Promise(() => {})")
        self.page.on("dialog", lambda d: d.accept())
        self.page.get_by_role("button", name="Reset offline data").click()
        self.page.wait_for_function("() => !window.before", timeout=10000)
        self.assertEqual(self.page.evaluate("() => caches.keys()"), [])
        self.assertEqual(self.page.evaluate("async () => (await navigator.serviceWorker.getRegistrations()).length"), 0)

    def test_reset_with_a_page_still_loading_in_another_tab_leaves_nothing_and_the_app_saves_again(self):
        self.save_plain()
        other = self.ctx.new_page()
        go = self.stall("/documents/plain.html")
        other.goto(self.base + "/documents/plain.html")  # the saved copy after 3 s, the server's answer still to come
        self.page.goto(self.base + "/#/")
        self.page.evaluate("() => { window.before = true }")
        self.page.on("dialog", lambda d: d.accept())
        self.page.get_by_role("button", name="Reset offline data").click(timeout=3000)  # while that answer is still to come
        self.page.wait_for_function("() => !window.before", timeout=10000)
        self.page.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=10000)  # the app works offline again
        go.set()
        self.page.wait_for_timeout(1000)
        plain = self.base + "/documents/plain.html"
        self.assertFalse(self.page.evaluate("async (u) => !!(await caches.match(u))", plain), "the late answer was saved")
        self.page.goto(self.base + "/#/r/documents%2Fplain.html")
        self.wait_cached(self.page, plain)

    def reset_while_the_server_is_stalled(self, open_reset) -> None:
        """Reset with no request answered and the app showing its offline badge: open_reset returns the control."""
        self.save_plain()
        self.page.goto(self.base + "/#/")
        go = self.stall()
        self.page.evaluate("() => { window.before = true; window.dispatchEvent(new Event('online')) }")  # asks for the lists
        self.page.get_by_text("Offline: saved copies").wait_for(timeout=8000)
        asked = []
        self.page.on("dialog", lambda d: (asked.append(d.message), d.accept()))
        worker, = self.ctx.service_workers
        # The reset ends by loading the app again, which waits for the stalled server: the click does not wait for that,
        # and the worker is asked for the caches, since a call into a page that is loading may hang until the server answers.
        open_reset().click(timeout=3000, no_wait_after=True)
        self.until("async () => !(await caches.keys()).length", within=8, where=worker)
        self.assertEqual(len(asked), 1)
        self.assertIn("does not answer", asked[0])  # the reader knows that nothing opens until it does
        go.set()
        self.page.wait_for_function("() => !window.before", timeout=10000)
        self.page.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=10000)

    def test_reset_works_while_the_server_is_stalled(self):
        self.reset_while_the_server_is_stalled(lambda: self.page.get_by_role("button", name="Reset offline data"))

    def test_reset_in_the_phones_header_menu_works_while_the_server_is_stalled(self):
        def item():
            self.page.set_viewport_size({"width": 390, "height": 800})
            self.page.get_by_role("button", name="All pages").click(timeout=3000)
            # the menu slides in, slowly on a loaded machine, and a click waits only 3 s for it to stand still
            self.page.get_by_role("menu").evaluate("m => Promise.all(m.getAnimations().map(a => a.finished)).then(() => null)")
            return self.page.get_by_role("menuitem", name="Reset offline data")

        self.reset_while_the_server_is_stalled(item)

    def first_worker(self, shell: bool = False) -> threading.Event:
        """The server gives the worker of the first version (caches v1), which does not know Reset offline data, until
        the event returned is set; shell: and that version's app, also after it."""
        fixtures = Path(__file__).parent / "fixtures"
        files = {}
        if shell:  # index.html and its script and style sheet, as built from the last commit before the v2 worker
            with tarfile.open(fixtures / "app-v1.tgz") as t:
                files = {"/" + m.name: t.extractfile(m).read() for m in t.getmembers()}
            files["/"] = files["/index.html"]
        upgraded = threading.Event()
        get = app.Handler.do_GET

        def older(handler):
            if handler.path == "/sw.js" and not upgraded.is_set():
                old = (fixtures / "sw-v1.js").read_bytes()
            elif handler.path in files:
                old = files[handler.path]
            else:
                return get(handler)
            handler.send_response(200)
            handler.send_header("Content-Type", mimetypes.guess_type(handler.path)[0] or "text/html")
            handler.send_header("Content-Length", str(len(old)))
            handler.end_headers()
            handler.wfile.write(old)

        patch = mock.patch.object(app.Handler, "do_GET", older)
        patch.start()
        self.addCleanup(patch.stop)
        return upgraded

    def reset_beside_a_held_page(self) -> threading.Event:
        """The first version's worker controls the app and another tab, whose page the server has yet to answer; the app
        resets, which that worker does not acknowledge. Returns the event that lets the answer come."""
        upgraded = self.first_worker()
        self.save_plain()
        go = self.stall("/documents/page.html")
        self.other = self.ctx.new_page()
        self.other.goto(self.base + "/#/")
        self.other.evaluate("() => { document.body.append(Object.assign(document.createElement('iframe'), { src: '/documents/page.html' })) }")
        self.page.goto(self.base + "/#/")
        self.page.on("dialog", lambda d: d.accept())
        self.page.get_by_role("button", name="Reset offline data").click()
        self.page.get_by_text("Close every other Tidemark tab and the app, then open it again").wait_for(timeout=10000)
        upgraded.set()
        return go

    def reopen_and_expect_nothing_of_the_first_version(self) -> None:
        self.page.close()
        self.other.close()
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/")
        self.page.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=10000)
        self.until("async () => (await caches.keys()).every((n) => !n.endsWith('-v1'))")

    def test_what_the_first_versions_worker_saves_after_a_reset_is_gone_once_the_app_is_opened_again(self):
        go = self.reset_beside_a_held_page()
        go.set()
        self.wait_cached(self.page, self.base + "/documents/page.html")  # that worker saved the late answer
        self.reopen_and_expect_nothing_of_the_first_version()
        self.assertFalse(self.page.evaluate("async (u) => !!(await caches.match(u))", self.base + "/documents/page.html"))

    def test_what_the_first_versions_worker_saves_after_a_reset_is_gone_with_the_app_opened_beside_its_tab(self):
        go = self.reset_beside_a_held_page()
        new = self.ctx.new_page()
        new.goto(self.base + "/#/")
        new.wait_for_timeout(1000)
        go.set()  # the browser lets the old worker finish before the new one takes over
        new.wait_for_function("() => !!navigator.serviceWorker.controller", timeout=10000)
        new.wait_for_timeout(1000)
        new.close()
        self.reopen_and_expect_nothing_of_the_first_version()  # the new worker may save anew what a tab still shows

    def test_the_new_worker_that_takes_over_from_the_first_version_saves_the_app_and_the_pages_again_at_once(self):
        self.ctx.add_init_script("""const mm = window.matchMedia.bind(window)
            window.matchMedia = (q) => q === '(display-mode: standalone)' ? { matches: true } : mm(q)""")
        page_url = f"{self.base}/documents/page.html"
        upgraded = self.first_worker()
        self.save_plain()
        self.wait_cached(self.page, page_url)
        upgraded.set()
        self.page.reload()  # finds the new worker
        self.until("""async (u) => { const n = (await caches.keys()).filter((n) => n.startsWith('tidemark-pages-'))
            return n.length === 1 && n[0] !== 'tidemark-pages-v1' && !!(await caches.match(u)) }""", page_url, 15)
        self.page.wait_for_timeout(500)
        self.ctx.set_offline(True)
        self.page.close()
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/")
        self.page.locator("main").get_by_role("link", name="Plain").wait_for(timeout=10000)
        self.page.goto(self.base + "/#/r/documents%2Fplain.html")
        self.page.frame_locator("iframe").locator("main p", has_text="Plain text.").wait_for(timeout=10000)

    def test_the_first_versions_app_still_opens_offline_after_the_new_worker_took_over_under_it(self):
        upgraded = self.first_worker(shell=True)
        self.save_plain()
        self.page.goto(self.base + "/#/")
        self.page.reload()  # through the worker, which saves the app and its lists
        for url in ("/", "/api/items", "/api/projects"):
            self.wait_cached(self.page, self.base + url)
        self.assertIn("tidemark-pages-v1", self.page.evaluate("() => caches.keys()"))
        upgraded.set()
        self.page.evaluate("async () => { await (await navigator.serviceWorker.getRegistration()).update() }")
        self.until("async () => (await caches.keys()).every((n) => !n.endsWith('-v1'))", within=10)
        self.ctx.set_offline(True)
        self.page.close()
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/")
        self.page.locator("main").get_by_role("link", name="Plain").wait_for(timeout=10000)
        self.page.goto(self.base + "/#/r/documents%2Fplain.html")
        self.page.frame_locator("iframe").locator("main p", has_text="Plain text.").wait_for(timeout=10000)

    def test_reset_that_the_worker_does_not_acknowledge_is_not_reported_as_done(self):
        worker = (UI_DIST / "sw.js").read_text()
        self.assertIn("'tidemark:reset'", worker)
        old = worker.replace("d.type === 'tidemark:reset'", "d.type === 'tidemark:not-known-yet'").encode()
        get = app.Handler.do_GET

        def older(handler):  # the worker of a version before Reset offline data, which does not know the message
            if handler.path != "/sw.js":
                return get(handler)
            handler.send_response(200)
            handler.send_header("Content-Type", "text/javascript")
            handler.send_header("Content-Length", str(len(old)))
            handler.end_headers()
            handler.wfile.write(old)

        with mock.patch.object(app.Handler, "do_GET", older):
            self.save_plain()
            self.page.goto(self.base + "/#/")
            self.page.evaluate("() => { window.before = true }")
            self.page.on("dialog", lambda d: d.accept())
            for _ in range(2):  # a second try, with the registration gone and the old worker still there, says the same
                self.page.get_by_role("button", name="Reset offline data").click()
                note = self.page.get_by_text("Close every other Tidemark tab and the app, then open it again")
                for _ in range(80):
                    if self.page.evaluate("() => caches.keys()") == ["tidemark-reset"]:
                        break
                    self.page.wait_for_timeout(100)
                expect(note).to_be_visible(timeout=8000)
                self.assertTrue(self.page.evaluate("() => window.before"), "the app loaded again as if the reset were done")
                # the mark that has the next worker delete what this one goes on saving
                self.assertEqual(self.page.evaluate("() => caches.keys()"), ["tidemark-reset"])
                self.assertEqual(self.page.evaluate("async () => (await navigator.serviceWorker.getRegistrations()).length"), 0)
                self.page.evaluate("async () => { await caches.open('tidemark-left-over') }")

    def test_a_compare_view_of_a_saved_page_is_the_servers_never_the_saved_page(self):
        f = self.dir / "docs" / "page.html"
        rid = reports.review_id(self.DOC_ID)
        rec = {"id": "send-0001", "page": rid, "key": self.DOC_ID, "file": str(f), "url": "/documents/page.html"}
        self.assertIsNotNone(rounds.record(rec, "Round one."))
        self.saved("page.html", lambda: self.frame.locator(".bn-app-status").wait_for())
        self.page.goto(self.base + "/documents/page.html?compare=1")  # never opened before: not in the cache
        self.page.wait_for_timeout(1500)  # the worker's background check has answered by now
        self.assertEqual(self.frame.locator("html[data-tm-compare]").count(), 1, "the saved live page under the compare URL")

    def test_a_compare_view_opened_once_reads_offline(self):
        f = self.dir / "docs" / "page.html"
        rid = reports.review_id(self.DOC_ID)
        rec = {"id": "send-0001", "page": rid, "key": self.DOC_ID, "file": str(f), "url": "/documents/page.html"}
        self.assertIsNotNone(rounds.record(rec, "Round one."))
        self.saved("page.html", lambda: self.frame.locator(".bn-app-status").wait_for())
        url = self.base + "/documents/page.html?compare=1"
        self.page.goto(url)
        self.frame.locator("html[data-tm-compare]").wait_for(timeout=10000)
        app_tab = self.ctx.new_page()  # a compare view is sandboxed: no cache storage of its own to ask
        app_tab.goto(self.base + "/")
        self.wait_cached(app_tab, url)
        self.ctx.set_offline(True)  # the context and its tabs are the test's own, closed in tearDown
        self.page.goto("about:blank")
        self.page.goto(url)
        self.frame.locator("html[data-tm-compare]").wait_for(timeout=10000)


class AppLeader(InApp):
    """In the app, the page's leader keys also reach the app's page-bar commands: Space m sets the status."""

    DOC_ID = "app-leader"
    HIDDEN = "() => document.querySelector('iframe').contentDocument.documentElement.classList.contains('tl-focus')"

    def test_space_m_d_sets_the_status_and_esc_stays_on_the_page(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").click()
        kb = self.page.keyboard
        kb.press(" ")
        inner.wait_for_selector(".bn-lead-item")
        items = dict(inner.evaluate("""() => [...document.querySelectorAll('.bn-lead-item')].map(i =>
          [i.querySelector('kbd').textContent, i.querySelector('.bn-lead-name').textContent.trim()])"""))
        self.assertEqual(items["b"], "Back to the list")
        self.assertIn("Mark", items["m"])
        self.page.wait_for_timeout(400)  # past the click's tap timer
        self.assertFalse(self.page.evaluate(self.HIDDEN), "the bar is shown")
        kb.press("Escape")
        self.assertFalse(inner.evaluate("() => !!document.querySelector('.bn-lead')"), "Esc closes the hint")
        self.assertFalse(self.page.evaluate(self.HIDDEN), "and the app's bar stays shown")
        self.assertIn("#/r/", self.page.url, "Esc closes the hint and leaves the page open")
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url):
            kb.press(" ")
            kb.press("m")
            kb.press("d")
        expect(self.status).to_have_attribute("aria-label", "Status: Done")

    def test_space_r_adds_the_page_to_the_reading_list(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").click()
        kb = self.page.keyboard
        kb.press(" ")
        inner.wait_for_selector(".bn-lead-item")
        items = dict(inner.evaluate("""() => [...document.querySelectorAll('.bn-lead-item')].map(i =>
          [i.querySelector('kbd').textContent, i.querySelector('.bn-lead-name').textContent.trim()])"""))
        self.assertEqual(items["r"], "Add to reading list")
        self.assertIn("Mark", items["m"])
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url) as req:
            kb.press("r")
        self.assertEqual(json.loads(req.value.post_data), {"add_tags": ["reading-list"]})
        expect(self.page.get_by_text("Added to reading list")).to_be_visible()

    def test_space_k_adds_the_page_to_the_task_list(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").click()
        kb = self.page.keyboard
        kb.press(" ")
        inner.wait_for_selector(".bn-lead-item")
        items = dict(inner.evaluate("""() => [...document.querySelectorAll('.bn-lead-item')].map(i =>
          [i.querySelector('kbd').textContent, i.querySelector('.bn-lead-name').textContent.trim()])"""))
        self.assertEqual(items["k"], "Add to task list")
        self.assertEqual(items["r"], "Add to reading list")
        with self.page.expect_request(lambda r: r.method == "PATCH" and "/api/items/" in r.url) as req:
            kb.press("k")
        self.assertEqual(json.loads(req.value.post_data), {"add_tags": ["task-list"]})
        expect(self.page.get_by_text("Added to task list")).to_be_visible()

    def test_space_works_before_the_page_has_the_focus(self):
        self.open_app()
        inner = self.page.frames[1]
        kb = self.page.keyboard
        theme = "document.documentElement.getAttribute('data-theme')"
        inner.evaluate("bn.review.vim(false)")
        self.assertEqual(self.page.evaluate("document.activeElement.tagName"), "BODY", "the app's window has the keys")
        before = inner.evaluate(theme)
        kb.press(" ")
        kb.press("t")  # t alone does nothing, so only a leader sequence switches the theme
        self.assertEqual(inner.evaluate(theme), before, "without Vim keys Space starts no leader sequence, so t after it leaves the theme")
        inner.evaluate("bn.review.vim(true)")
        kb.press(" ")
        kb.press("t")
        self.assertNotEqual(inner.evaluate(theme), before, "with Vim keys Space t reaches the page")
        self.assertFalse(self.page.evaluate(self.HIDDEN), "the bar stays shown")

    def test_a_held_esc_that_cancels_leaves_the_bar_shown(self):
        # report.js comes late, so the app's Esc listener (wired as soon as the page's document exists) runs first
        serve = app.Handler._template

        def late(handler, rel):
            if rel == "report.js":
                threading.Event().wait(0.5)
            return serve(handler, rel)

        with mock.patch.object(app.Handler, "_template", late):
            self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").click()
        self.page.wait_for_timeout(400)  # past the click's tap timer
        kb = self.page.keyboard
        kb.press(" ")
        kb.down("Escape")
        self.assertFalse(inner.evaluate("() => !!document.querySelector('.bn-lead')"), "Esc cancels")
        for _ in range(2):  # auto-repeats; each one checked, since two toggles would show the bar again
            kb.down("Escape")
            self.assertFalse(self.page.evaluate(self.HIDDEN), "its repeats leave the bar shown")
        kb.up("Escape")
        kb.press("Escape")
        self.assertTrue(self.page.evaluate(self.HIDDEN), "after its keyup Esc hides the bar again")

    def test_space_outside_the_page_leaves_its_open_menu_alone(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("#bn-more").click()
        menu = self.frame.locator("#bn-menu")
        expect(menu).to_be_visible()
        for _ in range(40):  # Shift+Tab back out of the page, the menu still open
            if self.page.evaluate("document.activeElement.tagName") == "BODY":
                break
            self.page.keyboard.press("Shift+Tab")
        self.assertEqual(self.page.evaluate("document.activeElement.tagName"), "BODY")
        expect(menu).to_be_visible()
        self.page.keyboard.press(" ")
        self.assertFalse(inner.evaluate("document.documentElement.hasAttribute('data-bn-lead')"), "no leader sequence")
        self.assertEqual(self.page.evaluate("document.activeElement.tagName"), "BODY", "the page does not take the focus")


class GoHome(InApp):
    """All pages (id home, Space h with Vim keys) goes to the library's home: it moves the app to #/, and the palette
    finds it by "home"."""

    DOC_ID = "go-home"
    NAMES = "[...document.querySelectorAll('.bn-pal-opt .bn-pal-name')].map(n => n.textContent)"

    def test_space_h_in_the_app_moves_the_app_home_not_the_frame(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").click()
        self.page.wait_for_timeout(400)  # past the click's tap timer
        kb = self.page.keyboard
        kb.press(" ")
        inner.wait_for_selector(".bn-lead-item")
        items = dict(inner.evaluate("""() => [...document.querySelectorAll('.bn-lead-item')].map(i =>
          [i.querySelector('kbd').textContent, i.querySelector('.bn-lead-name').textContent.trim()])"""))
        self.assertEqual(items["h"], "All pages")
        kb.press("h")
        self.page.wait_for_url(self.base + "/#/")
        expect(self.page.locator("iframe")).to_have_count(0)
        self.page.get_by_role("link", name="Page").first.wait_for()

    def test_the_page_palette_in_the_app_finds_it_by_home(self):
        self.open_app()
        inner = self.page.frames[1]
        self.page.evaluate("document.activeElement && document.activeElement.blur()")
        self.page.keyboard.press("Control+K")
        self.assertTrue(inner.evaluate("bn.palette.isOpen()"))
        self.page.keyboard.type("home")
        self.assertEqual(inner.evaluate(self.NAMES)[0], "All pages")
        self.page.keyboard.press("Enter")
        self.page.wait_for_url(self.base + "/#/")
        expect(self.page.locator("iframe")).to_have_count(0)

    def test_the_shortcuts_dialog_lists_space_h(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").click()
        self.page.wait_for_timeout(400)
        self.page.keyboard.press(" ")
        self.page.keyboard.press("?")
        rows = dict(inner.evaluate("""() => [...document.querySelectorAll('.bn-keys-lead dt')].map(dt =>
          [dt.textContent.replace(/\\s+/g, ' ').trim(), dt.nextElementSibling.textContent.trim()])"""))
        self.assertIn("Space h", rows)
        self.assertIn("home", rows["Space h"].lower())

    def test_the_app_palette_finds_all_pages_by_home_and_library(self):
        for query in ("home", "library"):
            with self.subTest(query=query):
                self.page.goto(self.base + "/#/tasks")
                self.page.wait_for_load_state()
                # From #/ the goto only changes the hash, so the app may still show home, which offers no All pages,
                # when Ctrl+K takes the commands on offer.
                expect(self.page.locator('nav a[href="#/tasks"]').first).to_have_attribute("aria-current", "page")
                self.page.keyboard.press("Control+K")
                palette = self.page.get_by_role("dialog", name="Commands")
                expect(palette).to_be_visible()
                self.page.keyboard.type(query)
                expect(palette.get_by_role("option", name="All pages", exact=True)).to_have_count(1)
                self.page.keyboard.press("Enter")
                self.page.wait_for_url(self.base + "/#/")


def _extra_page(doc_id: str, title: str) -> str:
    return (f'<!DOCTYPE html><html lang="en" data-doc-id="{doc_id}"><head><meta charset="utf-8"><title>{title}</title>'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            f'</head><body><main><h1>{title}</h1><p>Text.</p></main></body></html>')


class AppReadingListSelect(InApp):
    """The select bar's Reading list adds every selected page to the reading list with its other tags kept, in one
    toast; a page whose change fails stays selected and the toast says how many were added."""

    DOC_ID = "reading-select"
    EXTRA = {"alpha.html": _extra_page("reading-sel-alpha", "Alpha"), "beta.html": _extra_page("reading-sel-beta", "Beta")}
    START = {"/documents/page.html": ["paper"], "/documents/alpha.html": ["llm", "reading-list"], "/documents/beta.html": []}

    def items(self) -> dict[str, dict]:
        with urllib.request.urlopen(self.base + "/api/items") as r:
            return {i["url"]: i for i in json.loads(r.read())["items"]}

    def setUp(self):
        super().setUp()
        for url, item in self.items().items():
            req = urllib.request.Request(self.base + "/api/items/" + item["id"], method="PATCH",
                                         data=json.dumps({"tags": self.START[url]}).encode(), headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req).close()

    def select(self, *titles):
        self.page.goto(self.base + "/#/")
        self.page.locator("main a[href^='#/r/']").nth(2).wait_for()
        self.page.get_by_role("button", name="Select", exact=True).click()
        for t in titles:
            self.page.get_by_label(f"Select {t}").click()
        self.bar = self.page.get_by_role("toolbar", name="Selection")
        expect(self.bar.get_by_text(f"{len(titles)} selected")).to_be_visible()

    def test_adds_the_selected_pages_and_keeps_their_tags(self):
        self.select("Page", "Alpha", "Beta")
        self.bar.get_by_role("button", name="Reading list").click()
        expect(self.page.get_by_text("2 pages added to reading list")).to_be_visible()
        expect(self.bar.get_by_text("0 selected")).to_be_visible()
        tags = {url: i["tags"] for url, i in self.items().items()}
        self.assertEqual(tags, {"/documents/page.html": ["paper", "reading-list"], "/documents/alpha.html": ["llm", "reading-list"],
                                "/documents/beta.html": ["reading-list"]})

    def test_a_page_that_fails_stays_selected(self):
        beta = "/api/items/" + self.items()["/documents/beta.html"]["id"]
        self.ctx.route(lambda url: beta in url,
                       lambda route: route.fulfill(status=404, content_type="application/json", body='{"error": "no such page"}')
                       if route.request.method == "PATCH" else route.continue_())
        self.select("Page", "Alpha", "Beta")
        self.bar.get_by_role("button", name="Reading list").click()
        expect(self.page.get_by_text("Added 1 of 2 to the reading list; 1 failed")).to_be_visible()
        expect(self.bar.get_by_text("1 selected")).to_be_visible()
        expect(self.page.get_by_label("Select Beta")).to_be_checked()
        expect(self.page.get_by_label("Select Page")).not_to_be_checked()
        tags = {url: i["tags"] for url, i in self.items().items()}
        self.assertEqual(tags["/documents/page.html"], ["paper", "reading-list"])
        self.assertEqual(tags["/documents/beta.html"], [])

    def test_the_bar_fits_a_phone(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.select("Page")
        for width in (390, 320):
            self.page.set_viewport_size({"width": width, "height": 640})
            # a button's text fits in it (the icon-only × has a wider touch area than its box) and every button in the bar
            clipped = self.bar.evaluate("""bar => { const r = bar.getBoundingClientRect();
              return [...bar.querySelectorAll('button')].filter(b => { const c = b.getBoundingClientRect();
                return (b.textContent.trim() && b.scrollWidth > b.clientWidth + 1) || c.right > r.right + 0.5 || c.left < r.left - 0.5; })
                .map(b => b.textContent.trim() || b.getAttribute('aria-label')); }""")
            self.assertEqual(clipped, [], f"every button of the select bar shows whole at {width} px")


class AppTaskListSelect(InApp):
    """The select bar adds the picked pages to the task list, as it adds them to the reading list."""

    DOC_ID = "task-select"
    EXTRA = {"alpha.html": _extra_page("task-sel-alpha", "Alpha"), "beta.html": _extra_page("task-sel-beta", "Beta")}
    START = {"/documents/page.html": ["reading-list"], "/documents/alpha.html": ["llm", "task-list"], "/documents/beta.html": []}

    def items(self) -> dict[str, dict]:
        with urllib.request.urlopen(self.base + "/api/items") as r:
            return {i["url"]: i for i in json.loads(r.read())["items"]}

    def setUp(self):
        super().setUp()
        for url, item in self.items().items():
            req = urllib.request.Request(self.base + "/api/items/" + item["id"], method="PATCH",
                                         data=json.dumps({"tags": self.START[url]}).encode(), headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req).close()

    def select(self, *titles):
        self.page.goto(self.base + "/#/")
        self.page.locator("main a[href^='#/r/']").nth(2).wait_for()
        self.page.get_by_role("button", name="Select", exact=True).click()
        for t in titles:
            self.page.get_by_label(f"Select {t}").click()
        self.bar = self.page.get_by_role("toolbar", name="Selection")
        expect(self.bar.get_by_text(f"{len(titles)} selected")).to_be_visible()

    def test_adds_the_selected_pages_and_keeps_their_tags(self):
        self.select("Page", "Alpha", "Beta")
        self.bar.get_by_role("button", name="Task list").click()
        expect(self.page.get_by_text("2 pages added to task list")).to_be_visible()
        expect(self.bar.get_by_text("0 selected")).to_be_visible()
        tags = {url: i["tags"] for url, i in self.items().items()}
        self.assertEqual(tags, {"/documents/page.html": ["reading-list", "task-list"], "/documents/alpha.html": ["llm", "task-list"],
                                "/documents/beta.html": ["task-list"]})

    def test_keeps_a_tag_set_on_the_server_after_the_app_loaded(self):
        self.select("Beta")
        beta = self.items()["/documents/beta.html"]["id"]
        req = urllib.request.Request(self.base + "/api/items/" + beta, method="PATCH",
                                     data=json.dumps({"tags": ["from-agent"]}).encode(), headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req).close()
        self.bar.get_by_role("button", name="Task list").click()
        expect(self.page.get_by_text("1 page added to task list")).to_be_visible()
        self.assertEqual(self.items()["/documents/beta.html"]["tags"], ["from-agent", "task-list"])

    def test_a_page_that_fails_stays_selected(self):
        beta = "/api/items/" + self.items()["/documents/beta.html"]["id"]
        self.ctx.route(lambda url: beta in url,
                       lambda route: route.fulfill(status=404, content_type="application/json", body='{"error": "no such page"}')
                       if route.request.method == "PATCH" else route.continue_())
        self.select("Page", "Alpha", "Beta")
        self.bar.get_by_role("button", name="Task list").click()
        expect(self.page.get_by_text("Added 1 of 2 to the task list; 1 failed")).to_be_visible()
        expect(self.bar.get_by_text("1 selected")).to_be_visible()
        expect(self.page.get_by_label("Select Beta")).to_be_checked()
        tags = {url: i["tags"] for url, i in self.items().items()}
        self.assertEqual(tags["/documents/page.html"], ["reading-list", "task-list"])
        self.assertEqual(tags["/documents/beta.html"], [])

    def test_the_bar_shows_every_button_whole_on_a_phone(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.select("Page")
        for width in (320, 390, 420, 560, 899):
            self.page.set_viewport_size({"width": width, "height": 640})
            for name in ("Open", "Done", "Archived", "Reading list", "Task list"):
                b = self.bar.get_by_role("button", name=name)
                expect(b).to_be_visible()
                self.assertTrue(b.evaluate("b => b.scrollWidth <= b.clientWidth + 1"), f"{name} shows whole at {width} px")
            bar_right = self.bar.evaluate("b => b.getBoundingClientRect().right")
            self.assertLessEqual(self.bar.get_by_role("button", name="Task list").evaluate("b => b.getBoundingClientRect().right"),
                                 bar_right + 0.5, f"Task list stays inside the bar at {width} px")


class AppListVim(InApp):
    """With Vim keys on, the app's lists move a row cursor: j and k step through the rows, gg and G jump to the first and
    last, Enter opens the row's page, Enter in the search box goes to the first match, and : opens the palette.
    The setting is the pages' own (localStorage bn-vim); with it off the keys do nothing."""

    DOC_ID = "list-vim"
    EXTRA = {"alpha.html": _extra_page("list-alpha", "Alpha"), "beta.html": _extra_page("list-beta", "Beta"),
             "gamma.html": _extra_page("list-gamma", "Gamma")}
    ROWS = "main a[href^='#/r/']"
    FOCUSED = "() => (document.activeElement && document.activeElement.textContent || '').trim()"

    def setUp(self):
        super().setUp()
        # distinct change times, so the list's order is fixed: Gamma newest, then Beta, Alpha, Page
        for n, name in enumerate(("page.html", "alpha.html", "beta.html", "gamma.html")):
            t = time.time() - 3600 * (4 - n)
            os.utime(self.dir / "docs" / name, (t, t))

    def open_list(self, vim: bool | None = None):
        self.page.goto(self.base + "/#/")
        if vim is not None:
            self.page.evaluate("v => localStorage.setItem('bn-vim', JSON.stringify(v))", vim)
            self.page.reload()
        self.page.locator(self.ROWS).nth(3).wait_for()
        return [t.strip() for t in self.page.locator(self.ROWS).all_inner_texts()]

    def focused_title(self):
        return self.page.evaluate("""() => { const a = document.activeElement && document.activeElement.closest("a[href^='#/r/']");
          return a ? a.querySelector('span span').textContent.trim() : null }""")

    def test_j_k_gg_and_G_move_through_the_rows(self):
        titles = [t.splitlines()[0] for t in self.open_list()]
        self.assertEqual(titles[:4], ["Gamma", "Beta", "Alpha", "Page"])
        kb = self.page.keyboard
        kb.press("j")
        self.assertEqual(self.focused_title(), "Gamma", "the first j goes to the first row")
        kb.press("j")
        kb.press("j")
        self.assertEqual(self.focused_title(), "Alpha")
        kb.press("k")
        self.assertEqual(self.focused_title(), "Beta")
        kb.press("G")
        self.assertEqual(self.focused_title(), "Page")
        kb.press("j")
        self.assertEqual(self.focused_title(), "Page", "j on the last row stays there")
        kb.press("g")
        self.assertEqual(self.focused_title(), "Page", "a single g waits for the second")
        kb.press("g")
        self.assertEqual(self.focused_title(), "Gamma")
        kb.press("k")
        self.assertEqual(self.focused_title(), "Gamma", "k on the first row stays there")
        self.assertEqual(self.page.url, self.base + "/#/", "no key opened a page")

    def test_enter_opens_the_row_under_the_cursor(self):
        self.open_list()
        kb = self.page.keyboard
        kb.press("j")
        kb.press("j")
        kb.press("Enter")
        self.page.wait_for_url(re.compile(r".*#/r/documents%2Fbeta\.html$"))

    def test_the_keys_do_nothing_with_vim_keys_off(self):
        self.open_list(vim=False)
        self.page.keyboard.press("j")
        self.page.keyboard.press("G")
        self.assertIsNone(self.focused_title())

    def test_search_box_keeps_its_letters_and_enter_goes_to_the_first_match(self):
        self.open_list()
        kb = self.page.keyboard
        kb.press("/")
        kb.type("jkG a")
        self.assertEqual(self.page.locator("input[data-slot='search']").input_value(), "jkG a")
        self.page.locator("input[data-slot='search']").fill("alpha")
        expect(self.page.locator(self.ROWS)).to_have_count(1)
        kb.press("Enter")
        self.assertEqual(self.focused_title(), "Alpha")
        kb.press("Enter")
        self.page.wait_for_url(re.compile(r".*#/r/documents%2Falpha\.html$"))

    def test_a_modified_enter_in_the_search_box_keeps_the_focus_there(self):
        self.open_list()
        search = self.page.locator("input[data-slot='search']")
        search.fill("alpha")
        expect(self.page.locator(self.ROWS)).to_have_count(1)
        for chord in ("Control+Enter", "Shift+Enter", "Alt+Enter", "Meta+Enter"):
            with self.subTest(chord=chord):
                search.focus()
                self.page.keyboard.press(chord)
                expect(search).to_be_focused()

    def test_colon_opens_the_palette(self):
        self.open_list()
        self.page.keyboard.press(":")
        expect(self.page.get_by_role("dialog", name="Commands")).to_be_visible()

    def test_colon_is_a_letter_in_the_search_box_and_in_the_palette(self):
        self.open_list()
        kb = self.page.keyboard
        kb.press("/")
        kb.type("a:")
        self.assertEqual(self.page.locator("input[data-slot='search']").input_value(), "a:")
        expect(self.page.get_by_role("dialog", name="Commands")).to_have_count(0)
        kb.press("Escape")
        self.page.evaluate("document.activeElement && document.activeElement.blur()")
        kb.press(":")
        palette = self.page.get_by_role("dialog", name="Commands")
        expect(palette).to_be_visible()
        kb.press(":")
        expect(palette).to_be_visible()
        self.assertEqual(palette.locator("input").input_value(), ":")

    def test_the_keys_wait_while_a_menu_is_open(self):
        self.open_list()
        self.page.get_by_role("button", name=re.compile("^Status")).first.click()
        expect(self.page.get_by_role("menu")).to_be_visible()
        # the menu keeps the focus anyway, so ask the list's handler itself: it must leave the key alone
        taken = self.page.evaluate("""() => { const e = new KeyboardEvent('keydown', {key: 'G', bubbles: true, cancelable: true});
          document.body.dispatchEvent(e); return e.defaultPrevented }""")
        self.assertFalse(taken)
        expect(self.page.get_by_role("menu")).to_be_visible()
        self.assertIsNone(self.focused_title())


class AppListVimSelect(InApp):
    """In select mode the row cursor is on the rows' checkboxes and skips the pages that cannot be picked (their
    data-doc-id shared), at the top of the list as anywhere else."""

    DOC_ID = "list-vim-select"
    EXTRA = {"alpha.html": _extra_page("list-sel-alpha", "Alpha"), "dup1.html": _extra_page("list-dup", "Dup one"),
             "dup2.html": _extra_page("list-dup", "Dup two")}

    def setUp(self):
        super().setUp()
        # Dup two newest, then Dup one, Alpha, Page
        for n, name in enumerate(("page.html", "alpha.html", "dup1.html", "dup2.html")):
            t = time.time() - 3600 * (4 - n)
            os.utime(self.dir / "docs" / name, (t, t))

    def cursor(self):
        return self.page.evaluate("() => document.activeElement && document.activeElement.getAttribute('aria-label')")

    def test_j_and_k_skip_the_rows_that_cannot_be_picked(self):
        self.page.goto(self.base + "/#/")
        self.page.locator("main a[href^='#/r/']").nth(3).wait_for()
        self.page.get_by_role("button", name="Select", exact=True).click()
        expect(self.page.get_by_label("Select Alpha")).to_be_enabled()
        kb = self.page.keyboard
        kb.press("j")
        self.assertEqual(self.cursor(), "Select Alpha", "the first j goes to the first row that can be picked")
        kb.press("j")
        self.assertEqual(self.cursor(), "Select Page")
        kb.press("j")
        self.assertEqual(self.cursor(), "Select Page", "j on the last row stays there")
        kb.press("k")
        kb.press("k")
        self.assertEqual(self.cursor(), "Select Alpha", "k stops at the first row that can be picked")
        kb.press("G")
        self.assertEqual(self.cursor(), "Select Page")
        kb.press("g")
        kb.press("g")
        self.assertEqual(self.cursor(), "Select Alpha")


class AppListVimPhone(InApp):
    """On a phone the row the cursor moves to stays clear of the tab bar at the bottom of the screen."""

    DOC_ID = "list-vim-phone"
    EXTRA = {f"p{n:02}.html": _extra_page(f"list-phone-{n}", f"Page {n:02}") for n in range(24)}

    def test_the_cursor_row_stays_above_the_tab_bar(self):
        self.page.set_viewport_size({"width": 393, "height": 852})
        self.page.goto(self.base + "/#/")
        self.page.evaluate("localStorage.setItem('bn-vim', 'true')")
        self.page.reload()
        self.page.locator("main a[href^='#/r/']").nth(20).wait_for()
        bar = self.page.evaluate("""() => innerHeight - parseFloat(getComputedStyle(document.documentElement).fontSize)
          * parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--tabbar-h'))""")
        for n in range(25):
            self.page.keyboard.press("j")
            self.page.wait_for_timeout(30)
            bottom = self.page.evaluate("document.activeElement.getBoundingClientRect().bottom")
            self.assertLessEqual(bottom, bar, f"row {n + 1} ends under the tab bar")


class HomeByName(InApp):
    """The command that goes home is found by "homepage" and "go home", in the page's palette and the app's."""

    DOC_ID = "home-by-name"

    def test_the_page_palette_finds_all_pages_by_homepage(self):
        self.open_app()
        inner = self.page.frames[1]
        for query in ("homepage", "go home"):
            with self.subTest(query=query):
                self.page.evaluate("document.activeElement && document.activeElement.blur()")
                self.page.keyboard.press("Control+K")
                self.page.keyboard.type(query)
                self.assertEqual(inner.evaluate(GoHome.NAMES)[:1], ["All pages"])
                self.page.keyboard.press("Escape")

    def test_the_app_palette_finds_all_pages_by_homepage(self):
        for query in ("homepage", "go home"):
            with self.subTest(query=query):
                self.page.goto(self.base + "/#/tasks")
                self.page.wait_for_load_state()
                self.page.keyboard.press("Control+K")
                palette = self.page.get_by_role("dialog", name="Commands")
                self.page.keyboard.type(query)
                expect(palette.get_by_role("option", name="All pages", exact=True)).to_have_count(1)
                self.page.keyboard.press("Escape")


class HomeFromDisk(Browser):
    """A page opened from disk has no server, so no home to go to."""

    def test_a_page_from_disk_has_no_house_in_its_bar(self):
        self.open(self.write("<p>Alpha.</p>", "home-disk-bar"))
        expect(self.page.locator(".bn-bar")).to_be_visible()
        expect(self.page.locator(".bn-bar").get_by_role("link", name="All pages")).to_have_count(0)

    def test_a_page_from_disk_offers_no_home(self):
        self.open(self.write("<p>Alpha.</p>", "home-disk"))
        self.assertFalse(self.page.evaluate("(c => !!c && c.when())(bn.commands.find(c => c.id === 'home'))"))
        self.page.keyboard.press("Control+K")
        self.assertNotIn("All pages", self.page.evaluate(GoHome.NAMES))

    def test_the_shortcuts_dialog_on_a_page_from_disk_lists_no_space_h(self):
        self.open(self.write("<p>Alpha.</p>", "home-disk-keys"))
        self.page.evaluate("bn.review.vim(true)")
        self.page.locator("main p").click()
        self.page.wait_for_timeout(400)  # past the click's tap timer
        self.page.keyboard.press(" ")
        self.page.keyboard.press("?")
        self.page.wait_for_selector(".bn-keys-lead dt")
        rows = self.page.evaluate("""() => [...document.querySelectorAll('.bn-keys-lead dt')]
          .map(dt => dt.textContent.replace(/\\s+/g, ' ').trim())""")
        self.assertIn("Space t", rows, "the dialog lists the leader keys")
        self.assertNotIn("Space h", rows)


class AppCursor(InApp):
    """In the app, the page's cursor motions work inside the iframe once the page has the focus."""

    DOC_ID = "app-cursor"

    def setUp(self):
        super().setUp()
        (self.dir / "docs" / "page.html").write_text(
            f'<!DOCTYPE html><html lang="en" data-doc-id="{self.DOC_ID}"><head><meta charset="utf-8"><title>Page</title>'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            f'</head><body><main><h1>Page</h1>{CURSOR_BODY}</main></body></html>')

    def test_motions_move_the_cursor_in_the_iframe(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").first.click()
        self.page.wait_for_timeout(400)  # past the click's tap timer
        inner.evaluate(PLACE, "Alpha")
        kb = self.page.keyboard
        kb.press("w")
        kb.press("w")
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith(", two"))
        kb.press("}")
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith("Beta"))
        kb.press("G")
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith("Omega last line."))
        self.assertIn("#/r/", self.page.url, "the keys stay on the page")


class AppSections(InApp):
    """In the app, the section and question card keys work inside the iframe, and Esc out of a card stays in the page."""

    DOC_ID = "app-sections"

    def setUp(self):
        super().setUp()
        (self.dir / "docs" / "page.html").write_text(
            f'<!DOCTYPE html><html lang="en" data-doc-id="{self.DOC_ID}"><head><meta charset="utf-8"><title>Page</title>'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            f'</head><body><main><h1>Page</h1>{SECTIONS_BODY}</main></body></html>')

    def test_card_and_fold_keys_in_the_iframe(self):
        self.open_app()
        inner = self.page.frames[1]
        inner.evaluate("bn.review.vim(true)")
        self.frame.locator("main p").first.click()
        self.page.wait_for_timeout(400)  # past the click's tap timer
        inner.evaluate(PLACE, "Beta body")
        for k in ["]", "q", "i", "j", "Space", "Escape"]:
            self.page.keyboard.press(k)
        self.assertEqual(inner.evaluate("bn.review.answers()")["queue"]["choice"], ["RQ with Redis"])
        self.assertEqual(inner.evaluate(WHERE), "Which queue?")
        self.assertIn("#/r/", self.page.url, "Esc out of the card does not close the page")
        hidden = "document.documentElement.classList.contains('tl-focus')"
        self.assertFalse(inner.evaluate(hidden))
        # the first option's Comment button, then the Other box, where Vim's first Esc only leaves insert mode
        for tabs, focus, escapes in ((1, "BUTTON", 1), (4, "TEXTAREA", 2)):
            for k in ["i"] + ["Tab"] * tabs:
                self.page.keyboard.press(k)
            self.assertEqual(inner.evaluate("document.activeElement.tagName"), focus)
            for _ in range(escapes):
                self.page.keyboard.press("Escape")
            self.assertEqual(inner.evaluate(WHERE), "Which queue?", focus)
            self.assertFalse(inner.evaluate(hidden), f"Esc out of the card from its {focus} leaves the app bar shown")
        for k in ["z", "M"]:
            self.page.keyboard.press(k)
        self.assertEqual(sorted(inner.evaluate("bnFold.state()")), ["alpha", "alpha-sub", "beta", "gamma"])
        self.assertEqual(inner.evaluate(WHERE), "Beta")


class AppOpenKeys(InApp):
    """A page just opened in the app takes its bare keys without a click: the app's window still has the focus, so the
    app hands a key the page uses (j, k, /) to the page, which takes the focus for the keys after it."""

    DOC_ID = "app-open-keys"
    APP_FOCUS = "document.activeElement.tagName"

    def setUp(self):
        super().setUp()
        (self.dir / "docs" / "page.html").write_text(
            f'<!DOCTYPE html><html lang="en" data-doc-id="{self.DOC_ID}"><head><meta charset="utf-8"><title>Page</title>'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            f'</head><body><main><h1>Page</h1>{CURSOR_BODY}</main></body></html>')

    def opened(self):
        """Wait for the page in the reader and its cursor, which starts on the first heading."""
        self.frame = self.page.frame_locator("iframe")
        self.frame.locator(".bn-app-status").wait_for()
        inner = self.page.frames[1]
        inner.wait_for_function("() => !!window.bnCursor && !!bnCursor.range()")
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith("PageFirst"))
        return inner

    def assert_j_and_k_move(self, inner):
        self.assertEqual(self.page.evaluate(self.APP_FOCUS), "BODY", "nothing in the app has the focus")
        self.page.keyboard.press("j")
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith("First"), inner.evaluate(CURSOR_AT))
        self.assertTrue(inner.evaluate("document.hasFocus()"), "the page has the focus for the next keys")
        self.page.keyboard.press("j")
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith("Alpha"))
        self.page.keyboard.press("k")
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith("First"))
        self.assertIn("#/r/", self.page.url)

    def test_j_and_k_move_the_cursor_on_a_page_opened_at_its_route(self):
        self.open_app()
        self.assert_j_and_k_move(self.opened())

    def test_j_and_k_move_the_cursor_on_a_page_opened_from_the_list_with_the_keyboard(self):
        self.page.goto(self.base + "/#/")
        self.page.locator("main a[href^='#/r/']").first.wait_for()
        self.page.keyboard.press("j")
        self.page.keyboard.press("Enter")
        self.page.wait_for_url(re.compile(r".*#/r/documents%2Fpage\.html$"))
        self.assert_j_and_k_move(self.opened())

    def test_j_and_k_move_the_cursor_on_a_page_opened_from_the_list_with_a_click(self):
        self.page.goto(self.base + "/#/")
        self.page.locator("main a[href^='#/r/']").first.click()
        self.page.wait_for_url(re.compile(r".*#/r/documents%2Fpage\.html$"))
        self.assert_j_and_k_move(self.opened())

    def test_slash_opens_the_page_search(self):
        self.open_app()
        inner = self.opened()
        self.page.keyboard.press("/")
        self.page.keyboard.type("omega")
        self.assertEqual(inner.evaluate("document.activeElement.value"), "omega", "the page's search box has the letters")

    def test_a_key_the_page_does_not_use_leaves_the_focus_in_the_app(self):
        self.open_app()
        inner = self.opened()
        inner.evaluate("bn.review.vim(false)")
        self.page.keyboard.press("j")
        self.assertEqual(self.page.evaluate(self.APP_FOCUS), "BODY")
        self.assertFalse(inner.evaluate("document.hasFocus()"))

    def test_a_page_chord_runs_right_after_open(self):
        self.open_app()
        inner = self.opened()
        picking = "document.body.classList.contains('bn-picking')"
        self.page.keyboard.press("ControlOrMeta+Shift+E")
        self.assertTrue(inner.evaluate(picking), "Mod+Shift+E starts pick mode, once")
        self.assertTrue(inner.evaluate("document.hasFocus()"), "the page has the focus for the next keys")
        self.page.keyboard.press("ControlOrMeta+Shift+E")
        self.assertFalse(inner.evaluate(picking), "the next press reaches the page itself")

    def test_the_apps_keys_and_the_browsers_chords_stay_out_of_the_page(self):
        self.open_app()
        inner = self.opened()
        inner.evaluate("addEventListener('keydown', e => { window.got = (window.got || []).concat(e.key) }, true)")
        self.page.evaluate("addEventListener('keydown', e => { window.kept = (window.kept || []).concat([[e.key, e.defaultPrevented]]) })")
        self.page.keyboard.press("Control+l")
        self.assertEqual(self.page.evaluate("window.kept"), [["Control", False], ["l", False]], "a chord the page does not use stays the browser's")
        self.assertEqual(self.page.evaluate(self.APP_FOCUS), "BODY")
        self.page.keyboard.press("ControlOrMeta+K")
        self.assertTrue(inner.evaluate("bn.palette.isOpen()"), "Cmd+K opens the page's palette")
        self.page.keyboard.press("Escape")
        self.assertFalse(inner.evaluate("bn.palette.isOpen()"))
        self.assertEqual(self.page.evaluate(self.APP_FOCUS), "BODY")
        self.page.keyboard.press("Escape")
        self.assertTrue(inner.evaluate("document.documentElement.classList.contains('tl-focus')"), "Esc hides the bar, once")
        got = inner.evaluate("window.got")
        self.assertNotIn("k", got, "Cmd+K is the app's")
        self.assertEqual(got.count("Escape"), 1, "the palette's Esc only: the app keeps the Esc after it")


class AppOpenScrollKeys(InApp):
    """A page just opened in the app scrolls with the keys that scroll it when it has the focus (arrows, Page Up and
    Down, Home, End, Space): the app performs the first one in the page, which takes the focus for the keys after it."""

    DOC_ID = "app-open-scroll-keys"
    APP_FOCUS = AppOpenKeys.APP_FOCUS
    EXTRA = {"long.html": '<!DOCTYPE html><html lang="en" data-doc-id="app-open-keys-long"><head><meta charset="utf-8">'
             '<title>Long</title><link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js">'
             f'</script></head><body><main><h1>Page</h1>{CURSOR_BODY}{FILLER * 8}</main></body></html>'}

    def open_long(self):
        """Open, in a fresh app, the page longer than the window: the app's window has the focus, the page is at its top."""
        self.page.goto("about:blank")
        self.page.goto(self.base + "/#/r/documents%2Flong.html")
        self.frame = self.page.frame_locator("iframe")
        self.frame.locator(".bn-app-status").wait_for()
        inner = self.page.frames[1]
        inner.wait_for_function("() => !!window.bn && !!bn.review")
        self.assertEqual(self.page.evaluate(self.APP_FOCUS), "BODY", "nothing in the app has the focus")
        self.assertEqual(inner.evaluate("scrollY"), 0)
        return inner

    def settled_scroll(self, inner):
        """The page's scroll once a smooth scroll has come to rest."""
        y, start = None, time.monotonic()
        while time.monotonic() - start < 3:
            self.page.wait_for_timeout(150)
            now = inner.evaluate("scrollY")
            if now == y:
                break
            y = now
        return y

    def test_scroll_keys_scroll_the_page_right_after_open(self):
        """The first scroll key, which the app performs in the page, scrolls as far as the next one, which the page gets
        itself; Space scrolls when it starts no leader sequence (Vim keys off)."""
        for key, vim in (("ArrowDown", True), ("PageDown", True), ("Space", False), ("PageDown", False)):
            inner = self.open_long()
            inner.evaluate(f"bn.review.vim({'true' if vim else 'false'})")
            self.page.keyboard.press(key)
            first = self.settled_scroll(inner)
            self.assertGreater(first, 0, f"{key} scrolls the page")
            self.assertTrue(inner.evaluate("document.hasFocus()"), f"after {key} the page has the focus")
            self.page.keyboard.press(key)
            second = self.settled_scroll(inner) - first
            self.assertAlmostEqual(first, second, delta=2, msg=f"{key} from the app scrolls as far as in the page")
        inner = self.open_long()
        bottom = inner.evaluate("document.scrollingElement.scrollHeight - innerHeight")
        self.page.keyboard.press("End")
        self.assertAlmostEqual(self.settled_scroll(inner), bottom, delta=2, msg="End goes to the bottom")
        self.page.keyboard.press("Home")
        self.assertEqual(self.settled_scroll(inner), 0, "Home, in the page, back to the top")

    def test_page_down_goes_as_far_as_in_the_page_in_a_low_window_too(self):
        """Where the engine's fraction of the window counts on macOS too, not the window less 40 px."""
        self.page.set_viewport_size({"width": 1200, "height": 200})
        inner = self.open_long()
        self.page.keyboard.press("PageDown")
        first = self.settled_scroll(inner)
        self.assertGreater(first, 0)
        self.page.keyboard.press("PageDown")
        self.assertAlmostEqual(first, self.settled_scroll(inner) - first, delta=2)

    def test_a_scroll_key_the_page_takes_does_not_also_scroll_it(self):
        inner = self.open_long()
        inner.evaluate("""addEventListener('keydown', e => {
          if (e.key === 'ArrowDown') { e.preventDefault(); window.taken = (window.taken || 0) + 1 } })""")
        self.page.keyboard.press("ArrowDown")
        self.assertEqual(inner.evaluate("window.taken"), 1, "the page gets the key once")
        self.assertEqual(self.settled_scroll(inner), 0, "and the app does not scroll it")
        self.assertTrue(inner.evaluate("document.hasFocus()"))

    def test_an_app_text_box_keeps_every_key(self):
        inner = self.open_long()
        inner.wait_for_function("() => !!window.bnCursor && !!bnCursor.range()")
        picking = "document.body.classList.contains('bn-picking')"
        self.page.evaluate("() => { const i = document.createElement('input'); i.id = 'app-box'; document.body.appendChild(i); i.focus() }")
        for key in ("ArrowDown", "PageDown", "End", "Space", "j", "ControlOrMeta+Shift+E"):
            self.page.keyboard.press(key)
        self.assertEqual(self.page.evaluate("document.activeElement.id"), "app-box")
        self.assertEqual(self.page.evaluate("document.activeElement.value"), " j", "the box has its letters")
        self.assertFalse(inner.evaluate(picking))
        self.assertEqual(self.settled_scroll(inner), 0)
        self.assertTrue(inner.evaluate(CURSOR_AT)[1].startswith("PageFirst"), "the page's cursor stays")
        self.page.evaluate("document.getElementById('app-box').remove()")
        self.frame.locator(".bn-app-status").click()
        self.frame.get_by_role("menuitem", name="Tags and projects…").click()
        box = self.page.get_by_role("dialog").locator("input").first
        box.focus()
        for key in ("ArrowDown", "PageDown", "End", "ControlOrMeta+Shift+E"):
            self.page.keyboard.press(key)
        self.assertFalse(inner.evaluate(picking))
        self.assertEqual(self.settled_scroll(inner), 0)
        self.assertFalse(inner.evaluate("document.hasFocus()"))

    def assert_scroll_keys_left_alone(self, inner, what):
        """With the app's window given the focus back, ArrowDown and Page Down neither scroll the page nor give it the focus."""
        self.page.evaluate("() => { document.querySelector('iframe').blur(); window.focus() }")
        self.assertEqual(self.page.evaluate(self.APP_FOCUS), "BODY", "the app's window has the keys")
        self.assertFalse(inner.evaluate("document.hasFocus()"))
        self.assertTrue(inner.evaluate("document.activeElement === document.body"), "no text box has the page's focus")
        for key in ("ArrowDown", "PageDown"):
            self.page.keyboard.press(key)
            self.assertEqual(self.settled_scroll(inner), 0, f"{key} leaves the page where it is while {what}")
            self.assertFalse(inner.evaluate("document.hasFocus()"), f"{key} leaves the focus in the app while {what}")

    TEXT_BOX_KEYS = ("ArrowDown", "PageDown")

    def test_a_scroll_key_that_puts_the_page_in_a_text_box_does_not_also_scroll_it(self):
        """A page's text box loses the focus when the app's window takes it (Chromium and WebKit alike), so a page text box
        has the page's focus only once the page itself puts it there, here in answer to the key the app hands it."""
        for key in self.TEXT_BOX_KEYS:
            inner = self.open_long()
            inner.evaluate("""() => { const t = document.createElement('textarea'); t.id = 'page-box';
              document.querySelector('main h1').after(t);
              addEventListener('keydown', e => { if (/^(ArrowDown|PageDown)$/.test(e.key)) t.focus({ preventScroll: true }) }) }""")
            self.page.keyboard.press(key)
            self.assertEqual(inner.evaluate("document.activeElement.id"), "page-box", f"{key} puts the page in its text box")
            self.assertEqual(self.settled_scroll(inner), 0, f"and the app does not also scroll the page with {key}")

    def test_scroll_keys_leave_a_page_dialog_alone(self):
        inner = self.open_long()
        inner.evaluate("bn.review.openNotes()")
        self.assert_scroll_keys_left_alone(inner, "the page's General notes dialog is open")
        self.assertTrue(inner.is_visible("[role=dialog] .bn-dialog-t"), "the dialog stays open")

    def test_scroll_keys_leave_the_page_figure_viewer_alone(self):
        inner = self.open_long()
        inner.evaluate(f"""() => {{ document.querySelector('main h1').insertAdjacentHTML('afterend',
          `<figure class="fig"><img src='{FIG}' alt=""><figcaption>Figure.</figcaption></figure>`);
          document.querySelector('figure.fig img').click() }}""")
        inner.wait_for_selector("#bn-lightbox .lb-media")
        self.assert_scroll_keys_left_alone(inner, "the page's figure viewer is open")
        self.assertTrue(inner.is_visible("#bn-lightbox"), "the figure viewer stays open")


class AppOpenScrollKeysWebKit(AppOpenScrollKeys):
    """The same in WebKit (Safari), whose Page Down goes further than Chromium's."""

    ENGINE = INSTALL = "webkit"

    # Not Page Down: when a page answers it by focusing its text box, WebKit itself still scrolls the page.
    TEXT_BOX_KEYS = ("ArrowDown",)


SCORE = ('<math display="block"><mrow><mi>score</mi><mo>=</mo><munder><mo>∑</mo><mrow><mi>t</mi><mo>∈</mo><mi>q</mi>'
         '</mrow></munder><mi>idf</mi><mo>(</mo><mi>t</mi><mo>)</mo><mo>⋅</mo><mfrac><mover><mi>tf</mi><mo>~</mo></mover>'
         '<mrow><msub><mi>k</mi><mn>1</mn></msub><mo>+</mo><mover><mi>tf</mi><mo>~</mo></mover></mrow></mfrac></mrow></math>')
SCORE_TEXT = "score = ∑_(t ∈ q) idf(t) ⋅ tf~/(k_1 + tf~)"  # its linear form, written out by hand
WEIGHT = "<p>Each field weight <math><msub><mi>w</mi><mi>f</mi></msub></math> counts once.</p>"
MATHML = "http://www.w3.org/1998/Math/MathML"
# Every element inside a <math> is MathML: an HTML mark or del there breaks the formula's layout.
ONLY_MATHML = f"() => [...document.querySelectorAll('main math *')].every(e => e.namespaceURI === '{MATHML}')"
# A comment on the range from `first` in one text node to `last` in a later one.
SPAN = """([first, last, body]) => { const w = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
  let n, a = null, b = null; while ((n = w.nextNode())) { if (a && n.nodeValue.includes(last)) { b = n; break; }
    if (!a && n.nodeValue.includes(first)) a = n; }
  const r = document.createRange(); r.setStart(a, a.nodeValue.indexOf(first)); r.setEnd(b, b.nodeValue.indexOf(last) + last.length);
  return bn.review.addForRange(r, body).id; }"""


class Formulas(Browser):
    """MathML formulas keep their layout under the review layer: comments and change marks treat a <math> as one
    unit and put nothing inside it, and the export writes a formula out as linear text."""

    def export(self) -> str:
        return self.page.evaluate("bn.review.markdown()")

    def test_a_comment_inside_a_formula_marks_the_whole_formula_and_exports_it_readably(self):
        p = self.write(sections(f"<p>The score:</p>{SCORE}<p>After.</p>"), "math-comment")
        self.open(p)
        self.page.evaluate(SPAN, ["idf", ")", "Why idf?"])
        self.assertTrue(self.page.evaluate(ONLY_MATHML), "no mark inside the formula")
        self.assertEqual(self.page.locator("main mark.anno > math").count(), 1, "the mark holds the whole formula")
        md = self.export()
        self.assertIn("> idf(t)", md)
        self.assertIn(f"Formula: `{SCORE_TEXT}`", md)
        self.open(p)
        self.assertEqual(self.page.locator("main mark.anno > math").count(), 1, "the comment finds its formula again")
        self.assertTrue(self.page.evaluate(ONLY_MATHML))
        self.assertNotIn("Anchor not found", self.export())

    def test_a_comment_from_prose_into_an_inline_formula_marks_the_formula_whole(self):
        self.open(self.write(sections(WEIGHT), "math-inline"))
        self.page.evaluate(SPAN, ["field weight", "f", "Which weight?"])
        self.assertTrue(self.page.evaluate(ONLY_MATHML))
        self.assertEqual(self.page.locator("main p mark.anno > math").count(), 1)
        self.assertEqual(self.page.locator("main p mark.anno").first.inner_text(), "field weight ")
        md = self.export()
        self.assertIn("> field weight wf", md, "the quote is the selected text, as the anchor finds it")
        self.assertIn("Formula: `w_f`", md)

    def test_a_picked_formula_is_commented_as_a_formula(self):
        p = self.write(sections(f"<p>The score:</p>{SCORE}<p>After.</p>"), "math-pick")
        self.open(p)
        self.page.click("#bn-pick")
        self.page.locator("main math").click()
        self.page.keyboard.type("Explain the sum")
        self.page.keyboard.press("Control+Enter")
        md = self.export()
        self.assertIn(f"> formula: {SCORE_TEXT}", md)
        self.assertIn("Element: `main > math`", md)
        self.open(p)
        md = self.export()
        self.assertNotIn("Anchor not found", md)
        self.assertNotIn("changed since", md)

    def test_a_revised_formula_is_marked_whole_and_nothing_goes_inside_it(self):
        def page(k: str, w: str) -> str:
            return page_html(sections(f"<p>The score:</p>{SCORE.replace('<mn>1</mn>', k)}"
                                      f"{WEIGHT.replace('<mi>w</mi>', w)}<p>After.</p>"), "math-changes")
        p = self.dir / "page.html"
        p.write_text(page("<mn>1</mn>", "<mi>w</mi>"))
        self.open(p)
        self.page.evaluate("localStorage.setItem('bn-chg-on', '1')")
        p.write_text(page("<mn>2</mn>", "<mi>v</mi>"))
        self.open(p)
        self.assertTrue(self.page.evaluate(ONLY_MATHML), "no insertion or deletion mark inside a formula")
        block = self.page.locator("main math[display=block]")
        self.assertEqual(block.evaluate("m => [...m.classList].sort()"), ["bn-chg-math", "bn-chg-mod"],
                         "a display formula is a block of its own, marked changed as a whole")
        self.assertFalse(self.page.evaluate("document.querySelector('main').classList.contains('bn-chg-mod')"),
                         "the page itself is not a changed block")
        para = self.page.locator("main p", has_text="Each field")
        self.assertTrue(para.evaluate("p => p.classList.contains('bn-chg-mod')"))
        self.assertTrue(para.locator("math").evaluate("m => m.classList.contains('bn-chg-math')"))
        self.assertEqual(self.page.evaluate("bnChanges.state().stops"), ["changed", "changed"])

    def test_a_display_formula_has_room_around_it_and_a_wide_one_scrolls_on_a_phone(self):
        wide = SCORE.replace("<mi>score</mi>", "<mi>score</mi>" + "<mo>+</mo><mi>extra</mi>" * 12)
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.open(self.write(f"<p>Before.</p>{wide}<p>After.</p>", "math-layout"))
        s = self.page.evaluate("""() => { const m = document.querySelector('main math'), st = getComputedStyle(m);
          return { top: parseFloat(st.marginTop), bottom: parseFloat(st.marginBottom), font: st.fontFamily,
                   scroll: m.scrollWidth > m.clientWidth, page: document.scrollingElement.scrollWidth } }""")
        self.assertGreater(s["top"], 8)
        self.assertGreater(s["bottom"], 8)
        self.assertTrue(s["font"].startswith('"STIX Two Math"'), s["font"])
        self.assertTrue(s["scroll"], "the formula scrolls inside itself")
        self.assertLessEqual(s["page"], 390, "the page does not scroll sideways")


# What the code highlights paint: [class, text] in the order of the page, pieces that touch joined (a mark splits a
# token's text node, so it takes one range per node). A range left over from before a change counts as "stale".
PAINTED = """() => { const at = [], out = []; let pos = 0;
  const w = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT), start = new Map();
  for (let n; (n = w.nextNode());) { start.set(n, pos); if (!n.parentNode.closest('.bn-del')) pos += n.length; }
  for (const [name, h] of CSS.highlights) for (const r of h) {
    const n = r.startContainer, ok = n === r.endContainer && start.has(n) && r.endOffset <= n.length;
    at.push(ok ? [start.get(n) + r.startOffset, start.get(n) + r.endOffset, name.replace('bn-code-', ''),
                  (n.parentNode.closest('.bn-del') ? 'DELETED ' : '') + n.data.slice(r.startOffset, r.endOffset)] : [-1, -1, 'stale', '']); }
  at.sort((a, b) => a[0] - b[0]);
  for (const [s, e, c, t] of at) { const l = out[out.length - 1];
    if (l && l[2] === s && l[0] === c) { l[1] += t; l[2] = e; } else out.push([c, t, e]); }
  return out.map((x) => x.slice(0, 2)); }"""
# The colours of the pixels of a PNG (base64), as {"r,g,b": count}
PIXELS = """async (png) => { const i = new Image(); i.src = 'data:image/png;base64,' + png; await i.decode();
  const c = document.createElement('canvas'); c.width = i.width; c.height = i.height;
  const x = c.getContext('2d'); x.drawImage(i, 0, 0); const d = x.getImageData(0, 0, c.width, c.height).data, n = {};
  for (let k = 0; k < d.length; k += 4) { const s = d[k] + ',' + d[k + 1] + ',' + d[k + 2]; n[s] = (n[s] || 0) + 1; } return n; }"""
# A CSS colour as the [r, g, b] painted
RGB = """(css) => { const e = document.createElement('i'); e.style.color = css; document.body.append(e);
  const c = document.createElement('canvas').getContext('2d'); c.fillStyle = getComputedStyle(e).color; c.fillRect(0, 0, 1, 1);
  e.remove(); return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3); }"""
# A comment on words inside one text node
COMMENT = """([words, body]) => { const w = document.createTreeWalker(document.querySelector('main pre'), NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode()) && !n.data.includes(words)); const r = document.createRange(), i = n.data.indexOf(words);
  r.setStart(n, i); r.setEnd(n, i + words.length); bn.review.addForRange(r, body); }"""
# Marks in marks around a word of the code, and the innermost one's ground (each mark's drawn over the block's) and colours
MARKED = """(chain) => { let at = document.querySelector('main pre code'); at.textContent = '';
  for (const c of chain) { const m = document.createElement('mark'); m.className = c; at.append(m); at = m; }
  at.id = 'marked'; at.textContent = 'some code'; }"""
ON_MARK = """(classes) => { const el = document.getElementById('marked'), grounds = [], out = [];
  const c = document.createElement('canvas').getContext('2d');
  const px = (...fills) => { for (const f of fills) { c.fillStyle = f; c.fillRect(0, 0, 1, 1); } return [...c.getImageData(0, 0, 1, 1).data].slice(0, 3); };
  for (let e = el; e.nodeName !== 'CODE'; e = e.parentNode) grounds.unshift(getComputedStyle(e).backgroundColor);
  out.push(px(getComputedStyle(el.closest('pre')).backgroundColor, ...grounds));
  for (const k of classes) { const i = document.createElement('i'); i.style.color = `var(--code-${k})`; el.append(i);
    out.push(px(getComputedStyle(i).color)); i.remove(); }
  return out; }"""
CODE_CLASSES = ("comment", "string", "keyword", "number", "name", "ref")
PY = 'def area(r):\n    # the "area" of <a> circle\n    return "pi times r", 3.14 * r'
PY_PAINTED = [["keyword", "def"], ["name", "area"], ["comment", '# the "area" of <a> circle'], ["keyword", "return"],
              ["string", '"pi times r"'], ["number", "3.14"]]


def code(lang: str, text: str) -> str:
    return f'<pre data-lang="{lang}"><code>{html.escape(text, quote=False)}</code></pre>'


class CodeColours(Browser):
    """The colours of code blocks: ranges the browser paints, so the page's nodes stay as the author wrote them, and
    made again whenever a comment, a search or a change mark splits those nodes."""

    def painted(self) -> list:
        self.page.wait_for_timeout(50)
        return self.page.evaluate(PAINTED)

    def pixels(self, css: str, selector: str) -> int:
        """How many pixels of an element on the screen have a colour, give or take the engine's rounding of a mix."""
        seen = self.page.evaluate(PIXELS, base64.b64encode(self.page.locator(selector).screenshot()).decode())
        want = self.rgb(css)
        return sum(n for rgb, n in seen.items() if all(abs(int(a) - b) <= 2 for a, b in zip(rgb.split(","), want)))

    def rgb(self, css: str) -> list:
        return self.page.evaluate(RGB, css)

    def search(self, words: str) -> None:
        self.page.fill("#bn-q", words)
        self.page.wait_for_timeout(400)

    def test_a_block_is_coloured_and_its_nodes_stay_as_written(self):
        body = code("python", PY) + code("text", "if 'x' # 1") + "<p>Run <code>return 1</code>.</p><pre><code>def f(): 1</code></pre>"
        self.open(self.write(sections(body), "code-colours"))
        self.assertEqual(self.painted(), PY_PAINTED)
        self.assertEqual(self.page.evaluate("[...document.querySelector('main pre code').childNodes].map(n => n.nodeValue)"), [PY])

    def test_the_colours_show_on_the_screen(self):
        self.open(self.write(code("python", PY + "\n") + code("bash", "echo $HOME"), "code-pixels"))
        self.page.add_style_tag(content="main pre { font-size: 40px !important; }")  # strokes wide enough for the full colour
        for c in CODE_CLASSES:
            self.assertNotEqual(self.rgb(f"var(--code-{c})"), self.rgb("var(--ink)"))
            self.assertGreater(self.pixels(f"var(--code-{c})", f"main pre >> nth={int(c == 'ref')}"), 20, c)

    def test_a_comment_across_a_coloured_piece_survives_a_reload_with_its_colours(self):
        p = self.write(sections(code("python", PY)), "code-comment")
        self.open(p)
        self.page.evaluate(COMMENT, ['times r", 3.1', "Why so short?"])  # from inside the string into the number
        for step in ("made", "reloaded"):
            with self.subTest(step):
                self.assertEqual(self.page.locator("main pre mark.anno").all_text_contents(), ['times r", 3.1'])
                self.assertEqual(self.painted(), PY_PAINTED)
                self.assertNotIn("Anchor not found", self.page.evaluate("bn.review.markdown()"))
            self.open(p)

    def test_a_search_in_code_keeps_the_colours_and_its_current_hit_stays_readable(self):
        self.open(self.write(sections(code("python", PY)), "code-search"))
        for words, hits in (("retu", 1), ("return", 1), ("a", 5), ("", 0)):
            with self.subTest(words):
                self.search(words)
                self.assertEqual(self.page.locator("main pre mark.bn-hit").count(), hits)
                self.assertEqual(self.painted(), PY_PAINTED)
        self.assertEqual(self.page.evaluate("document.querySelector('main pre code').childNodes.length"), 1)
        self.page.add_style_tag(content="main pre { font-size: 40px !important; }")
        self.search("return")
        self.assertGreater(self.pixels("var(--hit-current-ink)", "main pre mark.bn-hit.current"), 20)
        self.assertEqual(self.pixels("var(--code-keyword)", "main pre mark.bn-hit.current"), 0)

    def test_copy_gives_the_exact_code_under_comments_and_search_hits(self):
        text = "\n".join(f"if a < {i}:  # über & 'so'\n\tb = \"x  y\"" for i in range(400))  # long enough to be cut into pieces
        self.open(self.write(sections(code("python", text)), "code-copy"))
        self.page.evaluate("navigator.clipboard ? 0 : Object.defineProperty(navigator, 'clipboard', {value: {}})")
        self.page.evaluate("navigator.clipboard.writeText = t => { window.copied = t; return Promise.resolve(); }")
        self.page.evaluate(COMMENT, ["a < 0", "?"])
        self.search("x y")
        self.page.locator(".bn-copy").first.click()
        self.assertEqual(self.page.evaluate("window.copied"), text)

    def test_change_marks_leave_the_deleted_words_out_of_the_code(self):
        def page(last: str) -> str:
            return page_html(sections(code("python", 'x = "one two"\ny = ' + last)), "code-changes")
        p = self.dir / "page.html"
        p.write_text(page("'old text' + 1"))
        self.open(p)
        self.page.evaluate("localStorage.setItem('bn-chg-on', '1')")
        p.write_text(page("new + 1"))
        self.open(p)
        self.assertGreater(self.page.locator("main pre .bn-del").count(), 0)
        self.assertEqual(self.painted(), [["string", '"one two"'], ["number", "1"]])

    def test_a_live_update_paints_the_new_code_and_forgets_the_old(self):
        self.open(self.write(sections(code("python", PY)), "code-live"))
        for body, want in ((code("sql", "SELECT 1"), [["keyword", "SELECT"], ["number", "1"]]), ("<p>No code.</p>", [])):
            self.page.evaluate("(h) => bn.liveUpdate(h)", page_html(sections(body), "code-live"))
            self.assertEqual(self.painted(), want)

    def test_blocks_far_away_or_folded_are_coloured_when_they_come_into_view_or_print(self):
        body = ("<details><summary>More</summary>" + code("sql", "SELECT 1") + "</details>" + code("sql", "FROM t") + FILLER * 8
                + code("sql", "WHERE a"))
        p = self.write(body, "code-far")
        self.open(p)
        self.assertNotIn(["keyword", "WHERE"], self.painted())
        self.page.evaluate("document.querySelector('details').open = true")
        self.assertEqual(self.painted(), [["keyword", "SELECT"], ["number", "1"], ["keyword", "FROM"]])
        self.page.evaluate("window.scrollTo({top: document.body.scrollHeight, behavior: 'instant'})")
        self.assertEqual(self.painted()[-1], ["keyword", "WHERE"])
        self.open(p)
        self.page.evaluate("window.dispatchEvent(new Event('beforeprint'))")
        self.assertEqual([t for _, t in self.page.evaluate(PAINTED)], ["SELECT", "1", "FROM", "WHERE"])

    def test_a_block_of_2000_lines_is_coloured_whole_without_holding_up_the_page(self):
        """Painted as one text node, WebKit takes about 12 seconds for it."""
        line = "def f1(a, b): return 'x', 12, a is None and 3  # c"
        p = self.write(code("python", "\n".join([line] * 2000)), "code-long")
        t0 = time.monotonic()
        self.open(p)
        self.page.evaluate("new Promise(r => requestAnimationFrame(() => setTimeout(r)))")
        took = time.monotonic() - t0
        self.assertEqual(self.painted(), 2000 * [
            ["keyword", "def"], ["name", "f1"], ["keyword", "return"], ["string", "'x'"], ["number", "12"], ["keyword", "is"],
            ["keyword", "None"], ["keyword", "and"], ["number", "3"], ["comment", "# c"]])
        self.assertLess(took, 5)

    def test_a_line_of_100000_characters_is_coloured_without_holding_up_the_page(self):
        """With its text node uncut WebKit takes 6 to 8 seconds for it, and with its ranges added to a highlight one by
        one each repaint keeps the script busy for more than a second."""
        p = self.write(code("json", "[" + ",".join(str(i % 10) for i in range(50000))), "code-line")
        t0 = time.monotonic()
        self.open(p)
        self.page.evaluate("new Promise(r => requestAnimationFrame(() => setTimeout(r)))")
        took = time.monotonic() - t0
        self.assertEqual(self.painted(), [["number", str(i % 10)] for i in range(50000)])
        self.assertLess(took, 5)
        again = self.page.evaluate("""async () => { const t = performance.now(); document.querySelector('main pre code').append(',7');
          await null; return performance.now() - t }""")
        self.assertEqual(len(self.painted()), 50000)  # as many as a highlight takes
        self.assertLess(again, 500)  # the observer's work, done before the page's next task; no layout or drawing

    def test_a_long_line_is_cut_between_whole_characters_and_reads_as_before(self):
        text = "[" + ", ".join('"e\u0301\U0001F469\u200D\U0001F527 wall"' for _ in range(2000))  # an accent and an emoji of three parts
        self.open(self.write(sections(code("json", text)), "code-cut"))
        self.assertEqual(self.painted(), [["string", '"e\u0301\U0001F469\u200D\U0001F527 wall"']] * 2000)
        nodes = self.page.evaluate("[...document.querySelector('main pre code').childNodes].map(n => n.nodeValue)")
        self.assertEqual("".join(nodes), text)
        self.assertGreater(len(nodes), 4)
        for before, after in zip(nodes, nodes[1:]):
            self.assertTrue(before[-1].isascii() and after[0].isascii(), (before[-3:], after[:3]))

    def test_without_the_highlight_api_the_code_is_plain_and_the_page_works(self):
        self.page.add_init_script("delete window.Highlight; Object.defineProperty(CSS, 'highlights', {value: undefined})")
        self.open(self.write(sections(code("python", PY)), "code-plain"))
        self.assertEqual(self.page.locator(".bn-copy").count(), 1)
        self.assertEqual(self.page.evaluate("document.querySelector('main pre').innerText"), PY)

    def test_every_colour_reads_on_the_code_background_in_every_theme_and_mode(self):
        def light(rgb: list) -> float:
            v = [x / 255 / 12.92 if x / 255 <= .04045 else ((x / 255 + .055) / 1.055) ** 2.4 for x in rgb]
            return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
        anno, hit, ins, now = "anno", "bn-hit", "bn-ins", "bn-hit current"
        marks = ([anno], ["anno active"], [hit], [ins], [now], [anno, hit], [hit, anno], ["anno active", hit], [anno, anno],
                 [ins, anno], [ins, hit], [anno, now], [now, anno], [now, "anno active"])
        for theme in sorted((TEMPLATE_DIR / "themes").glob("*.css")):
            p = self.write(code("python", PY), "code-theme", f"{theme.stem}.html")
            p.write_text(p.read_text().replace("<script", f'<link rel="stylesheet" href="{theme.as_uri()}"><script', 1))
            for mode in ("light", "dark"):
                self.open(p, "?theme=" + mode)
                bg = light(self.rgb("var(--code-bg)"))
                colours = [self.rgb(f"var(--code-{c})") for c in CODE_CLASSES]
                self.assertEqual(len({tuple(c) for c in colours}), len(CODE_CLASSES), f"{theme.stem} {mode}: two classes look alike")
                for c, rgb in zip(CODE_CLASSES, colours):
                    a, b = sorted((light(rgb), bg))
                    self.assertGreaterEqual((b + .05) / (a + .05), 4.5, f"{theme.stem} {mode} {c} {rgb}")
                faint = []
                for chain in marks:
                    for hover in (False, True):
                        self.page.mouse.move(0, 0)
                        self.page.evaluate(MARKED, chain)
                        if hover:
                            self.page.hover("#marked")
                        bg, *colours = self.page.evaluate(ON_MARK, CODE_CLASSES)
                        for c, rgb in zip(CODE_CLASSES, colours):
                            a, b = sorted((light(rgb), light(bg)))
                            if round((b + .05) / (a + .05), 2) < 4.5:
                                faint.append((chain, "hovered" if hover else "", c, round((b + .05) / (a + .05), 2)))
                self.assertEqual(faint, [], f"{theme.stem} {mode}")


class CodeColoursWebKit(CodeColours):
    ENGINE, INSTALL = "webkit", "webkit"


if __name__ == "__main__":
    unittest.main()
