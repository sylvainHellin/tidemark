"""One way of serving pages: a lesson is a page under a root, and only its marker (the lesson tag) sets it apart.

    uv run pytest -q tests/test_one_route.py
"""

from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tidemark import config
from tidemark.server import app, reports

SLUG = "2026-01-02_test-lesson"
URL = f"/documents/lessons/{SLUG}/index.html"
LESSON = f"""<!DOCTYPE html>
<html lang="en" data-doc-id="{SLUG}">
<head>
<meta charset="utf-8">
<meta name="tidemark-kind" content="lesson">
<link rel="stylesheet" href="../_assets/report.css">
<script src="../_assets/report.js"></script>
<title>A lesson</title>
</head><body><main><h2>One</h2><img src="figures/a.png"></main></body></html>
"""


class Folders(unittest.TestCase):
    """A home with one root, the lessons folder in it and one lesson."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.home)}),
                      mock.patch.object(app.Handler, "log_message", lambda *a: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.docs = self.home / "docs"
        self.lessons = self.docs / "lessons"
        self.page = self.write(f"lessons/{SLUG}/index.html", LESSON)
        (self.page.parent / "figures").mkdir()
        (self.page.parent / "figures" / "a.png").write_bytes(b"\x89PNG fake")
        (self.lessons / "_assets").symlink_to(app.TEMPLATE_DIR)
        self.cfg = config.Config(path=self.home / "config.toml", exists=False, roots={"documents": self.docs},
                                 lessons_dir=self.lessons)

    def write(self, rel: str, text: str) -> Path:
        path = self.docs / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def serve(self):
        srv, self.index = app.build(self.cfg, "127.0.0.1", 0)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        self.port = srv.server_address[1]

        def stop():
            srv.shutdown()
            srv.server_close()
            thread.join()
        self.addCleanup(stop)

    def ask(self, path: str, method: str = "GET", body=None):
        """(status, headers, body) without following a redirect."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.request(method, path, None if body is None else json.dumps(body))
            r = c.getresponse()
            return r.status, r.headers, r.read()
        finally:
            c.close()

    def json(self, path: str, method: str = "GET", body=None):
        status, _, raw = self.ask(path, method, body)
        self.assertEqual(status, 200, raw)
        return json.loads(raw)

    def items(self) -> dict:
        return {i["url"]: i for i in self.json("/api/items")["items"]}


class LessonsArePages(Folders):
    def test_a_lesson_is_listed_once_under_its_root_with_the_key_of_any_page(self):
        self.serve()
        items = self.items()
        self.assertEqual(list(items), [URL])
        item = items[URL]
        self.assertEqual((item["key"], item["id"], item["root"], item["title"], item["tags"], item["created"]),
                         (SLUG, reports.review_id(SLUG), "documents", "A lesson", ["lesson"], "2026-01-02"))


if __name__ == "__main__":
    unittest.main()
