"""One way of serving pages: a lesson is a page under a root, and only its marker (the lesson tag) sets it apart.

    uv run pytest -q tests/test_one_route.py
"""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urljoin

from tidemark import cli, config, migrate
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

    def test_a_folder_address_goes_to_its_page_so_links_between_lessons_work(self):
        self.serve()
        folder = f"/documents/lessons/{SLUG}"
        for path, to in ((folder + "/", "index.html"), (folder, f"{SLUG}/index.html"),
                         (folder + "/?round=2", "index.html?round=2")):
            status, headers, _ = self.ask(path)
            self.assertEqual((status, headers["Location"]), (302, to), path)
        self.assertEqual(self.ask("/documents/lessons/")[0], 404, "a folder without a page has no address")
        self.assertEqual(self.ask("/documents/lessons/_data/")[0], 404)

    def test_the_page_finds_its_assets_beside_the_lesson_folders(self):
        self.serve()
        for path in ("/documents/lessons/_assets/report.css", f"/documents/lessons/{SLUG}/figures/a.png"):
            self.assertEqual(self.ask(path)[0], 200, path)
        self.assertEqual(self.ask("/documents/lessons/_assets/report.html")[0], 404, "the template's pages stay private")

    def test_lessons_outside_every_root_get_a_root_of_their_own(self):
        conf = self.home / "own.toml"
        (self.home / "other").mkdir()
        conf.write_text(f'lessons_dir = "{self.lessons}"\n[roots]\ndocuments = "{self.home / "other"}"\n')
        self.cfg = config.load(conf)
        self.serve()
        self.assertEqual(list(self.items()), [f"/lessons/{SLUG}/index.html"])
        self.assertEqual(self.ask(f"/lessons/{SLUG}/index.html")[0], 200)
        status, headers, _ = self.ask(f"/lessons/{SLUG}/")
        self.assertEqual((status, headers["Location"]), (302, "index.html"))
        self.assertEqual(self.ask("/lessons/_assets/report.css")[0], 200)

    def test_lessons_in_a_folder_that_their_root_hides_get_a_root_of_their_own_too(self):
        hidden = self.docs / ".lessons"
        self.lessons.rename(hidden)
        self.write("area/from.html", f'<html data-doc-id="from"><body><a href="file://{hidden}/{SLUG}/index.html">it</a></body></html>')
        conf = self.home / "own.toml"
        conf.write_text(f'lessons_dir = "{hidden}"\n[roots]\ndocuments = "{self.docs}"\n')
        self.cfg = config.load(conf)
        self.serve()
        url = f"/lessons/{SLUG}/index.html"
        self.assertEqual(set(self.items()), {"/documents/area/from.html", url})
        self.assertEqual(self.ask(url)[0], 200)
        self.assertIn(f'href="{url}"', self.ask("/documents/area/from.html")[2].decode())


