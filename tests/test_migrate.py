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


if __name__ == "__main__":
    unittest.main()
