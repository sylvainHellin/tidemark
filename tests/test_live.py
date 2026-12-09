"""Live reload, the server half: GET /api/pages/events?url=<page url> streams the revision of a served page's file,
from one stat poller per file shared by every stream of it.

    uv run python -m unittest discover -s tests
"""

from __future__ import annotations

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
from urllib.parse import quote

from tidemark import config
from tidemark.server import app, live

SLUG = "2026-01-02_live-lesson"
PAGE = """<!DOCTYPE html>
<html lang="en" data-doc-id="{id}">
<head>
<meta charset="utf-8">
<title>Live test</title>
<script src="file:///home/someone/code/tidemark/template/report.js"></script>
</head><body><main><p>{text}</p></main></body></html>
"""
URL = "/documents/area/page.html"


def until(cond, timeout: float = 5.0, what: str = "condition"):
    end = time.time() + timeout
    while True:
        value = cond()
        if value:
            return value
        if time.time() > end:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.02)


class Events:
    """A raw EventSource connection to /api/pages/events: collects events and comment lines."""

    def __init__(self, port: int, url: str):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        q = quote(url, safe="")
        self.sock.sendall(f"GET /api/pages/events?url={q} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                          "Accept: text/event-stream\r\n\r\n".encode())
        self.events: list[tuple[str, dict, float]] = []
        self.comments: list[str] = []
        self.fields: list[str] = []
        self.status = 0
        self.headers = ""
        self.closed = threading.Event()
        self._buf = b""
        self._head = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()
        self._head.wait(5)

    def _read(self):
        event = {"type": "", "data": []}
        try:
            while True:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                self._buf += chunk
                if not self._head.is_set():
                    if b"\r\n\r\n" not in self._buf:
                        continue
                    head, self._buf = self._buf.split(b"\r\n\r\n", 1)
                    self.status = int(head.split()[1])
                    self.headers = head.decode()
                    self._head.set()
                    if self.status != 200:
                        break
                while b"\n" in self._buf:
                    line, self._buf = self._buf.split(b"\n", 1)
                    line = line.decode()
                    if line == "":
                        if event["type"] or event["data"]:
                            self.events.append((event["type"], json.loads("\n".join(event["data"])), time.monotonic()))
                        event = {"type": "", "data": []}
                    elif line.startswith(":"):
                        self.comments.append(line)
                    elif line.startswith("event:"):
                        event["type"] = line[6:].strip()
                    elif line.startswith("data:"):
                        event["data"].append(line[5:].lstrip())
                    else:
                        self.fields.append(line)
        except OSError:
            pass
        self._head.set()
        self.closed.set()

    def of(self, kind: str) -> list[dict]:
        return [d for t, d, _ in self.events if t == kind]

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class LiveReload(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        home = self.home = Path(self._tmp.name).resolve()
        self._env = mock.patch.dict(os.environ, {"HOME": str(home)})
        self._env.start()
        self._quiet = mock.patch.object(app.Handler, "log_message", lambda *a: None)
        self._quiet.start()
        docs = self.docs = home / "docs"
        (docs / "area").mkdir(parents=True)
        self.page = docs / "area" / "page.html"
        self.page.write_text(PAGE.format(id="live-a", text="First text."))
        (docs / "area" / "target.html").write_text(PAGE.format(id="live-b", text="Target."))
        (docs / "area" / "link.html").symlink_to(docs / "area" / "target.html")
        lessons = self.lessons = docs / "lessons"
        (lessons / SLUG).mkdir(parents=True)
        (lessons / SLUG / "index.html").write_text(
            '<html data-doc-id="%s"><head><script src="../_assets/report.js"></script><title>A lesson</title></head>'
            '<main></main></html>' % SLUG)
        (lessons / SLUG / "lesson.json").write_text(json.dumps({"title": "A lesson"}))
        self.cfg = config.Config(path=home / "config.toml", exists=False, roots={"documents": docs}, lessons_dir=lessons)
        self.srv, self.index = app.build(self.cfg, "127.0.0.1", 0)
        self.port = self.srv.server_address[1]
        self.base = "http://127.0.0.1:%d" % self.port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.streams: list[Events] = []

    def tearDown(self):
        for s in self.streams:
            s.close()
        live.close_all()
        self.srv.shutdown()
        self.srv.server_close()
        self._quiet.stop()
        self._env.stop()
        self._tmp.cleanup()

    # ---- helpers ----
    def get(self, path: str) -> tuple[int, bytes, dict]:
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def rev(self, url: str = URL) -> str:
        """The revision the page route answers with (its X-Tidemark-Revision header)."""
        status, _, headers = self.get(url)
        self.assertEqual(status, 200, url)
        return headers["X-Tidemark-Revision"]

    def stream(self, url: str = URL) -> Events:
        s = Events(self.port, url)
        self.streams.append(s)
        return s

    def hello(self, s: Events) -> dict:
        self.assertEqual(s.status, 200)
        return until(lambda: s.of("hello") and s.of("hello")[0], what="the hello event")

    def edit(self, path: Path, text: str):
        """Rewrite a file in place and move its mtime on by a second, as an editor saving it would."""
        st = path.stat()
        path.write_text(text)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

    # ---- tests ----
    def test_a_change_sends_the_new_revision_within_the_poll_interval(self):
        before = self.rev()
        s = self.stream()
        self.assertIn("text/event-stream", s.headers)
        self.assertEqual(self.hello(s), {"rev": before})
        # same size, other content: a poller that compares sizes alone misses it
        t0 = time.monotonic()
        self.edit(self.page, PAGE.format(id="live-a", text="Other text."))
        until(lambda: s.of("change"), timeout=live.POLL_S + 1.0, what="the change event")
        after = self.rev()
        self.assertNotEqual(after, before)
        self.assertEqual(s.of("change"), [{"rev": after}])
        self.assertLess(s.events[-1][2] - t0, live.POLL_S + 0.5)

    def test_the_served_page_carries_its_revision_in_the_boot(self):
        status, body, headers = self.get(URL)
        boot = json.loads(re.search(r"<script>TutorSync\.page\((.*?)\);</script>", body.decode()).group(1))
        self.assertEqual(boot["live"], {"url": URL, "rev": headers["X-Tidemark-Revision"]})

    def test_two_clients_share_one_poller_and_a_closed_client_releases_it(self):
        a, b = self.stream(), self.stream()
        self.hello(a), self.hello(b)
        self.assertEqual(live.watches(), {URL: 2})
        self.assertEqual(len([t for t in threading.enumerate() if t.name.startswith("page-watch")]), 1)
        self.edit(self.page, PAGE.format(id="live-a", text="Both see it."))
        until(lambda: a.of("change") and b.of("change"), what="both change events")
        a.close()
        until(lambda: live.watches() == {URL: 1}, what="the closed stream to be released")
        b.close()
        until(lambda: live.watches() == {}, what="the last stream to be released")
        until(lambda: not [t for t in threading.enumerate() if t.name.startswith("page-watch")],
              what="the poller to stop")

    def test_heartbeats_keep_the_stream_open(self):
        with mock.patch.object(live, "HEARTBEAT_S", 0.2):
            s = self.stream()
            self.hello(s)
            until(lambda: len(s.comments) >= 2, what="two heartbeats")
        self.assertTrue(any(f.startswith("retry:") for f in s.fields))

    def test_a_page_behind_a_symlink_follows_its_target(self):
        s = self.stream("/documents/area/link.html")
        self.assertEqual(self.hello(s), {"rev": self.rev("/documents/area/link.html")})
        self.edit(self.docs / "area" / "target.html", PAGE.format(id="live-b", text="Target edited."))
        until(lambda: s.of("change"), what="the change through the symlink")
        self.assertEqual(s.of("change")[-1], {"rev": self.rev("/documents/area/link.html")})

    def test_a_lesson_page_streams(self):
        url = f"/lessons/{SLUG}/"
        s = self.stream(url)
        self.assertEqual(self.hello(s), {"rev": self.rev(url)})
        page = self.lessons / SLUG / "index.html"
        self.edit(page, page.read_text().replace("<main></main>", "<main><p>New.</p></main>"))
        until(lambda: s.of("change"), what="the lesson's change event")
        self.assertEqual(s.of("change")[-1], {"rev": self.rev(url)})

    def test_a_deleted_page_says_gone_and_comes_back(self):
        s = self.stream()
        self.hello(s)
        text = self.page.read_text()
        self.page.unlink()
        until(lambda: s.of("gone"), what="the gone event")
        self.assertEqual(s.of("gone"), [{"rev": None}])
        self.assertFalse(s.closed.is_set())
        self.page.write_text(text + "\n")
        until(lambda: s.of("change"), what="the change once the page is back")
        self.assertEqual(s.of("change")[-1], {"rev": self.rev()})

    def test_a_lesson_page_linked_outside_the_lessons_folder_is_not_watched(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "secret.html").write_text("<html>secret</html>")
        slug = "2026-01-03_leaky"
        (self.lessons / slug).mkdir()
        (self.lessons / slug / "index.html").symlink_to(outside / "secret.html")
        (self.lessons / slug / "lesson.json").write_text(json.dumps({"title": "Leaky"}))
        self.assertEqual(self.get(f"/lessons/{slug}/")[0], 404)  # the page route refuses it
        for url in (f"/lessons/{slug}/", f"/lessons/{slug}/index.html"):
            s = self.stream(url)
            s.closed.wait(5)
            self.assertEqual(s.status, 404, url)
            self.assertEqual(s.events, [])
        self.assertEqual(live.watches(), {})

    def test_a_link_turned_outside_the_roots_says_gone_and_never_its_revision(self):
        outside = self.home / "outside"
        outside.mkdir()
        secret = outside / "secret.html"
        secret.write_text(PAGE.format(id="secret", text="Not served."))
        link = self.docs / "area" / "link.html"
        s = self.stream("/documents/area/link.html")
        self.hello(s)
        link.unlink()
        link.symlink_to(secret)  # the link now leads out of every root
        self.assertEqual(self.get("/documents/area/link.html")[0], 404)
        until(lambda: s.of("gone"), what="the gone event")
        self.edit(secret, PAGE.format(id="secret", text="Still not served."))
        time.sleep(live.POLL_S * 3)
        self.assertEqual(s.of("change"), [], "a file outside the roots leaked its revision")
        self.assertEqual(s.of("gone"), [{"rev": None}])
        link.unlink()
        link.symlink_to(self.docs / "area" / "target.html")  # back inside: served again
        until(lambda: s.of("change"), what="the change once the link leads back")
        self.assertEqual(s.of("change")[-1], {"rev": self.rev("/documents/area/link.html")})

    def test_unknown_pages_are_refused(self):
        for url in ("/documents/area/nope.html", "/documents/../etc/passwd", "/elsewhere/x.html", "", "/lessons/x/"):
            s = self.stream(url)
            s.closed.wait(5)
            self.assertEqual(s.status, 404, url)
        self.assertEqual(live.watches(), {})


if __name__ == "__main__":
    unittest.main()
