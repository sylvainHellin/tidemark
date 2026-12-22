"""Config defaults, `tidemark new` with an empty config, and the template link migration.

    uv run python -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidemark import REPO, TEMPLATE_DIR, cli, config

_spec = importlib.util.spec_from_file_location("migrate", REPO / "scripts" / "migrate_template_links.py")
migrate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migrate)


class TempHome(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.cfg_file = self.tmp / "config.toml"
        env = {"TIDEMARK_CONFIG": str(self.cfg_file), "XDG_DATA_HOME": str(self.tmp / "data")}
        self._env = mock.patch.dict(os.environ, env)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def run_cli(self, *argv: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                cli.main(list(argv))
            except SystemExit as e:
                if e.code not in (None, 0):
                    raise
        return out.getvalue()


class ConfigDefaults(TempHome):
    def check_defaults(self, cfg: config.Config):
        self.assertEqual(cfg.host, "127.0.0.1")
        self.assertEqual(cfg.port, 8320)
        self.assertEqual(cfg.base_url, "http://127.0.0.1:8320")
        self.assertEqual(cfg.roots, {})
        self.assertEqual(cfg.lessons_dir, self.tmp / "data" / "tidemark" / "lessons")
        self.assertEqual(cfg.data_dir, cfg.lessons_dir / "_data")
        self.assertEqual(cfg.theme, "plain")
        self.assertEqual(cfg.lesson_theme, "plain")
        self.assertEqual(cfg.app_theme, "plain")
        self.assertTrue(cfg.vim_default)
        self.assertEqual(cfg.figure_backend, "matplotlib")
        self.assertIsNone(cfg.texfig_dir)
        self.assertIsNone(cfg.vault)
        self.assertIsNone(cfg.remote_open.queue)
        self.assertEqual(cfg.remote_open.synced, [])
        self.assertEqual(cfg.theme_css(), TEMPLATE_DIR / "themes" / "plain.css")

    def test_missing_file(self):
        cfg = config.load()
        self.assertFalse(cfg.exists)
        self.check_defaults(cfg)

    def test_empty_file(self):
        self.cfg_file.write_text("")
        cfg = config.load()
        self.assertTrue(cfg.exists)
        self.check_defaults(cfg)

    def test_values(self):
        self.cfg_file.write_text(
            'port = 9000\ntheme = "tum"\nvim_default = false\n[roots]\ndocs = "~/Documents"\n'
            '[remote_open.synced]\n"~/Documents" = "/Users/x/Documents"\n'
        )
        cfg = config.load()
        self.assertEqual(cfg.base_url, "http://127.0.0.1:9000")
        self.assertEqual(cfg.lesson_theme, "tum")
        self.assertEqual(cfg.app_theme, "tum")
        self.assertFalse(cfg.vim_default)
        self.assertEqual(cfg.roots["docs"], Path.home() / "Documents")
        self.assertEqual(cfg.remote_open.synced, [(Path.home() / "Documents", Path("/Users/x/Documents"))])
        self.cfg_file.write_text('theme = "plain"\nlesson_theme = "tum"\napp_theme = "basenord"\n')
        cfg = config.load()
        self.assertEqual((cfg.lesson_theme, cfg.app_theme), ("tum", "basenord"))

    def test_the_data_folder_is_the_lessons_folders_data_unless_the_config_names_one(self):
        self.cfg_file.write_text('lessons_dir = "~/lessons"\n')
        cfg = config.load()
        self.assertEqual(cfg.data_dir, Path.home() / "lessons" / "_data")
        self.assertIn(f"data_dir = {str(Path.home() / 'lessons' / '_data')!r}", config.describe(cfg).splitlines())
        self.cfg_file.write_text('lessons_dir = "~/lessons"\ndata_dir = "~/state"\n')
        cfg = config.load()
        self.assertEqual((cfg.lessons_dir, cfg.data_dir), (Path.home() / "lessons", Path.home() / "state"))
        self.assertIn(f"data_dir = {str(Path.home() / 'state')!r}", config.describe(cfg).splitlines())

    def test_bad_values(self):
        for text in ('port = "80"', "data_dir = 1", 'figure_backend = "svg"', "nope = 1", 'vim_default = "no"', "[remote_open]\nx = 1"):
            self.cfg_file.write_text(text)
            with self.assertRaises(config.ConfigError, msg=text):
                config.load()
        # a data folder that holds a root or the lessons folder, whose pages the server would then refuse
        t = self.tmp
        (t / "docs" / "area").mkdir(parents=True)
        (t / "link").symlink_to(t / "docs")

        def write(data_dir: str, lessons_dir: str) -> None:
            self.cfg_file.write_text(f'data_dir = "{t}/{data_dir}"\nlessons_dir = "{t}/{lessons_dir}"\n'
                                     f'[roots]\nother = "{t}/other"\ndocuments = "{t}/docs/area"\n')

        for data_dir, lessons_dir, holds in (("docs/area", "lessons", "documents"), ("docs", "lessons", "documents"),
                                             ("link", "lessons", "documents"),
                                             ("other/../docs/area", "lessons", "documents"),
                                             ("lessons", "lessons", "lessons_dir"),
                                             ("state", "state/lessons", "lessons_dir")):
            write(data_dir, lessons_dir)
            with self.subTest(data_dir=data_dir), self.assertRaisesRegex(config.ConfigError, f"data_dir .*{holds}"):
                config.load()
        for data_dir in ("docs/area/state", "docs/are", "lessons/state"):  # inside or beside them is fine
            write(data_dir, "lessons")
            self.assertEqual(config.load().data_dir, t / data_dir)

    def test_send_to_agent_commands(self):
        self.cfg_file.write_text('[harness.paseo]\n'
                                 'send = "~/bin/paseo send --prompt-file \'{prompt_file}\' --host \'a b\' {agent}"\n')
        cfg = config.load()
        self.assertEqual(cfg.paseo["send"], [str(Path.home() / "bin/paseo"), "send", "--prompt-file", "{prompt_file}",
                                             "--host", "a b", "{agent}"])
        self.assertEqual(cfg.paseo["inspect"][:2], ["paseo", "inspect"])  # the others keep their defaults
        self.assertEqual(set(cfg.paseo), {"send", "new", "inspect"})  # nothing resumes a session: no import
        for text in ('[harness.paseo]\nsend = "paseo send {prompt}"', '[harness.paseo]\nopen = "x"',
                     '[harness.codex]\nsend = "x"', '[harness.paseo]\nsend = ""', '[harness.paseo]\nsend = "a \'b"'):
            self.cfg_file.write_text(text)
            with self.assertRaises(config.ConfigError, msg=text):
                config.load()

    def test_the_resume_keys_of_an_older_config_are_accepted_and_ignored(self):
        self.cfg_file.write_text('pages_dir = "~/p"\n[harness.paseo]\n'
                                 'import = "paseo import --cwd {pages_dir} --json {session_file}"\n'
                                 'send = "paseo send --prompt-file {prompt_file} {agent}"\n')
        cfg = config.load()
        self.assertFalse(hasattr(cfg, "pages_dir"))
        self.assertNotIn("import", cfg.paseo)
        self.assertEqual(cfg.paseo["send"], ["paseo", "send", "--prompt-file", "{prompt_file}", "{agent}"])
        self.assertNotIn("pages_dir", config.describe(cfg))
        self.assertNotIn("import", config.describe(cfg))

    def test_a_new_agent_starts_in_amp_unless_the_config_names_paseo(self):
        cfg = config.load(self.tmp / "none.toml")
        self.assertEqual(cfg.new_agent, "amp")
        self.assertEqual(cfg.amp["new"][:4], ["amp", "--execute", "{prompt}", "--stream-json"])
        self.cfg_file.write_text('[harness]\nnew_agent = "paseo"\n[harness.amp]\n'
                                 'new = "amp -x {prompt} --stream-json --executor runner:home --runner-dir /home/x"\n')
        cfg = config.load()
        self.assertEqual(cfg.new_agent, "paseo")
        self.assertEqual(cfg.amp["new"], ["amp", "-x", "{prompt}", "--stream-json", "--executor", "runner:home",
                                          "--runner-dir", "/home/x"])
        self.assertIn("new_agent = 'paseo'", config.describe(cfg))
        for text in ('[harness]\nnew_agent = "codex"', '[harness]\nnew_agent = 1', '[harness.amp]\nsend = "x"',
                     '[harness.amp]\nnew = "amp -x {agent}"', '[harness]\namp = "x"'):
            self.cfg_file.write_text(text)
            with self.assertRaises(config.ConfigError, msg=text):
                config.load()

    def test_a_new_agent_can_be_a_pi_session_in_a_rex_block(self):
        self.cfg_file.write_text(
            '[harness]\nnew_agent = "pi"\n[harness.pi]\n'
            'new = "rex run -s agents --label tidemark-{page} -c /home/x -- pi-capped --session-id {session} '
            '--name \'Tidemark {page}\' {prompt}"\n')
        cfg = config.load()
        self.assertEqual(cfg.new_agent, "pi")
        self.assertEqual(cfg.pi["new"], ["rex", "run", "-s", "agents", "--label", "tidemark-{page}", "-c", "/home/x",
                                         "--", "pi-capped", "--session-id", "{session}", "--name", "Tidemark {page}",
                                         "{prompt}"])
        self.assertIn("new_agent = 'pi'", config.describe(cfg))
        self.assertIn("[harness.pi]", config.describe(cfg))
        # without a config the default runs pi in a Rex block with the session id the server picks
        self.cfg_file.write_text("")
        cfg = config.load()
        self.assertEqual(cfg.new_agent, "amp")
        self.assertEqual(cfg.pi["new"][:2], ["rex", "run"])
        self.assertIn("{session}", cfg.pi["new"])
        # a pi command that names no {session} would start a session the server cannot route to
        for text in ('[harness.pi]\nnew = "rex run -- pi {prompt}"', '[harness.pi]\nnew = "pi {agent} {session}"',
                     '[harness.pi]\nsend = "pi {session}"', '[harness.pi]\nnew = 1', '[harness]\npi = "x"'):
            self.cfg_file.write_text(text)
            with self.assertRaises(config.ConfigError, msg=text):
                config.load()

    def test_unknown_theme(self):
        self.cfg_file.write_text('theme = "nope"')
        with self.assertRaises(config.ConfigError):
            config.load().theme_css()


class PageUrl(TempHome):
    def test_url_of_a_repo_sync_page(self):
        docs = self.tmp / "docs"
        self.cfg_file.write_text(f'base_url = "https://srv.example:1"\n[roots]\ndocuments = "{docs}"\n')
        for d in (".sync", ".sync/.cache", ".git", ".agents", "node_modules"):
            (docs / "repo" / d).mkdir(parents=True)
            (docs / "repo" / d / "p.html").write_text("<title>P</title>")
        self.assertEqual(self.run_cli("url", str(docs / "repo" / ".sync" / "p.html")).strip(),
                         "https://srv.example:1/documents/repo/.sync/p.html")
        for d in (".sync/.cache", ".git", ".agents", "node_modules"):
            with self.assertRaises(SystemExit, msg=d), contextlib.redirect_stderr(io.StringIO()):
                self.run_cli("url", str(docs / "repo" / d / "p.html"))

    def test_url_follows_symlinks_to_their_target(self):
        """url (and open, which calls it) judges the file a link resolves to, as the server does."""
        docs, outside = self.tmp / "docs", self.tmp / "outside"
        self.cfg_file.write_text(f'base_url = "https://srv.example:1"\n[roots]\ndocuments = "{docs}"\n')
        for d in (docs / "repo" / ".git", docs / "repo" / "pages", outside):
            d.mkdir(parents=True)
            (d / "p.html").write_text("<title>P</title>")
        (docs / "repo" / "to-git.html").symlink_to(".git/p.html")
        (docs / "repo" / "g").symlink_to(".git", target_is_directory=True)
        (docs / "repo" / "out.html").symlink_to(outside / "p.html")
        (docs / "repo" / "ok.html").symlink_to("pages/p.html")
        for link in ("to-git.html", "g/p.html", "out.html"):
            with self.assertRaises(SystemExit, msg=link), contextlib.redirect_stderr(io.StringIO()):
                self.run_cli("url", str(docs / "repo" / link))
        self.assertEqual(self.run_cli("url", str(docs / "repo" / "ok.html")).strip(),
                         "https://srv.example:1/documents/repo/pages/p.html")


class NewPage(TempHome):
    def test_new_with_empty_config(self):
        self.cfg_file.write_text("")
        dest = self.tmp / "out" / "2026-11-11_status.html"
        printed = self.run_cli("new", str(dest), "--title", "Status & next steps")
        self.assertEqual(printed.strip(), str(dest))
        page = dest.read_text()
        base = TEMPLATE_DIR.as_uri()
        self.assertIn(f'href="{base}/report.css"', page)
        self.assertIn(f'src="{base}/report.js"', page)
        self.assertIn(f'href="{base}/favicon.png"', page)
        self.assertIn(f'href="{base}/themes/plain.css"', page)
        self.assertIn('data-doc-id="2026-11-11_status"', page)
        self.assertIn("<title>Status &amp; next steps</title>", page)
        self.assertIn("<h1>Status &amp; next steps</h1>", page)
        self.assertNotIn("data-vim-default", page)
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                self.run_cli("new", str(dest))

    def test_new_with_theme_and_vim_off(self):
        self.cfg_file.write_text('theme = "tum"\nvim_default = false\n')
        dest = self.tmp / "p.html"
        self.run_cli("new", str(dest), "--id", "custom-id")
        page = dest.read_text()
        self.assertIn(f'href="{TEMPLATE_DIR.as_uri()}/themes/tum.css"', page)
        self.assertIn('<html data-vim-default="off"', page)
        self.assertIn('data-doc-id="custom-id"', page)

    def test_sessions(self):
        self.cfg_file.write_text("")
        dest = self.tmp / "s.html"
        with mock.patch.dict(os.environ, {"TIDEMARK_SESSION": "", "PI_SESSION_ID": "pi-1"}):
            self.run_cli("new", str(dest))
            self.assertIn('<meta charset="utf-8">\n<meta name="tidemark-session" content="pi-1">\n', dest.read_text())
            self.assertEqual(self.run_cli("session", str(dest), "--add").split(), ["pi-1"])
        with mock.patch.dict(os.environ, {"TIDEMARK_SESSION": "other-2"}):
            self.assertEqual(self.run_cli("session", str(dest), "--add").split(), ["pi-1", "other-2"])
        self.assertEqual(self.run_cli("session", str(dest), "--add", "x-3").split(), ["pi-1", "other-2", "x-3"])
        self.assertEqual(dest.read_text().count("tidemark-session"), 1)
        plain = self.tmp / "n.html"
        with mock.patch.dict(os.environ, {"TIDEMARK_SESSION": "", "PI_SESSION_ID": "", "AMP_CURRENT_THREAD_ID": ""}):
            self.run_cli("new", str(plain), "--session", "flag-4")
            self.assertEqual(self.run_cli("session", str(plain)).split(), ["flag-4"])
            self.run_cli("new", str(self.tmp / "none.html"))
            self.assertNotIn("tidemark-session", (self.tmp / "none.html").read_text())
        amp = self.tmp / "amp.html"
        with mock.patch.dict(os.environ, {"TIDEMARK_SESSION": "", "PI_SESSION_ID": "", "AMP_CURRENT_THREAD_ID": "T-amp-5"}):
            self.run_cli("new", str(amp))  # an Amp thread
            self.assertEqual(self.run_cli("session", str(amp)).split(), ["T-amp-5"])
        with mock.patch.dict(os.environ, {"TIDEMARK_SESSION": "", "PI_SESSION_ID": "pi-6", "AMP_CURRENT_THREAD_ID": "T-amp-5"}):
            self.assertEqual(self.run_cli("session", str(amp), "--add").split(), ["T-amp-5", "pi-6"])  # a pi run from Amp

    def test_readded_session_moves_to_the_end(self):
        from tidemark.page import add_session, page_sessions
        page = add_session(add_session(add_session('<head>\n<meta charset="utf-8">\n<title>t</title>', "a"), "b"), "c")
        self.assertEqual(page_sessions(page), ["a", "b", "c"])
        moved = add_session(page, "a")
        self.assertEqual(page_sessions(moved), ["b", "c", "a"])  # newest last: Send to agent tries it first
        self.assertEqual(moved.count("tidemark-session"), 1)
        self.assertEqual(add_session(moved, "a"), moved)  # already the newest: unchanged

    def test_subagent_records_its_parent_session(self):
        """A pi-subagents child's bash has PI_SESSION_ID of the child; the page records the parent that dispatched it."""
        from tidemark.page import current_session
        sessions = self.tmp / "sessions"
        sessions.mkdir()
        parent = sessions / "p_01a20000-0000-7000-8000-000000000001.jsonl"
        parent.write_text(json.dumps({"type": "session", "id": "01a20000-0000-7000-8000-000000000001", "cwd": "/x"}) + "\n"
                          + json.dumps({"type": "message", "message": {"role": "system", "content": "You are pi."}}) + "\n")
        child = sessions / "c_01a20000-0000-7000-8000-000000000002.jsonl"
        child.write_text(json.dumps({"type": "session", "id": "01a20000-0000-7000-8000-000000000002", "cwd": "/x",
                                     "parentSession": str(parent)}) + "\n"
                         + json.dumps({"type": "message", "message": {"role": "system", "content": "",
                                       "sections": {"tail": "<sub_agent_context>You are a sub-agent</sub_agent_context>"}}}) + "\n")
        env = {"TIDEMARK_SESSION": "", "PI_SESSION_ID": "01a20000-0000-7000-8000-000000000002", "PI_SESSION_FILE": str(child)}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(current_session(), "01a20000-0000-7000-8000-000000000001")
        with mock.patch.dict(os.environ, {**env, "TIDEMARK_SESSION": "explicit-1"}):
            self.assertEqual(current_session(), "explicit-1")  # what the parent passed wins
        orphan = sessions / "o_01a20000-0000-7000-8000-000000000003.jsonl"
        orphan.write_text(child.read_text().replace(str(parent), str(sessions / "gone.jsonl")))
        with mock.patch.dict(os.environ, {**env, "PI_SESSION_FILE": str(orphan), "AMP_CURRENT_THREAD_ID": "T-amp-1"}):
            self.assertIsNone(current_session())  # never the subagent's own id, nor the Amp thread around its pi
        with mock.patch.dict(os.environ, {**env, "PI_SESSION_ID": "01a20000-0000-7000-8000-000000000001",
                                          "PI_SESSION_FILE": str(parent)}):
            self.assertEqual(current_session(), "01a20000-0000-7000-8000-000000000001")  # a top-level session

    def test_session_goes_after_the_kind_line(self):
        from tidemark.page import add_session
        page = '<head>\n<meta charset="utf-8">\n<meta name="tidemark-kind" content="lesson">\n<title>t</title>'
        self.assertIn('content="lesson">\n<meta name="tidemark-session" content="a">\n<title>', add_session(page, "a"))

    def test_former_name_agent_pages(self):
        """Pages, settings and agents from before the rename to Tidemark keep working."""
        from tidemark.page import add_session, current_session, page_sessions
        head = '<head>\n<meta charset="utf-8">\n<meta name="agent-pages-kind" content="lesson">\n'
        old = head + '<meta name="agent-pages-session" content="a">\n<title>t</title>'
        self.assertEqual(page_sessions(old), ["a"])
        self.assertEqual(add_session(old, "b"), head + '<meta name="tidemark-session" content="a b">\n<title>t</title>')
        self.assertIn('content="lesson">\n<meta name="tidemark-session" content="a">\n<title>', add_session(head + "<title>t</title>", "a"))
        with mock.patch.dict(os.environ, {"TIDEMARK_SESSION": "", "AGENT_PAGES_SESSION": "old-1"}):
            self.assertEqual(current_session(), "old-1")
        xdg = self.tmp / "xdg"
        former = xdg / "agent-pages" / "config.toml"
        former.parent.mkdir(parents=True)
        former.write_text("")
        with mock.patch.dict(os.environ, {"TIDEMARK_CONFIG": "", "XDG_CONFIG_HOME": str(xdg)}):
            self.assertEqual(config.config_path(), former)
            (xdg / "tidemark").mkdir()
            (xdg / "tidemark" / "config.toml").write_text("")
            self.assertEqual(config.config_path(), xdg / "tidemark" / "config.toml")

    def test_lesson_new(self):
        self.cfg_file.write_text(f'lessons_dir = "{self.tmp / "lessons"}"\nlesson_theme = "tum"\n')
        self.run_cli("lesson", "new", "Row vs column", "--title", "Rows", "--date", "2026-11-11")
        d = self.tmp / "lessons" / "2026-11-11_row-vs-column"
        page = (d / "index.html").read_text()
        self.assertIn('href="../_assets/report.css"', page)
        self.assertIn('href="../_assets/themes/tum.css"', page)
        self.assertTrue((d / "lesson.json").is_file())
        self.assertEqual(json.loads((d / "lesson.json").read_text())["status"], "open")  # open, done or archived
        self.assertEqual((self.tmp / "lessons" / "_assets").resolve(), TEMPLATE_DIR.resolve())


