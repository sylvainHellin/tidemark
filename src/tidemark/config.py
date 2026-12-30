"""User configuration: ~/.config/tidemark/config.toml, or the file TIDEMARK_CONFIG names.

Every key has a default, so a missing or empty file works on localhost.
See config.example.toml at the repo root for the keys and what they do.
"""

from __future__ import annotations

import os
import re
import shlex
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import THEMES_DIR
from .server.reports import in_folder, servable

FIGURE_BACKENDS = ("texfig", "matplotlib", "none")
KNOWN_KEYS = {
    "host", "port", "base_url", "roots", "lessons_dir", "data_dir", "theme", "lesson_theme", "app_theme",
    "vim_default", "figure_backend", "texfig_dir", "vault", "remote_open", "template_aliases", "harness",
}
# Keys an older config may still hold, accepted and ignored: Send to agent no longer resumes a session in Paseo, so
# neither the folder of its Paseo workspace nor the command that imported a session into it has a use.
LEGACY_KEYS = {"pages_dir"}
LEGACY_PASEO_KEYS = {"import"}
REMOTE_OPEN_KEYS = {"queue", "mac_home", "log", "synced"}

# Send to agent drives the Paseo CLI through these command lines: split like a shell would (shlex), then each
# {placeholder} is filled inside its own argument, and the list runs with no shell. Placeholders per command:
#   send     {agent} (a Paseo agent id), {prompt_file} (the export, saved by the server)
#   new      {cwd} (the page's folder), {page}, {prompt} (one line naming the page and the export file)
#   inspect  {agent}
# Every value is a validated UUID, a hex review id or a path the server chose; nothing comes from page HTML.
PASEO_COMMANDS = {
    "send": "paseo send --no-wait --prompt-file {prompt_file} {agent}",
    "new": "paseo run --background --json --provider pi --cwd {cwd} --label tidemark.page={page} {prompt}",
    "inspect": "paseo inspect --json {agent}",
}
PASEO_PLACEHOLDERS = {
    "send": {"agent", "prompt_file"},
    "new": {"cwd", "page", "prompt"},
    "inspect": {"agent"},
}
# Start a new agent runs one harness's `new` command, [harness] new_agent: "amp" (the default), "paseo" or "pi".
# Amp's runs with the page's folder as working directory and must print stream JSON (--stream-json): the server reads
# the new thread's id from its first lines, records it on the page and lets the command run to the end of the turn.
# Placeholders: {cwd} (the page's folder), {page} (the review id), {prompt} (one line naming the page and the export).
# An Amp runner (--executor runner:<id> --runner-dir <folder>) keeps the thread going if the server stops the client.
AMP_COMMANDS = {
    "new": "amp --execute {prompt} --stream-json --no-archive-after-execute --label tidemark",
}
AMP_PLACEHOLDERS = {"new": {"cwd", "page", "prompt"}}
# pi's opens an interactive pi in a block of a Rex session and returns: the server picks the new session's id, a fresh
# UUID, passes it as {session} (pi --session-id creates the session with it) and adds it to the page once the command
# succeeds, so a later send reaches that pi through its tidemark-inbox listener. It runs in the page's folder too.
PI_COMMANDS = {
    "new": "rex run -s agents --focus=false --keep-open --label tidemark-{page}-{session} -c {cwd} "
           "-- pi --session-id {session} --name 'Tidemark {page}' {prompt}",
}
PI_PLACEHOLDERS = {"new": {"cwd", "page", "prompt", "session"}}
NEW_AGENTS = ("amp", "paseo", "pi")
PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


def command_template(text: str, allowed: set[str], where: str) -> list[str]:
    """A command line as an argv template: shlex-split, ~ expanded in each argument, placeholders checked."""
    try:
        argv = shlex.split(text)
    except ValueError as e:
        raise ConfigError(f"{where}: {e}") from e
    if not argv:
        raise ConfigError(f"{where} is empty")
    for arg in argv:
        unknown = set(PLACEHOLDER_RE.findall(arg)) - allowed
        if unknown:
            raise ConfigError(f"{where}: unknown placeholder {{{sorted(unknown)[0]}}}; this command knows "
                              + ", ".join(f"{{{p}}}" for p in sorted(allowed)))
    return [os.path.expanduser(a) if a.startswith("~") else a for a in argv]


