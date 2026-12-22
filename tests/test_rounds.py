"""Round history: at each Send to agent the server keeps an exact copy of the page file and the export it sent, under
the page's id in _data/rounds; GET /api/rounds lists them, <page url>?round=N shows one read-only, `tidemark rounds`
lists them from the shell. Runs on the temporary home of test_send.py (fake pi sessions, Paseo and amp).

    uv run python -m unittest discover -s tests
    uv run python -m unittest tests.test_rounds
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import re
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

# test_send.py, as `discover -s tests` imports it (the same module, not a second copy) and under -m unittest tests.x
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_send as ts  # noqa: E402
from tidemark import cli, config, report
from tidemark.server import agents, library, reports

MD2 = "# Comments on Send test\n\n- the table is fixed, now the chart\n"
URL = "/documents/area/page.html"
HOME = str(Path.home())  # before setUp moves HOME to a temporary folder
# a page that runs a script of its own and asks a question, whose answer report.js keeps in local storage
INERT_BODY = """<p>Text.</p>
<script>document.title = "ran"; localStorage.setItem("own-script", "ran");</script>
<div class="question" data-id="queue" data-type="single">
<p class="q-text">Which queue?</p>
<ul><li data-value="postgres">Postgres queue table</li><li data-value="rq">RQ with Redis</li></ul>
</div>"""


@contextlib.contextmanager
def playwright():
    """Playwright started under the real HOME, where it looks for its browsers unless PLAYWRIGHT_BROWSERS_PATH is set."""
    from playwright.sync_api import sync_playwright
    with mock.patch.dict(os.environ, HOME=HOME):
        pw = sync_playwright().start()
    try:
        yield pw
    finally:
        pw.stop()


class RoundHistory(unittest.TestCase):
    # the temporary home, server and helpers of the Send to agent tests, without their test methods
    setUp, start, tearDown = ts.SendToAgent.setUp, ts.SendToAgent.start, ts.SendToAgent.tearDown
    req, send, listen, item = ts.SendToAgent.req, ts.SendToAgent.send, ts.SendToAgent.listen, ts.SendToAgent.item
    paseo_agent = ts.SendToAgent.paseo_agent

    def use_data_dir(self, folder: Path) -> None:
        """Restart the server on a config that names its data folder."""
        self.srv.shutdown()
        self.srv.server_close()
        self.cfg = dataclasses.replace(self.cfg, data_dir=folder)
        self.start()

    def rounds(self, rid: str = ts.RID) -> dict:
        status, body = self.req("GET", f"/api/rounds?page={rid}")
        self.assertEqual(status, 200)
        return body

    def raw(self, path: str) -> tuple[int, bytes, dict]:
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def revise(self, old: str, new: str) -> bytes:
        self.page_file.write_text(self.page_file.read_text().replace(old, new))
        self.index.scan()
        return self.page_file.read_bytes()

    def two_rounds(self) -> tuple[bytes, bytes]:
        self.listen(ts.S_NEW, where="t1")
        first = self.page_file.read_bytes()
        self.assertEqual(self.send("send-0001")[1]["route"], "live")
        second = self.revise("<p>Text.</p>", "<p>Revised text.</p>")
        self.assertEqual(self.send("send-0002", markdown=MD2)[1]["route"], "live")
        return first, second

    def store(self, rid: str = ts.RID):
        return library.DATA / "rounds" / rid

    # ---- storage and list ----
    def test_each_send_keeps_the_page_bytes_and_the_export_as_a_round(self):
        first, second = self.two_rounds()
        body = self.rounds()
        self.assertEqual((body["page"], body["count"]), (ts.RID, 2))
        self.assertEqual([r["n"] for r in body["rounds"]], [2, 1], "newest first")
        r2, r1 = body["rounds"]
        self.assertEqual((r1["sends"], r2["sends"]), (["send-0001"], ["send-0002"]))
        self.assertEqual(r1["url"], URL)
        self.assertLess(r1["at"], r2["at"])
        self.assertEqual(r1["size"], len(first))
        self.assertNotEqual(r1["sha256"], r2["sha256"])
        self.assertEqual(self.raw(f"/api/rounds/{ts.RID}/1")[:2], (200, first))
        self.assertEqual(self.raw(f"/api/rounds/{ts.RID}/2")[:2], (200, second))
        self.assertEqual(self.req("GET", f"/api/rounds/{ts.RID}/1/export")[1], ts.MD)
        self.assertEqual(self.req("GET", f"/api/rounds/{ts.RID}/2/export")[1], MD2)
        # one folder per page: its list, its page copies by content hash, its exports by round
        d = self.store()
        self.assertEqual(sorted(p.name for p in d.iterdir()), ["exports", "pages", "rounds.json"])
        self.assertEqual((d / "pages" / f"{r1['sha256']}.html").read_bytes(), first)
        self.assertEqual((d / "exports" / "2.md").read_text(), MD2)
        stored = json.loads((d / "rounds.json").read_text())
        self.assertEqual((stored["page"], stored["key"], stored["doc_id"]), (ts.RID, ts.DOC_ID, ts.DOC_ID))

    def test_the_stored_copies_of_a_page_are_never_served_from_the_data_folder(self):
        self.two_rounds()
        self.index.scan()
        copies = sorted((self.store() / "pages").iterdir())
        self.assertEqual(len(copies), 2)
        for copy in copies:
            url = "/documents/" + copy.relative_to(self.docs).as_posix()
            self.assertTrue(url.startswith("/documents/lessons/_data/rounds/"), url)
            self.assertEqual(self.raw(url)[0], 404, url)

    def check_listed_once(self, folder: Path) -> None:
        self.use_data_dir(folder)
        self.two_rounds()  # it scans in between, and a listed copy would refuse the second send (a shared data-doc-id)
        self.index.scan()
        copies = sorted((folder.resolve() / "rounds" / ts.RID / "pages").iterdir())
        self.assertEqual(len(copies), 2)
        self.assertEqual([i["url"] for i in self.req("GET", "/api/items")[1]["items"]], [URL])
        self.assertEqual(self.send("send-0003")[0], 200)
        self.assertIn("AgentSend.page(", self.req("GET", URL)[1])
        self.assertEqual(self.raw("/documents/" + copies[0].relative_to(self.docs).as_posix())[0], 404)
        self.assertFalse([p for p in self.index.stamps if Path(p).is_relative_to(folder.resolve())], "not walked")
        with self.assertRaisesRegex(ValueError, "data folder"):
            report.page_url(self.cfg, copies[0])

    def test_a_page_with_rounds_is_listed_once_with_the_data_folder_under_a_root(self):
        self.check_listed_once(self.docs / "_data")

    def test_a_page_with_rounds_is_listed_once_with_a_data_folder_named_with_dots(self):
        self.check_listed_once(self.docs / "area" / ".." / "other" / "_data")

    def test_a_page_with_rounds_is_listed_once_with_the_data_folder_behind_a_symlink(self):
        (self.docs / "real").mkdir()
        (self.docs / "link").symlink_to(self.docs / "real")
        self.check_listed_once(self.docs / "link" / "_data")

    # The spelling tests fail without the identity check only on a disk that ignores case (a Mac's); elsewhere another
    # spelling names another folder.
    def test_a_page_with_rounds_is_listed_once_with_a_data_folder_spelled_in_another_case(self):
        on_disk = self.docs / "area" / "state"
        on_disk.mkdir()
        self.check_listed_once(self.docs / "area" / "STATE")
        for copy in (self.store() / "pages").iterdir():
            url = f"/documents/area/state/rounds/{ts.RID}/pages/{copy.name}"
            self.assertEqual(self.raw(url)[0], 404, url)
        self.assertNotIn(str(on_disk.resolve() / "rounds"), self.index.stamps, "not walked")

    def test_the_data_folder_is_not_served_under_another_spelling(self):
        lessons = self.cfg.lessons_dir
        for folder in ("_data", "state"):  # the default place, then a configured one with the old copy left behind
            self.use_data_dir(lessons / folder)
            (lessons / folder).mkdir(exist_ok=True)
            (lessons / folder / "s.json").write_text("{}")
            (self.docs / "area" / "refs.html").write_text(
                f'<img src="../lessons/{folder.upper()}/s.json">')
            self.index.scan()
            for url in (f"/lessons/{folder}/s.json", f"/lessons/{folder.upper()}/s.json", "/lessons/_DATA/s.json",
                        "/lessons/_Data/s.json", f"/documents/lessons/{folder.upper()}/s.json"):
                with self.subTest(folder=folder, url=url):
                    self.assertEqual(self.raw(url)[0], 404)

    def test_a_link_into_the_data_folder_is_not_served(self):
        self.use_data_dir(self.cfg.lessons_dir / "state")
        self.two_rounds()
        copy = next((self.store() / "pages").iterdir())
        (self.docs / "area" / "link.html").symlink_to(copy)
        (self.docs / "area" / "items.html").write_text('<a href="items.json">x</a><a href="../lessons/state/s.json">y</a>')
        (self.cfg.data_dir / "s.json").write_text("{}")
        (self.docs / "area" / "items.json").symlink_to(self.cfg.data_dir / "s.json")
        slug = "2026-12-01_linked"
        (self.cfg.lessons_dir / slug).mkdir()
        (self.cfg.lessons_dir / slug / "s.json").symlink_to(self.cfg.data_dir / "s.json")
        self.index.scan()
        rel = copy.relative_to(self.cfg.lessons_dir).as_posix()
        for url in ("/documents/area/link.html", "/documents/area/items.json", "/documents/lessons/state/s.json",
                    "/lessons/state/s.json", f"/lessons/{rel}", f"/lessons/{slug}/s.json"):
            with self.subTest(url=url):
                self.assertEqual(self.raw(url)[0], 404)
        self.assertEqual(self.raw("/documents/area/items.html")[0], 200)

    def test_each_send_is_a_round_of_its_own_and_an_unchanged_page_shares_one_copy(self):
        self.listen(ts.S_NEW, where="t1")
        self.send("send-0001")
        self.send("send-0002", markdown=MD2)  # same page, new comments: a new round, the same copy
        self.send("send-0003", markdown=MD2)  # sent again unchanged: a round of its own, numbered and timed
        self.send("send-0003", markdown=MD2)  # the same send asked again (an HTTP retry): no new round
        rounds = self.rounds()["rounds"]
        self.assertEqual([(r["n"], r["sends"]) for r in rounds],
                         [(3, ["send-0003"]), (2, ["send-0002"]), (1, ["send-0001"])])
        self.assertLess(rounds[1]["at"], rounds[0]["at"])
        self.assertEqual(len({r["sha256"] for r in rounds}), 1)
        self.assertEqual(len(list((self.store() / "pages").iterdir())), 1)
        self.assertEqual(self.req("GET", f"/api/rounds/{ts.RID}/3/export")[1], MD2)

    def test_sends_at_the_same_time_each_keep_their_round(self):
        import threading
        self.listen(ts.S_NEW, where="t1")
        ids = [f"send-{i:04d}" for i in range(1, 13)]
        results: dict[str, tuple] = {}

        def go(sid: str) -> None:
            results[sid] = self.send(sid, markdown=f"# Comments\n\nFrom {sid}.\n")

        threads = [threading.Thread(target=go, args=(sid,)) for sid in ids]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(sorted(results), ids)
        self.assertTrue(all(status == 200 for status, _ in results.values()), results)
        body = self.rounds()
        self.assertEqual(body["count"], len(ids))
        self.assertEqual(sorted(r["n"] for r in body["rounds"]), list(range(1, len(ids) + 1)))
        self.assertEqual(sorted(s for r in body["rounds"] for s in r["sends"]), ids)
        for r in body["rounds"]:  # each round's export is the one its own send carried
            self.assertEqual(self.req("GET", f"/api/rounds/{ts.RID}/{r['n']}/export")[1],
                             f"# Comments\n\nFrom {r['sends'][0]}.\n")
        stored = json.loads((self.store() / "rounds.json").read_text())
        self.assertEqual(len(stored["rounds"]), len(ids))

    def test_a_round_keeps_the_page_as_it_was_when_sent(self):
        # an edit while the route is looked up (here a slow Paseo status) is not what the reader sent
        self.paseo_agent(ts.S_NEW)
        sent = self.page_file.read_bytes()
        edits = []

        def slow_status(agent):
            edits.append(time.time())
            self.page_file.write_text(self.page_file.read_text().replace("<p>Text.</p>", "<p>Edited meanwhile.</p>"))
            return "running"

        before = time.time()
        with mock.patch.object(agents, "_paseo_status", side_effect=slow_status), \
                mock.patch.object(agents, "_watch_paseo"):
            status, body = self.send("send-0001")
        self.assertEqual((status, body["route"]), (200, "pending"))
        self.assertEqual(len(edits), 1)
        self.assertNotEqual(self.page_file.read_bytes(), sent)
        (r1,) = self.rounds()["rounds"]
        self.assertEqual(self.raw(f"/api/rounds/{ts.RID}/1")[:2], (200, sent))
        self.assertEqual(r1["size"], len(sent))
        self.assertTrue(before <= r1["at"] <= edits[0], "timed when sent, not when stored")

    def test_a_send_nobody_takes_keeps_no_round(self):
        status, body = self.send("send-0001")  # no listener, registration, Paseo agent or session file
        self.assertEqual((status, body["route"]), (200, "confirm"))
        self.assertEqual(self.rounds(), {"page": ts.RID, "count": 0, "rounds": []})
        self.assertFalse(self.store().exists())

    def test_a_page_without_its_own_id_keeps_rounds_under_its_url_id(self):
        # keyed by its URL, as its review and its sends are: the browser and `tidemark rounds` find them there
        self.page_file.write_text(ts.page("report-slug", ts.S_NEW))
        self.index.scan()
        rid = reports.review_id(URL)
        self.listen(ts.S_NEW)
        self.assertEqual(self.send("send-0001", rid=rid)[1]["route"], "live")
        body = self.rounds(rid)
        self.assertEqual((body["count"], body["rounds"][0]["sends"]), (1, ["send-0001"]))
        m = re.search(r"<script>Rounds\.page\((.*?)\);</script>", self.req("GET", URL)[1])
        self.assertEqual(json.loads(m.group(1)) if m else None, {"api": "/api/", "page": rid})
        status, text = self.req("GET", f"{URL}?round=1")
        self.assertEqual(status, 200)
        self.assertIn("Round 1 of 1", text)
        lines = self.cli(str(self.page_file)).splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("1  ") and lines[0].endswith(f"{self.base}{URL}?round=1"), lines)
        stored = json.loads((self.store(rid) / "rounds.json").read_text())
        self.assertEqual((stored["key"], stored["doc_id"]), (URL, None))

    def test_a_tutor_lesson_keeps_rounds(self):
        slug = "2026-01-02_round-lesson"
        d = self.cfg.lessons_dir / slug
        d.mkdir()
        (d / "index.html").write_text(ts.page(slug, ts.S_LESSON, "A lesson").replace(f' data-doc-id="{slug}"', ""))
        (d / "lesson.json").write_text(json.dumps({"title": "A lesson"}))
        rid = reports.review_id(library.tutor_key(slug))
        self.listen(ts.S_LESSON)
        self.assertEqual(self.send("send-0001", rid=rid)[1]["route"], "live")
        self.assertEqual(self.rounds(rid)["rounds"][0]["url"], f"/lessons/{slug}/")
        status, text = self.req("GET", f"/lessons/{slug}/?round=1")
        self.assertEqual(status, 200)
        self.assertIn("Round 1 of 1", text)
        self.assertIn(f'data-doc-id="{rid}~round-1"', text, "a page without data-doc-id gets one of its own")

    def test_a_lesson_the_lesson_route_refuses_keeps_no_round(self):
        # its index.html leads out of the lessons folder, or into a hidden folder in it: never served, never copied
        outside = self.home / "private.html"
        outside.write_text(ts.page("private", ts.S_LESSON, "Private"))
        hidden = self.cfg.lessons_dir / ".private" / "index.html"
        hidden.parent.mkdir()
        hidden.write_text(ts.page("hidden", ts.S_LESSON, "Hidden"))
        self.listen(ts.S_LESSON)
        for i, (slug, target) in enumerate((("2026-01-02_outside", outside), ("2026-01-03_hidden", hidden)), 1):
            with self.subTest(slug):
                d = self.cfg.lessons_dir / slug
                d.mkdir()
                (d / "index.html").symlink_to(target)
                (d / "lesson.json").write_text(json.dumps({"title": slug}))
                self.assertEqual(self.req("GET", f"/lessons/{slug}/")[0], 404, "the lesson route refuses it")
                rid = reports.review_id(library.tutor_key(slug))
                status, body = self.send(f"send-000{i}", rid=rid)
                self.assertEqual((status, body["route"]), (200, "live"), "the send itself goes through")
                self.assertEqual(self.rounds(rid)["count"], 0)
                self.assertEqual(self.raw(f"/api/rounds/{rid}/1")[0], 404)
                self.assertFalse(self.store(rid).exists())

    def test_a_lesson_the_lesson_route_refuses_still_starts_a_new_agent_without_a_round(self):
        outside = self.home / "private.html"
        outside.write_text(ts.page("private", ts.S_LESSON, "Private"))
        slug = "2026-01-02_outside"
        d = self.cfg.lessons_dir / slug
        d.mkdir()
        (d / "index.html").symlink_to(outside)
        (d / "lesson.json").write_text(json.dumps({"title": slug}))
        rid = reports.review_id(library.tutor_key(slug))
        status, body = self.send("send-0001", rid=rid, new=True)
        self.assertEqual((status, body.get("route"), body.get("harness")), (200, "new", "amp"), body)
        ts.until(lambda: self.req("GET", f"/api/sends?page={rid}")[1]["sends"][0]["state"] == "started",
                 what="the new thread")
        self.assertEqual(self.rounds(rid)["count"], 0)
        self.assertFalse(self.store(rid).exists())

    def test_bad_requests(self):
        self.two_rounds()
        self.assertEqual(self.req("GET", "/api/rounds?page=nope")[0], 400)
        self.assertEqual(self.req("GET", "/api/rounds?page=r0000000000000000")[1]["count"], 0)
        for path in (f"/api/rounds/{ts.RID}/3", f"/api/rounds/{ts.RID}/0", f"/api/rounds/{ts.RID}/x",
                     f"/api/rounds/{ts.RID}/3/export", "/api/rounds/r0000000000000000/1", "/api/rounds/../1"):
            self.assertEqual(self.raw(path)[0], 404, path)
        for q in ("3", "0", "x", ""):
            self.assertEqual(self.raw(f"{URL}?round={q}")[0], 404, q)
        self.assertEqual(self.raw("/documents/area/none.html?round=1")[0], 404)

    # ---- the read-only view ----
    def test_an_earlier_round_is_served_read_only(self):
        self.revise("</head>", f'<link rel="stylesheet" href="file://{self.page_file.parent}/page.css"></head>')
        self.two_rounds()
        status, text = self.req("GET", f"{URL}?round=1")
        self.assertEqual(status, 200)
        self.assertIn("<p>Text.</p>", text)
        self.assertNotIn("Revised", text)
        self.assertIn("Round 1 of 2", text)
        self.assertIn(time.strftime("%Y", time.localtime()), text)
        self.assertIn('href="page.html"', text, "a link back to the live page, relative to the round's URL")
        self.assertIn('href="?round=2"', text)
        self.assertIn(f'href="../../api/rounds/{ts.RID}/1/export"', text)
        # no review sync, no Send to agent, no round menu: its comments stay apart from the live page's
        for s in ("review-sync.js", "TutorSync", "agent-send.js", "AgentSend", "rounds.js"):
            self.assertNotIn(s, text)
        self.assertIn(f'data-doc-id="{ts.RID}~round-1"', text)
        self.assertIn("data-tm-round", text)
        self.assertIn("#bn-send", text, "the read-only style hides the send, comment and export controls")
        self.assertIn('href="/documents/area/page.css"', text, "its file:// links are rewritten as the live page's")
        # the latest round, and through the permanent link
        self.assertIn("Round 2 of 2", self.req("GET", f"{URL}?round=2")[1])
        with mock.patch.object(urllib.request.HTTPRedirectHandler, "redirect_request", return_value=None):
            status, _, headers = self.raw(f"/p/{ts.DOC_ID}?round=1")
        self.assertEqual((status, headers["Location"]), (302, f"..{URL}?round=1"))

    def inert_round(self) -> None:
        """One round of a page with a script of its own and a question card."""
        self.revise("<p>Text.</p>", INERT_BODY)
        self.revise("file:///home/someone/code/tidemark/template/report.js", "/_template/report.js")
        self.listen(ts.S_NEW, where="t1")
        self.assertEqual(self.send("send-0001")[1]["route"], "live")

    def test_an_earlier_round_runs_no_script(self):
        self.inert_round()
        status, text, headers = self.raw(f"{URL}?round=1")
        self.assertEqual(status, 200)
        csp = headers.get("Content-Security-Policy", "")
        directives = {d.strip().split(" ")[0]: d.strip() for d in csp.split(";") if d.strip()}
        self.assertIn("sandbox", directives, "a sandbox without allow-scripts or allow-forms")
        self.assertNotIn("allow-scripts", directives["sandbox"])
        self.assertNotIn("allow-forms", directives["sandbox"])
        self.assertEqual(directives.get("script-src"), "script-src 'none'")
        self.assertEqual(directives.get("form-action"), "form-action 'none'")
        self.assertIn(b"Round 1 of 1", text, "the bar is in the page itself, no script draws it")
        self.assertNotIn("Content-Security-Policy", self.raw(URL)[2], "the live page runs as before")

    def test_an_earlier_round_runs_no_script_in_a_browser(self):
        try:
            from playwright.sync_api import Error as PlaywrightError
        except ImportError:
            self.skipTest("playwright is not installed (uv sync installs the dev dependencies)")
        self.inert_round()
        with playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except PlaywrightError as e:
                self.skipTest(f"no Playwright Chromium ({e})")
            try:
                ctx = browser.new_context(service_workers="block")
                page = ctx.new_page()
                posts = []
                page.on("request", lambda r: r.method != "GET" and posts.append(r.url))
                page.goto(self.base + URL)  # the live page: its own script and report.js run
                page.wait_for_selector(".bn-bar")
                self.assertEqual(page.title(), "ran")
                ctx.clear_cookies()
                page.evaluate("localStorage.clear()")
                page.goto(f"{self.base}{URL}?round=1")
                page.get_by_text("Round 1 of 1").wait_for()
                self.assertTrue(page.locator("p.q-text", has_text="Which queue?").is_visible(), "the page stays readable")
                page.get_by_text("Postgres queue table").click()
                page.wait_for_timeout(300)
                self.assertEqual(page.title(), "Send test", "the page's own script did not run")
                self.assertEqual(page.locator(".bn-bar").count(), 0, "report.js did not run")
                storage = [o for o in ctx.storage_state()["origins"] if o["localStorage"]]
                self.assertEqual(storage, [], "nothing written to local storage")
                self.assertEqual(posts, [], "no write request")
            finally:
                browser.close()

    def own_font_round(self) -> None:
        """One round of a page whose stylesheet, beside it, loads a font from the page's own folder."""
        fonts = self.page_file.parent / "fonts"
        fonts.mkdir()
        # a subset of Noto Serif KR (SIL Open Font License) with the one glyph U+D55C
        (fonts / "own.woff2").write_bytes((Path(__file__).parent / "fixtures/one-glyph.woff2").read_bytes())
        (self.page_file.parent / "own.css").write_text(
            '@font-face{font-family:"Own Serif";src:url("fonts/own.woff2") format("woff2")}\n')
        self.revise("<title>", '<link rel="stylesheet" href="own.css"><title>')
        self.inert_round()

    def test_a_font_in_the_page_folder_is_sent_for_the_round_view_and_nothing_else(self):
        self.own_font_round()
        status, _, headers = self.raw("/documents/area/fonts/own.woff2")
        self.assertEqual(status, 200)
        # the round view's sandbox gives it an opaque origin, for which a font is a cross-origin (CORS) load
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        status, _, headers = self.raw("/documents/area/own.css")
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers, "only a font is opened to other origins")
        self.assertNotIn("Access-Control-Allow-Origin", self.raw(URL)[2], "never the page itself")

    def test_an_earlier_round_loads_the_page_own_fonts_in_a_browser(self):
        try:
            from playwright.sync_api import Error as PlaywrightError
        except ImportError:
            self.skipTest("playwright is not installed (uv sync installs the dev dependencies)")
        self.own_font_round()
        load = ("() => document.fonts.load('16px \"Own Serif\"', '\\uD55C')"
                ".then(fs => fs.map(f => f.family + ': ' + f.status).join(), e => 'failed: ' + e.name)")
        with playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except PlaywrightError as e:
                self.skipTest(f"no Playwright Chromium ({e})")
            try:
                page = browser.new_context(service_workers="block").new_page()
                page.goto(self.base + URL)
                self.assertEqual(page.evaluate(load), "Own Serif: loaded", "the live page loads it")
                page.goto(f"{self.base}{URL}?round=1")
                page.get_by_text("Round 1 of 1").wait_for()
                self.assertEqual(page.evaluate(load), "Own Serif: loaded", "so does the round view")
            finally:
                browser.close()

    def test_the_live_page_offers_its_rounds(self):
        text = self.req("GET", URL)[1]
        m = re.search(r'<script src="/_template/rounds\.js"></script>\s*<script>Rounds\.page\((.*?)\);</script>', text)
        self.assertIsNotNone(m)
        self.assertEqual(json.loads(m.group(1)), {"api": "/api/", "page": ts.RID})
        self.assertLess(text.index("rounds.js"), text.index("report.js"))
        self.assertEqual(self.raw("/_template/rounds.js")[0], 200)

    # ---- tidemark rounds ----
    def cli(self, *argv: str) -> str:
        out = io.StringIO()
        with mock.patch.object(config, "load", return_value=dataclasses.replace(self.cfg, base_url=self.base)), \
                contextlib.redirect_stdout(out):
            cli.main(["rounds", *argv])
        return out.getvalue()

    def test_rounds_command_lists_a_pages_rounds(self):
        path = str(self.page_file)
        self.assertEqual(self.cli(path), "")
        self.two_rounds()
        lines = self.cli(path).splitlines()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r"^2  \d{4}-\d\d-\d\d \d\d:\d\d  send-0002  " + re.escape(self.base + URL + "?round=2") + "$")
        self.assertTrue(lines[1].startswith("1  "))
        rounds = json.loads(self.cli(path, "--json"))
        self.assertEqual([r["n"] for r in rounds], [2, 1])
        self.assertEqual(rounds[1]["view"], f"{self.base}{URL}?round=1")
        # with the server down, from the data folder on this machine
        with mock.patch.object(urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.cli(path).splitlines(), lines)

    def test_the_server_and_the_commands_keep_the_data_in_the_configured_folder(self):
        self.use_data_dir(self.docs.parent / "state")
        self.two_rounds()
        self.assertEqual(library.DATA, self.cfg.data_dir)
        self.assertTrue((self.cfg.data_dir / "rounds" / ts.RID / "rounds.json").is_file())
        self.assertTrue((self.cfg.data_dir / "sends" / "send-0001.json").is_file())
        self.assertEqual(self.req("POST", f"/api/reviews/{ts.RID}", {"data": {"items": {"i1": {"s": "read"}}}})[0], 200)
        self.assertEqual(self.req("PATCH", f"/api/items/{ts.RID}", {"tags": ["x"]})[0], 200)
        self.assertTrue((self.cfg.data_dir / "items.json").is_file())
        self.assertFalse((self.cfg.lessons_dir / "_data").exists())
        path = str(self.page_file)
        lines = self.cli(path).splitlines()
        self.assertEqual(len(lines), 2)
        # with the server down, the commands read the same folder
        with mock.patch.object(urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(self.cli(path).splitlines(), lines)
            self.assertIn("{+Revised text+}", self.cli(path, "--diff", "2"))
            self.assertEqual(report.page_items(self.cfg, self.page_file), {"i1": {"s": "read"}})


if __name__ == "__main__":
    unittest.main()
