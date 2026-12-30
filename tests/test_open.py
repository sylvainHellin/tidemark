"""`tidemark open` and `drain` prefer the server's copy of a page, so comments sync between devices.

    uv run python -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidemark import cli, config, report

BASE = "https://server.example:15443"


class ServedUrl(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name).resolve()
        docs = self.home / "docs"
        (docs / "area").mkdir(parents=True)
        self.page = docs / "area" / "my page.html"
        self.page.write_text("<html><head><title>T</title></head></html>")
        self.sha = hashlib.sha256(self.page.read_bytes()).hexdigest()
        self.cfg = config.Config(path=self.home / "config.toml", exists=False, roots={"documents": docs}, base_url=BASE)
        self.asked: list[str] = []

    def tearDown(self):
        self._tmp.cleanup()

    def fetch(self, *answers):
        """A status fetcher answering in turn: a dict, None (404) or an exception (server unreachable)."""
        it = iter(answers)

        def f(cfg, path):
            self.asked.append(path)
            a = next(it, answers[-1])
            if isinstance(a, Exception):
                raise a
            return a
        return f

    def served(self, *answers, wait=15):
        return report.served_url(self.cfg, self.page, fetch=self.fetch(*answers), wait=wait, sleep=lambda s: None)

    def test_current_copy_opens_from_the_server(self):
        url, notes = self.served({"sha256": self.sha, "shared": []})
        self.assertEqual(url, BASE + "/documents/area/my%20page.html")
        self.assertEqual(notes, [])
        self.assertEqual(self.asked, ["/documents/area/my%20page.html"])

    def test_waits_until_the_server_has_the_current_version(self):
        url, _ = self.served(None, {"sha256": "old", "shared": []}, {"sha256": self.sha, "shared": []})
        self.assertIsNotNone(url)
        self.assertEqual(len(self.asked), 3)

    def test_stale_copy_falls_back_to_the_file(self):
        url, notes = self.served({"sha256": "old", "shared": []}, wait=3)
        self.assertIsNone(url)
        self.assertIn("not serve the current version", notes[0])

    def test_unreachable_server_falls_back_at_once(self):
        url, notes = self.served(OSError("refused"))
        self.assertIsNone(url)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("unreachable", notes[0])

    def test_outside_the_roots_and_other_files(self):
        other = self.home / "elsewhere.html"
        other.write_text("x")
        self.assertIsNone(report.served_url(self.cfg, other, fetch=self.fetch(None))[0])
        pdf = self.page.with_suffix(".pdf")
        pdf.write_bytes(b"%PDF")
        self.assertIsNone(report.served_url(self.cfg, pdf, fetch=self.fetch(None))[0])
        self.assertEqual(self.asked, [])

    def test_shared_id_warns(self):
        url, notes = self.served({"sha256": self.sha, "shared": ["/documents/b.html"]})
        self.assertIsNotNone(url)
        self.assertIn("/documents/b.html", notes[0])

    def test_drain_opens_only_server_links(self):
        self.assertEqual(report.request_url(self.cfg, {"url": BASE + "/documents/x.html"}), BASE + "/documents/x.html")
        for bad in ("https://evil.example/x.html", BASE + ".evil.example/x", "file:///etc/passwd", "", None, 3):
            self.assertIsNone(report.request_url(self.cfg, {"url": bad}), bad)
        self.assertIsNone(report.request_url(self.cfg, {}))

    def test_remote_open_queues_the_server_link(self):
        queue = self.home / "queue"
        self.cfg.remote_open = config.RemoteOpen(queue=queue, synced=[(self.home / "docs", Path("/Users/me/Documents"))])
        args = mock.Mock(path=str(self.page))
        with mock.patch.object(report, "IS_MAC", False), \
                mock.patch.object(report, "fetch_status", self.fetch({"sha256": self.sha, "shared": []})), \
                mock.patch("sys.stdout"):
            report.cmd_open(self.cfg, args)
        req = json.loads(next(queue.glob("*.json")).read_text())
        self.assertEqual(req["url"], BASE + "/documents/area/my%20page.html")
        self.assertEqual(req["mac_path"], "/Users/me/Documents/area/my page.html")


class Permalink(unittest.TestCase):
    """`tidemark url` prints /p/<data-doc-id> when the server sends that link to this very page, else the path link."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name).resolve()
        docs = self.home / "docs"
        (docs / "area").mkdir(parents=True)
        self.page = docs / "area" / "my page.html"
        self.direct = BASE + "/documents/area/my%20page.html"
        self.cfg = config.Config(path=self.home / "config.toml", exists=False, roots={"documents": docs}, base_url=BASE)
        self.asked: list[str] = []

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, doc_id: str | None):
        attr = f' data-doc-id="{doc_id}"' if doc_id is not None else ""
        self.page.write_text(f'<!DOCTYPE html>\n<html lang="en"{attr}>\n<head><title>T</title></head></html>')

    def fetch(self, answer):
        """The server's answer to /p/<id>: (status, Location) or an exception (unreachable)."""
        def f(cfg, doc_id):
            self.asked.append(doc_id)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return f

    def link(self, answer):
        return report.permalink(self.cfg, self.page, fetch=self.fetch(answer))

    def test_known_id_gives_the_permanent_link(self):
        self.write("budget-2026")
        self.assertEqual(self.link((302, "../documents/area/my%20page.html")), (BASE + "/p/budget-2026", []))
        self.assertEqual(self.asked, ["budget-2026"])
        # an absolute Location and a kept query string say the same
        self.assertEqual(self.link((302, "/documents/area/my%20page.html"))[0], BASE + "/p/budget-2026")
        # the app's reader: the page's server path encoded once more in the hash
        self.assertEqual(self.link((302, "../#/r/documents%2Farea%2Fmy%2520page.html"))[0], BASE + "/p/budget-2026")
        # the reader showing another page is no link to this one
        url, notes = self.link((302, "../#/r/documents%2Farea%2Fother.html"))
        self.assertIsNone(url)
        self.assertIn("/documents/area/other.html", notes[0])

    def test_a_lesson_under_a_root_gets_its_permanent_link(self):
        """The server sends /p/<slug> of a lesson to /lessons/<slug>/, though the lesson also lies under a root."""
        slug = "2026-01-02_topic"
        lessons = self.home / "docs" / "lessons"
        self.cfg.lessons_dir = lessons
        self.page = lessons / slug / "index.html"
        self.page.parent.mkdir(parents=True)
        self.write(slug)
        self.assertEqual(self.link((302, f"../#/r/lessons%2F{slug}%2F")), (BASE + f"/p/{slug}", []))
        self.assertIsNone(self.link((302, "../#/r/lessons%2F2026-01-02_other%2F"))[0])
        self.page = lessons / slug / "extra.html"  # another page in the lesson's folder is not the lesson
        self.write(slug)
        self.assertIsNone(self.link((302, f"../#/r/lessons%2F{slug}%2F"))[0])

    def test_no_own_id_asks_nothing(self):
        for doc_id in (None, "", "report-slug", "has space", "a/b", "../x", "%41"):
            self.write(doc_id)
            self.assertEqual(self.link((302, "../documents/area/my%20page.html")), (None, []), doc_id)
        self.assertEqual(self.asked, [])

    def test_server_answers_that_fall_back(self):
        self.write("budget-2026")
        for answer, says in (((404, ""), "does not know"),
                             ((409, ""), "other page"),
                             ((302, "../documents/area/other.html"), "/documents/area/other.html"),
                             (OSError("refused"), "unreachable")):
            url, notes = self.link(answer)
            self.assertIsNone(url, answer)
            self.assertEqual(len(notes), 1, answer)
            self.assertIn(says, notes[0], answer)

    def url(self, *argv: str) -> str:
        out = io.StringIO()
        args = cli.build_parser().parse_args(["url", *argv])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            report.cmd_url(self.cfg, args)
        return out.getvalue()

    def test_cmd_url_prints_the_permanent_link_unless_direct(self):
        self.write("budget-2026")
        with mock.patch.object(report, "fetch_permalink", self.fetch((302, "../documents/area/my%20page.html"))):
            self.assertEqual(self.url(str(self.page)), BASE + "/p/budget-2026\n")
            self.assertEqual(self.url("--direct", str(self.page)), self.direct + "\n")
        self.assertEqual(self.asked, ["budget-2026"])

    def test_open_keeps_the_path_link(self):
        self.write("budget-2026")
        sha = hashlib.sha256(self.page.read_bytes()).hexdigest()
        url, _ = report.served_url(self.cfg, self.page, fetch=lambda cfg, path: {"sha256": sha, "shared": []},
                                   wait=0, sleep=lambda s: None)
        self.assertEqual(url, self.direct)