def default_paseo() -> dict[str, list[str]]:
    return {k: command_template(v, PASEO_PLACEHOLDERS[k], f"harness.paseo.{k}") for k, v in PASEO_COMMANDS.items()}


def default_amp() -> dict[str, list[str]]:
    return {k: command_template(v, AMP_PLACEHOLDERS[k], f"harness.amp.{k}") for k, v in AMP_COMMANDS.items()}


def default_pi() -> dict[str, list[str]]:
    return {k: command_template(v, PI_PLACEHOLDERS[k], f"harness.pi.{k}") for k, v in PI_COMMANDS.items()}


class ConfigError(Exception):
    pass


@dataclass
class RemoteOpen:
    """How `tidemark open` on a machine without a browser reaches the Mac (queue folder carried by Syncthing)."""

    queue: Path | None = None
    mac_home: Path | None = None
    log: Path | None = None
    synced: list[tuple[Path, Path]] = field(default_factory=list)  # (local folder, Mac folder)


@dataclass
class Config:
    path: Path
    exists: bool
    host: str = "127.0.0.1"
    port: int = 8320
    base_url: str = ""
    roots: dict[str, Path] = field(default_factory=dict)
    lessons_dir: Path = Path()
    data_dir: Path | None = None  # the server's state, never served; None becomes <lessons_dir>/_data
    theme: str = "plain"
    lesson_theme: str = "plain"
    app_theme: str = "plain"  # the library app's colours and fonts
    vim_default: bool = True
    figure_backend: str = "matplotlib"
    texfig_dir: Path | None = None
    vault: Path | None = None
    template_aliases: list[Path] = field(default_factory=list)  # old template folders the server maps to template/
    remote_open: RemoteOpen = field(default_factory=RemoteOpen)
    paseo: dict[str, list[str]] = field(default_factory=default_paseo)  # Send to agent's Paseo command lines
    amp: dict[str, list[str]] = field(default_factory=default_amp)  # Send to agent's Amp command lines
    pi: dict[str, list[str]] = field(default_factory=default_pi)  # Start a new agent's pi command line
    new_agent: str = "amp"  # the harness Start a new agent starts

    def __post_init__(self) -> None:
        if self.data_dir is None:
            self.data_dir = default_data_dir(self.lessons_dir)

    def theme_css(self, name: str | None = None) -> Path:
        """The stylesheet of a theme: a name from template/themes/ or a path to a .css file."""
        return theme_css(name or self.theme)


def config_path() -> Path:
    env = os.environ.get("TIDEMARK_CONFIG") or os.environ.get("AGENT_PAGES_CONFIG")
    if env:
        return Path(env).expanduser()
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config").expanduser()
    path, former = base / "tidemark" / "config.toml", base / "agent-pages" / "config.toml"  # before the rename to Tidemark
    return former if not path.exists() and former.exists() else path


def default_lessons_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share").expanduser()
    return base / "tidemark" / "lessons"


def default_data_dir(lessons_dir: Path) -> Path:
    return Path(lessons_dir) / "_data"


def theme_css(theme: str) -> Path:
    if not theme:
        raise ConfigError("theme is empty")
    if "/" not in theme and not theme.endswith(".css"):
        css = THEMES_DIR / f"{theme}.css"
        if not css.is_file():
            names = ", ".join(sorted(p.stem for p in THEMES_DIR.glob("*.css")))
            raise ConfigError(f"unknown theme {theme!r}; built-in themes: {names}, or a path to a .css file")
        return css
    css = Path(theme).expanduser()
    if not css.is_file():
        raise ConfigError(f"theme stylesheet not found: {css}")
    return css.resolve()


