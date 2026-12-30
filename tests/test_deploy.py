"""scripts/deploy.sh and the dist swap of scripts/build-ui.sh, run for real on a temporary checkout with a remote.

Real: both scripts, git, curl, jq, `tidemark migrate`, the data folder and the pages. Fake, as programs first on PATH:
systemctl (a file with the state), pnpm (the build copies main.tsx), syncthing (its CLI, which resumes a folder) and uv
(it runs `tidemark migrate` in this Python, with the steps in the steps.py of the version it is asked to run). An HTTP
server here is both the service and Syncthing.
On macOS, which has no flock and BSD versions of realpath and cp, small programs stand in for the GNU ones.

    uv run python -m unittest tests.test_deploy
"""

from __future__ import annotations

import contextlib
import fcntl
import http.server
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

STUBS = {
    # `start` logs which version it starts, from the sources and from dist. As the unit's ExecCondition, it starts
    # nothing while a backup is unfinished, unless a deploy is running.
    "systemctl": """
        import fcntl, os
        from pathlib import Path
        fake, checkout = Path(os.environ["FAKE"]), Path(os.environ["TIDEMARK_CHECKOUT"])
        state, verb = fake / "service", sys.argv[2]

        def refused():
            tidemark = Path(os.environ["TIDEMARK_STATE"])
            try:
                fcntl.flock(open(tidemark / "deploy.lock"), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return any(not (c.parent / "outcome").exists() for c in tidemark.glob("backups/*/commit"))

        assert sys.argv[1] == "--user" and sys.argv[-1] == "tidemark-test.service", sys.argv
        if verb == "show":
            print(f"uv run --project {checkout} tidemark serve --port {os.environ['TIDEMARK_PORT']} ;")
        elif verb == "is-active":
            print(state.read_text())
            sys.exit(state.read_text() != "active")
        elif verb == os.environ.get("FAKE_KILL_ON"):
            os.kill(os.getppid(), 9)
        elif verb != "start" or not refused():
            state.write_text({"start": "active", "stop": "inactive"}[verb])
            versions = [(checkout / "apps/ui" / f).read_text() for f in ("src/main.tsx", "dist/index.html")]
            with open(fake / "events", "a") as f:
                print(verb, *(versions if verb == "start" else []), file=f)
        """,
    "uv": """
        import os
        from pathlib import Path
        args = sys.argv[1:]
        if args[0] == "sync":
            sys.exit()
        if args[:2] == ["run", "--no-project"]:
            os.execv(sys.executable, [sys.executable, *args[2:]])
        from tidemark import cli, migrate
        project, command = Path(args[args.index("--project") + 1]), args[args.index("tidemark") + 1:]
        if "--list" not in command:
            with open(Path(os.environ["FAKE"], "events"), "a") as f:
                print(*command, file=f)
        steps = {}
        exec((project / "steps.py").read_text(), steps)
        migrate.STEPS = steps["STEPS"]
        cli.main(command)
        """,
    "pnpm": """
        from pathlib import Path
        ui, args = Path(sys.argv[2]), sys.argv[3:]
        if args[0] == "install":
            (ui / "node_modules").mkdir(exist_ok=True)
        else:
            out, source = Path(args[args.index("--outDir") + 1]), (ui / "src/main.tsx").read_text()
            out.mkdir()
            (out / "index.html").write_text(source)
            sys.exit("syntax error" in source)
        """,
    "syncthing": """
        import json, os, urllib.request
        assert sys.argv[1:4] == ["cli", "config", "folders"] and sys.argv[5:] == ["paused", "set", "false"], sys.argv
        urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{os.environ['TIDEMARK_PORT']}/rest/config/folders/{sys.argv[4]}", method="PATCH",
            data=json.dumps({"paused": False}).encode(), headers={"X-API-Key": "secret"}))
        """,
}
GNU_STUBS = {
    "flock": """
        import fcntl
        assert sys.argv[1] == "-n", sys.argv
        try:
            fcntl.flock(int(sys.argv[2]), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(1)
        """,
    "realpath": """
        import os
        assert sys.argv[1] == "-m", sys.argv
        print(*map(os.path.realpath, sys.argv[2:]), sep="\\n")
        """,

    "cp": """
        import os
        from pathlib import Path
        *options, source, target = sys.argv[1:]
        if "--parents" in options:
            target += source
            Path(target).parent.mkdir(parents=True, exist_ok=True)
        if "--remove-destination" in options:
            Path(target).unlink(missing_ok=True)
        if "-aT" in options and Path(source).is_dir():
            source += "/."
        os.execv("/bin/cp", ["cp", "-a", source, target])
        """,
}

