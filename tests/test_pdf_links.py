"""A link to a PDF in a page of the reader app: where the PDF opens on an iPad and on a desktop."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_browser import InApp as _InApp


class PdfLinkInReader(_InApp):
    """WebKit on an iPad or iPhone shows a PDF in a frame as its first page only, with no scrolling. Playwright's WebKit
    has no PDF viewer (it drops a PDF in a frame and downloads one in a tab), so an HTML page stands in for the PDF at
    its address, and the tests check where that address opens."""

    ENGINE = INSTALL = "webkit"
    EXTRA = {"files.html": '<!DOCTYPE html><meta charset="utf-8"><title>Files</title><p><a href="deck.pdf">Deck</a></p>'}

    def open_link(self, touch_points: int) -> tuple[list[str], str]:
        """Follow the link on a device that calls itself a Mac, as an iPad does too: the addresses of the tabs it
        opened, and the address the reader's frame ends on."""
        self.ctx.close()
        # a service worker's requests pass by the stand-in
        self.ctx = self.browser.new_context(viewport={"width": 1024, "height": 1366}, has_touch=touch_points > 0,
                                            service_workers="block")
        self.ctx.add_init_script(
            "Object.defineProperty(Navigator.prototype, 'platform', { get: () => 'MacIntel' });"
            f"Object.defineProperty(Navigator.prototype, 'maxTouchPoints', {{ get: () => {touch_points} }});")
        self.ctx.route("**/deck.pdf", lambda route: route.fulfill(content_type="text/html", body="<p>The deck</p>"))
        self.page = self.ctx.new_page()
        self.page.goto(self.base + "/#/r/documents%2Ffiles.html")
        link = self.page.frame_locator("iframe").get_by_text("Deck")
        if touch_points:
            link.tap()
        else:
            link.click()

        def opened() -> tuple[list[str], str]:
            frame = self.page.query_selector("iframe").content_frame()
            return [p.url for p in self.ctx.pages if p != self.page], frame.url

        for _ in range(100):
            tabs, frame = opened()
            if self.pdf in [*tabs, frame]:
                break
            self.page.wait_for_timeout(50)
        self.page.wait_for_timeout(500)  # the other place, should the PDF open in both
        return opened()

    @property
    def pdf(self) -> str:
        return self.base + "/documents/deck.pdf"

    def test_a_tap_on_an_ipad_opens_the_pdf_in_a_tab_of_its_own(self):
        tabs, frame = self.open_link(touch_points=5)
        self.assertEqual(tabs, [self.pdf], f"the tabs the tap opened; the reader's frame is on {frame}")
        self.assertEqual(frame, self.base + "/documents/files.html", "the reader stays on the page")

    def test_a_click_on_a_mac_opens_the_pdf_in_the_reader(self):
        tabs, frame = self.open_link(touch_points=0)
        self.assertEqual(tabs, [], "no tab opens")
        self.assertEqual(frame, self.pdf)