class TemplateScript(unittest.TestCase):
    """A page that links report.css without report.js renders the styles but has no bar, search, comments or Send."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def page(self, head: str, name: str = "p.html") -> Path:
        p = self.dir / name
        p.write_text(f"<!DOCTYPE html><html><head>{head}</head><body><main></main></body></html>")
        return p

    def test_stylesheet_without_script_warns(self):
        p = self.page('<link rel="stylesheet" href="file:///x/template/report.css">')
        notes = report.template_notes(p)
        self.assertEqual(len(notes), 1)
        self.assertIn("report.js", notes[0])
        self.assertIn("Send to agent", notes[0])

    def test_stylesheet_and_script_pass(self):
        p = self.page('<link rel="stylesheet" href="/_template/report.css">\n<script src="/_template/report.js"></script>')
        self.assertEqual(report.template_notes(p), [])

    def test_other_pages_and_files_pass(self):
        self.assertEqual(report.template_notes(self.page('<link rel="stylesheet" href="site.css">')), [])
        pdf = self.dir / "x.pdf"
        pdf.write_bytes(b"%PDF report.css")
        self.assertEqual(report.template_notes(pdf), [])

    def test_url_warns(self):
        docs = self.dir / "docs"
        docs.mkdir()
        p = docs / "p.html"
        p.write_text('<html><head><link rel="stylesheet" href="/_template/report.css"></head></html>')
        cfg = config.Config(path=self.dir / "config.toml", exists=False, roots={"documents": docs}, base_url=BASE)
        with mock.patch("sys.stdout"), mock.patch("sys.stderr") as err:
            report.cmd_url(cfg, mock.Mock(path=str(p)))
        self.assertIn("report.js", "".join(c.args[0] for c in err.write.call_args_list))


if __name__ == "__main__":
    unittest.main()