# Writes a page, creates another and changes _data, then does what THEN says.
STEP = """
import os, signal
from tidemark.migrate import Step

def files(cfg):
    return [cfg.roots["documents"] / name for name in ("page.html", "new/created.html")]

def run(cfg):
    page, created = files(cfg)
    page.write_text("migrated")
    created.parent.mkdir(exist_ok=True)
    created.write_text("created")
    (cfg.data_dir / "items.json").write_text("migrated")
    (cfg.data_dir / "added.json").write_text("added")
    THEN

STEPS = [Step("fake", "a fake step", files, run)]
"""
FAILS = 'raise RuntimeError("no such luck")'
KILLS = "os.kill(os.getppid(), signal.SIGKILL); os._exit(1)"  # deploy.sh and the step, as a power loss would


class Handler(http.server.BaseHTTPRequestHandler):
    """The service's /api/items while systemctl has it running, and the part of Syncthing's REST API the script calls."""

    def reply(self, code: int, body=None):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        t: Deploy = self.server.test
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/api/items":
            answers = t.service.read_text() == "active" and t.version() not in t.mute
            return self.reply(200 if answers else 503)
        if self.headers["X-API-Key"] != "secret":
            return self.reply(403)
        path = self.path.removeprefix("/rest/")
        if path == "config/folders":
            return self.reply(200, [{"id": i, **f} for i, f in t.folders.items()])
        if self.command == "PATCH":
            folder, paused = path.removeprefix("config/folders/"), json.loads(body)["paused"]
            if folder in t.stuck and not paused:
                return self.reply(t.stuck[folder])
            t.folders[folder]["paused"] = paused
            with t.events.open("a") as f:
                print("pause" if paused else "resume", folder, file=f)
        if path.startswith("config/folders/"):
            return self.reply(200, t.folders[path.removeprefix("config/folders/")])
        return self.reply(200, {"state": "idle", "needTotalItems": 0})

    do_PATCH = do_POST = do_GET

    def log_message(self, *args):
        pass