class OldAddresses(Folders):
    """Links to lessons from before they were ordinary pages."""

    def follow(self, path: str) -> str:
        """Where a browser at `path` lands: the redirect resolved against it."""
        status, headers, _ = self.ask(path)
        self.assertEqual(status, 302, path + ": a browser may not keep the answer, since the page can move")
        return urljoin(path, headers["Location"])

    def test_every_old_address_goes_to_the_page_with_its_query(self):
        self.serve()
        hashed = reports.inplace_slug(URL)
        for old, new in ((f"/lessons/{SLUG}/", URL), (f"/lessons/{SLUG}", URL), (f"/lessons/{SLUG}/index.html", URL),
                         (f"/lessons/{SLUG}/?round=2&compare=1", URL + "?round=2&compare=1"),
                         (f"/lessons/{hashed}", URL), (f"/lessons/{hashed}/", URL),
                         (f"/lessons/{SLUG}/figures/a.png", f"/documents/lessons/{SLUG}/figures/a.png")):
            self.assertEqual(self.follow(old), new, old)
        self.assertEqual(self.ask("/lessons/2026-01-02_no-such/")[0], 404)
        self.assertEqual(self.ask("/lessons/_assets/report.css")[0], 200)

    def other(self, rel: str, doc_id: str | None, text: str = LESSON) -> str:
        """Another page, with an id of its own or none; its URL."""
        self.write(rel, text.replace(f' data-doc-id="{SLUG}"', f' data-doc-id="{doc_id}"' if doc_id else ""))
        return "/documents/" + rel

    def both(self, url: str | None):
        """The old address and the old review address name the page at url, or none."""
        old, alias = f"/lessons/{SLUG}/", f"/api/lessons/{SLUG}/review"
        if url is None:
            self.assertEqual((self.ask(old)[0], self.ask(alias)[0]), (404, 404))
            return
        self.assertEqual(self.follow(old), url)
        entry = next(e for e in self.index.all_entries() if e["url"] == url)
        note = {"notes": f"of {url}"}
        self.json(alias, "POST", {"data": note})
        self.assertEqual(self.json(f"/api/reviews/{reports.review_id(entry['key'])}")["data"], note)

    def test_a_folder_of_the_same_name_elsewhere_is_another_page(self):
        for rel in (f"aaa/{SLUG}/index.html", f"zzz/{SLUG}/index.html"):  # before and after lessons/ in any walk
            self.other(rel, rel[:3])
        self.serve()
        self.both(URL)
        self.assertEqual(self.json(f"/api/reviews/{reports.review_id('aaa')}")["updated"], 0)

    def test_a_moved_lesson_is_found_by_its_id_and_never_by_a_folder_name(self):
        self.page.rename(self.docs / "moved.html")
        self.other(f"aaa/{SLUG}/index.html", "aaa")
        self.serve()
        self.both("/documents/moved.html")
        (self.docs / "moved.html").unlink()
        self.both(None)

    def test_a_page_with_another_id_in_the_lessons_folder_is_not_the_lesson(self):
        self.other(f"lessons/{SLUG}/index.html", "something-else")
        self.serve()
        self.both(None)
        self.other("area/moved.html", SLUG)
        self.both("/documents/area/moved.html")

    def test_the_lessons_folder_is_enough_for_a_page_without_an_id(self):
        self.other(f"lessons/{SLUG}/index.html", None)
        self.serve()
        self.both(URL)

    def test_several_pages_with_the_id_give_no_answer_unless_one_is_the_lessons_folder(self):
        self.other("a.html", SLUG)
        self.serve()
        self.assertEqual(self.follow(f"/lessons/{SLUG}/"), URL)
        self.assertEqual(self.ask(f"/api/lessons/{SLUG}/review")[0], 409, "their comments are not synced")
        self.page.rename(self.docs / "b.html")
        self.assertEqual(self.ask(f"/lessons/{SLUG}/")[0], 404)

    def test_a_lesson_an_overview_links_or_that_lost_its_tag_is_listed_and_keeps_its_old_addresses(self):
        self.write("lessons/index.html", f'<html data-doc-id="all"><body><a href="{SLUG}/index.html">one</a></body></html>')
        self.serve()
        self.assertIn(URL, self.items())
        self.assertEqual(self.follow(f"/lessons/{SLUG}/"), URL)
        self.page.write_text(LESSON.replace('content="lesson"', 'content="report"'))
        for slug in (SLUG, reports.inplace_slug(URL)):
            self.assertEqual(self.follow(f"/lessons/{slug}/"), URL)

    def test_a_page_under_a_root_named_lessons_keeps_its_address(self):
        own = self.home / "own" / SLUG / "index.html"
        own.parent.mkdir(parents=True)
        own.write_text(LESSON.replace(SLUG, "own"))
        self.cfg.roots["lessons"] = self.home / "own"
        self.serve()
        self.assertEqual(self.ask(f"/lessons/{SLUG}/index.html")[0], 200)
        self.assertEqual(self.follow(f"/lessons/{SLUG}/"), f"/lessons/{SLUG}/index.html")

    def test_a_moved_lesson_is_reached_from_its_old_folder_when_the_folder_is_still_there(self):
        """With the root lessons, for a lessons folder no other root serves; its other folders and files stay its own."""
        self.cfg.roots = {"documents": self.docs / "area", "lessons": self.lessons}
        self.write("area/empty.html", "<title>Empty</title>")
        self.write("lessons/other/notes.txt", "x")
        (self.docs / "area" / "moved").mkdir()
        self.page.rename(self.docs / "area" / "moved" / "index.html")
        self.serve()
        moved = "/documents/moved/index.html"
        for old in ("", "/", "/index.html"):
            self.assertEqual(self.follow(f"/lessons/{SLUG}{old}"), moved, old)
        status, headers, _ = self.ask(f"/lessons/{SLUG}/?round=2")
        self.assertEqual((status, headers["Location"]), (302, "../../documents/moved/index.html?round=2"))
        self.assertEqual(self.ask("/lessons/other/")[0], 404)

    def test_the_old_review_address_is_the_pages_one_record(self):
        self.serve()
        record, old = f"/api/reviews/{reports.review_id(SLUG)}", f"/api/lessons/{SLUG}/review"
        at = self.json(old, "POST", {"data": {"notes": "from an open tab"}})["updated"]
        self.assertEqual(self.json(record), {"updated": at, "data": {"notes": "from an open tab"}})
        self.json(record, "POST", {"data": {"notes": "from the new page"}, "at": at})
        self.assertEqual(self.json(old)["data"], {"notes": "from the new page"})
        self.assertEqual(self.ask(old, "POST", {"data": {}, "at": at})[0], 409, "a stale tab must merge first")
        self.assertEqual(self.ask("/api/lessons/2026-01-02_no-such/review")[0], 404)


