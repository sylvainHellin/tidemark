"""tidemark: HTML pages an agent writes for a person to read and comment on.

  tidemark new <path> [--title T] [--id slug] [--theme T]   create a page from the template
  tidemark session <path> [--add [ID]]                      print (or add) the agent sessions that wrote a page
  tidemark open <path>                                      open a page in the Mac browser, from either machine
  tidemark url <path> [--direct]                            print the permanent link of a page, else its path link
  tidemark items <path> [--state S] [--json]                print the ids of a page's archived (or read) items
  tidemark rounds <path> [--json]                           list a page's rounds (each Send to agent), newest first
  tidemark rounds <path> --diff N[..M] | --grep WORD...     what changed between two rounds; the rounds holding words
  tidemark tags <path> [--add TAG]... [--remove TAG]...     print a page's tags after changing them through the server
  tidemark meta <path> [--topic T] [--status S] [...]       print a page's title, topic, summary, projects and status
                                                            after setting some through the server
  tidemark shot <path> [--mode light|dark|both] [--full]    take PNG pictures of a rendered page, print their paths
  tidemark page outline <path> [--depth N] [--find TEXT]    list a page's sections, question cards and items
  tidemark page get <path> <address>                        print one part's hash and exact source
  tidemark page check <path>                                check ids, tags in <main> and question cards
  tidemark drain                                            Mac only: open the pages another machine queued
  tidemark fig build <file.tex|file.py>                     render a figure (texfig or matplotlib backend)
  tidemark config                                           print the effective configuration
  tidemark serve [--host H] [--port P]                      run the server: the pages and the library app
  tidemark migrate-items                                    once: move _data/pages.json into _data/items.json
  tidemark migrate [--list [--json]]                        run (or list) the one-time changes a new version makes

Configuration: ~/.config/tidemark/config.toml (TIDEMARK_CONFIG overrides the path); see config.example.toml.
"""

from __future__ import annotations

import argparse
import sys

from . import config, figures, migrate, pagecli, report, shot
from .server import app as server


def cmd_config(cfg: config.Config, _args) -> None:
    print(config.describe(cfg))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tidemark", description=__doc__.split("\n\n")[0],
                                 epilog=__doc__.split("\n\n", 1)[1], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new", help="create a page from the template")
    p.add_argument("path")
    p.add_argument("--title", help="sets <title> and the h1")
    p.add_argument("--id", help="data-doc-id slug (default: the file stem, the folder's name for an index.html)")
    p.add_argument("--theme", help="theme for this page (default: the config's theme, its lesson_theme in lessons_dir)")
    p.add_argument("--session", help="id of the agent session writing the page "
                   "(default: $TIDEMARK_SESSION, else $PI_SESSION_ID, else $AMP_CURRENT_THREAD_ID)")
    p.set_defaults(fn=report.cmd_new)
    p = sub.add_parser("session", help="print the agent sessions that wrote a page, oldest first")
    p.add_argument("path")
    p.add_argument("--add", nargs="?", const="", metavar="ID",
                   help="first append this session (default: the current one) unless the page lists it")
    p.set_defaults(fn=report.cmd_session)
    p = sub.add_parser("open", help="open a page in the Mac browser, from either machine")
    p.add_argument("path")
    p.set_defaults(fn=report.cmd_open)
    p = sub.add_parser("url", help="print the permanent link of a page (/p/<data-doc-id>), else its path link")
    p.add_argument("path")
    p.add_argument("--direct", action="store_true", help="print the path link, even when the page has a permanent link")
    p.set_defaults(fn=report.cmd_url)
    p = sub.add_parser("items", help="print the ids of a page's archived items (data-item-id), one per line")
    p.add_argument("path")
    p.add_argument("--state", choices=("archived", "read", "all"), default="archived",
                   help="which items to list (default: archived)")
    p.add_argument("--json", action="store_true", help="print every item's state as JSON instead")
    p.set_defaults(fn=report.cmd_items)
    p = sub.add_parser("rounds", help="list what each Send to agent sent of a page, newest first, with view links")
    p.add_argument("path")
    p.add_argument("--json", action="store_true", help="print the rounds (or the --grep hits) as JSON instead")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--diff", metavar="N[..M]",
                   help="print what changed in the page text from round N to round M (M: a round, or live or "
                        "nothing for the page file now); N alone: from the round before N to N")
    g.add_argument("--grep", nargs="+", metavar="WORD",
                   help="list the rounds whose page or export holds every word (case left aside), with a snippet")
    p.set_defaults(fn=report.cmd_rounds)

    p = sub.add_parser("tags", help="print a page's tags, after adding or removing some through the running server")
    p.add_argument("path")
    p.add_argument("--add", action="append", default=[], metavar="TAG",
                   help="add a tag (repeatable), e.g. task-list, reading-list or lesson")
    p.add_argument("--remove", action="append", default=[], metavar="TAG", help="remove a tag (repeatable)")
    p.add_argument("--json", action="store_true", help="print the page's id, link and tags as JSON instead")
    p.set_defaults(fn=report.cmd_tags)
    p = sub.add_parser("meta", help="print a page's title, topic, summary, projects and status, after setting some "
                       "through the running server")
    p.add_argument("path")
    p.add_argument("--title", help="its name in the library, in place of the page's own title")
    p.add_argument("--topic", help="its subject area")
    p.add_argument("--summary", help="one line shown in the list")
    p.add_argument("--project", action="append", dest="projects", metavar="ID",
                   help="an open project or area note of the vault, in place of the folder's (repeatable; \"\": none)")
    p.add_argument("--status", choices=("open", "done", "archived"))
    p.add_argument("--json", action="store_true", help="print them as JSON, with the page's id and link")
    p.set_defaults(fn=report.cmd_meta)
    p = sub.add_parser("drain", help="Mac only: open the requests queued by another machine")
    p.set_defaults(fn=report.cmd_drain)
    shot.add_parser(sub)
    pagecli.add_parser(sub)
    figures.add_parser(sub)
    p = sub.add_parser("config", help="print the effective configuration")
    p.set_defaults(fn=cmd_config)
    server.add_parser(sub)
    migrate.add_parser(sub)
    return ap


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        cfg = config.load()
        args.fn(cfg, args)
    except config.ConfigError as e:
        print(f"tidemark: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
