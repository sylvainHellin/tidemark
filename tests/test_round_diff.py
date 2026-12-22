"""Comparing and searching a page's rounds: <page url>?round=M&compare=N shows round M with the change marks of
report.js against round N (?compare=N: the live page against round N), still inert; GET /api/rounds?page=&q= finds
words across the rounds; `tidemark rounds <path> --diff N[..M]` and `--grep <words>` do the same from the shell.
Runs on the temporary home of test_send.py (fake pi sessions, Paseo and amp).

    uv run python -m unittest tests.test_round_diff
"""

from __future__ import annotations

import io
import json
import re
import sys
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_rounds as tr  # noqa: E402
import test_send as ts  # noqa: E402

URL = tr.URL


class RoundDiff(unittest.TestCase):
    # the temporary home, server and helpers of the round history tests, without their test methods
    H = tr.RoundHistory
    setUp, start, tearDown, req, send, listen, item = H.setUp, H.start, H.tearDown, H.req, H.send, H.listen, H.item
    rounds, raw, revise, two_rounds, store, cli = H.rounds, H.raw, H.revise, H.two_rounds, H.store, H.cli

    def csp(self, headers: dict) -> dict:
        csp = headers.get("Content-Security-Policy", "")
        return {d.strip().split(" ")[0]: d.strip() for d in csp.split(";") if d.strip()}

    # ---- search ----
    def test_search_finds_words_in_a_rounds_page_or_export(self):
        self.two_rounds()  # round 1: "Text." and "fix the table"; round 2: "Revised text." and "now the chart"
        status, body = self.req("GET", f"/api/rounds?page={ts.RID}&q=chart")
        self.assertEqual(status, 200)
        self.assertEqual((body["count"], body["q"]), (2, "chart"))
        (r2,) = body["rounds"]
        self.assertEqual(r2["n"], 2)
        self.assertEqual([h["in"] for h in r2["hits"]], ["export"], "only its export has the word")
        self.assertIn("the chart", r2["hits"][0]["snippet"])
        # words found in the page, case left aside; the page's head and scripts are not its text
        body = self.req("GET", f"/api/rounds?page={ts.RID}&q=REVISED")[1]
        self.assertEqual([(r["n"], [h["in"] for h in r["hits"]]) for r in body["rounds"]], [(2, ["page"])])
        self.assertEqual([r["n"] for r in self.req("GET", f"/api/rounds?page={ts.RID}&q=text")[1]["rounds"]], [2, 1])
        self.assertEqual(self.req("GET", f"/api/rounds?page={ts.RID}&q=report.js")[1]["rounds"], [])
        # every word, each in the page or the export
        found = self.req("GET", f"/api/rounds?page={ts.RID}&q=revised%20chart")[1]["rounds"]
        self.assertEqual([(r["n"], sorted(h["in"] for h in r["hits"])) for r in found], [(2, ["export", "page"])])
        self.assertEqual(self.req("GET", f"/api/rounds?page={ts.RID}&q=revised%20zebra")[1]["rounds"], [])
        # no words: the whole list, as before
        self.assertEqual(len(self.req("GET", f"/api/rounds?page={ts.RID}&q=%20")[1]["rounds"]), 2)

    def test_grep_command_lists_the_rounds_holding_the_words(self):
        path = str(self.page_file)
        self.two_rounds()
        lines = self.cli(path, "--grep", "table").splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertRegex(lines[0], r"^2  \d{4}-\d\d-\d\d \d\d:\d\d  export  .*the table is fixed")
        self.assertRegex(lines[1], r"^1  \d{4}-\d\d-\d\d \d\d:\d\d  export  .*fix the table")
        self.assertEqual(self.cli(path, "--grep", "heron"), "")
        found = json.loads(self.cli(path, "--grep", "Revised", "--json"))
        self.assertEqual([(r["n"], r["hits"][0]["in"]) for r in found], [(2, "page")])
        self.assertEqual(found[0]["view"], f"{self.base}{URL}?round=2")
        # with the server down, from the data folder on this machine
        with mock.patch.object(urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.cli(path, "--grep", "table").splitlines(), lines)

    # ---- the text diff of the CLI ----
    def test_diff_command_prints_what_changed_between_two_rounds(self):
        path = str(self.page_file)
        self.two_rounds()  # "Text." became "Revised text."
        out = self.cli(path, "--diff", "1..2").splitlines()
        self.assertRegex(out[0], r"^--- round 1, \d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertRegex(out[1], r"^\+\+\+ round 2, \d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertIn("~ [-Text-]{+Revised text+}.", out)
        self.assertEqual(self.cli(path, "--diff", "2"), self.cli(path, "--diff", "1..2"), "N: against the round before")
        back = self.cli(path, "--diff", "2..1").splitlines()
        self.assertIn("~ [-Revised text-]{+Text+}.", back)
        # against the live page, with lines added and removed
        self.revise("<p>Revised text.</p>", "<p>Revised text, live.</p><p>A new paragraph.</p>")
        live = self.cli(path, "--diff", "2..live").splitlines()
        self.assertEqual(live[1], f"+++ live page, {self.page_file}")
        self.assertIn("~ Revised text{+, live+}.", live)
        self.assertIn("+ A new paragraph.", live)
        self.assertEqual(self.cli(path, "--diff", "2.."), self.cli(path, "--diff", "2..live"))
        self.revise("<p>Revised text, live.</p><p>A new paragraph.</p>", "<p>Revised text.</p>")
        self.assertEqual(self.cli(path, "--diff", "2..live").splitlines()[2:], ["(no change in the page text)"])
        # from the data folder when the server is down
        with mock.patch.object(urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.cli(path, "--diff", "1..2").splitlines(), out)

    def test_diff_command_refuses_a_round_that_does_not_exist(self):
        path = str(self.page_file)
        self.two_rounds()
        for spec in ("1", "3", "1..3", "0..1", "x", "1..2..3"):
            with self.subTest(spec), redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                self.cli(path, "--diff", spec)
            self.assertTrue(err.getvalue().strip(), spec)

    # ---- the compare view ----
    def test_compare_view_is_served_inert_with_the_older_round_as_baseline(self):
        self.two_rounds()
        status, text, headers = self.raw(f"{URL}?round=2&compare=1")
        self.assertEqual(status, 200)
        text = text.decode()
        self.assertIn("Revised text.", text)
        self.assertIn("Changes from round 1 to round 2", text)
        d = self.csp(headers)
        self.assertIn("sandbox", d)
        for flag in ("allow-scripts", "allow-same-origin", "allow-forms"):
            self.assertEqual(flag in d["sandbox"], flag == "allow-scripts", flag)
        self.assertEqual(d.get("connect-src"), "connect-src 'none'", "report.js sends nothing")
        self.assertEqual(d.get("form-action"), "form-action 'none'")
        nonce = re.fullmatch(r"script-src 'nonce-([A-Za-z0-9_-]{16,})'", d.get("script-src", ""))
        self.assertIsNotNone(nonce, d.get("script-src"))
        # the one script allowed is the template's report.js; the page's own carry no nonce
        self.assertEqual(re.findall(r'<script[^>]*\bnonce="([^"]+)"[^>]*>', text), [nonce.group(1)])
        self.assertIn(f'<script nonce="{nonce.group(1)}" src="/_template/report.js"></script>', text)
        base = re.search(r'<script type="application/json" id="bn-compare-base">(.*?)</script>', text, re.S)
        self.assertIsNotNone(base)
        given = json.loads(base.group(1))
        self.assertEqual(given["label"], "round 1")
        self.assertIn("<p>Text.</p>", given["html"])
        self.assertNotIn("</script", base.group(1), "the old page cannot close the data block")
        for s in ("review-sync.js", "agent-send.js", "rounds.js"):
            self.assertNotIn(s, text)
        self.assertIn(f'data-doc-id="{ts.RID}~round-2"', text)
        # the live page against the latest round, and the bad ones
        self.revise("<p>Revised text.</p>", "<p>Revised text, live.</p>")
        status, text = self.req("GET", f"{URL}?compare=2")
        self.assertEqual(status, 200)
        self.assertIn("Revised text, live.", text)
        self.assertIn("Changes from round 2 to the live page", text)
        for q in ("compare=3", "compare=x", "compare=", "round=2&compare=3", "round=3&compare=1"):
            self.assertEqual(self.raw(f"{URL}?{q}")[0], 404, q)

    def test_the_round_view_links_its_changes(self):
        self.two_rounds()
        text = self.req("GET", f"{URL}?round=2")[1]
        self.assertIn('href="?round=2&amp;compare=1"', text)
        self.assertIn('href="?compare=2"', text)
        self.assertNotIn("compare=0", self.req("GET", f"{URL}?round=1")[1])

    # ---- in a browser ----
    def browser(self):
        try:
            from playwright.sync_api import Error as PlaywrightError
        except ImportError:
            self.skipTest("playwright is not installed (uv sync installs the dev dependencies)")
        pw = self.enterContext(tr.playwright())
        try:
            browser = pw.chromium.launch()
        except PlaywrightError as e:
            self.skipTest(f"no Playwright Chromium ({e})")
        self.addCleanup(browser.close)
        return browser

    def heron_rounds(self) -> None:
        """Round 1 mentions a heron, round 2 a crane; the page runs a script of its own and loads report.js."""
        self.revise("file:///home/someone/code/tidemark/template/report.js", "/_template/report.js")
        self.revise("<p>Text.</p>", '<h2 id="s">Birds</h2><p>Text about the heron.</p>'
                    '<script>document.title = "ran"; localStorage.setItem("own-script", "ran");</script>')
        self.listen(ts.S_NEW, where="t1")
        self.assertEqual(self.send("send-0001")[1]["route"], "live")
        self.revise("the heron", "the crane")
        self.assertEqual(self.send("send-0002", markdown=tr.MD2)[1]["route"], "live")

    def test_compare_view_marks_the_words_added_in_a_browser(self):
        self.heron_rounds()
        ctx = self.browser().new_context(service_workers="block")
        page = ctx.new_page()
        posts, errors = [], []
        page.on("request", lambda r: r.method != "GET" and posts.append(r.url))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{self.base}{URL}?round=2&compare=1")
        page.get_by_text("Changes from round 1 to round 2").wait_for()
        page.wait_for_selector("mark.bn-ins")
        self.assertEqual(page.locator("mark.bn-ins").all_inner_texts(), ["crane"])
        # report.js keeps the space before the insertion in the deleted span ("heron ")
        self.assertEqual([t.strip() for t in page.locator("del.bn-del").all_inner_texts()], ["heron"])
        self.assertTrue(page.locator("#bn-chg").is_visible(), "the change count and steps show")
        self.assertFalse(page.locator("#bn-chg-read").is_visible(), "nothing to mark as read")
        self.assertTrue(page.locator("#bn-send").count() == 0 or not page.locator("#bn-send").is_visible())
        self.assertEqual(page.title(), "Send test", "the page's own script did not run")
        page.wait_for_timeout(300)
        storage = [o for o in ctx.storage_state()["origins"] if o["localStorage"]]
        self.assertEqual(storage, [], "nothing written to local storage")
        self.assertEqual(posts, [], "no write request")
        self.assertEqual(errors, [])

    def test_compare_views_show_no_storage_notice_in_a_browser(self):
        # sandboxed, they have no local storage, but nothing can be typed there either
        self.heron_rounds()
        page = self.browser().new_context(service_workers="block").new_page()
        for query in ("round=2&compare=1", "compare=1"):
            with self.subTest(query=query):
                page.goto(f"{self.base}{URL}?{query}")
                page.wait_for_selector("mark.bn-ins")
                self.assertEqual(page.get_by_role("alert").all_inner_texts(), [])

    def test_compare_view_shows_its_marks_and_offers_no_mark_as_read_anywhere_in_a_browser(self):
        # report.js starts the change marks off on a live page; the compare view exists to show them
        self.heron_rounds()
        page = self.browser().new_context(service_workers="block").new_page()
        page.goto(f"{self.base}{URL}?round=2&compare=1")
        page.wait_for_selector("mark.bn-ins")
        self.assertFalse(page.evaluate("document.body.classList.contains('bn-diff-off')"), "the marks are on")
        self.assertEqual(page.get_attribute("#bn-chg-tog", "aria-pressed"), "true")
        self.assertTrue(page.locator("del.bn-del").first.is_visible(), "the deleted words show struck through")
        # Mark as read: not on the bar, not in the More menu, not in the palette
        page.click("#bn-more")
        self.assertTrue(page.locator("#bn-menu").is_visible())
        self.assertEqual(page.locator("[data-menu-item='changes.read']:visible, "
                                      "[data-bar-item='changes.read']:visible").count(), 0)
        # nor Customize bar, which has no storage to save into here
        self.assertFalse(page.locator("#bn-customize").is_visible())
        # and the menu does not end on the separator that stood above it
        last = ("[...document.querySelectorAll('#bn-menu > *')].filter(e => e.checkVisibility())"
                ".map(e => e.id || e.className).pop()")
        self.assertNotEqual(page.evaluate(last), "bn-menu-sep")
        self.assertFalse(page.evaluate("bn.commands.find(c => c.id === 'changes.read').when()"))
        self.assertTrue(page.evaluate("bn.commands.find(c => c.id === 'changes.next').when()"))
        # the controls the compare view hides are not offered by the palette either
        hidden = ("notes", "panel", "pick", "highlight", "export", "download", "clear", "bar.customize")
        offered = "bn.commands.filter(c => !c.when || c.when()).map(c => c.id)"
        ids = page.evaluate(offered)
        for i in hidden:
            self.assertNotIn(i, ids, f"{i} is offered in the compare view")
        page.keyboard.press("Escape")
        page.keyboard.press("Control+K")
        page.wait_for_selector(".bn-pal-q")
        names = page.evaluate("[...document.querySelectorAll('.bn-pal-opt .bn-pal-name')].map(n => n.textContent)")
        for n in ("General notes", "Comments panel", "Clear all", "Export Markdown", "Customize bar"):
            self.assertNotIn(n, names)
        # trying a hidden one leaves the page's keys working: ]d (] without Vim keys, on by default) steps to the change
        page.fill(".bn-pal-q", "notes")
        page.keyboard.press("Enter")
        page.keyboard.press("Escape")
        page.evaluate("document.activeElement.blur()")  # off the More button, where the page keys do not act
        self.assertEqual(page.inner_text("#bn-chg-n"), "1")
        page.keyboard.press("]")
        page.keyboard.press("d")
        self.assertEqual(page.inner_text("#bn-chg-n"), "1/1")
        # with text selected, neither the palette nor Mod+Shift+M offers to comment on it: its box would be hidden
        select = ("(() => { const r = document.createRange(); r.selectNodeContents(document.querySelector('main p'));"
                  " const s = getSelection(); s.removeAllRanges(); s.addRange(r); })()")
        page.evaluate(select)
        self.assertNotIn("comment.selection", page.evaluate(offered))
        page.keyboard.press("Control+Shift+M")
        self.assertEqual(page.locator(".anno-pop").count(), 0, "no hidden comment box opened")
        page.evaluate("getSelection().removeAllRanges()")
        # nor does c in a Vim selection made with v
        page.keyboard.press("v")
        page.keyboard.press("Shift+ArrowRight")
        self.assertTrue(page.evaluate("bn.commands.find(c => c.id === 'visual.copy').when()"), "in a Vim selection")
        self.assertFalse(page.evaluate("bn.commands.find(c => c.id === 'visual.comment').when()"))
        page.keyboard.press("c")
        self.assertEqual(page.locator(".anno-pop").count(), 0, "no hidden comment box opened")
        page.keyboard.press("Escape")
        page.evaluate("getSelection().removeAllRanges()")
        page.keyboard.press("]")
        page.keyboard.press("d")
        self.assertEqual(page.inner_text("#bn-chg-n"), "1/1", "the page keys still act")
        # the live page offers them all, and Comment on the selection for selected text
        page.goto(self.base + URL)
        page.wait_for_selector(".bn-bar")
        ids = page.evaluate(offered)
        for i in hidden:
            self.assertIn(i, ids)
        page.evaluate(select)
        self.assertIn("comment.selection", page.evaluate(offered))
        page.keyboard.press("Control+Shift+M")
        page.wait_for_selector(".anno-pop textarea")
        page.keyboard.press("Escape")
        page.click("#bn-more")
        self.assertTrue(page.locator("#bn-customize").is_visible(), "the live page's More menu has Customize bar")
        # under its separator (without report.css here it has no height, so it is checked for display, as above)
        self.assertTrue(page.evaluate("document.querySelector('#bn-menu > .bn-menu-sep').checkVisibility()"))
        self.assertEqual(page.evaluate(last), "bn-customize")

    def test_compare_views_banner_sits_under_the_page_bar_and_its_menu_in_a_browser(self):
        # the steps through the changes sit in the More menu by default: the banner covers neither it nor the bar
        self.revise("<title>", '<link rel="stylesheet" href="/_template/report.css"><title>')
        self.heron_rounds()
        page = self.browser().new_context(service_workers="block", viewport={"width": 1100, "height": 700}).new_page()
        page.goto(f"{self.base}{URL}?round=2&compare=1")
        page.wait_for_selector("mark.bn-ins")
        on_top = ("sel => { const e = document.querySelector(sel), r = e.getBoundingClientRect();"
                  " const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
                  " return !!hit && (hit === e || e.contains(hit)); }")
        page.click("#bn-more")
        for item in ("changes.prev", "changes.next"):
            self.assertTrue(page.evaluate(on_top, f"#bn-menu [data-menu-item='{item}']"), item)
        page.keyboard.press("Escape")
        # scrolled down a long page, both stay on screen, the banner under the bar
        page.evaluate("document.querySelector('main').insertAdjacentHTML('beforeend', '<div style=\"height:3000px\"></div>');"
                      "scrollTo(0, 1500)")
        page.wait_for_timeout(200)
        self.assertTrue(page.evaluate(on_top, "#bn-more"))
        self.assertTrue(page.evaluate(on_top, ".tm-round-bar strong"))

    def test_the_dialog_compares_and_searches_rounds_in_a_browser(self):
        self.heron_rounds()
        page = self.browser().new_context(service_workers="block").new_page()
        page.goto(self.base + URL)
        page.wait_for_selector(".bn-bar")
        page.click("#bn-more")
        page.click("#bn-rounds")
        dialog = page.locator("dialog.tm-rounds")
        dialog.wait_for()
        # the latest round against the live page, and each round against the one before
        self.assertEqual(dialog.get_by_role("link", name="Changes since round 2").get_attribute("href"), "?compare=2")
        self.assertEqual(dialog.locator('a[href="?round=2&compare=1"]').count(), 1)
        self.assertEqual(dialog.locator('a[href*="compare=0"]').count(), 0)
        dialog.locator("select.tm-from").select_option("1")
        dialog.locator("select.tm-to").select_option("2")
        self.assertEqual(dialog.get_by_role("link", name="Compare", exact=True).get_attribute("href"),
                         "?round=2&compare=1")
        # a word only round 1 has
        dialog.get_by_role("searchbox").fill("heron")
        page.wait_for_function("() => document.querySelectorAll('dialog.tm-rounds li.tm-hit').length === 1")
        hit = dialog.locator("li.tm-hit")
        self.assertIn("Round 1", hit.inner_text())
        self.assertIn("the heron", hit.locator(".tm-snippet").inner_text())
        dialog.get_by_role("searchbox").fill("")
        page.wait_for_function("() => document.querySelectorAll('dialog.tm-rounds li.tm-hit').length === 0"
                               " && document.querySelectorAll('dialog.tm-rounds li.tm-row').length === 2")
        page.goto(f"{self.base}{URL}?round=2&compare=1")
        page.wait_for_selector("mark.bn-ins")


if __name__ == "__main__":
    unittest.main()