def _str(data: dict, key: str, where: str) -> str | None:
    v = data.get(key)
    if v is None:
        return None
    if not isinstance(v, str):
        raise ConfigError(f"{where}{key} must be a string, got {type(v).__name__}")
    return v


def _path(data: dict, key: str, where: str = "") -> Path | None:
    v = _str(data, key, where)
    return Path(v).expanduser() if v else None


def load(path: Path | None = None) -> Config:
    path = path or config_path()
    data: dict = {}
    exists = path.is_file()
    if exists:
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: {e}") from e
    unknown = set(data) - KNOWN_KEYS - LEGACY_KEYS
    if unknown:
        raise ConfigError(f"{path}: unknown keys {', '.join(sorted(unknown))}")

    cfg = Config(path=path, exists=exists)
    cfg.host = _str(data, "host", "") or cfg.host
    port = data.get("port", cfg.port)
    if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
        raise ConfigError(f"{path}: port must be an integer between 1 and 65535")
    cfg.port = port
    cfg.base_url = (_str(data, "base_url", "") or f"http://{cfg.host}:{cfg.port}").rstrip("/")

    roots = data.get("roots", {})
    if not isinstance(roots, dict) or not all(isinstance(v, str) for v in roots.values()):
        raise ConfigError(f"{path}: roots must be a table of name = \"folder\"")
    cfg.roots = {name: Path(v).expanduser() for name, v in roots.items()}

    cfg.lessons_dir = _path(data, "lessons_dir") or default_lessons_dir()
    cfg.data_dir = _path(data, "data_dir") or default_data_dir(cfg.lessons_dir)
    for name, folder in (*((f"the root {n}", f) for n, f in cfg.roots.items()), ("lessons_dir", cfg.lessons_dir)):
        if in_folder(folder.resolve(), cfg.data_dir):  # no file in the data folder is served
            raise ConfigError(f"{path}: data_dir ({cfg.data_dir}) holds {name} ({folder}), so none of its pages would be "
                              "served; give the server's state a folder of its own")
    if servable(cfg.lessons_dir, cfg.roots, cfg.data_dir) is None:  # in no root, or in a folder its root hides
        if "lessons" in cfg.roots:
            raise ConfigError(f"{path}: lessons_dir ({cfg.lessons_dir}) is not served by any root, and the one it would get, "
                              f"lessons, is {cfg.roots['lessons']}; name one of the two differently")
        cfg.roots["lessons"] = cfg.lessons_dir
    cfg.theme = _str(data, "theme", "") or "plain"
    cfg.lesson_theme = _str(data, "lesson_theme", "") or cfg.theme
    cfg.app_theme = _str(data, "app_theme", "") or cfg.lesson_theme

    vim = data.get("vim_default", True)
    if not isinstance(vim, bool):
        raise ConfigError(f"{path}: vim_default must be true or false")
    cfg.vim_default = vim

    backend = _str(data, "figure_backend", "") or "matplotlib"
    if backend not in FIGURE_BACKENDS:
        raise ConfigError(f"{path}: figure_backend must be one of {', '.join(FIGURE_BACKENDS)}")
    cfg.figure_backend = backend
    cfg.texfig_dir = _path(data, "texfig_dir")
    cfg.vault = _path(data, "vault")
    aliases = data.get("template_aliases", [])
    if not isinstance(aliases, list) or not all(isinstance(v, str) and v for v in aliases):
        raise ConfigError(f"{path}: template_aliases must be a list of folders")
    cfg.template_aliases = [Path(v).expanduser() for v in aliases]

    ro = data.get("remote_open", {})
    if not isinstance(ro, dict):
        raise ConfigError(f"{path}: remote_open must be a table")
    unknown = set(ro) - REMOTE_OPEN_KEYS
    if unknown:
        raise ConfigError(f"{path}: unknown keys in remote_open: {', '.join(sorted(unknown))}")
    synced = ro.get("synced", {})
    if not isinstance(synced, dict) or not all(isinstance(v, str) for v in synced.values()):
        raise ConfigError(f"{path}: remote_open.synced must be a table of \"local folder\" = \"Mac folder\"")
    cfg.remote_open = RemoteOpen(
        queue=_path(ro, "queue", "remote_open."),
        mac_home=_path(ro, "mac_home", "remote_open."),
        log=_path(ro, "log", "remote_open."),
        synced=[(Path(k).expanduser(), Path(v)) for k, v in synced.items()],
    )

    harness = data.get("harness", {})
    if not isinstance(harness, dict) or set(harness) - {"new_agent", "paseo", "amp", "pi"}:
        raise ConfigError(f"{path}: harness must be a table with only new_agent, [harness.paseo], [harness.amp] "
                          "and [harness.pi]")
    new_agent = harness.get("new_agent", cfg.new_agent)
    if new_agent not in NEW_AGENTS:
        raise ConfigError(f"{path}: harness.new_agent must be one of {', '.join(NEW_AGENTS)}")
    cfg.new_agent = new_agent
    for name, commands, placeholders in (("paseo", cfg.paseo, PASEO_PLACEHOLDERS), ("amp", cfg.amp, AMP_PLACEHOLDERS),
                                         ("pi", cfg.pi, PI_PLACEHOLDERS)):
        table = harness.get(name, {})
        if not isinstance(table, dict):
            raise ConfigError(f"{path}: harness.{name} must be a table")
        legacy = LEGACY_PASEO_KEYS if name == "paseo" else set()
        unknown = set(table) - set(placeholders) - legacy
        if unknown:
            raise ConfigError(f"{path}: unknown keys in harness.{name}: {', '.join(sorted(unknown))}")
        for k, v in table.items():
            if k in legacy:
                continue
            if not isinstance(v, str):
                raise ConfigError(f"{path}: harness.{name}.{k} must be a command line string")
            commands[k] = command_template(v, placeholders[k], f"{path}: harness.{name}.{k}")
    if not any("{session}" in arg for arg in cfg.pi["new"]):
        raise ConfigError(f"{path}: harness.pi.new must pass {{session}} to pi (--session-id {{session}}), "
                          "or the page cannot name the new session")
    return cfg


