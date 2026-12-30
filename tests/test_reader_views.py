"""The app's reader on what its frame can go to besides a page of the lists: an earlier round, a compare view, a site
outside, a file no list has and a page that is an app; and what Print prints of each.

    uv run pytest -q tests/test_reader_views.py
"""

from __future__ import annotations

import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_browser import InApp as _InApp, expect
from test_open_in_app import PLAIN, page_of
from tidemark.server import rounds

PARAS = "".join(f"<p>Paragraph {i} of the page.</p>" for i in range(300)) + "<h2>The very end</h2>"
LINKS = """<p><a id="round" href="?round=1">Round</a> <a id="compare" href="?compare=1">Compare</a>
<a id="out" href="OUT">Out</a> <a id="mockup" href="mockup.html">Mockup</a> <a id="gone" href="nobody.html">Gone</a></p>"""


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
            "mockup.html": PLAIN.replace("Plain", "Mockup"),
            "app.html": page_of("an-app", "An app", PARAS, '<meta name="tidemark-kind" content="app">'),
        }
        old = page_of("a-page", "Before", links + PARAS.replace("very", "old")).encode()
        kept = {"n": 1, "at": 1.7e9, "session": "", "title": "Before"}
        keep = mock.patch.object(rounds, "get", lambda rid, n, *a, **k: (kept, 1, old) if str(n) == "1" else None)
        keep.start()
        self.addCleanup(keep.stop)
        super().setUp()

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


class ViewsWebKit(Views):
    ENGINE = INSTALL = "webkit"


del _InApp

if __name__ == "__main__":
    unittest.main()
