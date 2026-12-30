"""Every address of a page opens it in the app: the bare address of a page or a lesson, its permanent link and an old
lesson link, online and from the offline worker, with the query and the section.

    uv run pytest -q tests/test_open_in_app.py
"""

from __future__ import annotations

import http.client
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_browser import InApp as _InApp, expect
from tidemark.server import app

DESK, PHONE = {"width": 1280, "height": 800}, {"width": 390, "height": 844}
SLUG = "2026-12-01_how-knots-hold"
LESSON = f"/documents/lessons/{SLUG}/index.html"


def page_of(doc_id: str, title: str, body: str = "", head: str = "") -> str:
    return (f'<!DOCTYPE html><html lang="en" data-doc-id="{doc_id}"><head><meta charset="utf-8"><title>{title}</title>{head}'
            '<link rel="stylesheet" href="/_template/report.css"><script src="/_template/report.js"></script>'
            f'</head><body><main><h1>{title}</h1>{body}</main></body></html>')


TALL = '<p>Text.</p><div style="height:3000px"></div><h2 id="far">Far</h2><div style="height:3000px"></div>'
PLAIN = '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Plain</title></head><body><h1>Plain</h1></body></html>'


class _Served(_InApp):
    DOC_ID = "open-in-app"
    EXTRA = {
        "tall.html": page_of("tall-page", "Tall", TALL),
        "my page (1).html": page_of("spaced", "Spaced", TALL),
        "links.html": page_of("links-page", "Links", '<p><a id="tab" target="_blank" href="tall.html#far">Tab</a></p>'),
        "stories.html": PLAIN.replace("<title>Plain", '<meta name="tidemark-kind" content="app"><title>Stories'),
        "plain.html": PLAIN,
        "figure.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>',
        "with-figure.html": page_of("with-figure", "With figure", '<img src="figure.svg" alt="">'),
    }

    def setUp(self):
        build = app.build

        def with_lesson(cfg, *a):  # in place before the server's first scan
            page = self.dir / "docs" / "lessons" / SLUG / "index.html"
            page.parent.mkdir(parents=True)
            page.write_text(page_of(SLUG, "How knots hold", TALL, '<meta name="tidemark-kind" content="lesson">'))
            return build(cfg, *a)

        with mock.patch.object(app, "build", with_lesson):
            super().setUp()

    def in_reader(self, title: str, route: str, root: str = "/"):
        """The app is at #/r/<route> and its frame shows the page, with the app's status in the page's bar."""
        expect(self.page).to_have_url(self.base + root + "#/r/" + route)
        frame = self.page.frame_locator("iframe")
        expect(frame.locator("main h1")).to_have_text(title)
        expect(frame.locator(".bn-app-status")).to_have_attribute("aria-label", "Status: Open")
        self.assertEqual(len(self.page.frames), 2, "one frame, the page's")
        return self.page.frames[1]

    def at_section(self, frame):
        self.assertTrue(frame.url.endswith("#far"), frame.url)
        frame.wait_for_function("Math.abs(document.getElementById('far').getBoundingClientRect().top) < 200")

    def worker(self, shell: str = "/", *routes: str):
        """Open the pages in the app from shell until the offline worker controls it and has saved them."""
        self.page.goto(self.base + shell)
        self.page.wait_for_function("navigator.serviceWorker.controller !== null", timeout=10000)
        self.page.reload()
        for r in routes:
            self.page.goto(self.base + shell + "#/r/" + r)
            self.page.frame_locator("iframe").locator("h1").wait_for()
        self.page.goto("about:blank")