class Migration(Folders):
    """`tidemark migrate` on a data folder from before."""

    def setUp(self):
        super().setUp()
        self.data = self.lessons / "_data"
        self.former = f"tutor:{SLUG}"
        self.rid, self.former_rid = reports.review_id(SLUG), reports.review_id(self.former)

    def put(self, rel: str, data: dict) -> Path:
        path = self.data / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        return path

    def read(self, rel: str) -> dict:
        return json.loads((self.data / rel).read_text())

    def lesson_json(self, **meta):
        path = self.page.parent / "lesson.json"
        path.write_text(json.dumps(meta))
        os.utime(path, (1000, 1000))

    def migrate(self) -> str:
        out = io.StringIO()
        with mock.patch.object(config, "load", return_value=self.cfg), contextlib.redirect_stdout(out):
            cli.main(["migrate"])
        return out.getvalue()

    def test_a_lesson_keeps_what_lesson_json_and_the_app_said(self):
        self.lesson_json(title="Shown title", topic="Databases", summary="One line", projects=["learning"], tags=["db"],
                         status="learning", created="2026-01-02")
        self.put("items.json", {self.former: {"status": "done", "tags": ["reading-list"], "updated": 2000,
                                              "lesson": {"status": "open", "tags": ["db"]}}, "other": {"tags": ["x"]}})
        self.migrate()
        self.assertEqual(self.read("items.json"), {"other": {"tags": ["x"]}, SLUG: {
            "title": "Shown title", "topic": "Databases", "summary": "One line", "projects": ["learning"],
            "tags": ["reading-list"], "status": "done", "updated": 2000}})

    def test_a_lesson_json_revised_after_the_app_wins_only_for_what_it_changed(self):
        self.lesson_json(topic="New topic", status="open")
        os.utime(self.page.parent / "lesson.json", (3000, 3000))
        self.put("items.json", {self.former: {"status": "done", "topic": "Old topic", "updated": 2000,
                                              "lesson": {"status": "open", "topic": "First topic"}}})
        self.migrate()
        entry = self.read("items.json")[SLUG]
        self.assertEqual((entry["status"], entry["topic"]), ("done", "New topic"))

    def test_the_title_of_the_file_is_not_frozen_and_no_project_stays_no_project(self):
        self.lesson_json(title="A lesson", topic="T")
        self.migrate()
        self.assertEqual(self.read("items.json")[SLUG], {"topic": "T", "projects": []})

    def test_comments_rounds_and_sends_move_with_the_lesson(self):
        review = self.put(f"review/{SLUG}.json", {"updated": 5, "data": {"notes": "n"}}).read_bytes()
        old_url = f"/lessons/{SLUG}/"
        self.put(f"rounds/{self.former_rid}/rounds.json", {
            "page": self.former_rid, "key": self.former, "doc_id": None,
            "rounds": [{"n": 1, "at": 1, "sends": ["s1"], "sha256": "ab", "size": 1, "url": old_url, "path": "p"}]})
        self.put("sends/s1.json", {"id": "s1", "page": self.former_rid, "key": self.former, "url": old_url, "state": "done"})
        other = self.put("sends/s2.json", {"id": "s2", "page": "r0", "key": "k", "url": "/documents/x.html"}).read_bytes()
        self.migrate()
        self.assertEqual((self.data / "review" / "pages" / f"{self.rid}.json").read_bytes(), review)
        self.assertFalse((self.data / "review" / f"{SLUG}.json").exists())
        self.assertEqual(self.read("sends/s1.json"), {"id": "s1", "page": self.rid, "key": SLUG, "url": URL, "state": "done"})
        self.assertEqual((self.data / "sends" / "s2.json").read_bytes(), other)
        self.serve()
        found = self.json(f"/api/rounds?page={self.rid}")["rounds"]
        self.assertEqual([(r["n"], r["url"]) for r in found], [(1, URL)])
        self.assertEqual(self.read(f"rounds/{self.rid}/rounds.json")["doc_id"], SLUG)

    def state(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.docs)): p.read_bytes() for p in self.docs.rglob("*")
                if p.is_file() and p.name != "migrations.json"}

    def refused(self, *named: str):
        """The step does not start: both --list and the run say why, and no file changes."""
        before = self.state()
        for argv in (["migrate", "--list", "--json"], ["migrate"]):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(config, "load", return_value=self.cfg), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                cli.main(argv)
            for text in named:
                self.assertIn(text, err.getvalue())
        self.assertEqual(self.state(), before)
        self.assertFalse((self.data / "migrations.json").exists())

    def rounds_of(self, rid: str, key: str, note: str = "") -> Path:
        return self.put(f"rounds/{rid}/rounds.json", {"page": rid, "key": key, "doc_id": None, "note": note, "rounds": [
            {"n": 1, "at": 5, "sends": ["s1"], "sha256": "ab", "url": f"/lessons/{SLUG}/"}]})

    def test_everything_ambiguous_is_listed_at_once_and_no_file_is_touched(self):
        self.page.write_text(LESSON.replace('<meta name="tidemark-kind" content="lesson">\n', ""))  # a marker to write
        self.put("items.json", {self.former: {"status": "done", "tags": ["old"], "updated": 1},
                                SLUG: {"status": "archived", "tags": ["old"], "updated": 2}})
        self.put(f"review/{SLUG}.json", {"updated": 5, "data": {"notes": "old"}})
        self.put(f"review/pages/{self.rid}.json", {"updated": 9, "data": {"notes": "new"}})
        self.rounds_of(self.former_rid, self.former)
        self.rounds_of(self.rid, SLUG)
        self.refused("status", f"review/{SLUG}.json", f"rounds/{self.former_rid}")

    def test_an_unreadable_file_stops_the_step(self):
        for rel in ("items.json", f"review/{SLUG}.json", f"review/pages/{self.rid}.json", f"rounds/{self.former_rid}/rounds.json",
                    "sends/s1.json", f"../{SLUG}/lesson.json"):
            with self.subTest(rel):
                self.put(f"review/{SLUG}.json", {"updated": 5, "data": {}})
                path = self.put(rel, {})
                path.write_text('{"updated": 5, "da')
                self.refused(path.name)
                path.unlink()

    def test_an_id_that_several_pages_have_stops_the_step(self):
        self.put(f"review/{SLUG}.json", {"updated": 5, "data": {}})
        self.write("area/copy.html", LESSON)
        self.refused(SLUG, "/documents/area/copy.html")
        (self.data / "review" / f"{SLUG}.json").unlink()
        self.page.unlink()
        self.write("area/other.html", LESSON)
        self.put(f"review/{reports.inplace_slug('/documents/area/copy.html')}.json", {"updated": 5, "data": {}})
        self.refused("/documents/area/other.html", "/documents/area/copy.html")

    def test_a_lesson_whose_id_is_not_its_folders_name_keeps_its_records_unless_another_page_has_that_name(self):
        self.page.write_text(LESSON.replace(f'data-doc-id="{SLUG}"', 'data-doc-id="rows"'))
        self.put(f"review/{SLUG}.json", {"updated": 5, "data": {}})
        other = self.write("area/other.html", LESSON)
        self.refused(URL, "/documents/area/other.html")
        other.unlink()
        self.migrate()
        self.assertTrue((self.data / f"review/pages/{reports.review_id('rows')}.json").exists())

    def test_equal_records_and_entries_are_one(self):
        same = {"updated": 5, "data": {"notes": "same"}}
        self.put("items.json", {self.former: {"status": "done", "updated": 1}, SLUG: {"status": "done", "topic": "T", "updated": 2}})
        self.put(f"review/{SLUG}.json", same)
        self.put(f"review/pages/{self.rid}.json", same)
        self.migrate()
        self.assertEqual(self.read("items.json"), {SLUG: {"projects": [], "status": "done", "topic": "T", "updated": 2}})
        self.assertEqual(self.read(f"review/pages/{self.rid}.json"), same)
        self.assertFalse((self.data / "review" / f"{SLUG}.json").exists())

    def test_a_lesson_that_moved_or_is_part_of_another_page_takes_its_state_along(self):
        def moved():
            self.page.rename(self.docs / "moved.html")

        def part():
            self.write("lessons/index.html", f'<html data-doc-id="all"><body><a href="{SLUG}/index.html">one</a></body></html>')
        for change in (part, moved):
            with self.subTest(change.__name__):
                self.put("items.json", {self.former: {"status": "done", "updated": 1}})
                self.put(f"review/{SLUG}.json", {"updated": 5, "data": {}})
                self.rounds_of(self.former_rid, self.former)
                change()
                self.migrate()
                self.assertEqual(self.read("items.json")[SLUG]["status"], "done")
                self.assertTrue((self.data / f"review/pages/{self.rid}.json").exists())
                self.assertEqual(self.read(f"rounds/{self.rid}/rounds.json")["key"], SLUG)
                shutil.rmtree(self.data)

    def test_records_whose_page_is_gone_stay_and_are_listed(self):
        gone = "2026-01-02_gone"
        self.put("items.json", {f"tutor:{gone}": {"status": "done", "updated": 1}})
        self.put(f"review/{gone}.json", {"updated": 5, "data": {}})
        self.rounds_of(reports.review_id(f"tutor:{gone}"), f"tutor:{gone}")
        before = self.state()
        out = self.migrate()
        self.assertEqual({k: v for k, v in self.state().items() if k in before and k != "lessons/_data/items.json"},
                         {k: v for k, v in before.items() if k != "lessons/_data/items.json"})
        self.assertEqual(self.read("items.json")[f"tutor:{gone}"], {"status": "done", "updated": 1})
        for named in ("items.json", f"review/{gone}.json", f"rounds/{reports.review_id(f'tutor:{gone}')}"):
            self.assertRegex(out, f"left.*{re.escape(named)}")

    def test_a_run_cut_off_after_any_write_is_finished_by_the_next(self):
        self.page.write_text(LESSON.replace('<meta name="tidemark-kind" content="lesson">\n', ""))
        self.lesson_json(topic="T", title="Old title")
        self.write("area/marked.html", LESSON.replace(SLUG, "marked"))
        # the title is the page's own, so it is not kept: a rerun must not take lesson.json's older one instead
        self.put("items.json", {self.former: {"status": "done", "title": "A lesson", "updated": 2000,
                                              "lesson": {"topic": "T", "title": "Old title"}}})
        self.put(f"review/{SLUG}.json", {"updated": 5, "data": {"notes": "n"}})
        self.put(f"review/{reports.inplace_slug('/documents/area/marked.html')}.json", {"updated": 6, "data": {}})
        self.rounds_of(self.former_rid, self.former)
        self.put("sends/s1.json", {"key": self.former, "page": self.former_rid, "url": f"/lessons/{SLUG}/"})
        start = self.home / "start"
        shutil.copytree(self.docs, start, symlinks=True)
        self.migrate()
        done = self.state()
        self.assertNotIn("title", self.read("items.json")[SLUG])
        real, cuts = os.replace, 0
        while True:
            shutil.rmtree(self.docs)
            shutil.copytree(start, self.docs, symlinks=True)
            left = cuts + 1

            def replace(path, to):
                nonlocal left
                result = real(path, to)
                left -= 1
                if left == 0:
                    raise KeyboardInterrupt
                return result
            try:
                with mock.patch.object(os, "replace", replace):
                    self.migrate()
                break  # fewer writes than that
            except KeyboardInterrupt:
                cuts += 1
            (self.data / "migrations.json").unlink(missing_ok=True)
            self.migrate()
            self.assertEqual(self.state(), done, f"cut after write {cuts}")
        self.assertGreaterEqual(cuts, 7, "the marker, items, two reviews, the rounds folder and its index, a send")

    def test_a_marked_page_elsewhere_keeps_its_comments_under_its_own_id(self):
        self.write("area/marked.html", LESSON.replace(SLUG, "marked"))
        self.write("area/plain.html", LESSON.replace(SLUG, "plain").replace('content="lesson"', 'content="report"'))
        marked, plain, gone = (reports.inplace_slug(f"/documents/area/{n}.html") for n in ("marked", "plain", "gone"))
        for slug in (marked, plain, gone):
            self.put(f"review/{slug}.json", {"updated": 1, "data": {"notes": slug}})
        out = self.migrate()
        for name, slug in (("marked", marked), ("plain", plain)):
            self.assertEqual(self.read(f"review/pages/{reports.review_id(name)}.json")["data"], {"notes": slug})
        self.assertTrue((self.data / "review" / f"{gone}.json").exists())
        self.assertIn(gone, out)

    def test_an_unmarked_lesson_gets_the_marker_is_announced_and_keeps_its_date(self):
        self.page.write_text(LESSON.replace('<meta name="tidemark-kind" content="lesson">\n', ""))
        os.utime(self.page, (5000, 5000))
        self.assertEqual([s.files(self.cfg) for s in migrate.STEPS if s.id == "lessons-are-pages"], [[self.page]])
        self.migrate()
        self.assertIn('content="lesson"', self.page.read_text())
        self.assertEqual(self.page.stat().st_mtime, 5000)

    def test_a_second_run_changes_nothing(self):
        self.lesson_json(topic="T", status="open")
        self.put("items.json", {self.former: {"status": "done", "topic": "Mine", "updated": 2000, "lesson": {"topic": "T"}}})
        self.put(f"review/{SLUG}.json", {"updated": 5, "data": {}})
        self.migrate()

        def state():
            return {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file() and p.name != "migrations.json"}
        before = state()
        (self.data / "migrations.json").unlink()  # as after a run cut off before it was recorded
        self.migrate()
        self.assertEqual(state(), before)