class Deploy(unittest.TestCase):
    """The checkout runs v1, and so does its remote until release()."""

    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = home = Path(tmp.name).resolve()
        self.dev, self.checkout, self.state = home / "dev", home / "checkout", home / "state"
        self.docs, self.data = home / "docs", home / "lessons" / "_data"
        for folder in (home / "bin", home / "fake", self.docs, self.data):
            folder.mkdir(parents=True)
        (self.docs / "page.html").write_text("page")
        (self.data / "items.json").write_text("items")
        (home / "config.toml").write_text(f'lessons_dir = "{self.data.parent}"\n[roots]\ndocuments = "{self.docs}"\n')
        self.service, self.events = home / "fake" / "service", home / "fake" / "events"
        self.service.write_text("active")
        self.events.touch()
        for name, code in (STUBS | (GNU_STUBS if sys.platform == "darwin" else {})).items():
            stub = home / "bin" / name
            body = "\n".join(line.removeprefix(" " * 8) for line in code.splitlines())
            stub.write_text(f"#!{sys.executable}\nimport sys{body}\n")
            stub.chmod(0o755)

        self.mute: set[str] = set()  # versions that start but do not answer
        self.stuck: dict[str, int] = {}  # folders Syncthing does not resume, and the status it answers with
        self.folders = {"documents": {"path": str(self.docs), "paused": False},
                        "lessons": {"path": "~/lessons", "paused": False},
                        "music": {"path": str(home / "music"), "paused": False}}
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.test = self
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_port
        (home / "syncthing.xml").write_text(f"<configuration>\n<gui>\n<address>127.0.0.1:{port}</address>\n"
                                            "<apikey>secret</apikey>\n</gui>\n</configuration>\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("TIDEMARK_", "GIT_"))} | {
            "HOME": str(home), "PATH": f"{home / 'bin'}:{os.environ['PATH']}", "FAKE": str(home / "fake"),
            "TIDEMARK_CHECKOUT": str(self.checkout), "TIDEMARK_UNIT": "tidemark-test.service",
            "TIDEMARK_PORT": str(port), "TIDEMARK_STATE": str(self.state), "TIDEMARK_WAIT": "2",
            "TIDEMARK_CONFIG": str(home / "config.toml"), "SYNCTHING_CONFIG": str(home / "syncthing.xml"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}

        self.sh("git", "init", "-q", "--bare", "-b", "main", home / "origin.git")
        self.sh("git", "clone", "-q", home / "origin.git", self.dev)
        for name in ("scripts/deploy.sh", "scripts/build-ui.sh", "scripts/ui_inputs.py"):
            (self.dev / name).parent.mkdir(exist_ok=True)
            shutil.copy2(REPO / name, self.dev / name)
        (self.dev / ".gitignore").write_text("dist/\nnode_modules/\n")
        (self.dev / "apps" / "ui" / "src").mkdir(parents=True)
        self.release("v1")
        self.sh("git", "clone", "-q", home / "origin.git", self.checkout)
        self.sh(self.checkout / "scripts" / "build-ui.sh")
        self.addCleanup(self.remove_worktrees)
        self.before = self.snapshot()

    def sh(self, *cmd) -> str:
        return subprocess.run(cmd, env=self.env, check=True, capture_output=True, text=True).stdout

    def worktrees(self) -> list[Path]:
        """Those of the checkout besides itself."""
        lines = self.sh("git", "-C", self.checkout, "worktree", "list", "--porcelain").splitlines()
        return [Path(w.removeprefix("worktree ")) for w in lines if w.startswith("worktree ")][1:]

    def remove_worktrees(self):
        """What a killed deploy leaves in /var/tmp."""
        for w in self.worktrees():
            shutil.rmtree(w.parent)

    def release(self, version: str, step: str | None = None):
        """Push `version` to the remote, with a migrate step that ends in the statement `step`."""
        (self.dev / "apps" / "ui" / "src" / "main.tsx").write_text(version)
        (self.dev / "steps.py").write_text("STEPS = []" if step is None else STEP.replace("THEN", step))
        self.sh("git", "-C", self.dev, "add", ".")
        self.sh("git", "-C", self.dev, "commit", "-qm", version)
        self.sh("git", "-C", self.dev, "push", "-q", "origin", "HEAD:main")

    def version(self) -> str:
        return (self.checkout / "apps" / "ui" / "src" / "main.tsx").read_text()

    def snapshot(self) -> dict[str, str]:
        """The commit, and every file of dist, the pages and the lessons folder."""
        files = {str(f.relative_to(self.home)): f.read_text() for top in
                 (self.checkout / "apps" / "ui" / "dist", self.docs, self.data.parent)
                 for f in sorted(top.rglob("*")) if f.is_file()}
        return {"commit": self.sh("git", "-C", self.checkout, "rev-parse", "HEAD").strip(), **files}

    def deploy(self, **env: str) -> subprocess.CompletedProcess:
        time.sleep(1 - time.time() % 1)  # a backup is named by its second, and the fake build takes less than one
        self.events.write_text("")
        return subprocess.run([self.checkout / "scripts" / "deploy.sh"], env=self.env | env, capture_output=True,
                              text=True, timeout=60)

    def happened(self) -> list[str]:
        """What the last deploy did to the service, Syncthing and the data, in order."""
        return self.events.read_text().splitlines()

    def paused(self) -> list[str]:
        return [i for i, f in self.folders.items() if f["paused"]]

    def assert_as_before(self, ran: subprocess.CompletedProcess):
        """The deploy failed and left v1 running on the files as they were, with nothing paused or left over."""
        self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertEqual(self.snapshot(), self.before, ran.stdout + ran.stderr)
        self.assertEqual(self.service.read_text(), "active")
        self.assertEqual(self.paused(), [])
        self.assertFalse((self.state / "syncthing-paused").exists())
        self.assertEqual(self.worktrees(), [])

    def test_a_deploy_twice_runs_the_step_once_and_ends_unchanged(self):
        self.release("v2", step="pass")
        ran = self.deploy()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertEqual(self.happened(), ["pause documents", "pause lessons", "stop", "migrate", "start v2 v2",
                                           "resume documents", "resume lessons"])
        after = self.snapshot()
        self.assertEqual((after["docs/page.html"], after["docs/new/created.html"], after["lessons/_data/items.json"]),
                         ("migrated", "created", "migrated"))
        stamp = self.sh(sys.executable, self.checkout / "scripts" / "ui_inputs.py")
        self.assertEqual(after["checkout/apps/ui/dist/.inputs-sha256"], stamp)
        [backup] = (self.state / "backups").iterdir()
        self.assertEqual((backup / "_data" / "items.json").read_text(), "items")
        self.assertEqual(Path(f"{backup}/files{self.docs}/page.html").read_text(), "page")

        again = self.deploy()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.snapshot(), after)
        self.assertEqual(self.happened(), ["stop", "start v2 v2"])
        self.assertEqual((self.paused(), self.worktrees()), ([], []))

    def assert_waits_for_the_operator(self, ran: subprocess.CompletedProcess, doing: str) -> Path:
        """The deploy failed, stopped the service, left both folders paused and said how to go back. The last backup."""
        self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertEqual((self.service.read_text(), self.paused()), ("inactive", ["documents", "lessons"]))
        self.assertNotIn("resume documents", self.happened())
        backup = max((self.state / "backups").iterdir())
        self.assertFalse((backup / "outcome").exists())
        self.assertIn(f"FAILED {doing}", ran.stderr)
        self.assertIn(f"backup: {backup} ({(backup / 'commit').read_text().strip()} ran before)\n", ran.stderr)
        self.assertIn((backup / "restore.sh").read_text(), ran.stderr)
        self.assertIn("STILL PAUSED: documents lessons\n", ran.stderr)
        return backup

    def test_a_step_that_fails_leaves_the_files_and_its_restore_script_puts_them_back(self):
        self.release("v2", step='(page.parent / "new" / "mine.html").write_text("mine"); ' + FAILS)
        ran = self.deploy()
        backup = self.assert_waits_for_the_operator(ran, "running the migrate steps")
        self.assertIn("no such luck", ran.stderr)
        self.assertEqual(self.worktrees(), [])
        self.assertEqual(self.happened(), ["pause documents", "pause lessons", "stop", "migrate", "stop"])
        left = self.snapshot()
        self.assertEqual((left["docs/page.html"], left["docs/new/created.html"], left["lessons/_data/items.json"]),
                         ("migrated", "created", "migrated"))
        self.assertEqual((backup / "created").read_text(), f"{self.docs}/new/created.html\n")

        restore = ["bash", backup / "restore.sh"]
        self.sh(*restore)
        new = {"docs/new/created.html": "created", "docs/new/mine.html": "mine"}  # the operator's to delete
        self.assertEqual(self.snapshot(), self.before | new)
        self.assertEqual((self.service.read_text(), self.paused()), ("active", []))
        [replaced] = backup.glob("replaced.*")
        self.assertEqual((replaced / "_data" / "items.json").read_text(), "migrated")
        self.sh(*restore)
        self.assertEqual(self.snapshot(), self.before | new)

        self.release("v3", step="pass")
        ran = self.deploy()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_every_restore_moves_what_it_replaces_to_a_folder_of_its_own(self):
        self.release("v2", step=FAILS)
        steps = self.dev / "steps.py"  # two steps write the same page
        steps.write_text(steps.read_text().replace("files, run)]", 'files, run), Step("again", "again", files, run)]'))
        self.sh("git", "-C", self.dev, "commit", "-qam", "two steps")
        self.sh("git", "-C", self.dev, "push", "-q", "origin", "HEAD:main")
        backup = self.assert_waits_for_the_operator(self.deploy(), "running the migrate steps")

        seen: set[Path] = set()
        for edit in ("after the failure", "between two runs"):
            with self.subTest(edit=edit):
                for file in (self.docs / "page.html", self.data / "items.json", self.data / "new.json",
                             self.checkout / "apps" / "ui" / "dist" / "index.html"):
                    file.write_text(edit)
                said = self.sh("bash", backup / "restore.sh")
                self.assertEqual(self.snapshot(), self.before | {"docs/new/created.html": "created"})
                [replaced] = set(backup.glob("replaced.*")) - seen
                self.assertIn(f"{replaced}\n", said)
                for file in (f"files{self.docs}/page.html", "_data/items.json", "_data/new.json", "dist/index.html"):
                    self.assertEqual((replaced / file).read_text(), edit)
                seen.add(replaced)

    def test_a_second_restore_that_fails_halfway_leaves_the_backup_unfinished(self):
        self.release("v2", step=FAILS)
        backup = self.assert_waits_for_the_operator(self.deploy(), "running the migrate steps")
        self.sh("bash", backup / "restore.sh")
        Path(f"{backup}/files{self.docs}/page.html").unlink()
        self.assertNotEqual(subprocess.run(["bash", backup / "restore.sh"], env=self.env, capture_output=True).returncode, 0)
        ran = self.deploy()
        self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn(f"unfinished backup: {backup} ", ran.stderr)

    def test_a_restore_script_that_was_cut_off_refuses(self):
        self.release("v2", step=FAILS)
        backup = self.assert_waits_for_the_operator(self.deploy(), "running the migrate steps")
        script, left = backup / "restore.sh", self.snapshot()
        whole = script.read_text()
        first, *lines = whole.splitlines(keepends=True)
        ends = [*range(1, len(first)), *(len(first) + sum(map(len, lines[:n])) for n in range(len(lines)))]
        self.events.write_text("")
        for end in ends:
            script.write_text(whole[:end])
            ran = subprocess.run(["bash", script], env=self.env, capture_output=True, text=True, errors="replace")
            self.assertNotEqual(ran.returncode, 0, whole[:end])
        self.assertIn("cut off", ran.stderr)
        self.assertEqual((self.happened(), self.snapshot(), [*backup.glob("replaced.*")]), ([], left, []))

    def test_a_deploy_killed_as_its_steps_start_leaves_a_whole_restore_script(self):
        self.release("v2", step=KILLS)
        cat = self.home / "bin" / "cat"  # kills a deploy that still writes once the steps have started
        cat.write_text('#!/bin/bash\nif compgen -G "$TIDEMARK_STATE/backups/*/steps-started" >/dev/null; then kill -9 $PPID; fi\n'
                       'exec /bin/cat "$@"\n')
        cat.chmod(0o755)
        self.assertEqual(self.deploy().returncode, -signal.SIGKILL)
        cat.unlink()
        [backup] = (self.state / "backups").iterdir()
        self.sh("bash", backup / "restore.sh")
        self.assertEqual((self.snapshot(), self.service.read_text()),
                         (self.before | {"docs/new/created.html": "created"}, "active"))

    def test_a_migrated_version_that_does_not_answer_is_stopped_and_nothing_is_put_back(self):
        self.release("v2", step="pass")
        self.mute = {"v2"}
        ran = self.deploy()
        self.assert_waits_for_the_operator(ran, "waiting for the new version to answer")
        self.assertIn("no 200 from", ran.stderr)
        self.assertEqual(self.happened(), ["pause documents", "pause lessons", "stop", "migrate", "start v2 v2", "stop"])
        self.assertEqual((self.version(), self.snapshot()["docs/page.html"]), ("v2", "migrated"))

    def test_a_failure_before_the_steps_offers_only_the_code_to_put_back(self):
        self.release("v2", step="pass")
        steps = self.dev / "steps.py"  # the second list, once the service is stopped, fails
        steps.write_text(steps.read_text().replace("def files(cfg):", "def files(cfg):\n    if Path(os.environ['FAKE'], "
                         "'service').read_text() == 'inactive': raise OSError('disk gone')").replace(
                         "import os, signal", "import os, signal\nfrom pathlib import Path"))
        self.sh("git", "-C", self.dev, "commit", "-qam", "v2 steps")
        self.sh("git", "-C", self.dev, "push", "-q", "origin", "HEAD:main")
        ran = self.deploy()
        backup = self.assert_waits_for_the_operator(ran, "backing up the data")
        self.assertIn("disk gone", ran.stderr)
        self.assertNotIn("migrate", self.happened())
        (self.data / "items.json").write_text("after the failure")
        self.sh("bash", backup / "restore.sh")
        self.assertEqual(self.snapshot(), self.before | {"lessons/_data/items.json": "after the failure"})
        self.assertEqual((self.service.read_text(), self.paused()), ("active", []))

    def test_a_code_deploy_that_does_not_answer_puts_the_old_version_back(self):
        self.release("v2")
        self.mute = {"v2"}
        self.assert_as_before(self.deploy())
        self.assertEqual(self.happened(), ["stop", "start v2 v2", "stop", "start v1 v1"])
        [backup] = (self.state / "backups").iterdir()
        self.assertIn("rolled back to", (backup / "outcome").read_text())

    def test_an_old_app_that_cannot_be_put_back_stays_in_the_backup(self):
        self.release("v2")
        self.mute = {"v2"}
        mv = self.home / "bin" / "mv"  # fails on the way back only: the new app comes from the worktree src/
        mv.write_text(f'#!/bin/bash\n[[ $2 == "{self.checkout}/apps/ui/dist" && $1 != */src/* ]] && exit 1\n'
                      'exec /bin/mv "$@"\n')
        mv.chmod(0o755)
        ran = self.deploy()
        self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        [backup] = (self.state / "backups").iterdir()
        self.assertEqual((backup / "dist" / "index.html").read_text(), "v1")
        self.assertFalse((backup / "outcome").exists())
        self.assertIn("COULD NOT GO BACK", ran.stderr)

        ran = self.deploy()
        self.assertIn(f"unfinished backup: {backup} ", ran.stderr)
        self.assertEqual(self.happened(), [])

    def test_a_build_that_fails_never_stops_the_service(self):
        self.release("v2 syntax error", step="pass")
        ran = self.deploy()
        self.assert_as_before(ran)
        self.assertIn("the app build failed", ran.stderr)
        self.assertEqual(self.happened(), [])

    def test_what_a_killed_deploy_left_is_reported_before_anything_can_end_the_next(self):
        self.release("v2", step=KILLS)
        self.assertEqual(self.deploy().returncode, -signal.SIGKILL)
        self.assertEqual((self.paused(), self.service.read_text()), (["documents", "lessons"], "inactive"))
        (self.checkout / "steps.py").write_text("# changed by hand")
        ran = self.deploy(TIDEMARK_PROCEED="1")
        self.assertNotEqual(ran.returncode, 0)
        self.assertIn("still paused from a deploy that was cut off: documents lessons\n", ran.stderr)
        self.assertIn("tidemark-test.service is inactive\n", ran.stderr)
        self.assertIn("has uncommitted changes", ran.stderr)
        self.assertEqual(self.happened(), [])

    def test_an_unfinished_backup_stops_the_next_deploy_until_told_to_proceed(self):
        self.release("v2", step=KILLS)
        self.deploy()
        [unfinished] = (self.state / "backups").iterdir()
        self.assertEqual((unfinished / "commit").read_text().strip(), self.before["commit"])
        self.assertEqual((unfinished / "_data" / "items.json").read_text(), "items")
        half_migrated = self.snapshot()

        def assert_stops():
            ran = self.deploy()
            self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertIn(f"unfinished backup: {unfinished} ({self.before['commit'][:7]} ran before; the migrate steps "
                          "had started)\n", ran.stderr)
            self.assertIn("TIDEMARK_PROCEED=1", ran.stderr)
            self.assertEqual((self.happened(), self.snapshot()), ([], half_migrated))
        assert_stops()

        self.release("v3 syntax error", step="pass")  # fails before the stop: the folders stay paused all the same
        self.assertNotEqual(self.deploy(TIDEMARK_PROCEED="1").returncode, 0)
        self.assertEqual((self.happened(), self.paused()), ([], ["documents", "lessons"]))
        assert_stops()

        for version, step in (("v4", FAILS), ("v5", None)):  # v5 has no step, yet the files wait for the operator
            self.release(version, step)
            self.mute = {"v5"}
            ran = self.deploy(TIDEMARK_PROCEED="1")
            backup = self.assert_waits_for_the_operator(ran, "")
            self.assertIn(f"earlier unfinished backup: {unfinished}\n", ran.stderr)
        self.sh("bash", backup / "restore.sh")  # goes back to files an earlier deploy left: not for the service yet
        self.assertEqual((self.service.read_text(), self.paused()), ("inactive", ["documents", "lessons"]))
        half_migrated = self.snapshot()
        assert_stops()

        self.release("v6", step="pass")
        ran = self.deploy(TIDEMARK_PROCEED="1")
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertEqual((self.version(), self.service.read_text(), self.paused()), ("v6", "active", []))
        ran = self.deploy()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_a_deploy_killed_before_its_steps_says_that_the_data_is_as_it_was(self):
        self.release("v2")
        self.assertEqual(self.deploy(FAKE_KILL_ON="start").returncode, -signal.SIGKILL)
        ran = self.deploy()
        self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn(f"({self.before['commit'][:7]} ran before; no migrate step had started, the data is as it was)\n",
                      ran.stderr)
        self.assertEqual(self.happened(), [])

    def test_a_deploy_rolled_back_does_not_stop_the_next(self):
        self.release("v2")
        self.mute = {"v2"}
        self.deploy()
        self.release("v3", step="pass")
        ran = self.deploy()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertEqual(self.happened()[2:5], ["stop", "migrate", "start v3 v3"])

    def test_a_signal_during_the_steps_leaves_everything_to_the_operator(self):
        self.release("v2", step="os.kill(os.getppid(), signal.SIGTERM)")
        ran = self.deploy()
        self.assert_waits_for_the_operator(ran, "running the migrate steps")
        self.assertEqual((ran.returncode, self.happened()[-1]), (143, "stop"))

    def test_a_signal_once_the_new_version_answers_changes_nothing(self):
        """The reader of its output stops reading, so the deploy waits in its last line, where the signal comes."""
        self.release("v2")
        read, write = os.pipe()
        with open(read, "rb") as out:
            deploy = subprocess.Popen([self.checkout / "scripts" / "deploy.sh"], env=self.env, stdout=write,
                                      stderr=subprocess.PIPE, text=True)
            self.assertIn(b"building", out.readline())
            os.set_blocking(write, False)
            with contextlib.suppress(BlockingIOError):
                while True:
                    os.write(write, b"\n")
            os.set_blocking(write, True)
            os.close(write)
            end = time.time() + 30
            while not list(self.state.glob("backups/*/outcome")) and time.time() < end:
                time.sleep(0.05)
            deploy.send_signal(signal.SIGTERM)
            said = out.read().decode()
            err = deploy.communicate(timeout=30)[1]
        self.assertEqual((deploy.returncode, err), (0, ""))
        self.assertIn("answers on port", said)
        self.assertEqual((self.version(), self.happened()), ("v2", ["stop", "start v2 v2"]))

    def test_a_second_deploy_at_the_same_time_does_nothing(self):
        self.release("v2")
        self.state.mkdir()
        with (self.state / "deploy.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            ran = self.deploy()
            self.assertEqual((ran.returncode, ran.stderr), (1, "deploy: another deploy is running\n"))
            self.assertEqual((self.happened(), self.snapshot()), ([], self.before))
        ran = self.deploy()
        self.assertEqual((ran.returncode, self.version()), (0, "v2"), ran.stdout + ran.stderr)

    def test_a_folder_syncthing_does_not_resume_fails_the_deploy(self):
        self.release("v2", step="pass")
        self.stuck = {"lessons": 500}
        ran = self.deploy()
        self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn("STILL PAUSED: lessons\n", ran.stderr)
        self.assertNotIn("nothing deployed", ran.stderr)
        self.assertEqual((self.version(), self.service.read_text(), self.paused()), ("v2", "active", ["lessons"]))

        self.stuck = {"lessons": 200}  # it accepts the request, and the folder stays paused
        ran = self.deploy()
        self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn("STILL PAUSED: lessons\n", ran.stderr)

        self.stuck = {}
        again = self.deploy()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.paused(), [])
        self.assertFalse((self.state / "syncthing-paused").exists())

    def test_a_deploy_killed_while_it_resumes_leaves_the_folders_still_paused_to_the_next(self):
        curl = self.home / "bin" / "curl"
        for version, killed_at, left in (("v2", "documents", ["documents", "lessons"]), ("v3", "lessons", ["lessons"])):
            with self.subTest(killed_at=killed_at):
                self.release(version, step="pass")
                steps = self.dev / "steps.py"  # a step of its own for each version
                steps.write_text(steps.read_text().replace('"fake"', f'"fake {version}"'))
                self.sh("git", "-C", self.dev, "commit", "-qam", f"{version} step")
                self.sh("git", "-C", self.dev, "push", "-q", "origin", "HEAD:main")
                curl.write_text(f'#!/bin/bash\n[[ "$*" == *config/folders/{killed_at}*false}}* ]] && {{ kill -9 $PPID; exit; }}\n'
                                'exec /usr/bin/curl "$@"\n')
                curl.chmod(0o755)
                self.assertEqual(self.deploy().returncode, -signal.SIGKILL)
                curl.write_text('#!/bin/bash\nexec /usr/bin/curl "$@"\n')
                self.assertEqual(self.paused(), left)
                ran = self.deploy()
                self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
                self.assertIn(f"still paused from a deploy that was cut off: {' '.join(left)}\n", ran.stderr)
                self.assertEqual(self.paused(), [])

    def test_a_path_with_a_newline_is_refused_before_the_stop(self):
        (self.docs / "two\nlines.html").write_text("page")
        (self.docs / "link.html").symlink_to(self.docs / "two\nlines.html")
        self.before = self.snapshot()
        for name in (r"two\\nlines.html", "link.html"):
            with self.subTest(name=name):
                self.release("v2 " + name, step="pass")
                steps = self.dev / "steps.py"
                steps.write_text(steps.read_text().replace('"page.html"', f'"{name}"'.replace(r"\\n", r"\n")))
                self.sh("git", "-C", self.dev, "commit", "-qam", "steps")
                self.sh("git", "-C", self.dev, "push", "-q", "origin", "HEAD:main")
                ran = self.deploy()
                self.assert_as_before(ran)
                self.assertIn("a path with a newline", ran.stderr)
                self.assertEqual(self.happened(), [])
                self.assertFalse((self.state / "backups").exists())

    def test_a_step_whose_check_fails_ends_the_deploy_before_the_stop(self):
        self.release("v2", step="pass")
        steps = self.dev / "steps.py"
        steps.write_text(steps.read_text().replace("files, run)]", 'files, run, check=lambda cfg: [][0])]'))
        self.sh("git", "-C", self.dev, "commit", "-qam", "steps")
        self.sh("git", "-C", self.dev, "push", "-q", "origin", "HEAD:main")
        ran = self.deploy()
        self.assert_as_before(ran)
        self.assertIn("step fake cannot run", ran.stderr)
        self.assertEqual(self.happened(), [])

    def test_a_state_folder_that_syncthing_carries_is_refused_before_any_write(self):
        self.release("v2", step="pass")
        self.folders["documents"]["paused"] = True
        inside, linked = self.docs / "state", self.home / "linked"
        linked.mkdir()
        (linked / "backups").symlink_to(self.data.parent)  # in lessons, which is not paused and starts with ~
        for state, folder in ((inside, "documents"), (linked, "lessons")):
            with self.subTest(folder=folder):
                before = sorted(state.iterdir()) if state.exists() else None
                ran = self.deploy(TIDEMARK_STATE=str(state))
                self.assertNotEqual(ran.returncode, 0, ran.stdout + ran.stderr)
                self.assertIn(f"is in the Syncthing folder {folder}\n", ran.stderr)
                self.assertEqual(sorted(state.iterdir()) if state.exists() else None, before)
                self.assertEqual((self.happened(), self.snapshot()), ([], self.before))

    def test_a_syncthing_that_does_not_answer_ends_the_deploy_before_any_write(self):
        self.release("v2")
        config = self.home / "syncthing.xml"
        config.write_text(config.read_text().replace("secret", "wrong"))
        ran = self.deploy()
        self.assertIn("Syncthing does not answer", ran.stderr)
        self.assertEqual((ran.returncode, self.happened(), self.state.exists()), (1, [], False))

    def test_a_state_folder_beside_a_syncthing_folder_of_the_same_prefix_is_fine(self):
        self.folders["stat"] = {"path": str(self.home / "stat"), "paused": False}
        ran = self.deploy()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_build_ui_replaces_dist_only_by_a_complete_build(self):
        ui = self.checkout / "apps" / "ui"
        (ui / "src" / "main.tsx").write_text("v2 syntax error")
        build = [self.checkout / "scripts" / "build-ui.sh"]
        self.assertNotEqual(subprocess.run(build, env=self.env, capture_output=True).returncode, 0)
        self.assertEqual(self.snapshot(), self.before)
        (ui / "src" / "main.tsx").write_text("v2")
        self.sh(*build)
        self.assertEqual((ui / "dist" / "index.html").read_text(), "v2")
        self.assertEqual(list((ui / "node_modules").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