class BareAddress(_Served):
    def test_a_page_and_a_lesson_open_in_the_reader(self):
        for size in (DESK, PHONE):
            for path, title in (("/documents/tall.html", "Tall"), (LESSON, "How knots hold")):
                with self.subTest(path, width=size["width"]):
                    self.page.set_viewport_size(size)
                    self.page.goto(self.base + path)
                    self.in_reader(title, path[1:].replace("/", "%2F"))

    def test_the_query_and_the_section_reach_the_page(self):
        for address, query in (("/documents/tall.html?theme=dark#far", "?theme=dark"), ("/p/tall-page?theme=dark#far", "?theme=dark"),
                               ("/p/tall-page#far", "")):
            with self.subTest(address):
                self.page.goto("about:blank")
                self.page.goto(self.base + address)
                frame = self.in_reader("Tall", "documents%2Ftall.html" + query.replace("?", "%3F").replace("=", "%3D") + "%23far")
                self.at_section(frame)
                if query:
                    self.assertEqual(frame.evaluate("document.documentElement.dataset.theme"), "dark")

    def test_an_old_lesson_address_opens_the_reader_at_its_section(self):
        for old in (f"/lessons/{SLUG}/#far", f"/lessons/{SLUG}/index.html#far"):
            with self.subTest(old):
                self.page.goto("about:blank")
                self.page.goto(self.base + old)
                self.at_section(self.in_reader("How knots hold", LESSON[1:].replace("/", "%2F") + "%23far"))

    def test_a_folder_opens_its_page(self):
        self.page.goto(f"{self.base}/documents/lessons/{SLUG}/")
        self.in_reader("How knots hold", LESSON[1:].replace("/", "%2F"))

    def test_a_name_with_a_space_and_brackets(self):
        self.page.goto(self.base + "/documents/my page (1).html#far")
        self.at_section(self.in_reader("Spaced", "documents%2Fmy%2520page%2520(1).html%23far"))

    def test_an_app_page_opens_at_its_own_route(self):
        self.page.goto(self.base + "/documents/stories.html")
        self.page.wait_for_url(self.base + "/#/app/documents%2Fstories.html")
        expect(self.page.locator("header")).to_have_text("Stories")

    def test_back_leaves_the_reader_in_one_press(self):
        for address in ("/documents/tall.html", "/p/tall-page", f"/lessons/{SLUG}/"):
            with self.subTest(address):
                self.page.goto(self.base + "/healthz")
                self.page.goto(self.base + address)
                self.page.frame_locator("iframe").locator(".bn-app-status").wait_for()
                self.page.go_back()
                expect(self.page).to_have_url(self.base + "/healthz")

    def test_a_link_to_a_new_tab_opens_the_app_there(self):
        self.page.goto(self.base + "/documents/links.html")
        with self.ctx.expect_page() as tab:
            self.page.frame_locator("iframe").locator("#tab").click()
        self.page = tab.value
        self.at_section(self.in_reader("Tall", "documents%2Ftall.html%23far"))

    def test_other_files_open_as_themselves(self):
        self.page.goto(self.base + "/documents/figure.svg")
        self.assertEqual(self.page.url, self.base + "/documents/figure.svg")

    def test_a_page_that_is_gone_is_a_404(self):
        self.assertEqual(self.page.goto(self.base + "/documents/nobody.html").status, 404)

    def test_without_a_built_app_the_page_itself_opens(self):
        with mock.patch.object(app, "UI", self.dir / "no-app"):
            self.page.goto(self.base + "/documents/tall.html#far")
            self.page.wait_for_selector(".bn-bar")
            self.assertEqual(self.page.url, self.base + "/documents/tall.html#far")


class BareAddressWebKit(_Served):
    ENGINE = INSTALL = "webkit"

    def test_the_section_and_back(self):
        self.page.set_viewport_size(PHONE)
        self.page.goto(self.base + "/healthz")
        self.page.goto(self.base + "/p/tall-page#far")
        self.at_section(self.in_reader("Tall", "documents%2Ftall.html%23far"))
        self.page.go_back()
        expect(self.page).to_have_url(self.base + "/healthz")