class PdfLinkOnAPhone(_InApp):
    """The same links on an iPhone, in Safari and in the Home Screen app, with the stand-in for the PDF as above."""

    ENGINE = INSTALL = "webkit"
    EXTRA = {"files.html": '<!DOCTYPE html><meta charset="utf-8"><title>Files</title><p><a href="deck.pdf">Deck</a></p>'
                           '<p><a href="deck.pdf" target="_self">In place</a></p>'}
    SITE = "https://tidemark.test"  # the Home Screen app's address; Safari's own scheme exists for https only

    def open_reader(self, site: str = "", standalone: bool = False):
        self.ctx.close()
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, service_workers="block")
        self.ctx.add_init_script(
            "Object.defineProperty(Navigator.prototype, 'platform', { get: () => 'iPhone' });"
            f"Object.defineProperty(Navigator.prototype, 'standalone', {{ get: () => {str(standalone).lower()} }});")
        if site:
            self.ctx.route(site + "/**", lambda route: route.fulfill(
                response=route.fetch(url=self.base + route.request.url.removeprefix(site))))
        self.ctx.route("**/deck.pdf*", lambda route: route.fulfill(content_type="text/html", body="<p>The deck</p>"))
        self.page = self.ctx.new_page()
        self.asked: list[str] = []
        self.page.on("request", lambda r: self.asked.append(r.url))
        self.page.goto((site or self.base) + "/#/r/documents%2Ffiles.html")
        self.frame = self.page.frame_locator("iframe")
        self.frame.get_by_text("Deck").wait_for()

    def tap(self, text: str) -> tuple[list[str], str]:
        """Tap a link: the addresses of the tabs it opened, and the address the reader's frame ends on."""
        self.frame.get_by_text(text).tap()
        self.page.wait_for_timeout(1000)
        return ([p.url for p in self.ctx.pages if p != self.page],
                self.page.query_selector("iframe").content_frame().url)

    def test_a_link_added_later_with_a_query_and_a_fragment_opens_in_a_tab(self):
        self.open_reader()
        self.frame.locator("body").evaluate(
            "b => b.insertAdjacentHTML('beforeend', '<p><a href=\"deck.pdf?v=2#page=3\"><b>Slide 3</b></a></p>')")
        tabs, frame = self.tap("Slide 3")
        self.assertEqual(tabs, [self.base + "/documents/deck.pdf?v=2#page=3"])
        self.assertEqual(frame, self.base + "/documents/files.html", "the reader stays on the page")

    def test_a_link_with_its_own_target_keeps_it(self):
        self.open_reader()
        tabs, frame = self.tap("In place")
        self.assertEqual((tabs, frame), ([], self.base + "/documents/deck.pdf"))

    def test_the_tap_leaves_the_link_as_it_was(self):
        self.open_reader()
        link = self.frame.get_by_text("Deck")
        tabs, _ = self.tap("Deck")
        self.assertEqual(tabs, [self.pdf])
        self.assertEqual(link.evaluate("a => a.outerHTML"), '<a href="deck.pdf">Deck</a>')
        link.evaluate("a => a.setAttribute('href', 'page.html')")
        tabs, frame = self.tap("Deck")
        self.assertEqual(tabs, [self.pdf], "the link's new address opens no tab")
        self.assertEqual(frame, self.base + "/documents/page.html")

    def test_a_link_whose_handler_stops_the_click_opens_in_a_tab(self):
        self.open_reader()
        html = '<a href="deck.pdf" rel="nofollow">Stopped</a>'
        self.frame.locator("body").evaluate(
            "(b, html) => { b.insertAdjacentHTML('beforeend', html);"
            " b.lastElementChild.addEventListener('click', (e) => e.stopPropagation()) }", html)
        tabs, frame = self.tap("Stopped")
        self.assertEqual((tabs, frame), ([self.pdf], self.base + "/documents/files.html"))
        self.assertEqual(self.frame.get_by_text("Stopped").evaluate("a => a.outerHTML"), html)

    def test_a_click_the_page_cancels_opens_nothing(self):
        self.open_reader()
        self.frame.get_by_text("Deck").evaluate("a => a.addEventListener('click', (e) => e.preventDefault())")
        self.assertEqual(self.tap("Deck"), ([], self.base + "/documents/files.html"))

    @property
    def pdf(self) -> str:
        return self.base + "/documents/deck.pdf"

    def test_the_home_screen_app_hands_the_pdf_to_safari(self):
        """A new window of the Home Screen app has no Done button and no tabs, so a PDF there would be a dead end.
        Only iOS knows Safari's scheme (this WebKit shows an error page), so the test checks what the app asks for."""
        self.open_reader(self.SITE, standalone=True)
        self.frame.get_by_text("Deck").tap()
        self.page.wait_for_timeout(1000)
        self.assertEqual([p for p in self.ctx.pages if p != self.page], [], "no window of the app opens")
        self.assertEqual([u for u in self.asked if "deck.pdf" in u], ["x-safari-" + self.SITE + "/documents/deck.pdf"])


if __name__ == "__main__":
    unittest.main()
