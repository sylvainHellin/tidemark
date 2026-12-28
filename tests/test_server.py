"""Routes of `tidemark serve` against temporary roots, lessons folder and home.

    uv run python -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import http.client
import io
import json
import os
import re
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import quote, unquote, urljoin

from tidemark import cli, config, lessons
from tidemark.server import app, jobs, library, reports

SLUG = "2026-01-02_test-lesson"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 24  # the first bytes of each image type are what the server checks
GIF = b"GIF89a" + b"\0" * 24
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 24
WEBP = b"RIFF\x20\0\0\0WEBPVP8 " + b"\0" * 16
PAGE = """<!doctype html><html><head><title>Budget review</title>
<link rel="stylesheet" href="file:///Users/someone/code/tidemark/template/report.css">
<script src="file:///home/someone/code/tidemark/template/report.js"></script>
<link rel="icon" href="file:///Users/someone/old-template/favicon.png">
</head><body>
<img src="figures/chart.png">
<a href="file:///home/someone/docs/area/other.html">other</a>
<a href="file:///Users/someone/elsewhere/notes.txt">outside</a>
<link rel="stylesheet" href="../../old-template/report.css">
</body></html>
"""


MARKER = '<meta name="tidemark-kind" content="lesson">'
LESSON_PAGE = f"""<!DOCTYPE html>
<html lang="en" data-doc-id="2026-03-04_how-it-works">
<head>
<meta charset="utf-8">
{MARKER}
<title>How it works</title>
</head><body><main><h2>Idea</h2><h2>Parts</h2></main></body></html>
"""
PLAIN_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Plain report</title>
</head><body><main><p>Answer.</p></main></body></html>
"""
INPLACE_URL = "/documents/area/2026-03-04_how-it-works.html"
REVIEW_PAGE = """<!DOCTYPE html>
<html lang="en" data-doc-id="{id}">
<head>
<meta charset="utf-8">
<title>Reviewed</title>
<script src="file:///home/someone/code/tidemark/template/report.js"></script>
</head><body><main><p>Text.</p></main></body></html>
"""


class PageKind(unittest.TestCase):
    def test_marker_read(self):
        self.assertEqual(reports.page_kind(LESSON_PAGE), "lesson")
        self.assertEqual(reports.page_kind(PLAIN_PAGE), "report")
        self.assertEqual(reports.page_kind("<head><meta content='lesson' name='tidemark-kind'></head>"), "lesson")
        self.assertEqual(reports.page_kind('<head><meta name="tidemark-kind" content="report"></head>'), "report")
        self.assertEqual(reports.page_kind("<head>" + " " * 30_000 + MARKER), "report")  # past the first 20 kB
        former = PLAIN_PAGE.replace('<meta charset="utf-8">\n', '<meta charset="utf-8">\n<meta name="agent-pages-kind" content="lesson">\n')
        self.assertEqual(reports.page_kind(former), "lesson")  # the name before the rename to Tidemark
        self.assertEqual(reports.set_kind(former, "report"), PLAIN_PAGE)
        self.assertEqual(reports.set_kind(former, "lesson"), reports.set_kind(PLAIN_PAGE, "lesson"))

    def test_set_kind(self):
        marked = reports.set_kind(PLAIN_PAGE, "lesson")
        self.assertIn('<meta charset="utf-8">\n' + MARKER + "\n<title>", marked)
        self.assertEqual(reports.set_kind(marked, "lesson").count(MARKER), 1)
        self.assertEqual(reports.set_kind(marked, "report"), PLAIN_PAGE)
        app_page = PLAIN_PAGE.replace("<title>", MARKER.replace("lesson", "app") + "\n<title>")
        self.assertEqual(reports.set_kind(app_page, "report"), app_page)  # taking the lesson tag away leaves an app alone
        no_charset = "<html><head>\n<title>T</title></head></html>"
        self.assertEqual(reports.set_kind(no_charset, "lesson"), "<html><head>\n" + MARKER + "\n<title>T</title></head></html>")
        with self.assertRaises(ValueError):
            reports.set_kind("<p>no head</p>", "lesson")

    def test_inplace_slug(self):
        slug = reports.inplace_slug(INPLACE_URL)
        self.assertRegex(slug, r"^page-[0-9a-f]{12}$")
        self.assertEqual(slug, reports.inplace_slug(INPLACE_URL))
        self.assertNotEqual(slug, reports.inplace_slug("/documents/area/other.html"))