class ByRequest(_Served):
    """Only a browser tab gets the app: the header Sec-Fetch-Dest says what asks, and the answers are kept apart."""

    def ask(self, path: str, dest: str | None = None, **headers) -> tuple[int, dict, str]:
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        try:
            conn.request("GET", path, headers=headers | ({"Sec-Fetch-Dest": dest} if dest else {}))
            r = conn.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode()
        finally:
            conn.close()

    def test_the_file_itself_for_everything_but_a_tab(self):
        for dest in (None, "iframe", "empty"):
            with self.subTest(dest):
                status, headers, body = self.ask("/documents/tall.html", dest)
                self.assertEqual(status, 200)
                self.assertIn('id="far"', body)
                self.assertEqual(headers["vary"], "Sec-Fetch-Dest")

    def test_a_tabs_answer_is_never_stored_nor_a_304(self):
        etag = self.ask("/documents/tall.html")[1]["etag"]
        status, headers, body = self.ask("/documents/tall.html", "document", **{"If-None-Match": etag})
        self.assertEqual(status, 200)
        self.assertNotIn('id="far"', body)
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["vary"], "Sec-Fetch-Dest")
        status, headers, _ = self.ask("/documents/tall.html", "iframe", **{"If-None-Match": etag})
        self.assertEqual(status, 304)
        self.assertEqual(headers.get("vary"), "Sec-Fetch-Dest")


class Offline(_Served):
    """The offline worker's answers: it asks the server for a page without the tab's header, so it sends the tab to the
    app itself."""

    def test_with_the_worker_and_the_server_there(self):
        self.worker()
        self.page.goto(self.base + "/healthz")
        self.page.goto(self.base + "/documents/tall.html?theme=dark#far")
        self.at_section(self.in_reader("Tall", "documents%2Ftall.html%3Ftheme%3Ddark%23far"))
        self.page.go_back()
        expect(self.page).to_have_url(self.base + "/healthz")

    def test_a_saved_page_offline(self):
        self.worker("/", "documents%2Ftall.html")
        self.ctx.set_offline(True)
        for size in (DESK, PHONE):
            for address in ("/documents/tall.html#far", "/p/tall-page#far"):
                with self.subTest(address, width=size["width"]):
                    self.page.set_viewport_size(size)
                    self.page.goto("about:blank")
                    self.page.goto(self.base + address)
                    self.at_section(self.in_reader("Tall", "documents%2Ftall.html%23far"))

    def test_a_saved_lesson_offline_at_its_old_address(self):
        saved = LESSON[1:].replace("/", "%2F")
        self.worker("/", saved)
        self.ctx.set_offline(True)
        for address in ("/", "/index.html", ""):
            with self.subTest(address):
                self.page.goto("about:blank")
                self.page.goto(f"{self.base}/lessons/{SLUG}{address}#far")
                self.at_section(self.in_reader("How knots hold", saved + "%23far"))
        self.page.goto("about:blank")
        self.page.goto(self.base + "/lessons/2026-12-01_never-saved/")
        expect(self.page.frame_locator("iframe").locator("body")).to_contain_text("offline")

    def test_a_saved_page_offline_with_only_the_phones_copy_of_the_app(self):
        self.page.set_viewport_size(PHONE)
        self.worker("/app/", "documents%2Ftall.html")
        self.page.goto(self.base + "/healthz")
        self.page.evaluate("async (u) => { for (const n of await caches.keys()) await (await caches.open(n)).delete(u) }", self.base + "/")
        self.ctx.set_offline(True)
        for address in ("/documents/tall.html#far", "/p/tall-page#far"):
            with self.subTest(address):
                self.page.goto("about:blank")
                self.page.goto(self.base + address)
                self.at_section(self.in_reader("Tall", "documents%2Ftall.html%23far", "/app/"))