class Migration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.old = self.tmp / "old-template"
        self.old.mkdir()
        old = self.old.as_uri()
        self.root = self.tmp / "docs"
        self.page = self.root / "a" / "report.html"
        self.page.parent.mkdir(parents=True)
        self.original = (
            f'<link rel="icon" href="{old}/favicon.png">\n<link rel="stylesheet" href="{old}/report.css">\n'
            f'<script src="{old}/report.js"></script>\n<img src="{old}/gone.png">\n'
        )
        self.page.write_text(self.original)
        self.lesson = self.root / "lessons" / "2026-11-04_x" / "index.html"
        self.lesson.parent.mkdir(parents=True)
        self.lesson.write_text('<link rel="stylesheet" href="../_assets/theme-tum.css">\n')
        skipped = self.root / "app" / "node_modules" / "pkg" / "index.html"
        skipped.parent.mkdir(parents=True)
        skipped.write_text(f'<link href="{old}/report.css">')
        (self.root / "plain.html").write_text("<p>no template</p>")

    def tearDown(self):
        self._tmp.cleanup()

    def test_dry_run_changes_nothing(self):
        changed = migrate.migrate([self.root], self.old, TEMPLATE_DIR, dry_run=True, backup=None)
        self.assertEqual(sorted(p for p, n, _ in changed if n), sorted([self.page, self.lesson]))
        self.assertEqual(self.page.read_text(), self.original)

    def test_rewrite_with_backup(self):
        backup = self.tmp / "backup"
        changed = migrate.migrate([self.root], self.old, TEMPLATE_DIR, dry_run=False, backup=backup)
        counts = {p: n for p, n, _ in changed}
        self.assertEqual(counts, {self.page: 3, self.lesson: 1})
        text = self.page.read_text()
        new = TEMPLATE_DIR.as_uri()
        self.assertIn(f'href="{new}/report.css"', text)
        self.assertIn(f'src="{new}/report.js"', text)
        self.assertIn(f'href="{new}/favicon.png"', text)
        self.assertIn(f'src="{self.old.as_uri()}/gone.png"', text)  # no such file in the new template: left alone
        self.assertEqual(self.lesson.read_text(), '<link rel="stylesheet" href="../_assets/themes/tum.css">\n')
        self.assertEqual((backup / self.page.relative_to("/")).read_text(), self.original)
        node = self.root / "app" / "node_modules" / "pkg" / "index.html"
        self.assertIn(self.old.as_uri(), node.read_text())
        again = migrate.migrate([self.root], self.old, TEMPLATE_DIR, dry_run=False, backup=None)
        self.assertEqual([p for p, n, _ in again if n], [])

    def test_several_old_folders(self):
        older = self.tmp / "side-projects" / "pages" / "template"  # the repo before its rename
        page = self.root / "b" / "plan.html"
        page.parent.mkdir(parents=True)
        page.write_text(f'<link rel="stylesheet" href="{older.as_uri()}/report.css">\n')
        changed = migrate.migrate([self.root], [self.old, older], TEMPLATE_DIR, dry_run=False, backup=None)
        counts = {p: n for p, n, _ in changed}
        self.assertEqual(counts, {self.page: 3, self.lesson: 1, page: 1})
        self.assertEqual(page.read_text(), f'<link rel="stylesheet" href="{TEMPLATE_DIR.as_uri()}/report.css">\n')
        self.assertEqual(migrate.default_old()[1], Path.home() / "code/side-projects/pages/template")
        self.assertEqual(migrate.default_old()[2], Path.home() / "code/side-projects/agent-pages/template")

    def test_meta_names_from_before_tidemark(self):
        page = self.root / "c" / "lesson.html"
        page.parent.mkdir(parents=True)
        page.write_text('<meta name="agent-pages-kind" content="lesson">\n<meta name="agent-pages-session" content="a">\n')
        changed = migrate.migrate([self.root], self.old, TEMPLATE_DIR, dry_run=False, backup=None)
        self.assertEqual({p: n for p, n, _ in changed}[page], 2)
        self.assertEqual(page.read_text(), '<meta name="tidemark-kind" content="lesson">\n<meta name="tidemark-session" content="a">\n')

    def test_rewrite_keeps_the_modification_time(self):
        past = 1_700_000_000_123_456_789  # 2023-11-14, with nanoseconds
        os.utime(self.page, ns=(past, past))
        migrate.migrate([self.root], self.old, TEMPLATE_DIR, dry_run=False, backup=None)
        self.assertIn(f'href="{TEMPLATE_DIR.as_uri()}/report.css"', self.page.read_text())
        self.assertEqual(self.page.stat().st_mtime_ns, past)  # the page keeps its date in the lists


if __name__ == "__main__":
    unittest.main()


_bspec = importlib.util.spec_from_file_location("bundle", TEMPLATE_DIR / "bundle.py")
bundle = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(bundle)


class Bundle(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        (self.tmp / "fig.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
        t = TEMPLATE_DIR.as_uri()
        self.page = self.tmp / "page.html"
        self.page.write_text(
            f'<link rel="icon" href="{t}/favicon.png">\n<link rel="stylesheet" href="{t}/report.css">\n'
            f'<img src="fig.png"><img src="{(self.tmp / "fig.png").as_uri()}"><img src="https://x.org/a.png">\n'
            f'<img src="gone.png">\n<script src="{t}/report.js"></script>\n'
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_fonts_and_local_images_become_data_uris(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            html = bundle.bundle(self.page)
        self.assertNotIn('url("fonts/', html)
        self.assertIn("data:font/woff2;base64,", html)
        self.assertEqual(html.count('<img src="data:image/png;base64,'), 2)
        self.assertIn('<img src="https://x.org/a.png">', html)
        self.assertIn('<img src="gone.png">', html)
        self.assertIn("gone.png", err.getvalue())
        self.assertNotIn(TEMPLATE_DIR.as_uri(), html)
