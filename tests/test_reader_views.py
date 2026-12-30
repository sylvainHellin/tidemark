"""The app's reader on what its frame can go to besides a page of the lists: an earlier round, a compare view, a site
outside, a file no list has and a page that is an app; and what Print prints of each.

    uv run pytest -q tests/test_reader_views.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_browser import InApp as _InApp, PlaywrightError, expect
from test_open_in_app import PLAIN, page_of
from tidemark.server import rounds

PARAS = "".join(f"<p>Paragraph {i} of the page.</p>" for i in range(300)) + "<h2>The very end</h2>"
LINKS = """<p><a id="round" href="?round=1">Round</a> <a id="compare" href="?compare=1">Compare</a>
<a id="out" href="OUT">Out</a> <a id="mockup" href="sub/mockup.html">Mockup</a> <a id="gone" href="nobody.html">Gone</a>
<a id="unknown" href="/p/nobody">Unknown</a> <a id="other" href="plain.html">Other</a>
<a id="by-id" href="/p/a-page?compare=1">Changes, by id</a></p>"""


class _Outside(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!DOCTYPE html><title>Outside</title><h1>Outside</h1>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class _Views(_InApp):
    DOC_ID = "reader-views"

    def setUp(self):
        out = ThreadingHTTPServer(("127.0.0.1", 0), _Outside)
        threading.Thread(target=out.serve_forever, daemon=True).start()
        self.addCleanup(out.server_close)
        self.addCleanup(out.shutdown)
        links = LINKS.replace("OUT", "http://localhost:%d/" % out.server_address[1])
        self.EXTRA = {
            "a.html": page_of("a-page", "Now", links + PARAS),
            "plain.html": PLAIN.replace("</body>", links + "</body>"),
            "app.html": PLAIN.replace("Plain", "An app").replace("<title>", '<meta name="tidemark-kind" content="app"><title>')
                             .replace("</body>", PARAS + "</body>"),
            "scripted.html": page_of("scripted", "Scripted app", links, '<meta name="tidemark-kind" content="app">'),
        }
        old = page_of("a-page", "Before", links + PARAS.replace("very", "old")).encode()
        kept = {"n": 1, "at": 1.7e9, "session": "", "title": "Before"}
        keep = mock.patch.object(rounds, "get", lambda rid, n, *a, **k: (kept, 1, old) if str(n) == "1" else None)
        keep.start()
        self.addCleanup(keep.stop)
        super().setUp()
        mockup = self.dir / "docs" / "sub" / "mockup.html"  # below the page that links it: a part of it, in no list
        mockup.parent.mkdir()
        mockup.write_text(PLAIN.replace("Plain", "Mockup"))

    def route(self, path: str) -> str:
        return self.base + "/#/r/documents%2F" + path

    def opened(self, path: str = "a.html"):
        """The list, then the page in the reader, as a click in the list opens it."""
        self.page.goto(self.base + "/#/lessons")
        self.page.locator("header, nav").first.wait_for()
        self.page.evaluate("(h) => { location.hash = h }", "#/r/documents%2F" + path)
        self.frame = self.page.frame_locator("iframe")
        self.frame.locator("h1").wait_for()
        self.page.wait_for_timeout(300)

    def shows(self, route: str, title: str, bar: str | None = None):
        expect(self.page).to_have_url(self.route(route))
        expect(self.frame.locator("h1")).to_have_text(title)
        if bar:
            expect(self.frame.locator(".tm-round-bar strong")).to_contain_text(bar)
        else:
            expect(self.frame.locator(".tm-round-bar")).to_have_count(0)

    def back(self):
        self.page.wait_for_timeout(500)
        self.page.evaluate("history.back()")
        self.page.wait_for_timeout(1000)  # a second step back would have come by now


class Views(_Views):
    """A round and a compare view have routes of their own, so Back, Copy link and Reload act on what is shown."""

    def test_back_from_a_view_returns_to_the_page(self):
        for link, route, title, bar in (("round", "a.html%3Fround%3D1", "Before", "Round 1 of 1"),
                                        ("compare", "a.html%3Fcompare%3D1", "Now", "Changes from round 1")):
            with self.subTest(link):
                self.opened()
                self.frame.locator("#" + link).click()
                self.shows(route, title, bar)
                self.back()
                self.shows("a.html", "Now")
                self.back()
                expect(self.page).to_have_url(self.base + "/#/lessons")

    def test_the_links_of_the_views_are_routes_too(self):
        self.opened()
        self.frame.locator("#round").click()
        self.shows("a.html%3Fround%3D1", "Before", "Round 1 of 1")
        self.frame.get_by_role("link", name="Changes since, on the live page").click()
        self.shows("a.html%3Fcompare%3D1", "Now", "Changes from round 1")
        self.frame.get_by_role("link", name="Live page").click()
        self.shows("a.html", "Now")
        self.back()
        self.shows("a.html%3Fcompare%3D1", "Now", "Changes from round 1")
        self.back()
        self.shows("a.html%3Fround%3D1", "Before", "Round 1 of 1")
        self.back()
        self.shows("a.html", "Now")

    def test_back_into_a_compare_view_from_another_page(self):
        self.opened()
        self.frame.locator("#compare").click()
        self.shows("a.html%3Fcompare%3D1", "Now", "Changes from round 1")
        self.frame.locator("#other").click()
        self.shows("plain.html", "Plain")
        self.back()
        self.shows("a.html%3Fcompare%3D1", "Now", "Changes from round 1")
        self.back()
        self.shows("a.html", "Now")

    def test_the_live_page_from_a_compare_view_opened_by_id(self):
        self.opened()
        self.frame.locator("#by-id").click()
        expect(self.frame.locator(".tm-round-bar strong")).to_contain_text("Changes from round 1")
        self.frame.get_by_role("link", name="Live page").click()
        self.shows("a.html", "Now")

    def test_back_from_a_site_outside_returns_to_the_page(self):
        self.opened("plain.html")  # report.js gives a link to another site a tab of its own
        self.frame.locator("#out").click()
        expect(self.frame.locator("h1")).to_have_text("Outside")
        self.back()
        self.shows("plain.html", "Plain")

    def test_copy_link_and_reload_on_a_compare_view(self):
        self.opened()
        self.frame.locator("#compare").click()
        self.shows("a.html%3Fcompare%3D1", "Now", "Changes from round 1")
        self.page.evaluate("""() => { window.copied = [];
          Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t) => { copied.push(t) } }, configurable: true }) }""")
        self.page.get_by_role("button", name="More").click()
        self.page.get_by_role("menuitem", name="Copy link").click()
        self.page.wait_for_function("copied.length")
        self.assertEqual(self.page.evaluate("copied"), [self.route("a.html%3Fcompare%3D1")])
        self.page.evaluate("document.querySelector('iframe').dataset.first = '1'")
        self.page.get_by_role("button", name="More").click()
        self.page.get_by_role("menuitem", name="Reload the page").click()
        expect(self.page.locator("iframe[data-first]")).to_have_count(0)
        self.shows("a.html%3Fcompare%3D1", "Now", "Changes from round 1")

    def test_the_route_follows_to_a_file_no_list_has(self):
        self.opened()
        self.frame.locator("#mockup").click()
        self.shows("sub%2Fmockup.html", "Mockup")
        self.back()
        self.shows("a.html", "Now")

    def test_the_route_stays_on_a_link_to_nothing(self):
        for link, text in (("#gone", "404"), ("#unknown", "nobody")):
            with self.subTest(link):
                self.opened()
                self.frame.locator(link).click()
                expect(self.frame.locator("body")).to_contain_text(text)
                self.page.wait_for_timeout(300)
                expect(self.page).to_have_url(self.route("a.html"))
                self.back()
                self.shows("a.html", "Now")

    def test_an_app_page_with_report_js_opens_once(self):
        self.page.goto(self.base + "/#/lessons")
        self.page.evaluate("""() => { window.moves = 0;
          for (const f of ['pushState', 'replaceState']) { const was = history[f].bind(history); history[f] = (...a) => { moves++; was(...a) } } }""")
        self.page.evaluate("location.hash = '#/r/documents%2Fscripted.html'")
        expect(self.page).to_have_url(self.base + "/#/app/documents%2Fscripted.html")
        expect(self.page.frame_locator("iframe").locator("h1")).to_have_text("Scripted app")
        self.page.wait_for_timeout(1000)
        expect(self.page).to_have_url(self.base + "/#/app/documents%2Fscripted.html")
        self.assertLessEqual(self.page.evaluate("moves"), 1)


class ViewsWebKit(Views):
    ENGINE = INSTALL = "webkit"


@unittest.skipUnless(shutil.which("Xvfb") and shutil.which("pdftotext"), "needs Xvfb and pdftotext: headless Chromium prints no frame")
class PrintedPdf(_Views):
    """The PDF that Print really saves: Chromium with a window on a display of its own, printing without its dialog."""

    def setUp(self):
        super().setUp()
        r = subprocess.Popen(["Xvfb", "-displayfd", "1", "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(r.stdout.close)
        self.addCleanup(r.wait)
        self.addCleanup(r.kill)
        display = ":" + r.stdout.readline().strip()
        self.out = self.dir / "printed"
        self.out.mkdir()
        profile = self.dir / "profile" / "Default"
        profile.mkdir(parents=True)
        to_pdf = {"version": 2, "selectedDestinationId": "Save as PDF",
                  "recentDestinations": [{"id": "Save as PDF", "origin": "local", "account": ""}]}
        (profile / "Preferences").write_text(json.dumps({
            "printing": {"print_preview_sticky_settings": {"appState": json.dumps(to_pdf)}},
            "savefile": {"default_directory": str(self.out)}}))
        exe = Path(self._pw.chromium.executable_path)  # the full browser, else one an earlier Playwright left
        if not exe.is_file():
            exe = max(exe.parents[2].glob(f"chromium-*/{exe.parent.name}/{exe.name}"), default=exe)
        try:
            self.window = self._pw.chromium.launch_persistent_context(
                str(profile.parent), executable_path=exe, headless=False, args=["--kiosk-printing"],
                env={**os.environ, "DISPLAY": display})
        except PlaywrightError as e:
            super().tearDown()
            self.skipTest(f"no Playwright chromium; run `uv run playwright install chromium` ({e})")
        self.page = self.window.new_page()

    def tearDown(self):
        self.window.close()
        super().tearDown()

    def printed(self) -> tuple[int, str]:
        """The pages and the text of the one PDF saved by now."""
        for _ in range(100):
            files = list(self.out.glob("*.pdf"))
            if files and files[0].read_bytes().rstrip().endswith(b"%%EOF"):
                break
            self.page.wait_for_timeout(100)
        self.assertEqual(len(files), 1, "one print")
        text = subprocess.run(["pdftotext", "-layout", files[0], "-"], check=True, capture_output=True, text=True).stdout
        files[0].unlink()
        return text.count("\f"), text

    def whole(self, title: str, end: str):
        pages, text = self.printed()
        self.assertGreater(pages, 4, text[:300])
        self.assertRegex(text, rf"(?m)^\s*{title}")
        self.assertIn("Paragraph 299 of the page.", text)
        self.assertRegex(text, f"The.*{end}", "the last line")

    def test_every_kind_of_page_prints_whole(self):
        for path, title, end in (("a.html", "Now", "very end"), ("a.html%3Fround%3D1", "Before", "old end"),
                                 ("a.html%3Fcompare%3D1", "Now", "very end"), ("app.html", "An app", "very end")):
            for focus in ("app", "page"):
                with self.subTest(path, focus=focus):
                    self.page.goto("about:blank")
                    self.page.goto(self.route(path))
                    self.page.frame_locator("iframe").locator("h1").wait_for()
                    self.page.wait_for_timeout(800)
                    if focus == "page":
                        self.page.frame_locator("iframe").locator("p", has_text="Paragraph 3 of").click()
                    self.page.keyboard.press("Control+p")
                    self.whole(title, end)

    def test_print_in_the_apps_menu_on_a_view(self):
        for path, title, end in (("a.html%3Fround%3D1", "Before", "old end"), ("a.html%3Fcompare%3D1", "Now", "very end")):
            with self.subTest(path):
                self.page.goto("about:blank")
                self.page.goto(self.route(path))
                self.page.get_by_role("button", name="More").click()
                self.page.get_by_role("menuitem", name="Print").click()
                self.whole(title, end)


del _InApp

if __name__ == "__main__":
    unittest.main()