class ServerRoutes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        home = Path(self._tmp.name).resolve()
        self._env = mock.patch.dict(os.environ, {"HOME": str(home)})
        self._env.start()
        self._quiet = mock.patch.object(app.Handler, "log_message", lambda *a: None)
        self._quiet.start()
        self.home = home
        docs = home / "docs"
        (docs / "area" / "reports" / "figures").mkdir(parents=True)
        (docs / "area" / "reports" / "page.html").write_text(PAGE)
        (docs / "area" / "reports" / "figures" / "chart.png").write_bytes(b"\x89PNG fake")
        (docs / "area" / "reports" / "secret.png").write_bytes(b"not referenced")
        (docs / "area" / "reports" / "notes.py").write_text("print('no')")
        (docs / "area" / "other.html").write_text("<title>Other</title>")
        (docs / "area" / "2026-03-04_how-it-works.html").write_text(LESSON_PAGE)
        (docs / "area" / "plain.html").write_text(PLAIN_PAGE)
        (docs / ".hidden").mkdir()
        (docs / ".hidden" / "x.html").write_text("<title>Hidden</title>")
        # an old copy of the template, now an alias of the repo template
        (docs / "old-template").mkdir()
        (docs / "old-template" / "report.html").write_text("<title>Old skeleton</title>")
        # the repo itself, under the fake home as on the real machines
        (home / "code").mkdir()
        (home / "code" / "tidemark").symlink_to(app.REPO)
        code = home / "code-sync"
        (code / "org" / "repo" / "sync").mkdir(parents=True)
        (code / "org" / "repo" / "sync" / "plan.html").write_text("<title>Plan</title>")
        lessons = docs / "lessons"
        (lessons / SLUG).mkdir(parents=True)
        (lessons / SLUG / "index.html").write_text("<title>A lesson</title><main><h2>One</h2></main>")
        (lessons / SLUG / "lesson.json").write_text(json.dumps({"title": "A lesson"}))
        self.cfg = config.Config(path=home / "config.toml", exists=False, roots={"documents": docs, "code": code},
                                 lessons_dir=lessons, template_aliases=[home / "old-template", docs / "old-template"])
        self.srv, self.index = app.build(self.cfg, "127.0.0.1", 0)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self._quiet.stop()
        self._env.stop()
        self._tmp.cleanup()

    def get(self, path: str, data: bytes | None = None, headers: dict | None = None) -> tuple[int, bytes, str]:
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers.get("Content-Type", "")

    def logged(self, request) -> str:
        """What the server wrote to stderr for one request, once its thread is through."""
        err, threads = io.StringIO(), set(threading.enumerate())
        with contextlib.redirect_stderr(err):
            request()
            for t in set(threading.enumerate()) - threads:
                t.join(10)
        return err.getvalue()

    def test_a_client_that_hangs_up_is_one_line_in_the_log(self):
        (self.home / "docs" / "area" / "reports" / "figures" / "chart.png").write_bytes(PNG + bytes(20_000_000))

        def hang_up():
            with socket.create_connection(self.srv.server_address[:2]) as s:
                s.sendall(b"GET /documents/area/reports/figures/chart.png HTTP/1.0\r\n\r\n")
                self.assertIn(b"200", s.recv(1000))
        self.assertRegex(self.logged(hang_up), r"\Atidemark serve: 127\.0\.0\.1 closed the connection early "
                                               r"\((BrokenPipe|ConnectionReset)Error\)\n\Z")

    def test_an_error_of_the_server_keeps_its_traceback(self):
        def fail():
            with self.assertRaises(http.client.RemoteDisconnected):
                self.get("/api/items")
        with mock.patch.object(app.Handler, "do_GET", side_effect=ZeroDivisionError):
            log = self.logged(fail)
        self.assertIn("Traceback (most recent call last)", log)
        self.assertIn("ZeroDivisionError", log)

    def test_report_page_links_rewritten(self):
        status, body, ctype = self.get("/documents/area/reports/page.html")
        self.assertEqual(status, 200)
        self.assertTrue(ctype.startswith("text/html"))
        text = body.decode()
        self.assertIn('href="/_template/report.css"', text)  # repo template, Mac home
        self.assertIn('src="/_template/report.js"', text)  # repo template, Linux home
        self.assertIn('href="/_template/favicon.png"', text)  # old template folder (alias)
        self.assertIn('href="/documents/area/other.html"', text)  # a page under a root
        self.assertIn("file:///Users/someone/elsewhere/notes.txt", text)  # outside: left alone

    def test_only_indexed_pages_and_their_files(self):
        self.assertEqual(self.get("/documents/area/reports/figures/chart.png")[0], 200)
        self.assertEqual(self.get("/documents/area/reports/secret.png")[0], 404)
        self.assertEqual(self.get("/documents/area/reports/notes.py")[0], 404)
        self.assertEqual(self.get("/documents/.hidden/x.html")[0], 404)
        self.assertEqual(self.get("/documents/area/../area/other.html")[0], 404)
        self.assertEqual(self.get("/nosuchroot/x.html")[0], 404)
        self.assertEqual(self.get("/code/org/repo/sync/plan.html")[0], 200)

    def test_office_files_a_page_links_are_served_like_a_pdf(self):
        area = self.home / "docs" / "area"
        office = (".xlsx", ".docx", ".pptx", ".csv")
        for ext in (".pdf", *office):
            (area / f"linked{ext}").write_bytes(b"linked " + ext.encode())
            (area / f"unlinked{ext}").write_bytes(b"not referenced")
            (area / ".." / ".hidden" / f"private{ext}").write_bytes(b"hidden")
            (area / f"leak{ext}").symlink_to(f"../.hidden/private{ext}")
        (area / "files.html").write_text("<title>Files</title>" + "".join(
            f'<a href="linked{ext}">file</a><a href="leak{ext}">leak</a><a href="../.hidden/private{ext}">hidden</a>'
            for ext in (".pdf", *office)))
        self.index.scan()
        self.assertEqual(self.get("/documents/area/linked.pdf")[:2], (200, b"linked .pdf"))
        for ext in (".pdf", *office):
            for path in ("area/unlinked", "area/leak", ".hidden/private"):
                self.assertEqual(self.get(f"/documents/{path}{ext}")[0], 404, path + ext)
        self.assertEqual({ext: self.get(f"/documents/area/linked{ext}")[0] for ext in office}, dict.fromkeys(office, 200))
        for ext in office:
            self.assertEqual(self.get(f"/documents/area/linked{ext}")[1], b"linked " + ext.encode())

    def test_template_routes(self):
        status, body, ctype = self.get("/_template/report.css")
        self.assertEqual(status, 200)
        self.assertTrue(ctype.startswith("text/css"))
        self.assertEqual(self.get("/lessons/_assets/report.css")[1], body)
        self.assertEqual(self.get("/_template/report.html")[0], 404)  # skeleton pages are not assets
        self.assertEqual(self.get("/_template/bundle.py")[0], 404)
        self.assertEqual(self.get("/favicon.png")[0], 200)
        self.assertEqual(self.get("/apple-touch-icon.png")[0], 200)
        # a relative link into the old template folder under a root gets the repo template
        self.assertEqual(self.get("/documents/old-template/report.css")[1], body)

    def pages(self) -> list[dict]:
        """The unmarked pages under the roots, as /index.json lists them."""
        status, body, _ = self.get("/index.json")
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_page_index(self):
        pages = {p["url"]: p for p in self.pages()}
        self.assertIn("/documents/area/reports/page.html", pages)
        page = pages["/documents/area/reports/page.html"]
        self.assertEqual((page["title"], page["root"], page["area"], page["path"]),
                         ("Budget review", "documents", "area", "~/docs/area/reports/page.html"))
        self.assertEqual(pages["/code/org/repo/sync/plan.html"]["area"], "org/repo")
        self.assertFalse(any("/lessons/" in u for u in pages))  # tutor lessons are listed by /api/items only
        self.assertFalse(any("old-template" in u for u in pages))
        self.assertFalse(any(".hidden" in u for u in pages))
        mtimes = [p["mtime"] for p in self.pages()]
        self.assertEqual(mtimes, sorted(mtimes, reverse=True))

    def test_lessons(self):
        tutor = [i["slug"] for i in json.loads(self.get("/api/items")[1])["items"] if i["origin"] == "tutor"]
        self.assertEqual(tutor, [SLUG])
        self.assertEqual(self.get(f"/lessons/{SLUG}/")[0], 200)
        self.assertEqual(self.get("/lessons/_data/state.json")[0], 404)
        self.assertEqual(json.loads(self.get("/api/projects")[1]), {"projects": []})  # no vault configured
        payload = json.dumps({"data": {"answers": {"q1": "yes"}}}).encode()
        status, _, _ = self.get(f"/api/lessons/{SLUG}/review", payload, {"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        review = json.loads(self.get(f"/api/lessons/{SLUG}/review")[1])
        self.assertEqual(review["data"], {"answers": {"q1": "yes"}})
        self.assertEqual(self.get("/api/lessons/2026-01-02_nope/review")[0], 404)

    def post(self, path: str, body: dict, headers: dict | None = None) -> tuple[int, dict]:
        status, data, _ = self.get(path, json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})})
        return status, json.loads(data or b"{}")

    def test_lessons_private_files(self):
        lessons = self.cfg.lessons_dir
        (lessons / "_data").mkdir(exist_ok=True)
        (lessons / "_data" / "state.json").write_text("{}")
        (lessons / SLUG / ".env").write_text("TOKEN=secret")
        (lessons / SLUG / "figures").mkdir()
        (lessons / SLUG / "figures" / "chart.png").write_bytes(b"\x89PNG fake")
        (lessons / SLUG / "state-link.json").symlink_to(lessons / "_data" / "state.json")
        # what a lesson page and the app load keep working
        self.assertEqual(self.get(f"/lessons/{SLUG}/")[0], 200)
        self.assertEqual(self.get(f"/lessons/{SLUG}/index.html")[0], 200)
        self.assertEqual(self.get(f"/lessons/{SLUG}/figures/chart.png")[:2], (200, b"\x89PNG fake"))
        self.assertEqual(self.get("/lessons/_assets/report.css")[0], 200)
        self.assertEqual(self.get("/lessons/_assets/review-sync.js")[0], 200)
        # dot files, dot and dot-dot segments, and anything that resolves into _data stay private
        for path in (f"/lessons/{SLUG}/.env", "/lessons/./_data/state.json",
                     f"/lessons/{SLUG}/../_data/state.json", f"/lessons/{SLUG}/state-link.json",
                     "/lessons/_assets/../../.git/HEAD", "/lessons/%2e/_data/state.json"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path)[0], 404)

    def test_marker_scan(self):
        pages = {p["url"]: p for p in self.pages()}
        self.assertNotIn(INPLACE_URL, pages)  # marked: listed by /api/items with the lesson tag
        self.assertEqual(pages["/documents/area/plain.html"]["kind"], "report")
        self.assertTrue(all(p["kind"] == "report" for p in pages.values()))
        self.assertEqual(self.get(INPLACE_URL)[0], 200)  # still served at its own URL
        # the lessons-folder URL of an in-place lesson (older app builds, links) redirects to the page
        slug = reports.inplace_slug(INPLACE_URL)
        self.assertEqual(self.get(f"/lessons/{slug}/")[1], self.get(INPLACE_URL)[1])
        self.assertEqual(self.get("/lessons/page-000000000000/")[0], 404)

    def test_inplace_lesson_listed_and_edited(self):
        slug = reports.inplace_slug(INPLACE_URL)
        m = self.items()[INPLACE_URL]
        self.assertEqual((m["title"], m["created"], m["status"], m["slug"], m["doc_id"]),
                         ("How it works", "2026-03-04", "open", slug, "2026-03-04_how-it-works"))
        self.assertEqual(m["path"], "~/docs/area/2026-03-04_how-it-works.html")
        self.assertEqual(m["counts"]["sections"], 2)
        before = (self.home / "docs" / "area" / "2026-03-04_how-it-works.html").read_text()
        status, r = self.patch(m["id"], {"status": "done", "title": "Own title", "tags": ["x", "lesson"]})
        self.assertEqual((status, r["status"]), (200, "done"))
        self.assertEqual((self.home / "docs" / "area" / "2026-03-04_how-it-works.html").read_text(), before)
        stored = self.stored()["2026-03-04_how-it-works"]
        self.assertEqual((stored["status"], stored["title"], stored["tags"]), ("done", "Own title", ["x"]))
        m = self.items()[INPLACE_URL]
        self.assertEqual((m["title"], m["status"], m["tags"]), ("Own title", "done", ["x", "lesson"]))
        self.assertEqual(library.read_meta(slug)["title"], "Own title")
        self.assertEqual(self.post(f"/api/lessons/{slug}/review", {"data": {"notes": "n"}})[0], 200)
        self.assertEqual(json.loads(self.get(f"/api/lessons/{slug}/review")[1])["data"], {"notes": "n"})
        self.assertEqual(self.get("/api/lessons/page-000000000000/review")[0], 404)

    def test_an_app_page_stands_apart_from_the_list_and_keeps_its_record(self):
        page = self.home / "docs" / "area" / "stories.html"
        page.write_text(PLAIN_PAGE.replace('<html lang="en">', '<html lang="en" data-doc-id="stories">')
                        .replace("Plain report", "Stories &amp; more")
                        .replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + MARKER.replace("lesson", "app")))
        self.index.scan()
        url = "/documents/area/stories.html"
        listing = json.loads(self.get("/api/items")[1])
        self.assertNotIn(url, [i["url"] for i in listing["items"]])
        self.assertEqual([(a["url"], a["title"], a["icon"]) for a in listing["apps"]], [(url, "Stories & more", "")])
        page.write_text(page.read_text().replace('<meta charset="utf-8">', '<meta charset="utf-8">\n<meta name="tidemark-icon" content="Book-Open">'))
        self.index.scan()
        self.assertEqual([a["icon"] for a in json.loads(self.get("/api/items")[1])["apps"]], ["book-open"])
        self.assertNotIn(url, [p["url"] for p in self.pages()])
        self.assertEqual(self.get(url)[0], 200)
        self.assertEqual(self.index.permalink("stories"), [url])  # its permanent link /p/stories
        rid = reports.review_id("stories")
        self.assertEqual(self.post(f"/api/reviews/{rid}", {"data": {"answers": {"a": 1}}, "at": 0})[0], 200)
        self.assertEqual(json.loads(self.get(f"/api/reviews/{rid}")[1])["data"], {"answers": {"a": 1}})

    def test_an_app_page_with_the_report_script_can_be_sent_to_an_agent(self):
        page = self.home / "docs" / "area" / "board.html"
        page.write_text(REVIEW_PAGE.format(id="board").replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + MARKER.replace("lesson", "app")))
        self.index.scan()
        self.assertIn("AgentSend.page(", self.get("/documents/area/board.html")[1].decode())
        rid = reports.review_id("board")
        self.assertEqual(self.post(f"/api/items/{rid}/sent", {})[0], 200)
        self.assertEqual(library.get_item(rid)["status"], "sent")
        self.assertNotIn("board", [i["key"] for i in library.list_items()])

    def test_an_app_a_page_above_links_stays_an_app_with_its_record(self):
        folder = self.home / "docs" / "area" / "sub"
        folder.mkdir()
        (folder / "game.html").write_text(PLAIN_PAGE.replace('<html lang="en">', '<html lang="en" data-doc-id="game">')
                                          .replace('<meta charset="utf-8">', '<meta charset="utf-8">\n' + MARKER.replace("lesson", "app")))
        (self.home / "docs" / "area" / "links.html").write_text(PLAIN_PAGE.replace("Answer.", '<a href="sub/game.html">Game</a>'))
        self.index.scan()
        self.assertEqual([a["url"] for a in json.loads(self.get("/api/items")[1])["apps"]], ["/documents/area/sub/game.html"])
        self.assertEqual(self.get(f"/api/reviews/{reports.review_id('game')}")[0], 200)

    def test_inplace_revision_targets_the_page(self):
        slug = reports.inplace_slug(INPLACE_URL)
        job = jobs.create_revision(slug, "## Notes\nmore on parts")
        self.assertEqual((job["kind"], job["slug"], job["title"]), ("revise", slug, "How it works"))
        line = jobs._revise_line(job)
        self.assertIn(str(self.home / "docs" / "area" / "2026-03-04_how-it-works.html"), line)
        self.assertNotIn("lesson.json", jobs._revise_prompt(job))
        self.assertGreater(jobs._page_mtime(slug), 0)

    def test_cross_origin_mutation_refused(self):
        payload = json.dumps({"data": {}}).encode()
        status, _, _ = self.get(f"/api/lessons/{SLUG}/review", payload, {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)

    def test_app_theme(self):
        # default app theme plain: report.css's tokens, prefixed, with the Inter faces
        status, body, ctype = self.get("/api/theme.css")
        self.assertEqual(status, 200)
        self.assertTrue(ctype.startswith("text/css"))
        css = body.decode()
        self.assertIn("--pg-bg: #F4F1E8", css)
        self.assertIn(":root[data-theme=\"dark\"]", css)
        self.assertIn('font-family: "Report Inter"', css)
        self.assertNotIn("--bg:", css)  # nothing collides with the app's own tokens
        self.assertNotIn(".bn-bar", css)  # tokens only, not the page styles
        # tum: its own tokens after report.css's, Helvetica, no Inter faces
        self.assertIn("--pg-primary: #0065BD", app.app_theme_css(config.theme_css("tum"), "tum"))
        self.assertNotIn("@font-face", app.app_theme_css(config.theme_css("tum"), "tum"))

    # ---- review state of every served page (template/review-sync.js) ----
    def boot(self, url: str) -> dict | None:
        """The TutorSync.page() call the server put into a page's head, or None."""
        text = self.get(url)[1].decode()
        m = re.search(r"<script>TutorSync\.page\((.*?)\);</script>", text, re.S)
        if m is None:
            self.assertNotIn("review-sync.js", text)
            return None
        self.assertLess(text.index("/_template/review-sync.js"), text.index(m.group(0)))
        if "report.js" in text:
            self.assertLess(text.index(m.group(0)), text.index("report.js"))  # before report.js reads storage
        return json.loads(m.group(1).replace("<\\/", "</"))

    def write_page(self, rel: str, text: str) -> None:
        (self.home / "docs" / rel).write_text(text)
        self.index.scan()

    def test_review_boot_in_served_pages(self):
        b = self.boot("/documents/area/reports/page.html")  # no data-doc-id: keyed by its URL
        self.assertRegex(b["path"], r"^reviews/r[0-9a-f]{16}$")
        self.assertEqual((b["api"], b["state"], b.get("shared"), b.get("lesson")), ("/api/", {"updated": 0, "data": {}}, [], False))
        self.assertIsNone(self.boot("/documents/area/plain.html"))  # no report.js, no review layer
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="ided"))
        self.assertNotEqual(self.boot("/documents/area/ided.html")["path"], b["path"])

    def test_page_review_round_trip(self):
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="ided"))
        path = self.boot("/documents/area/ided.html")["path"]
        status, r = self.post(f"/api/{path}", {"data": {"notes": "ends </script> here", "junk": 1}})
        self.assertEqual(status, 200)
        self.assertGreater(r["updated"], 0)
        self.assertEqual(json.loads(self.get(f"/api/{path}")[1])["data"], {"notes": "ends </script> here"})
        b = self.boot("/documents/area/ided.html")
        self.assertEqual(b["state"]["data"], {"notes": "ends </script> here"})
        # the same page moved to another folder keeps its id, so its comments follow it
        (self.home / "docs" / "area" / "ided.html").rename(self.home / "docs" / "area" / "reports" / "ided.html")
        self.index.scan()
        self.assertEqual(self.boot("/documents/area/reports/ided.html")["state"]["data"], {"notes": "ends </script> here"})
        self.assertEqual(self.get("/api/reviews/r0000000000000000")[0], 404)
        self.assertEqual(self.post(f"/api/{path}", {"data": {}}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.post(f"/api/{path}", {"data": []})[0], 400)

    def test_review_post_from_an_older_base_is_refused(self):
        # a device that last synced before another device wrote must merge first (review-sync.js pulls on 409)
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="ided"))
        path = self.boot("/documents/area/ided.html")["path"]
        for url in (f"/api/{path}", f"/api/lessons/{SLUG}/review"):
            status, first = self.post(url, {"data": {"notes": "one"}})  # an old client sends no base: accepted
            self.assertEqual(status, 200, url)
            status, second = self.post(url, {"data": {"notes": "two"}, "at": first["updated"]})
            self.assertEqual(status, 200, url)
            status, r = self.post(url, {"data": {"notes": "stale"}, "at": first["updated"]})
            self.assertEqual((status, r.get("stale"), r.get("updated")), (409, True, second["updated"]), url)
            self.assertEqual(json.loads(self.get(url)[1])["data"], {"notes": "two"}, url)
            self.assertEqual(self.post(url, {"data": {"notes": "new"}, "at": 0})[0], 409, url)  # never synced, server has data
            self.assertEqual(self.post(url, {"data": {"notes": "x"}, "at": "soon"})[0], 400, url)

    def test_item_states_are_stored_with_the_review(self):
        # read and archived items (data-item-id, report.js) sync like the comments
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="ided"))
        path = self.boot("/documents/area/ided.html")["path"]
        items = {"a": {"s": "read", "at": 1}, "b": {"s": "archived", "at": 2}}
        self.assertEqual(self.post(f"/api/{path}", {"data": {"items": items}})[0], 200)
        self.assertEqual(json.loads(self.get(f"/api/{path}")[1])["data"], {"items": items})

    def items_cli(self, *argv: str) -> str:
        """tidemark items with the test's config; its stdout."""
        out = io.StringIO()
        with mock.patch.object(config, "load", return_value=dataclasses.replace(self.cfg, base_url=self.base)), \
                contextlib.redirect_stdout(out):
            cli.main(["items", *argv])
        return out.getvalue()

    def test_items_command_lists_a_pages_archived_ids(self):
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="ided"))
        page = str(self.home / "docs" / "area" / "ided.html")
        self.assertEqual(self.items_cli(page), "")  # nothing stored yet
        path = self.boot("/documents/area/ided.html")["path"]
        items = {"x1": {"s": "archived", "at": 1}, "x2": {"s": "read", "at": 2}, "x3": {"s": "archived", "at": 3}}
        self.post(f"/api/{path}", {"data": {"items": items}})
        self.assertEqual(self.items_cli(page), "x1\nx3\n")
        self.assertEqual(self.items_cli(page, "--state", "read"), "x2\n")
        self.assertEqual(json.loads(self.items_cli(page, "--json")), items)
        # with the server down, the record is read from the data folder on this machine
        with mock.patch.object(urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.items_cli(page), "x1\nx3\n")

    def test_shared_doc_id_not_synced(self):
        self.write_page("area/twin-a.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/reports/twin-b.html", REVIEW_PAGE.format(id="twin"))
        b = self.boot("/documents/area/twin-a.html")
        self.assertEqual((b["shared"], b["state"]), (["/documents/area/reports/twin-b.html"], None))
        self.assertEqual(self.post(f"/api/{b['path']}", {"data": {"notes": "n"}})[0], 409)
        self.assertEqual(self.get(f"/api/{b['path']}")[0], 409)

    def test_review_boot_in_lessons(self):
        self.write_page("area/2026-03-04_how-it-works.html", LESSON_PAGE.replace("</head>", '<script src="report.js"></script></head>'))
        slug = reports.inplace_slug(INPLACE_URL)
        self.post(f"/api/lessons/{slug}/review", {"data": {"notes": "n"}})
        b = self.boot(INPLACE_URL)
        self.assertEqual((b["path"], b["lesson"], b["state"]["data"]), (f"lessons/{slug}/review", True, {"notes": "n"}))
        # Send to agent names the lesson by its id in the one list
        send = json.loads(re.search(r"<script>AgentSend\.page\((.*?)\);</script>", self.get(INPLACE_URL)[1].decode()).group(1))
        items = json.loads(self.get("/api/items")[1])["items"]
        self.assertEqual(send["page"], next(i["id"] for i in items if i["url"] == INPLACE_URL))
        (self.cfg.lessons_dir / SLUG / "index.html").write_text(
            '<html data-doc-id="%s"><head><script src="../_assets/report.js"></script><title>A lesson</title></head><main></main></html>' % SLUG)
        for url in (f"/lessons/{SLUG}/", f"/lessons/{SLUG}/index.html", f"/documents/lessons/{SLUG}/index.html"):
            b = self.boot(url)
            self.assertEqual((b["path"], b["lesson"]), (f"lessons/{SLUG}/review", True), url)

    def test_page_status(self):
        self.write_page("area/twin-a.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/reports/twin-b.html", REVIEW_PAGE.format(id="twin"))
        page = self.home / "docs" / "area" / "reports" / "page.html"
        status, body, _ = self.get("/api/pages/status?url=" + quote("/documents/area/reports/page.html"))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"sha256": hashlib.sha256(page.read_bytes()).hexdigest(), "shared": []})
        self.assertEqual(json.loads(self.get("/api/pages/status?url=/documents/area/twin-a.html")[1])["shared"],
                         ["/documents/area/reports/twin-b.html"])
        self.assertEqual(self.get(f"/api/pages/status?url=/lessons/{SLUG}/")[0], 200)
        self.assertEqual(self.get("/api/pages/status?url=/documents/area/missing.html")[0], 404)
        self.assertEqual(self.get("/api/pages/status?url=/documents/area/reports/secret.png")[0], 404)

    def test_repo_sync_folder_served(self):
        """A repo's .sync folder under a root (a git repo in ~/Documents) is served and listed like the code root's
        mirrored sync folders; every other hidden folder, and a hidden folder inside .sync, stays private."""
        repo = self.home / "docs" / "area" / "repo"
        (repo / ".sync" / "figures").mkdir(parents=True)
        (repo / ".sync" / "check.html").write_text('<title>Sync check</title><img src="figures/f.png">')
        (repo / ".sync" / "figures" / "f.png").write_bytes(b"\x89PNG fake")
        for d in (".git", ".agents", ".stversions", ".sync/.cache", ".sync/node_modules"):
            (repo / d).mkdir(parents=True)
            (repo / d / "x.html").write_text('<title>Private</title><img src="f.png">')
            (repo / d / "f.png").write_bytes(b"\x89PNG fake")
        self.index.scan()
        self.assertEqual(self.get("/documents/area/repo/.sync/check.html")[0], 200)
        self.assertEqual(self.get("/documents/area/repo/.sync/figures/f.png")[0], 200)
        for d in (".git", ".agents", ".stversions", ".sync/.cache", ".sync/node_modules"):
            self.assertEqual(self.get(f"/documents/area/repo/{d}/x.html")[0], 404, d)
            self.assertEqual(self.get(f"/documents/area/repo/{d}/f.png")[0], 404, d)
            self.assertEqual(self.get("/api/pages/status?url=" + quote(f"/documents/area/repo/{d}/x.html"))[0], 404, d)
        self.assertEqual(self.get("/api/pages/status?url=" + quote("/documents/area/repo/.sync/check.html"))[0], 200)
        pages = {p["url"]: p for p in self.pages()}
        self.assertEqual(pages["/documents/area/repo/.sync/check.html"]["area"], "area/repo")
        self.assertFalse(any("Private" == p["title"] for p in pages.values()))
        self.assertFalse(reports.hidden(("area", "repo", ".sync", "check.html")))
        for parts in ((".git", "x.html"), (".agents", "x.html"), (".sync", ".cache", "x.html"), (".sync", "dist", "x.html"),
                      (".syncthing", "x.html"), ("x", ".sync.bak", "y.html")):
            self.assertTrue(reports.hidden(parts), parts)

    def test_linked_pages_below_a_page_are_part_of_it(self):
        """An HTML file a listed page links to, in a folder below that page's folder (any depth), is part of the
        page: served, but not listed. One nobody links to, or one linked from a page beside its folder, is listed."""
        sync = self.home / "docs" / "area" / "repo" / ".sync"
        (sync / "topic" / "designs" / "sub").mkdir(parents=True)
        (sync / "topic" / "page.html").write_text(
            '<title>Topic page</title><a href="designs/a.html">A</a> <a href="./designs/b.html#screen-2">B</a>'
            ' <iframe src="designs/sub/c.html"></iframe>')
        (sync / "topic" / "designs" / "a.html").write_text('<title>Design A</title><a href="../page.html">back</a>')
        (sync / "topic" / "designs" / "b.html").write_text("<title>Design B</title>")
        (sync / "topic" / "designs" / "sub" / "c.html").write_text("<title>Design C</title>")
        (sync / "topic" / "designs" / "orphan.html").write_text("<title>Orphan design</title>")
        # a sibling page linking into a folder that is not below its own: both stay listed
        (sync / "other").mkdir()
        (sync / "topic2").mkdir()
        (sync / "other" / "page2.html").write_text('<title>Other page</title><a href="../topic2/x.html">X</a>')
        (sync / "topic2" / "x.html").write_text("<title>Topic2 X</title>")
        self.index.scan()
        base = "/documents/area/repo/.sync/"
        listed = {p["url"] for p in self.pages()}
        items = self.items()
        for rel in ("topic/page.html", "topic/designs/orphan.html", "other/page2.html", "topic2/x.html"):
            self.assertIn(base + rel, listed, rel)
            self.assertIn(base + rel, items, rel)
        for rel in ("topic/designs/a.html", "topic/designs/b.html", "topic/designs/sub/c.html"):
            self.assertNotIn(base + rel, listed, rel)
            self.assertNotIn(base + rel, items, rel)
            self.assertEqual(self.get(base + rel)[0], 200, rel)

    def test_a_symlink_to_a_page_does_not_change_which_pages_are_part_of_it(self):
        """A page reached first through a symlink in a shallower folder still owns the pages it links below its own
        folder: links resolve from the page's own folder, whichever path the walk meets first."""
        docs = self.home / "docs"
        (docs / "area" / "deep" / "topic" / "designs").mkdir(parents=True)
        (docs / "area" / "deep" / "topic" / "page.html").write_text('<title>Deep page</title><a href="designs/m.html">M</a>')
        (docs / "area" / "deep" / "topic" / "designs" / "m.html").write_text("<title>Mockup M</title>")
        (docs / "area" / "alias.html").symlink_to("deep/topic/page.html")  # area/ is walked before area/deep/
        self.index.scan()
        listed = {p["url"] for p in self.pages()}
        self.assertIn("/documents/area/deep/topic/page.html", listed)
        self.assertNotIn("/documents/area/deep/topic/designs/m.html", listed)
        self.assertNotIn("/documents/area/deep/topic/designs/m.html", self.items())
        self.assertEqual(self.get("/documents/area/deep/topic/designs/m.html")[0], 200)

    def test_a_link_to_a_symlink_loop_is_skipped(self):
        """A page linking an HTML symlink that points at itself is listed; the loop does not break the scan."""
        topic = self.home / "docs" / "area" / "loopy"
        (topic / "parts").mkdir(parents=True)
        (topic / "parts" / "loop.html").symlink_to("loop.html")
        (topic / "page.html").write_text('<title>Loopy page</title><a href="parts/loop.html">loop</a>')
        self.index.scan()
        self.assertIn("/documents/area/loopy/page.html", {p["url"] for p in self.pages()})

    def test_a_page_part_of_another_keeps_its_permalink(self):
        """A page part of another, with its own data-doc-id, is not listed and has no review key of its own, but
        /p/<id> still opens it."""
        topic = self.home / "docs" / "area" / "permtopic"
        (topic / "designs").mkdir(parents=True)
        (topic / "page.html").write_text('<title>Owner</title><a href="designs/a.html">A</a>')
        (topic / "designs" / "a.html").write_text(REVIEW_PAGE.format(id="part-own-id"))
        self.index.scan()
        url = "/documents/area/permtopic/designs/a.html"
        self.assertNotIn(url, {p["url"] for p in self.pages()})
        self.assertNotIn(url, self.items())
        self.assertNotIn(reports.review_id("part-own-id"), self.index.reviews)
        self.assertNotIn("part-own-id", self.index.keys)
        self.assertEqual(self.landing("/p/part-own-id"), url)

    def test_a_link_inside_an_html_comment_does_not_make_a_page_part_of_another(self):
        topic = self.home / "docs" / "area" / "commented"
        (topic / "designs").mkdir(parents=True)
        (topic / "page.html").write_text('<title>Commented</title><!-- <a href="designs/a.html">A</a> -->'
                                         '<!--\n<iframe src="designs/b.html"></iframe>\n-->')
        (topic / "designs" / "a.html").write_text("<title>Design A</title>")
        (topic / "designs" / "b.html").write_text("<title>Design B</title>")
        self.index.scan()
        listed = {p["url"] for p in self.pages()}
        for rel in ("designs/a.html", "designs/b.html"):
            self.assertIn("/documents/area/commented/" + rel, listed, rel)

    # ---- symlinks: what is served is decided by the file a link resolves to ----
    def refused(self, url: str) -> None:
        self.assertEqual(self.get(url)[0], 404, url)
        self.assertEqual(self.get("/api/pages/status?url=" + quote(url))[0], 404, url)

    def listed_titles(self) -> list[str]:
        return [p["title"] for p in self.pages()]

    def test_file_symlink_into_hidden_folder_refused(self):
        docs = self.home / "docs"
        (docs / ".git").mkdir()
        (docs / ".git" / "config").write_text("[remote] token = secret")
        (docs / ".hidden" / "f.png").write_bytes(b"\x89PNG hidden")
        (docs / "area" / "cfg.html").symlink_to("../.git/config")
        (docs / "area" / "link.html").symlink_to("../.hidden/x.html")
        (docs / "area" / "leak.png").symlink_to("../.hidden/f.png")
        (docs / "area" / "uses-leak.html").write_text('<title>Uses leak</title><img src="leak.png">')
        self.index.scan()
        self.refused("/documents/area/cfg.html")
        self.refused("/documents/area/link.html")
        self.assertEqual(self.get("/documents/area/leak.png")[0], 404)
        self.assertEqual(self.get("/documents/area/uses-leak.html")[0], 200)  # the page itself is fine
        self.assertNotIn("Hidden", self.listed_titles())
        self.assertFalse(any(".git" in p["url"] or ".hidden" in p["url"] for p in self.pages()))

    def test_directory_symlink_into_hidden_folder_refused(self):
        docs = self.home / "docs"
        (docs / ".hidden" / "f.png").write_bytes(b"\x89PNG hidden")
        (docs / "area" / "g").symlink_to("../.hidden", target_is_directory=True)
        (docs / "area" / "via-dir.html").write_text('<title>Via dir</title><img src="g/f.png"><a href="g/x.html">x</a>')
        self.index.scan()
        self.assertEqual(self.get("/documents/area/g/f.png")[0], 404)
        self.refused("/documents/area/g/x.html")
        self.assertNotIn("Hidden", self.listed_titles())

    def test_symlink_out_of_every_root_refused(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "secret.html").write_text("<title>Outside</title>")
        (outside / "secret.png").write_bytes(b"\x89PNG outside")
        docs = self.home / "docs"
        (docs / "area" / "out.html").symlink_to(outside / "secret.html")
        (docs / "area" / "out.png").symlink_to(outside / "secret.png")
        (docs / "area" / "ext").symlink_to(outside, target_is_directory=True)
        (docs / "area" / "uses-out.html").write_text('<title>Uses out</title><img src="out.png"><img src="ext/secret.png">')
        self.index.scan()
        self.refused("/documents/area/out.html")
        self.refused("/documents/area/ext/secret.html")
        self.assertEqual(self.get("/documents/area/out.png")[0], 404)
        self.assertEqual(self.get("/documents/area/ext/secret.png")[0], 404)
        self.assertNotIn("Outside", self.listed_titles())

    def test_symlink_to_servable_page_served(self):
        """A link whose target is itself servable keeps working, and the target is listed once, so its comments sync."""
        docs = self.home / "docs"
        self.write_page("area/reports/ided.html", REVIEW_PAGE.format(id="linked"))
        (docs / "area" / "alias.html").symlink_to("reports/ided.html")
        (docs / "area" / "rep").symlink_to("reports", target_is_directory=True)
        self.index.scan()
        for url in ("/documents/area/alias.html", "/documents/area/rep/ided.html", "/documents/area/reports/ided.html"):
            status, body, _ = self.get(url)
            self.assertEqual(status, 200, url)
            self.assertIn("<title>Reviewed</title>", body.decode())
            self.assertEqual(self.get("/api/pages/status?url=" + quote(url))[0], 200, url)
        self.assertEqual(self.get("/documents/area/rep/figures/chart.png")[0], 200)
        urls = [p["url"] for p in self.pages()]
        self.assertEqual(urls.count("/documents/area/reports/ided.html"), 1)
        path = self.boot("/documents/area/alias.html")["path"]
        self.assertEqual(self.get(f"/api/{path}")[0], 200)  # not 409: the link is not a second page with the id

    # ---- one list: every page with one status and general tags (GET/PATCH /api/items) ----
    def items(self) -> dict[str, dict]:
        status, body, _ = self.get("/api/items")
        self.assertEqual(status, 200)
        return {i["url"]: i for i in json.loads(body)["items"]}

    def patch(self, rid: str, body: dict, headers: dict | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(f"{self.base}/api/items/{rid}", method="PATCH", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def stored(self) -> dict:
        return json.loads((self.cfg.lessons_dir / "_data" / "items.json").read_text())

    def vault(self, notes: dict[str, str]) -> Path:
        """A vault with these 01-projects notes (name -> frontmatter), configured for the library."""
        vault = self.home / "vault"
        (vault / "01-projects").mkdir(parents=True)
        for name, fm in notes.items():
            (vault / "01-projects" / f"{name}.md").write_text(f"---\n{fm}\n---\nA project.\n")
        library.configure(self.cfg.lessons_dir, vault, self.cfg.data_dir)
        return vault

    def test_items_link_to_the_project_whose_folders_hold_them(self):
        # a repo whose .sync is a symlink into the synced code root, as on the real machines
        repo = self.home / "repos" / "proj"
        repo.mkdir(parents=True)
        (repo / ".sync").symlink_to(self.home / "code-sync" / "org" / "repo" / "sync")
        vault = self.vault({
            "Proj": "status: active\nrepo: ~/repos/proj",
            "Wide": "status: active\npages:\n  - ~/docs/area",
            "Reports": "status: active\npages: ~/docs/area/reports",
            "Old": "status: done\npages: ~/docs",
        })
        # `tidemark lesson new` guesses the project from the cwd by the same folders
        cfg = dataclasses.replace(self.cfg, vault=vault)
        self.assertEqual(lessons.guess_project(cfg, self.home / "docs" / "area" / "reports"), "Reports")
        self.assertEqual(lessons.guess_project(cfg, self.home / "code-sync" / "org" / "repo" / "sync"), "Proj")
        self.assertIsNone(lessons.guess_project(cfg, self.home / "docs"))
        items = self.items()
        self.assertEqual(items["/code/org/repo/sync/plan.html"]["projects"], ["Proj"])  # through the repo's .sync
        self.assertEqual(items["/documents/area/plain.html"]["projects"], ["Wide"])
        self.assertEqual(items["/documents/area/reports/page.html"]["projects"], ["Reports"])  # the deepest folder
        self.assertEqual(items[f"/lessons/{SLUG}/"]["projects"], [])  # no open note holds docs/lessons
        projects = {p["id"]: p for p in json.loads(self.get("/api/projects")[1])["projects"]}
        self.assertEqual(projects["Proj"]["folders"], ["~/repos/proj"])
        self.assertEqual(projects["Reports"]["folders"], ["~/docs/area/reports"])
        # links set by hand win over the folder: unlinking keeps the page out, linking adds to it
        plan = items["/code/org/repo/sync/plan.html"]
        self.assertEqual(self.patch(plan["id"], {"projects": []})[0], 200)
        self.assertEqual(self.items()["/code/org/repo/sync/plan.html"]["projects"], [])
        plain = items["/documents/area/plain.html"]
        self.assertEqual(self.patch(plain["id"], {"projects": ["Wide", "Proj"]})[0], 200)
        self.assertEqual(self.items()["/documents/area/plain.html"]["projects"], ["Wide", "Proj"])
        self.assertEqual(json.loads(self.get("/api/items?project=Reports")[1])["items"][0]["url"],
                         "/documents/area/reports/page.html")

    def test_items_list_reports_and_tutor_lessons(self):
        items = self.items()
        tutor = items[f"/lessons/{SLUG}/"]
        self.assertEqual((tutor["origin"], tutor["slug"], tutor["title"], tutor["status"], tutor["tags"], tutor["key"]),
                         ("tutor", SLUG, "A lesson", "open", ["lesson"], f"tutor:{SLUG}"))
        self.assertEqual(tutor["id"], reports.review_id(f"tutor:{SLUG}"))
        marked = items[INPLACE_URL]
        self.assertEqual((marked["origin"], marked["tags"], marked["key"], marked["slug"], marked["status"]),
                         ("report", ["lesson"], "2026-03-04_how-it-works", reports.inplace_slug(INPLACE_URL), "open"))
        plain = items["/documents/area/plain.html"]
        self.assertEqual((plain["origin"], plain["tags"], plain["status"], plain["slug"], plain["root"], plain["area"]),
                         ("report", [], "open", None, "documents", "area"))
        for field in ("id", "key", "url", "title", "path", "mtime", "root", "area", "status", "tags", "projects",
                      "topic", "summary", "sessions", "origin", "created", "changed"):
            self.assertIn(field, plain, field)
        self.assertIn("/code/org/repo/sync/plan.html", items)
        changed = [i["changed"] for i in json.loads(self.get("/api/items")[1])["items"]]
        self.assertEqual(changed, sorted(changed, reverse=True))  # newest change first

    def test_old_list_routes_removed(self):
        self.assertEqual(self.get("/api/lessons")[0], 404)
        self.assertEqual(self.get("/api/pages")[0], 404)
        body = json.dumps({"url": "/documents/area/plain.html", "kind": "lesson"}).encode()
        self.assertEqual(self.get("/api/pages/kind", body, {"Content-Type": "application/json"})[0], 404)
        self.assertEqual(self.get(f"/api/lessons/{SLUG}/opened", b"{}", {"Content-Type": "application/json"})[0], 404)
        self.assertNotIn("lesson", reports.page_kind((self.home / "docs" / "area" / "plain.html").read_text()))

    def test_lesson_json_read_as_a_fallback_and_pages_json_not_read(self):
        data = self.cfg.lessons_dir / "_data"
        data.mkdir(parents=True, exist_ok=True)
        old = {INPLACE_URL: {"status": "understood", "tags": ["Lesson", "Deep  Dive"], "title": "Own"},
               "/documents/area/plain.html": {"status": "archived", "tags": ["old"]}}
        raw = json.dumps(old, indent=2).encode()
        (data / "pages.json").write_bytes(raw)
        lesson_raw = json.dumps({"title": "A lesson", "status": "learning", "tags": ["sql"], "projects": []})
        (self.cfg.lessons_dir / SLUG / "lesson.json").write_text(lesson_raw)
        items = self.items()
        # a page now at a URL pages.json lists does not inherit that entry: only tidemark migrate-items reads it
        self.assertEqual((items[INPLACE_URL]["status"], items[INPLACE_URL]["title"], items[INPLACE_URL]["tags"]),
                         ("open", "How it works", ["lesson"]))
        self.assertEqual((items["/documents/area/plain.html"]["status"], items["/documents/area/plain.html"]["tags"]),
                         ("open", []))
        self.assertEqual((items[f"/lessons/{SLUG}/"]["status"], items[f"/lessons/{SLUG}/"]["tags"]), ("open", ["sql", "lesson"]))
        self.assertFalse((data / "items.json").exists())  # reading writes nothing
        # a PATCH stores only what it sets; a tutor lesson's other fields still come from lesson.json
        status, r = self.patch(items[f"/lessons/{SLUG}/"]["id"], {"status": "archived"})
        self.assertEqual((status, r["status"], r["tags"]), (200, "archived", ["sql", "lesson"]))
        self.assertEqual(set(self.stored()), {f"tutor:{SLUG}"})
        self.assertEqual((data / "pages.json").read_bytes(), raw)
        self.assertEqual((self.cfg.lessons_dir / SLUG / "lesson.json").read_text(), lesson_raw)

    def migrate(self) -> str:
        """tidemark migrate-items with the test's config; its stdout."""
        out = io.StringIO()
        with mock.patch.object(config, "load", return_value=self.cfg), contextlib.redirect_stdout(out):
            cli.main(["migrate-items"])
        return out.getvalue()

    def test_migrate_items_moves_pages_json_into_items_json_once(self):
        data = self.cfg.lessons_dir / "_data"
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="kept"))
        self.write_page("area/twin-a.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/reports/twin-b.html", REVIEW_PAGE.format(id="twin"))
        rid = self.items()["/documents/area/ided.html"]["id"]
        self.assertEqual(self.patch(rid, {"status": "archived"})[0], 200)  # items.json already has a status
        old = {INPLACE_URL: {"status": "understood", "tags": ["Lesson", "Deep  Dive"], "title": "Own"},
               "/documents/area/plain.html": {"status": "learning", "tags": ["old"]},
               "/documents/area/ided.html": {"status": "understood", "tags": ["t"]},
               "/documents/area/gone.html": {"status": "understood"},
               "/documents/area/twin-a.html": {"status": "understood"}}
        raw = json.dumps(old, indent=2).encode()
        (data / "pages.json").write_bytes(raw)
        out = self.migrate()
        self.assertIn("/documents/area/gone.html", out)  # no page there now: reported and dropped
        self.assertFalse((data / "pages.json").exists())
        self.assertEqual((data / "pages.json.migrated").read_bytes(), raw)
        stored = self.stored()
        self.assertEqual({k: v for k, v in stored["2026-03-04_how-it-works"].items()},
                         {"status": "done", "tags": ["deep dive"], "title": "Own"})  # keyed by its data-doc-id
        self.assertEqual(stored["/documents/area/plain.html"], {"status": "open", "tags": ["old"]})
        self.assertEqual((stored["kept"]["status"], stored["kept"]["tags"]), ("archived", ["t"]))  # never overwritten
        self.assertNotIn("/documents/area/gone.html", stored)
        self.assertNotIn("twin", stored)  # a shared data-doc-id would stand for both pages: dropped and reported
        self.assertIn("/documents/area/twin-a.html", out)
        items = self.items()
        self.assertEqual((items[INPLACE_URL]["status"], items[INPLACE_URL]["title"], sorted(items[INPLACE_URL]["tags"])),
                         ("done", "Own", ["deep dive", "lesson"]))
        # the migrated fields follow a page that keeps its data-doc-id through a move
        (self.home / "docs" / "area" / "ided.html").rename(self.home / "docs" / "area" / "reports" / "ided.html")
        self.index.scan()
        moved = self.items()["/documents/area/reports/ided.html"]
        self.assertEqual((moved["id"], moved["status"], moved["tags"]), (rid, "archived", ["t"]))
        # a second run finds nothing to do and changes nothing
        out = self.migrate()
        self.assertIn("nothing to migrate", out)
        self.assertEqual(self.stored(), stored)
        self.assertEqual((data / "pages.json.migrated").read_bytes(), raw)

    def test_start_writes_no_items_json(self):
        data = self.cfg.lessons_dir / "_data"
        data.mkdir(parents=True, exist_ok=True)
        (data / "pages.json").write_text(json.dumps({"/documents/area/plain.html": {"status": "done"}}))
        srv, _ = app.build(self.cfg, "127.0.0.1", 0)
        srv.server_close()
        self.items()
        self.assertFalse((data / "items.json").exists())
        self.assertTrue((data / "pages.json").exists())  # nothing migrates it at start

    def tutor_item(self) -> dict:
        return self.items()[f"/lessons/{SLUG}/"]

    def write_lesson_json(self, meta: dict, ahead: float = 5) -> None:
        """lesson.json as the tutor skill writes it, its mtime `ahead` seconds from now."""
        path = self.cfg.lessons_dir / SLUG / "lesson.json"
        path.write_text(json.dumps(meta))
        t = time.time() + ahead
        os.utime(path, (t, t))

    def test_tutor_edit_of_lesson_json_after_start_wins(self):
        self.write_lesson_json({"title": "A lesson", "status": "learning", "tags": ["sql"]}, ahead=-100)
        self.assertEqual(self.tutor_item()["status"], "open")
        self.write_lesson_json({"title": "Renamed", "status": "understood", "tags": ["sql"], "summary": "S"})
        item = self.tutor_item()
        self.assertEqual((item["status"], item["title"], item["summary"]), ("done", "Renamed", "S"))

    def test_lesson_json_newer_than_a_patch_wins_for_the_fields_it_changed(self):
        self.write_lesson_json({"title": "A lesson", "status": "learning", "tags": ["sql"]}, ahead=-100)
        status, r = self.patch(self.tutor_item()["id"], {"status": "archived", "tags": ["mine"]})
        self.assertEqual((status, r["status"], r["tags"]), (200, "archived", ["mine", "lesson"]))
        self.write_lesson_json({"title": "A lesson", "status": "understood", "tags": ["sql"]})  # the tutor: understood
        item = self.tutor_item()
        self.assertEqual((item["status"], item["tags"]), ("done", ["mine", "lesson"]))  # its unchanged tags do not undo the PATCH
        status, r = self.patch(item["id"], {"status": "open"})
        self.assertEqual((status, r["status"]), (200, "open"))  # a later PATCH wins again

    def backdate_store(self, key: str, ago: float) -> None:
        """Move the stored entry's `updated` stamp `ago` seconds into the past, as if that change were older."""
        path = self.cfg.lessons_dir / "_data" / "items.json"
        items = json.loads(path.read_text())
        items[key]["updated"] = time.time() - ago
        path.write_text(json.dumps(items))

    def test_a_later_patch_or_send_keeps_what_lesson_json_won(self):
        key = f"tutor:{SLUG}"
        self.write_lesson_json({"title": "A lesson", "status": "learning", "tags": ["sql"]}, ahead=-1000)
        self.assertEqual(self.patch(self.tutor_item()["id"], {"status": "archived", "tags": ["mine"]})[0], 200)
        self.backdate_store(key, 500)
        self.write_lesson_json({"title": "A lesson", "status": "done", "tags": ["sql"]}, ahead=-400)  # the tutor: done
        item = self.tutor_item()
        self.assertEqual((item["status"], item["tags"]), ("done", ["mine", "lesson"]))
        status, r = self.patch(item["id"], {"tags": ["mine", "two"]})  # Sylvain edits only the tags
        self.assertEqual((status, r["status"], r["tags"]), (200, "done", ["mine", "two", "lesson"]))
        self.assertEqual(self.tutor_item()["status"], "done")
        self.backdate_store(key, 300)
        self.write_lesson_json({"title": "A lesson", "status": "done", "tags": ["sql", "joins"]}, ahead=-200)
        self.assertEqual(self.tutor_item()["tags"], ["sql", "joins", "lesson"])  # the tutor's new tags win
        library.mark_sent(key)
        item = self.tutor_item()
        self.assertEqual((item["status"], item["tags"]), ("sent", ["sql", "joins", "lesson"]))  # the send keeps them
        self.backdate_store(key, 100)
        self.write_lesson_json({"title": "A lesson", "status": "done", "tags": ["sql", "joins"]}, ahead=-50)
        self.assertEqual(self.tutor_item()["status"], "sent")  # lesson.json rewritten unchanged undoes nothing

    def test_copy_of_a_tutor_lesson_under_a_root_is_its_own_page(self):
        lesson = self.cfg.lessons_dir / SLUG / "index.html"
        lesson.write_text(LESSON_PAGE.replace("2026-03-04_how-it-works", SLUG))  # data-doc-id = the slug, as lessons.py stamps it
        copy = self.home / "docs" / "area" / "copy.html"
        self.write_page("area/copy.html", lesson.read_text())
        before = copy.read_text()
        items = self.items()
        tutor, twin = items[f"/lessons/{SLUG}/"], items["/documents/area/copy.html"]
        self.assertNotEqual(tutor["id"], twin["id"])
        self.assertEqual(twin["shared"], [])
        status, r = self.patch(tutor["id"], {"status": "done", "tags": ["x"]})
        self.assertEqual((status, r["origin"], r["status"]), (200, "tutor", "done"))
        self.assertEqual(copy.read_text(), before)  # the copy keeps its marker
        items = self.items()
        self.assertEqual((items["/documents/area/copy.html"]["status"], items["/documents/area/copy.html"]["tags"]),
                         ("open", ["lesson"]))
        # the tutor lesson's review sync is keyed by its slug, untouched by the copy
        self.assertEqual(self.post(f"/api/lessons/{SLUG}/review", {"data": {"notes": "n"}})[0], 200)
        self.assertEqual(json.loads(self.get(f"/api/lessons/{SLUG}/review")[1])["data"], {"notes": "n"})

    def test_status_and_tags_survive_a_move(self):
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="moving"))
        item = self.items()["/documents/area/ided.html"]
        status, r = self.patch(item["id"], {"status": "done", "tags": ["Budget", " Q4  plan ", "budget", ""]})
        self.assertEqual(status, 200, r)
        self.assertEqual((r["status"], r["tags"]), ("done", ["budget", "q4 plan"]))
        (self.home / "docs" / "area" / "ided.html").rename(self.home / "docs" / "area" / "reports" / "ided.html")
        self.index.scan()
        moved = self.items()["/documents/area/reports/ided.html"]
        self.assertEqual((moved["id"], moved["status"], moved["tags"]), (item["id"], "done", ["budget", "q4 plan"]))
        self.assertEqual(self.stored()["moving"]["status"], "done")

    # ---- permanent links: /p/<data-doc-id> ----
    def raw(self, path: str, method: str = "GET") -> tuple[int, dict, bytes]:
        """One request sent as written (no redirect followed, no path normalised): status, headers, body."""
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        try:
            conn.request(method, path)
            r = conn.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
        finally:
            conn.close()

    def landing(self, path: str) -> str:
        """Which page a 302 from path opens, as a server path with its query: the page the app's reader shows
        (/#/r/<encoded path>), or the page itself."""
        status, headers, _ = self.raw(path)
        self.assertEqual(status, 302, path)
        full = urljoin(self.base + path, headers["location"])
        self.assertTrue(full.startswith(self.base + "/"), full)
        if full.startswith(self.base + "/#/r/"):
            return "/" + unquote(full[len(self.base + "/#/r/"):])
        return full[len(self.base):]

    def test_permalink_redirects_to_the_page_uncached(self):
        self.write_page("area/perm.html", REVIEW_PAGE.format(id="perm-one"))
        for method in ("GET", "HEAD"):
            status, headers, _ = self.raw("/p/perm-one", method)
            self.assertEqual(status, 302, method)
            self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(self.landing("/p/perm-one"), "/documents/area/perm.html")
        # relative, so it also works behind a path prefix
        self.assertFalse(self.raw("/p/perm-one")[1]["location"].startswith(("/", "http")))
        self.assertEqual(self.get("/p/perm-one")[0], 200)  # followed, the app

    def test_permalink_opens_the_page_in_the_app(self):
        # the app's reader frames the page under its own bar (All pages, status), as a link from the list does;
        # the hash is the app's pageHash: the server path without its slash, encoded once more
        self.write_page("area/perm.html", REVIEW_PAGE.format(id="perm-app"))
        self.assertEqual(self.raw("/p/perm-app")[1]["location"], "../#/r/documents%2Farea%2Fperm.html")
        self.write_page("area/my page.html", REVIEW_PAGE.format(id="perm-space"))
        self.assertEqual(self.raw("/p/perm-space")[1]["location"], "../#/r/documents%2Farea%2Fmy%2520page.html")
        self.assertEqual(self.raw(f"/p/{SLUG}")[1]["location"], f"../#/r/lessons%2F{SLUG}%2F")
        # a query (?round=N, ?theme=) still goes to the page itself, which reads it
        self.assertEqual(self.raw("/p/perm-app?round=2")[1]["location"], "../documents/area/perm.html?round=2")

    def test_permalink_keeps_the_query_string(self):
        self.write_page("area/perm.html", REVIEW_PAGE.format(id="perm-q"))
        self.assertEqual(self.landing("/p/perm-q?round=2&x=a%20b"), "/documents/area/perm.html?round=2&x=a%20b")

    def test_permalink_follows_a_move_without_waiting_for_a_rescan(self):
        self.write_page("area/perm.html", REVIEW_PAGE.format(id="perm-move"))
        self.assertEqual(self.landing("/p/perm-move"), "/documents/area/perm.html")
        (self.home / "docs" / "area" / "perm.html").rename(self.home / "docs" / "area" / "reports" / "moved.html")
        self.index.last_miss_scan = time.time()  # a rescan for some other miss just ran
        self.assertEqual(self.landing("/p/perm-move"), "/documents/area/reports/moved.html")
        # into another root
        (self.home / "docs" / "area" / "reports" / "moved.html").rename(self.home / "code-sync" / "org" / "far.html")
        self.assertEqual(self.landing("/p/perm-move"), "/code/org/far.html")

    def test_permalink_sees_a_page_just_written(self):
        (self.home / "docs" / "area" / "fresh.html").write_text(REVIEW_PAGE.format(id="perm-new"))  # no scan
        self.assertEqual(self.landing("/p/perm-new"), "/documents/area/fresh.html")

    def test_permalink_sees_a_page_written_just_after_another_miss(self):
        self.assertEqual(self.raw("/p/nobody-here")[0], 404)
        self.index.last_miss_scan = time.time()  # that miss spent the rescan budget
        (self.home / "docs" / "area" / "fresh2.html").write_text(REVIEW_PAGE.format(id="perm-new2"))
        self.assertEqual(self.landing("/p/perm-new2"), "/documents/area/fresh2.html")

    def test_permalink_never_sends_to_the_page_now_at_the_old_path(self):
        self.write_page("area/alpha.html", REVIEW_PAGE.format(id="perm-alpha"))
        self.assertEqual(self.landing("/p/perm-alpha"), "/documents/area/alpha.html")
        area = self.home / "docs" / "area"
        (area / "alpha.html").rename(area / "beta.html")
        (area / "alpha.html").write_text(REVIEW_PAGE.format(id="perm-other"))  # another page takes the old path
        self.index.last_miss_scan = time.time()
        self.assertEqual(self.landing("/p/perm-alpha"), "/documents/area/beta.html")
        self.assertEqual(self.landing("/p/perm-other"), "/documents/area/alpha.html")

    def test_permalink_sees_a_duplicate_written_after_the_scan(self):
        self.write_page("area/first.html", REVIEW_PAGE.format(id="perm-dup"))
        self.assertEqual(self.landing("/p/perm-dup"), "/documents/area/first.html")
        (self.home / "docs" / "area" / "reports" / "second.html").write_text(REVIEW_PAGE.format(id="perm-dup"))
        self.index.last_miss_scan = time.time()
        status, headers, body = self.raw("/p/perm-dup")
        self.assertEqual(status, 409)
        self.assertIn("/documents/area/reports/second.html", body.decode())

    def test_permalink_sees_an_id_changed_in_place(self):
        self.write_page("area/edit.html", REVIEW_PAGE.format(id="perm-before"))
        self.assertEqual(self.landing("/p/perm-before"), "/documents/area/edit.html")
        (self.home / "docs" / "area" / "edit.html").write_text(REVIEW_PAGE.format(id="perm-after"))
        self.index.last_miss_scan = time.time()
        self.assertEqual(self.raw("/p/perm-before")[0], 404)
        self.assertEqual(self.landing("/p/perm-after"), "/documents/area/edit.html")

    def test_permalink_scans_only_when_something_changed(self):
        self.write_page("area/still.html", REVIEW_PAGE.format(id="perm-still"))
        time.sleep(0.1)  # past the window in which a write during the scan could keep the scan's timestamps
        self.index.scan()
        with mock.patch.object(self.index, "scan", wraps=self.index.scan) as scan:
            self.assertEqual(self.landing("/p/perm-still"), "/documents/area/still.html")
            self.assertEqual(self.raw("/p/nobody-at-all")[0], 404)
            self.assertEqual(scan.call_count, 0)

    def test_permalink_of_a_shared_id_names_both_pages(self):
        self.write_page("area/twin-a.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/reports/twin-b.html", REVIEW_PAGE.format(id="twin"))
        status, headers, body = self.raw("/p/twin")
        self.assertEqual(status, 409)
        self.assertNotIn("location", headers)
        self.assertIn("/documents/area/twin-a.html", body.decode())
        self.assertIn("/documents/area/reports/twin-b.html", body.decode())

    def test_permalink_unknown_id(self):
        status, headers, body = self.raw("/p/no-such-page")
        self.assertEqual(status, 404)
        self.assertNotIn("location", headers)
        self.assertIn("no-such-page", body.decode())
        self.assertIn("text/html", headers["content-type"])

    def test_permalink_ignores_pages_without_their_own_id(self):
        self.write_page("area/skeleton.html", REVIEW_PAGE.format(id="report-slug"))
        self.assertEqual(self.raw("/p/report-slug")[0], 404)
        # a page without data-doc-id is keyed by its URL, which is no page id
        self.assertEqual(self.raw("/p/" + quote("/documents/area/plain.html", safe=""))[0], 404)

    def test_permalink_refuses_encoded_and_traversal_ids(self):
        self.write_page("area/perm.html", REVIEW_PAGE.format(id="perm-safe"))
        for path in ("/p/..%2F_data", "/p/..%2f_data", "/p/%2e%2e", "/p/../lessons/_data", "/p/..", "/p/.hidden",
                     "/p/perm%2Dsafe", "/p/perm-safe/", "/p/perm-safe/x", "/p/", "/p", "/p/a%20b", "/p%2Fperm-safe"):
            status, headers, body = self.raw(path)
            self.assertIn(status, (400, 404), path)
            self.assertNotIn("location", headers, path)
            self.assertNotIn(b"items", body, path)

    def test_permalink_of_lessons(self):
        # a page with the lesson tag under a root, by its data-doc-id
        self.assertEqual(self.landing("/p/2026-03-04_how-it-works"), INPLACE_URL)
        # a tutor lesson, by its slug
        self.assertEqual(self.landing(f"/p/{SLUG}"), f"/lessons/{SLUG}/")

    def url_cli(self, *argv: str) -> tuple[str, str]:
        """tidemark url with the test's config pointed at this server; its stdout and stderr."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(config, "load", return_value=dataclasses.replace(self.cfg, base_url=self.base)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(["url", *argv])
        return out.getvalue(), err.getvalue()

    def test_url_prints_the_permanent_link_that_survives_a_move(self):
        self.write_page("area/perm.html", REVIEW_PAGE.format(id="perm-cli"))
        page = self.home / "docs" / "area" / "perm.html"
        self.assertEqual(self.url_cli(str(page))[0], f"{self.base}/p/perm-cli\n")
        self.assertEqual(self.url_cli("--direct", str(page))[0], f"{self.base}/documents/area/perm.html\n")
        moved = self.home / "docs" / "area" / "reports" / "perm.html"
        page.rename(moved)
        self.assertEqual(self.url_cli(str(moved))[0], f"{self.base}/p/perm-cli\n")
        self.assertEqual(self.landing("/p/perm-cli"), "/documents/area/reports/perm.html")

    def test_url_falls_back_to_the_path_link(self):
        plain = self.home / "docs" / "area" / "plain.html"  # no data-doc-id
        self.assertEqual(self.url_cli(str(plain)), (f"{self.base}/documents/area/plain.html\n", ""))
        self.write_page("area/twin-a.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/reports/twin-b.html", REVIEW_PAGE.format(id="twin"))
        out, err = self.url_cli(str(self.home / "docs" / "area" / "twin-a.html"))
        self.assertEqual(out, f"{self.base}/documents/area/twin-a.html\n")
        self.assertIn("/documents/area/reports/twin-b.html", err)

    def test_sent_goes_back_to_open_when_the_page_changes(self):
        self.write_page("area/ided.html", REVIEW_PAGE.format(id="sent-one"))
        self.write_page("area/other-ided.html", REVIEW_PAGE.format(id="sent-two"))
        page = self.home / "docs" / "area" / "ided.html"
        library.mark_sent("sent-one", at=page.stat().st_mtime - 100)  # the agent rewrote the page after the send
        library.mark_sent("sent-two")
        items = self.items()
        self.assertEqual(items["/documents/area/ided.html"]["status"], "open")
        self.assertEqual(items["/documents/area/other-ided.html"]["status"], "sent")
        self.assertEqual(self.stored()["sent-one"]["status"], "sent")  # worked out on reading, not written
        self.assertEqual(self.stored()["sent-two"]["status"], "sent")
        rid = items["/documents/area/ided.html"]["id"]
        self.assertEqual(self.patch(rid, {"tags": ["x"]})[1]["status"], "open")

    def test_an_export_marks_the_page_sent_until_the_page_changes(self):
        self.write_page("area/exported.html", REVIEW_PAGE.format(id="exported"))
        page = self.home / "docs" / "area" / "exported.html"
        old = time.time() - 3600
        os.utime(page, (old, old))  # written an hour ago, exported now
        rid = self.items()["/documents/area/exported.html"]["id"]
        self.assertEqual(self.patch(rid, {"status": "done"})[0], 200)
        before = time.time()
        status, r = self.post(f"/api/items/{rid}/sent", {})
        self.assertEqual((status, r["status"], r["url"]), (200, "sent", "/documents/area/exported.html"), r)
        self.assertGreaterEqual(r["sent_at"], before)
        self.assertEqual(self.items()["/documents/area/exported.html"]["status"], "sent")
        self.assertEqual(self.stored()["exported"]["status"], "sent")
        page.write_text(REVIEW_PAGE.format(id="exported").replace("Text.", "Revised."))  # the agent answers
        self.assertEqual(self.items()["/documents/area/exported.html"]["status"], "open")

    def test_marking_sent_refuses_an_unknown_shared_or_foreign_page(self):
        self.write_page("area/twin-a.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/reports/twin-b.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/mine.html", REVIEW_PAGE.format(id="mine"))
        items = self.items()
        self.assertEqual(self.post("/api/items/nosuchpage/sent", {})[0], 404)
        self.assertEqual(self.post(f"/api/items/{items['/documents/area/twin-a.html']['id']}/sent", {})[0], 409)
        rid = items["/documents/area/mine.html"]["id"]
        self.assertEqual(self.post(f"/api/items/{rid}/sent", {}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.items()["/documents/area/mine.html"]["status"], "open")
        self.assertNotIn("twin", self.stored() if (self.cfg.lessons_dir / "_data" / "items.json").exists() else {})

    def test_lesson_tag_toggles_the_marker(self):
        page = self.home / "docs" / "area" / "plain.html"
        mtime = page.stat().st_mtime_ns
        item = self.items()["/documents/area/plain.html"]
        status, r = self.patch(item["id"], {"tags": ["Lesson", "x"]})
        self.assertEqual(status, 200, r)
        self.assertIn('<meta charset="utf-8">\n' + MARKER + "\n<title>", page.read_text())
        self.assertEqual(page.stat().st_mtime_ns, mtime)  # the page keeps its date
        self.assertEqual((sorted(r["tags"]), r["slug"]), (["lesson", "x"], reports.inplace_slug("/documents/area/plain.html")))
        self.assertEqual(self.stored()["/documents/area/plain.html"]["tags"], ["x"])  # lesson lives in the file
        status, r = self.patch(item["id"], {"tags": ["x"]})
        self.assertEqual((status, r["tags"], r["slug"]), (200, ["x"], None))
        self.assertEqual(page.read_text(), PLAIN_PAGE)
        self.write_page("area/nohead.html", "<title>No head</title><p>text</p>")
        rid = self.items()["/documents/area/nohead.html"]["id"]
        self.assertEqual(self.patch(rid, {"tags": ["lesson"]})[0], 400)
        self.assertEqual((self.home / "docs" / "area" / "nohead.html").read_text(), "<title>No head</title><p>text</p>")

    def test_tag_deltas_from_stale_views_both_survive(self):
        url = "/documents/area/plain.html"
        rid = self.items()[url]["id"]
        self.assertEqual(self.patch(rid, {"tags": ["llm"]})[0], 200)
        # two clients that both saw ["llm"] each send only their change: neither erases the other's
        status, r = self.patch(rid, {"add_tags": ["task-list"]})
        self.assertEqual((status, r["tags"]), (200, ["llm", "task-list"]))
        status, r = self.patch(rid, {"add_tags": ["Reading-List"], "remove_tags": ["llm"]})
        self.assertEqual((status, r["tags"]), (200, ["task-list", "reading-list"]))
        self.assertEqual(self.stored()[url]["tags"], ["task-list", "reading-list"])
        status, r = self.patch(rid, {"add_tags": ["task-list"], "remove_tags": ["no-such-tag"], "status": "done"})
        self.assertEqual((status, r["tags"], r["status"]), (200, ["task-list", "reading-list"], "done"))

    def test_a_tag_delta_with_the_lesson_tag_toggles_the_marker(self):
        page = self.home / "docs" / "area" / "plain.html"
        rid = self.items()["/documents/area/plain.html"]["id"]
        status, r = self.patch(rid, {"add_tags": ["lesson", "x"]})
        self.assertEqual((status, sorted(r["tags"])), (200, ["lesson", "x"]))
        self.assertIn(MARKER, page.read_text())
        status, r = self.patch(rid, {"remove_tags": ["lesson"]})
        self.assertEqual((status, r["tags"], r["slug"]), (200, ["x"], None))
        self.assertEqual(page.read_text(), PLAIN_PAGE)
        tutor = self.items()[f"/lessons/{SLUG}/"]["id"]
        status, r = self.patch(tutor, {"add_tags": ["task-list"], "remove_tags": ["lesson"]})
        self.assertEqual((status, r["tags"]), (200, ["task-list", "lesson"]))  # a tutor lesson keeps its lesson tag

    def test_a_tag_delta_refused(self):
        rid = self.items()["/documents/area/plain.html"]["id"]
        self.assertEqual(self.patch(rid, {"tags": ["llm"]})[0], 200)
        for body in ({"tags": ["x"], "add_tags": ["y"]}, {"tags": ["x"], "remove_tags": ["llm"]}, {"add_tags": "x"},
                     {"remove_tags": None}, {"add_tags": ["x"], "remove_tags": ["X"]}):
            with self.subTest(body=body):
                self.assertEqual(self.patch(rid, body)[0], 400)
        self.assertEqual(self.items()["/documents/area/plain.html"]["tags"], ["llm"])

    def test_tutor_lesson_keeps_lesson_tag_and_lesson_json(self):
        before = (self.cfg.lessons_dir / SLUG / "lesson.json").read_text()
        rid = self.items()[f"/lessons/{SLUG}/"]["id"]
        status, r = self.patch(rid, {"status": "archived", "tags": ["sql"], "topic": "Databases"})
        self.assertEqual(status, 200, r)
        self.assertEqual((r["status"], r["tags"], r["topic"]), ("archived", ["sql", "lesson"], "Databases"))
        self.assertEqual((self.cfg.lessons_dir / SLUG / "lesson.json").read_text(), before)
        self.assertEqual(self.items()[f"/lessons/{SLUG}/"]["status"], "archived")

    def test_patch_refused(self):
        rid = self.items()["/documents/area/plain.html"]["id"]
        for body in ({"status": "learning"}, {"status": "sent"}, {"status": "later"}, {"kind": "lesson"},
                     {"tags": "x"}, {"projects": ["no-such-project"]}, {"topic": 3}):
            with self.subTest(body=body):
                self.assertEqual(self.patch(rid, body)[0], 400)
        self.assertEqual(self.patch("r0000000000000000", {"status": "done"})[0], 404)
        self.assertEqual(self.patch(rid, {"status": "done"}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.items()["/documents/area/plain.html"]["status"], "open")

    def patch_many(self, body: dict, headers: dict | None = None) -> tuple[int, dict]:
        req = urllib.request.Request(f"{self.base}/api/items", method="PATCH", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_patch_many(self):
        self.write_page("area/twin-a.html", REVIEW_PAGE.format(id="twin"))
        self.write_page("area/reports/twin-b.html", REVIEW_PAGE.format(id="twin"))
        items = self.items()
        ids = [items[u]["id"] for u in ("/documents/area/plain.html", INPLACE_URL, f"/lessons/{SLUG}/")]
        writes = mock.patch.object(library, "_write_json", wraps=library._write_json)
        with writes as w:
            status, r = self.patch_many({"ids": ids, "status": "done"})
        self.assertEqual(status, 200, r)
        self.assertEqual(w.call_count, 1)  # one write for the whole selection
        self.assertEqual([i["status"] for i in r["items"]], ["done"] * 3)
        self.assertEqual({i["id"] for i in r["items"]}, set(ids))
        items = self.items()
        self.assertEqual([items[u]["status"] for u in ("/documents/area/plain.html", INPLACE_URL, f"/lessons/{SLUG}/")],
                         ["done"] * 3)
        before = self.stored()
        twin = items["/documents/area/twin-a.html"]["id"]
        for body, code in (({"ids": ids, "status": "sent"}, 400), ({"ids": ids, "status": "later"}, 400),
                           ({"ids": [], "status": "open"}, 400), ({"ids": "x", "status": "open"}, 400),
                           ({"ids": ids, "status": "open", "tags": []}, 400), ({"ids": ids}, 400),
                           ({"ids": [*ids, "r0000000000000000"], "status": "open"}, 404),
                           ({"ids": [*ids, twin], "status": "open"}, 409)):
            with self.subTest(body=body):
                self.assertEqual(self.patch_many(body)[0], code)
                self.assertEqual(self.stored(), before)  # all or nothing
        self.assertEqual(self.patch_many({"ids": ids, "status": "open"}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.stored(), before)

    def test_app_and_health(self):
        self.assertIn(self.get("/")[0], (200, 503))  # 503 until apps/ui is built
        self.assertEqual(json.loads(self.get("/healthz")[1]), {"ok": True})

    def head_etag(self, path: str) -> str:
        req = urllib.request.Request(self.base + path)
        with urllib.request.urlopen(req) as r:
            r.read()
            return r.headers.get("ETag", "")

    def test_revalidation_answers_304(self):
        # A reopened page on a slow line costs one round trip instead of the whole page and template again.
        for path in ("/_template/report.css", "/documents/area/reports/page.html",
                     "/documents/area/reports/figures/chart.png", "/"):
            with self.subTest(path=path):
                etag = self.head_etag(path)
                self.assertTrue(etag, "no ETag")
                status, body, _ = self.get(path, headers={"If-None-Match": etag})
                self.assertEqual(status, 304)
                self.assertEqual(body, b"")
                self.assertEqual(self.get(path, headers={"If-None-Match": '"other"'})[0], 200)

    def test_service_worker_served_at_the_app_root(self):
        # The service worker must sit at the app root so its scope covers the app, /app/ and every page under a root,
        # and must always be revalidated, or a fixed worker would not reach the phones that cached the old one.
        dist = self.home / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<title>app</title>")
        (dist / "sw.js").write_text("self.addEventListener('fetch', () => {})\n")
        with mock.patch.object(app, "UI", dist):
            req = urllib.request.Request(self.base + "/sw.js")
            with urllib.request.urlopen(req) as r:
                body, headers = r.read(), r.headers
            self.assertEqual(body, (dist / "sw.js").read_bytes())
            self.assertTrue(headers["Content-Type"].startswith("text/javascript"))
            self.assertEqual(headers["Cache-Control"], "no-cache")
            self.assertTrue(headers["ETag"])
            self.assertEqual(self.get("/sw.js", headers={"If-None-Match": headers["ETag"]})[0], 304)
            # a second copy under /app/ would register a second worker with a narrower scope
            self.assertEqual(self.get("/app/sw.js")[0], 404)
        self.assertTrue((app.REPO / "apps" / "ui" / "public" / "sw.js").is_file())  # Vite copies it into dist

    def test_changed_page_gets_new_etag(self):
        path = "/documents/area/plain.html"
        before = self.head_etag(path)
        (self.home / "docs" / "area" / "plain.html").write_text(PLAIN_PAGE.replace("Answer.", "Revised answer."))
        self.assertNotEqual(self.head_etag(path), before)
        self.assertEqual(self.get(path, headers={"If-None-Match": before})[0], 200)

    def paste(self, page: str, body: bytes, query: str = "", headers: dict | None = None) -> tuple[int, dict]:
        status, out, _ = self.get("/api/assets?page=" + quote(page, safe="") + query, body,
                                  {"Content-Type": "application/octet-stream", **(headers or {})})
        return status, json.loads(out or b"{}") if out.startswith(b"{") else {}

    def test_pasted_image_stored_next_to_its_page(self):
        status, r = self.paste("/documents/area/plain.html", PNG, "&name=../../evil.png")
        self.assertEqual(status, 200, r)
        path = Path(r["path"])
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.parent, self.home / "docs" / "area" / "plain.assets")
        self.assertEqual(path.suffix, ".png")
        self.assertNotIn("evil", path.name)  # the server names the file, never the client
        self.assertFalse((self.home / "evil.png").exists())
        self.assertEqual(path.read_bytes(), PNG)
        self.assertEqual(r["url"], "/documents/area/plain.assets/" + path.name)
        self.assertEqual(self.get(r["url"]), (200, PNG, "image/png"))
        # each image keeps its own file, with the extension of its real type
        for body, ext in ((GIF, ".gif"), (JPEG, ".jpg"), (WEBP, ".webp")):
            status, r2 = self.paste("/documents/area/plain.html", body)
            self.assertEqual(status, 200, r2)
            self.assertEqual(Path(r2["path"]).suffix, ext)
            self.assertEqual(Path(r2["path"]).read_bytes(), body)
        self.assertEqual(len(list(path.parent.iterdir())), 4)

    def test_pasted_image_on_a_lesson(self):
        status, r = self.paste(f"/lessons/{SLUG}/", PNG)
        self.assertEqual(status, 200, r)
        self.assertEqual(Path(r["path"]).parent, self.cfg.lessons_dir / SLUG / "index.assets")
        self.assertEqual(r["url"], f"/lessons/{SLUG}/index.assets/{Path(r['path']).name}")
        self.assertEqual(self.get(r["url"])[0], 200)

    def test_pasted_images_served_only_beside_their_page(self):
        status, r = self.paste("/documents/area/plain.html", PNG)
        folder = Path(r["path"]).parent
        (folder / "data.py").write_text("print('no')")
        self.assertEqual(self.get("/documents/area/plain.assets/data.py")[0], 404)
        orphan = self.home / "docs" / "area" / "nopage.assets"
        orphan.mkdir()
        (orphan / "x.png").write_bytes(PNG)
        self.assertEqual(self.get("/documents/area/nopage.assets/x.png")[0], 404)

    def test_paste_refuses_what_is_not_an_image(self):
        for body in (b"just text", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                     b"%PDF-1.7\n", b"RIFF\0\0\0\0WAVEfmt "):
            self.assertEqual(self.paste("/documents/area/plain.html", body)[0], 415, body)
        self.assertEqual(self.paste("/documents/area/plain.html", b"")[0], 400)
        self.assertFalse((self.home / "docs" / "area" / "plain.assets").exists())

    def test_paste_refuses_an_oversize_body_unread(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=5)
        conn.putrequest("POST", "/api/assets?page=" + quote("/documents/area/plain.html", safe=""))
        conn.putheader("Content-Length", str(10 * 1024 * 1024 + 1))
        conn.endheaders()  # no body sent: the answer comes from the header alone
        self.assertEqual(conn.getresponse().status, 413)
        conn.close()
        self.assertFalse((self.home / "docs" / "area" / "plain.assets").exists())

    def test_paste_only_for_pages_the_server_serves(self):
        for page in ("/documents/area/../area/plain.html", "/documents/../docs/area/plain.html",
                     "/documents/.hidden/x.html", "/nosuchroot/x.html", "/documents/area/missing.html",
                     "/documents/area/reports/figures/chart.png", "/lessons/../area/plain.html",
                     "/lessons/no-such-lesson/", "", "/etc/passwd"):
            self.assertEqual(self.paste(page, PNG)[0], 404, page)
        self.assertEqual(self.paste("/documents/area/plain.html", PNG, headers={"Origin": "http://evil.example"})[0], 403)
        self.assertFalse((self.home / "docs" / "area" / "plain.assets").exists())


if __name__ == "__main__":
    unittest.main()
