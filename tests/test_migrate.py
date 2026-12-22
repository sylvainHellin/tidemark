"""`tidemark migrate`: the ordered one-time steps on the data folder, run by scripts/deploy.sh with the server stopped.
The steps are fakes in migrate.STEPS; the config, the data folder and the pages are real files in a temporary folder.

    uv run python -m unittest tests.test_migrate
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidemark import cli, migrate


class Migrate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.page = self.home / "docs" / "page.html"
        self.page.parent.mkdir()
        self.page.write_text("old")
        self.lessons = self.home / "lessons"
        self.data = self.lessons / "_data"
        self.done = self.data / "migrations.json"
        conf = self.home / "config.toml"
        conf.write_text(f'lessons_dir = "{self.lessons}"\n[roots]\ndocuments = "{self.page.parent}"\n')
        env = mock.patch.dict(os.environ, {"TIDEMARK_CONFIG": str(conf)})
        env.start()
        self.addCleanup(env.stop)
        self.ran: list[str] = []

    def step(self, name: str, fail: bool = False) -> migrate.Step:
        def run(cfg):
            self.ran.append(name)
            if fail:
                raise RuntimeError("no such luck")
            self.page.write_text(self.page.read_text() + f" {name}")
        return migrate.Step(name, f"what {name} does", files=lambda cfg: [self.page], run=run)

    def migrate(self, steps: list[migrate.Step], *argv: str) -> tuple[int, str, str]:
        """The exit code, stdout and stderr of `tidemark migrate` with these steps."""
        out, err, code = io.StringIO(), io.StringIO(), 0
        with mock.patch.object(migrate, "STEPS", steps), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(["migrate", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def recorded(self) -> list[str]:
        return [d["id"] for d in json.loads(self.done.read_text())["done"]]

    def test_steps_run_once_in_list_order(self):
        steps = [self.step("b-first"), self.step("a-second")]
        self.assertEqual(self.migrate(steps)[0], 0)
        self.assertEqual(self.page.read_text(), "old b-first a-second")
        self.assertEqual(self.recorded(), ["b-first", "a-second"])
        self.assertEqual(self.migrate([*steps, self.step("c-later")])[0], 0)
        self.assertEqual(self.ran, ["b-first", "a-second", "c-later"])
        self.assertEqual(self.recorded(), ["b-first", "a-second", "c-later"])

    def test_a_failed_step_stops_the_run_and_runs_again(self):
        bad = self.step("bad", fail=True)
        code, _, err = self.migrate([self.step("good"), bad, self.step("after")])
        self.assertEqual(code, 1)
        self.assertEqual(err.splitlines()[-1], "tidemark migrate: step bad failed: no such luck")
        self.assertEqual((self.ran, self.recorded()), (["good", "bad"], ["good"]))
        self.assertEqual(self.migrate([self.step("good"), self.step("bad"), self.step("after")])[0], 0)
        self.assertEqual(self.ran, ["good", "bad", "bad", "after"])

    def test_list_prints_the_pending_steps_and_writes_nothing(self):
        self.migrate([self.step("one")])
        before = self.done.read_bytes(), self.page.read_bytes()
        steps = [self.step("one"), self.step("two")]
        code, out, _ = self.migrate(steps, "--list")
        self.assertEqual((code, out), (0, f"two: what two does\n  {self.page}\n"))
        code, out, _ = self.migrate(steps, "--list", "--json")
        self.assertEqual((code, json.loads(out)), (0, {
            "data_dir": str(self.data), "roots": [str(self.page.parent), str(self.lessons)],
            "pending": [{"id": "two", "title": "what two does", "files": [str(self.page)]}]}))
        self.assertEqual((self.done.read_bytes(), self.page.read_bytes()), before)
        self.assertEqual(self.ran, ["one"])

    def test_nothing_pending_leaves_the_data_folder_alone(self):
        self.assertEqual(self.migrate([]), (0, "", ""))
        self.assertFalse(self.data.exists())

    def test_a_configured_data_dir_holds_the_record(self):
        conf, state = Path(os.environ["TIDEMARK_CONFIG"]), self.home / "state"
        conf.write_text(f'data_dir = "{state}"\n' + conf.read_text())
        self.assertEqual(self.migrate([self.step("one")])[0], 0)
        self.assertEqual([p.name for p in state.iterdir()], ["migrations.json"])
        self.assertFalse(self.data.exists())
        self.assertEqual(json.loads(self.migrate([], "--list", "--json")[1])["data_dir"], str(state))

    def test_an_unreadable_record_runs_nothing(self):
        self.data.mkdir(parents=True)
        for text in ("{", "[]", '{"done": [1]}'):
            self.done.write_text(text)
            for argv in ((), ("--list",)):
                with self.subTest(text=text, argv=argv):
                    code, _, err = self.migrate([self.step("one")], *argv)
                    self.assertEqual(code, 1)
                    self.assertIn(str(self.done), err.splitlines()[-1])
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