def describe(cfg: Config) -> str:
    """The effective configuration, one key per line."""
    ro = cfg.remote_open
    lines = [
        f"# {cfg.path}{'' if cfg.exists else ' (missing: defaults)'}",
        f"host = {cfg.host!r}",
        f"port = {cfg.port}",
        f"base_url = {cfg.base_url!r}",
        f"lessons_dir = {str(cfg.lessons_dir)!r}",
        f"data_dir = {str(cfg.data_dir)!r}",
        f"theme = {cfg.theme!r}",
        f"lesson_theme = {cfg.lesson_theme!r}",
        f"app_theme = {cfg.app_theme!r}",
        f"vim_default = {str(cfg.vim_default).lower()}",
        f"figure_backend = {cfg.figure_backend!r}",
        f"texfig_dir = {str(cfg.texfig_dir) if cfg.texfig_dir else ''!r}",
        f"vault = {str(cfg.vault) if cfg.vault else ''!r}",
        f"template_aliases = {[str(p) for p in cfg.template_aliases]!r}",
        "[roots]",
        *(f"{k} = {str(v)!r}" for k, v in cfg.roots.items()),
        "[remote_open]",
        f"queue = {str(ro.queue) if ro.queue else ''!r}",
        f"mac_home = {str(ro.mac_home) if ro.mac_home else ''!r}",
        f"log = {str(ro.log) if ro.log else ''!r}",
        "[remote_open.synced]",
        *(f"{str(a)!r} = {str(b)!r}" for a, b in ro.synced),
        "[harness]",
        f"new_agent = {cfg.new_agent!r}",
        "[harness.paseo]",
        *(f"{k} = {shlex.join(v)!r}" for k, v in cfg.paseo.items()),
        "[harness.amp]",
        *(f"{k} = {shlex.join(v)!r}" for k, v in cfg.amp.items()),
        "[harness.pi]",
        *(f"{k} = {shlex.join(v)!r}" for k, v in cfg.pi.items()),
    ]
    return "\n".join(lines)
