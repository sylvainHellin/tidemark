"""Office and CSV files a page links: their content types, and a click on such a link in the reader app and in the
views of an earlier round."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_rounds as tr
from test_browser import InApp as _InApp

TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".csv": "text/csv",
}


class ContentTypes(unittest.TestCase):
    def test_known_without_a_mime_types_file(self):
        """Python's own table lacks the Office types; a machine may have no mime.types file that adds them."""
        code = ("import mimetypes; mimetypes.knownfiles = []; import tidemark.server.app; "
                f"print(*(mimetypes.guess_type('a' + e)[0] for e in {list(TYPES)}))")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.split(), list(TYPES.values()))


class ClickInReader(_InApp):
    EXTRA = {"files.html": '<meta charset="utf-8"><title>Files</title>' + "".join(
        f'<p><a href="Prüfung{e}">{e}</a></p>' for e in TYPES)}

    def test_a_linked_file_downloads(self):
        for ext in TYPES:
            (self.dir / "docs" / f"Prüfung{ext}").write_bytes(b"PK\x03\x04" + ext.encode())
        self.page.goto(self.base + "/#/r/documents%2Ffiles.html")
        self.page.wait_for_function("navigator.serviceWorker.controller")  # the file then comes through sw.js
        for ext in TYPES:
            with self.subTest(ext):
                with self.page.expect_download(timeout=5000) as got:
                    self.page.frame_locator("iframe").get_by_text(ext).click()
                self.assertEqual(got.value.suggested_filename, f"Prüfung{ext}")
                self.assertEqual(got.value.path().read_bytes(), b"PK\x03\x04" + ext.encode())


class ClickInReaderWebKit(ClickInReader):
    """In a frame WebKit drops an Office file and shows a CSV as raw text unless it comes as an attachment."""

    ENGINE = INSTALL = "webkit"


class ClickInRoundViews(unittest.TestCase):
    """The sandbox of a round's view and of the compare view lets a click download a linked file."""

    ENGINE = "chromium"
    # the temporary home, server and helpers of the round history tests, without their test methods
    H = tr.RoundHistory
    setUp, start, tearDown, req, send, listen = H.setUp, H.start, H.tearDown, H.req, H.send, H.listen
    revise = H.revise

    def test_a_linked_file_downloads(self):
        try:
            from playwright.sync_api import Error as PlaywrightError
        except ImportError:
            self.skipTest("playwright is not installed (uv sync installs the dev dependencies)")
        for ext in TYPES:
            (self.page_file.parent / f"data{ext}").write_bytes(b"linked " + ext.encode())
        self.revise("file:///home/someone/code/tidemark/template/report.js", "/_template/report.js")
        self.revise("<p>Text.</p>", "<p>Text.</p>" + "".join(f'<p><a href="data{e}">file {e}</a></p>' for e in TYPES))
        self.listen(tr.ts.S_NEW, where="t1")
        self.assertEqual(self.send("send-0001")[1]["route"], "live")
        self.revise("<p>Text.</p>", "<p>Revised text.</p>")
        self.assertEqual(self.send("send-0002", markdown=tr.MD2)[1]["route"], "live")
        pw = self.enterContext(tr.playwright(in_app=True))
        try:
            browser = getattr(pw, self.ENGINE).launch()
        except PlaywrightError as e:
            self.skipTest(f"no Playwright {self.ENGINE} ({e})")
        self.addCleanup(browser.close)
        page = browser.new_context(service_workers="block").new_page()
        for query in ("round=1", "round=2&compare=1", "compare=1"):
            page.goto(f"{self.base}{tr.URL}?{query}")
            view = page.frame_locator("iframe")
            if "compare" in query:
                view.locator("mark.bn-ins").first.wait_for()
            for ext in TYPES:
                with self.subTest(query=query, ext=ext):
                    with page.expect_download(timeout=5000) as got:
                        view.get_by_text(f"file {ext}").click()
                    self.assertEqual(got.value.suggested_filename, f"data{ext}")
                    self.assertEqual(got.value.path().read_bytes(), b"linked " + ext.encode())


class ClickInRoundViewsWebKit(ClickInRoundViews):
    ENGINE = "webkit"


if __name__ == "__main__":
    unittest.main()