class _Below(BaseHTTPRequestHandler):
    """A proxy that serves tidemark below /tm, as `tailscale serve --set-path /tm` does."""
    to = 0

    def do_GET(self):
        if not self.path.startswith("/tm/"):
            return self.send_error(404)
        conn = http.client.HTTPConnection("127.0.0.1", self.to, timeout=30)
        try:
            conn.request("GET", self.path[3:], headers=dict(self.headers.items()))
            r = conn.getresponse()
            body = r.read()
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() not in ("content-length", "date", "server"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        finally:
            conn.close()

    def log_message(self, *a):
        pass


class BelowAPrefix(_Served):
    def setUp(self):
        super().setUp()
        self.proxy = ThreadingHTTPServer(("127.0.0.1", 0), type("Below", (_Below,), {"to": self.srv.server_address[1]}))
        self.proxy.daemon_threads = True
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.addCleanup(self.proxy.server_close)
        self.addCleanup(self.proxy.shutdown)
        self.base = "http://127.0.0.1:%d/tm" % self.proxy.server_address[1]

    def shown(self, title: str, route: str):
        expect(self.page).to_have_url(self.base + "/#/r/" + route)
        expect(self.page.frame_locator("iframe").locator("h1")).to_have_text(title)

    def test_online_and_offline(self):
        self.page.goto(self.base + "/documents/plain.html")
        self.shown("Plain", "documents%2Fplain.html")
        self.page.goto(f"{self.base}/lessons/{SLUG}/")
        self.shown("How knots hold", LESSON[1:].replace("/", "%2F"))
        self.worker("/", "documents%2Fplain.html")
        self.ctx.set_offline(True)
        self.page.goto(self.base + "/documents/plain.html")
        self.shown("Plain", "documents%2Fplain.html")


class Printing(_Served):
    """The browser's own print of the reader is the app's window with the page cut to it; Print prints the frame, the
    whole page with its print styles."""

    def opened(self, path: str = "/documents/tall.html"):
        self.page.goto(self.base + path)
        frame = self.page.frame_locator("iframe")
        frame.locator("h1").wait_for()
        self.page.wait_for_function("() => !!document.querySelector('iframe').contentDocument.querySelector('.bn-app-status') "
                                    "|| !!document.querySelector('header')")
        self.page.evaluate("""() => { window.printed = [];
          window.print = () => printed.push('app');
          document.querySelector('iframe').contentWindow.print = () => printed.push('page') }""")
        return frame

    def printed(self) -> list[str]:
        self.page.wait_for_timeout(100)
        return self.page.evaluate("printed.splice(0)")

    def test_the_key_the_menu_and_the_palette_print_the_page(self):
        for size in (DESK, PHONE):
            with self.subTest(width=size["width"]):
                self.page.set_viewport_size(size)
                self.page.goto("about:blank")
                frame = self.opened()
                self.page.evaluate("document.activeElement && document.activeElement.blur()")
                self.page.keyboard.press("Control+p")
                self.assertEqual(self.printed(), ["page"], "the focus in the app")
                frame.locator("main p").first.click()
                self.page.keyboard.press("Control+p")
                self.assertEqual(self.printed(), ["page"], "the focus in the page")
                frame.locator("#bn-more").click()
                frame.locator("#bn-menu").get_by_role("menuitem", name="Print").click()
                self.assertEqual(self.printed(), ["page"], "the More menu")
                self.page.keyboard.press("Control+k")
                self.page.keyboard.type("print")
                self.page.keyboard.press("Enter")
                self.assertEqual(self.printed(), ["page"], "the palette")

    def test_a_page_without_the_bar_prints_from_the_apps_menu(self):
        self.opened("/documents/plain.html")
        self.page.get_by_role("button", name="More").click()
        self.page.get_by_role("menuitem", name="Print").click()
        self.assertEqual(self.printed(), ["page"])
        self.page.keyboard.press("Control+p")
        self.assertEqual(self.printed(), ["page"])

    def test_the_list_prints_as_the_browser_does(self):
        self.page.goto(self.base + "/#/")
        self.page.get_by_role("link", name="Tall").first.wait_for()
        self.assertTrue(self.page.evaluate(
            "document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'p', ctrlKey: true, bubbles: true, cancelable: true}))"))


class NoPageAlone(_Served):
    def test_nothing_offers_the_page_outside_the_app(self):
        self.page.goto(self.base + "/documents/tall.html")
        frame = self.in_reader("Tall", "documents%2Ftall.html")
        self.assertNotIn("alone", frame.evaluate("document.getElementById('bn-menu').textContent"))
        self.assertFalse(frame.evaluate("bn.commands.some(c => /alone/i.test(c.name))"))
        self.assertEqual(frame.locator(".bn-home").count(), 0)


if __name__ == "__main__":
    unittest.main()