class Commands(Folders):
    """The CLI on a lesson: what `tidemark lesson new` did is new, tags and meta."""

    def cli(self, *argv: str) -> tuple[str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(config, "load", return_value=self.cfg), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            cli.main(list(argv))
        return out.getvalue(), err.getvalue()

    def test_a_new_page_in_the_lessons_folder(self):
        self.cfg.lesson_theme = "tum"
        for folder, theme in ((self.lessons, "tum"), (self.docs, "plain")):
            page = folder / "2026-02-03_fresh" / "index.html"
            self.cli("new", str(page), "--title", "Fresh")
            text = page.read_text()
            self.assertIn('data-doc-id="2026-02-03_fresh"', text)
            self.assertIn(f"themes/{theme}.css", text)

    def test_topic_summary_and_status_through_the_server(self):
        self.serve()
        self.cfg.base_url = f"http://127.0.0.1:{self.port}"
        page = self.lessons / "2026-02-03_fresh" / "index.html"
        self.cli("new", str(page), "--title", "Fresh")
        with mock.patch("time.sleep"):
            self.cli("tags", str(page), "--add", "lesson")
        self.cli("meta", str(page), "--topic", "Old topic", "--summary", "One line")
        out, _ = self.cli("meta", str(page), "--topic", "Databases", "--status", "done")
        self.assertEqual(out, "title: Fresh\ntopic: Databases\nsummary: One line\nprojects:\nstatus: done\n")
        item = self.items()["/documents/lessons/2026-02-03_fresh/index.html"]
        self.assertEqual((item["topic"], item["summary"], item["status"], item["tags"], item["created"]),
                         ("Databases", "One line", "done", ["lesson"], "2026-02-03"))

    def test_the_lesson_tag_needs_no_server(self):
        self.cfg.base_url = "http://127.0.0.1:9"
        page = self.write("area/new.html", LESSON.replace(SLUG, "new").replace('<meta name="tidemark-kind" content="lesson">\n', ""))
        out, err = self.cli("tags", str(page), "--add", "lesson")
        self.assertEqual(out, "lesson\n")
        self.assertIn("unreachable", err)
        self.assertIn('content="lesson"', page.read_text())
        with self.assertRaises(SystemExit):
            self.cli("tags", str(page), "--add", "task-list")

    def test_an_app_gets_no_lesson_tag_without_the_server_either(self):
        self.cfg.base_url = "http://127.0.0.1:9"
        page = self.write("area/app.html", LESSON.replace(SLUG, "app").replace('content="lesson"', 'content="app"'))
        before = page.read_bytes()
        for option in ("--add", "--remove"):
            with self.assertRaises(SystemExit):
                self.cli("tags", str(page), option, "lesson")
        self.assertEqual(page.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
