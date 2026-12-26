"""`tidemark tags <path>`: prints a page's tags, after adding or removing some through the running server's
PATCH api/items/<id>, as the app does; the reading list and the task list are the tags reading-list and task-list.
Runs on the temporary roots, lessons folder and server of test_server.py.

    uv run python -m unittest discover -s tests
    uv run python -m unittest tests.test_tags_cli
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

# test_server.py, as `discover -s tests` imports it (the same module, not a second copy) and under -m unittest tests.x
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_server as tsv  # noqa: E402
from tidemark import cli, config

PLAIN = "/documents/area/plain.html"
LESSON = tsv.INPLACE_URL
TUTOR = f"/lessons/{tsv.SLUG}/"


class TagsCommand(unittest.TestCase):
    # the temporary home, roots, lessons folder and server of the route tests, without their test methods
    setUp, tearDown, get, items, patch, stored = (tsv.ServerRoutes.setUp, tsv.ServerRoutes.tearDown, tsv.ServerRoutes.get,
                                                  tsv.ServerRoutes.items, tsv.ServerRoutes.patch, tsv.ServerRoutes.stored)
    write_page = tsv.ServerRoutes.write_page

    def path(self, url: str) -> Path:
        if url.startswith("/lessons/"):
            return self.cfg.lessons_dir / url.split("/")[2] / "index.html"
        return self.home / "docs" / url[len("/documents/"):]

    def cli(self, *argv: str, cfg: config.Config | None = None) -> str:
        out = io.StringIO()
        with mock.patch.object(config, "load", return_value=cfg or dataclasses.replace(self.cfg, base_url=self.base)), \
                contextlib.redirect_stdout(out):
            cli.main(["tags", *argv])
        return out.getvalue()

    def refused(self, *argv: str, cfg: config.Config | None = None) -> str:
        """The command's error: it exits non-zero and says why on stderr."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            self.cli(*argv, cfg=cfg)
        self.assertNotEqual(e.exception.code, 0)
        return err.getvalue()

    def test_prints_the_tags_on_one_line_or_as_json(self):
        self.patch(self.items()[PLAIN]["id"], {"tags": ["llm", "reading-list"]})
        self.assertEqual(self.cli(str(self.path(PLAIN))), "llm, reading-list\n")
        self.assertEqual(json.loads(self.cli(str(self.path(PLAIN)), "--json")),
                         {"id": self.items()[PLAIN]["id"], "url": self.base + PLAIN, "tags": ["llm", "reading-list"]})
        self.patch(self.items()[PLAIN]["id"], {"tags": []})
        self.assertEqual(self.cli(str(self.path(PLAIN))), "\n", "a page without tags prints an empty line")

    def test_adds_and_removes_tags_through_the_server_and_leaves_the_file_alone(self):
        page = self.path(PLAIN)
        before, mtime = page.read_bytes(), page.stat().st_mtime_ns
        self.patch(self.items()[PLAIN]["id"], {"tags": ["llm"]})
        self.assertEqual(self.cli(str(page), "--add", "task-list", "--add", "Reading-List"), "llm, task-list, reading-list\n")
        self.assertEqual(self.items()[PLAIN]["tags"], ["llm", "task-list", "reading-list"])
        self.assertEqual(self.cli(str(page), "--remove", "task-list", "--add", "llm"), "llm, reading-list\n")
        self.assertEqual(self.items()[PLAIN]["tags"], ["llm", "reading-list"])
        self.assertEqual(self.cli(str(page), "--remove", "no-such-tag"), "llm, reading-list\n", "a tag it lacks changes nothing")
        self.assertEqual((page.read_bytes(), page.stat().st_mtime_ns), (before, mtime))

    def test_a_tag_set_elsewhere_meanwhile_survives(self):
        rid = self.items()[PLAIN]["id"]
        self.patch(rid, {"tags": ["llm"]})
        real = urllib.request.urlopen

        def app_edits_first(req, *a, **kw):
            # the reader's app adds a tag after the command read the page's tags, before its change arrives
            if getattr(req, "method", None) == "PATCH":
                edit = urllib.request.Request(f"{self.base}/api/items/{rid}", method="PATCH", headers={"Content-Type": "application/json"},
                                              data=json.dumps({"tags": ["llm", "reading-list"]}).encode())
                real(edit).close()
            return real(req, *a, **kw)

        with mock.patch.object(urllib.request, "urlopen", app_edits_first):
            out = self.cli(str(self.path(PLAIN)), "--add", "task-list", "--remove", "llm")
        self.assertEqual(out, "reading-list, task-list\n")
        self.assertEqual(self.items()[PLAIN]["tags"], ["reading-list", "task-list"])

    def test_a_tutor_lesson_is_found_by_its_folder_and_keeps_the_lesson_tag(self):
        lesson_json = self.cfg.lessons_dir / tsv.SLUG / "lesson.json"
        before = lesson_json.read_text()
        self.assertEqual(self.cli(str(self.path(TUTOR)), "--add", "task-list", "--remove", "lesson"), "task-list, lesson\n")
        self.assertEqual(self.items()[TUTOR]["tags"], ["task-list", "lesson"])
        self.assertEqual(lesson_json.read_text(), before)

    def test_the_lesson_tag_writes_the_marker_as_in_the_app(self):
        page = self.path(PLAIN)
        self.cli(str(page), "--add", "lesson")
        self.assertIn(tsv.MARKER, page.read_text())
        self.assertEqual(self.cli(str(page), "--remove", "lesson"), "\n")
        self.assertEqual(page.read_text(), tsv.PLAIN_PAGE)
        self.assertEqual(self.cli(str(self.path(LESSON)), "--add", "task-list"), "task-list, lesson\n")

    def test_an_unreachable_server_is_an_error_and_changes_nothing(self):
        page = self.path(PLAIN)
        before, stored = page.read_bytes(), self.stored() if (self.cfg.lessons_dir / "_data" / "items.json").exists() else None
        with mock.patch.object(urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
            err = self.refused(str(page), "--add", "task-list")
        self.assertIn(f"the server at {self.base} is unreachable", err)
        self.assertEqual(page.read_bytes(), before)
        self.assertEqual(self.items()[PLAIN]["tags"], [])
        if stored is not None:
            self.assertEqual(self.stored(), stored)

    def test_an_app_page_is_an_error_that_says_so(self):
        page = self.path("/documents/area/board.html")
        page.write_text(tsv.PLAIN_PAGE.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + tsv.MARKER.replace("lesson", "app")))
        self.index.scan()
        self.assertIn("is an app", self.refused(str(page)))

    def test_a_page_the_server_does_not_list_is_an_error(self):
        extra = self.home / "extra"
        extra.mkdir()
        (extra / "page.html").write_text(tsv.PLAIN_PAGE)
        # the command knows a root the server does not serve, so the server lists no page at that link
        cfg = dataclasses.replace(self.cfg, base_url=self.base, roots={**self.cfg.roots, "extra": extra})
        before = self.items()
        self.assertIn("the server does not list", self.refused(str(extra / "page.html"), "--add", "task-list", cfg=cfg))
        self.assertEqual(self.items(), before)
        # a copy there that reuses a listed page's data-doc-id is still not that page
        (extra / "copy.html").write_text(tsv.LESSON_PAGE)
        err = self.refused(str(extra / "copy.html"), "--add", "task-list", cfg=cfg)
        self.assertIn(f"the server does not list {self.base}/extra/copy.html", err)
        self.assertEqual(self.items(), before)
        outside = self.home / "elsewhere.html"
        outside.write_text(tsv.PLAIN_PAGE)
        self.assertIn("outside the served roots", self.refused(str(outside), "--add", "task-list"))
        self.assertIn("is not a file", self.refused(str(self.home / "docs" / "none.html")))
        self.assertEqual(outside.read_text(), tsv.PLAIN_PAGE)

    def test_a_page_whose_data_doc_id_is_shared_is_refused(self):
        twin = tsv.REVIEW_PAGE.format(id="twin")
        self.write_page("area/twin-a.html", twin)
        self.write_page("area/twin-b.html", twin)
        before = self.items()
        for page in ("twin-a.html", "twin-b.html"):
            for args in (("--add", "task-list"), ()):  # refused even to read: the tags shown would not be its own
                with self.subTest(page=page, args=args):
                    err = self.refused(str(self.home / "docs" / "area" / page), *args)
                    self.assertIn("data-doc-id 'twin' is used by several pages", err)
                    self.assertIn("/documents/area/twin-a.html", err)
                    self.assertIn("/documents/area/twin-b.html", err)
        self.assertEqual(self.items(), before)


if __name__ == "__main__":
    unittest.main()
