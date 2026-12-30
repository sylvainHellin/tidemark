<img src="template/icon/icon-small.svg" width="64" alt="">

# Tidemark

HTML pages an agent writes for a person to read and comment on.
A page is a report, for an answer too long for the chat, or a lesson, which teaches a topic.
The app shows every page in one list, each with one status (open, sent, done, archived) and free tags; a lesson is a page with the tag `lesson`, which only filters the list.
A page carries that tag when its head has `<meta name="tidemark-kind" content="lesson">`, so the tag travels with the file.
A page with `<meta name="tidemark-kind" content="app">` is an app of its own: it is in no list, and has an entry in the sidebar and the phone's header menu that opens it under a bar with only its title.
The frame carries `data-tidemark-home`, and the house in that bar first sends the app's window a `tidemark:home` event; an app that shows more than its start goes back a step itself and calls `preventDefault()`, else the house leads to the list.
`<meta name="tidemark-icon" content="book-open">` gives that entry an open book instead of the window; further names go into `APP_ICONS` in `apps/ui/src/components/shell.tsx`.
The reader comments on the page, answers its questions and pastes the export back to the agent, from a desktop browser or a phone.
The repo holds the page template with its themes, the `tidemark` CLI, the server with the library app that lists every page, the figure backends, and two agent skills that teach an agent to write reports and lessons.

## Credits

Suhyung Jang (TUM CMS) built the lesson library app as `tutorLibrary`: the app in `apps/ui/`, the lesson index and review sync of the server, the graded answers, and the touch and IME fixes in the template.
His original README is in `docs/upstream/`.
Sylvain Hellin built the page template, the `tidemark` CLI and the skills.

## Parts

- `template/`: `report.css`, `report.js`, the page skeleton, `themes/` (plain, tum, basenord) and `review-sync.js`; its README documents every component and what the reader can do.
- `skills/tidemark/`, `skills/tutor/`: the agent skills for report pages and for lessons.
- `src/tidemark/`: the `tidemark` CLI and its config module (stdlib and PyYAML).
- `src/tidemark/server/`: the standard-library HTTP server behind `tidemark serve` (`app.py`), the page index (`reports.py`), the one list with its status and tag store (`library.py`) and the link inbox and agent jobs (`jobs.py`); it serves `template/` at `/_template/` and at the `_assets/` of the lessons folder, and the app theme's tokens for the app at `/api/theme.css` (`theme.py`).
- `apps/ui/`: the React app, one build laid out for desktop and phone, in the colours and fonts of the app theme and in the light or dark mode the pages use; `dist/` is built on the machine that serves it.
- `scripts/job_done.py`: the agent reports a finished job; `scripts/migrate_template_links.py`: points pages at `template/` instead of an old template folder (the report-html folder, or the repo before its rename).

## Install

Requirements: git and [uv](https://docs.astral.sh/uv/); Node and pnpm to build the library app; for TikZ figures, tectonic, pdftoppm (poppler) and a checkout of [tex-fig](https://github.com/sylvainHellin/tex-fig).

```bash
git clone https://github.com/sylvainHellin/tidemark.git ~/code/tidemark
mkdir -p ~/.config/tidemark
cp ~/code/tidemark/config.example.toml ~/.config/tidemark/config.toml
```

The CLI runs from the checkout with no global install, `uv run --project ~/code/tidemark tidemark <command>`, so a shim on the `PATH` (here `~/.local/bin/tidemark`) makes it the `tidemark` command the skills call:

```bash
printf '#!/bin/sh\nexec uv run --quiet --project "$HOME/code/tidemark" tidemark "$@"\n' > ~/.local/bin/tidemark
chmod +x ~/.local/bin/tidemark
tidemark config      # prints the effective configuration
```

## Configure

The config is `~/.config/tidemark/config.toml` (`TIDEMARK_CONFIG` overrides the path); every key has a default, so an empty file works on localhost, and `config.example.toml` explains each key.
The keys a new machine usually sets:

- `lessons_dir`: the folder new lessons go to, whose pages get `lesson_theme`; when it lies in no root, the server publishes it as the root `lessons`.
- `data_dir`: the folder of the server's state (comments, statuses, sends, rounds), by default `<lessons_dir>/_data`; it may lie in a root or in `lessons_dir`, but not be or hold one; to change it, stop the server and move the old folder there.
- `theme`, `lesson_theme` and `app_theme`: `plain`, `tum`, `basenord`, or the path to any stylesheet that overrides the template's tokens; `app_theme` gives the library app its colours and fonts and defaults to `lesson_theme`.
- `figure_backend`: `matplotlib`, `texfig` (with `texfig_dir`), or `none`.
- `[roots]` and `base_url`: the folders the server publishes and the address it is reached at, for the links `tidemark url` prints.
- `vault`: an Obsidian vault whose open project and area notes group the pages; unset, pages have no projects.

## Use

```bash
tidemark new <path.html> [--title T] [--id slug] [--theme T]   # page from template/report.html, a lesson too
tidemark session <path> [--add [ID]]                           # agent sessions that wrote a page (add the current one)
tidemark open <path>                                           # open the server's copy (Mac), or queue it for the Mac
tidemark url <path> [--direct]                                 # permanent server link of a page under a configured root
tidemark rounds <path> [--json]                                # the page's earlier rounds: one per Send to agent, with its view link
tidemark rounds <path> --diff N[..M]                           # text diff of round N-1 to N, N to M, or N to the page now (N..)
tidemark rounds <path> --grep WORDS [--json]                   # rounds whose page or export holds every word, with a snippet
tidemark tags <path> [--add TAG]... [--remove TAG]... [--json]  # the page's tags, changed first through the running server
tidemark meta <path> [--title T] [--topic T] [--summary S] [--project ID]... [--status S] [--json]   # its fields in the library, through the running server
tidemark shot <path> [--mode light|dark|both] [--width PX] [--full] [--out DIR] [--timeout S]   # PNG pictures of the loaded page, paths printed
tidemark page outline <path> [--depth N] [--find TEXT|/RE/] [--json]   # sections, question cards and items with address, hash, size
tidemark page get <path> <address>                             # a part's hash, then its exact source (sec:id, q:id, item:id)
tidemark page check <path>                                     # data-doc-id, unique ids, tags in <main>, complete cards
tidemark page set <path> <address> --if-hash H [--file F]      # replace a part with stdin or F; exit 3 on a stale hash
tidemark page insert <path> --before|--after ADDR [--file F]   # insert whole elements next to a part
tidemark page insert <path> --into ADDR --first|--last         # insert whole elements inside a part
tidemark page delete <path> <address> --if-hash H              # remove a part
tidemark page move <path> <address> --before|--after ADDR --if-hash H   # move a part next to another
tidemark page move <path> <address> --into ADDR --first|--last --if-hash H   # move a part inside another
tidemark page patch <path> <address> --if-hash H --old S --new S        # replace the one S found in the part
tidemark drain                                                 # Mac LaunchAgent: open the queued pages
tidemark fig build <file.tex|file.py>                          # figure via tex-fig or matplotlib
tidemark config                                                # effective configuration
tidemark migrate-items                                         # once, with the server stopped: _data/pages.json into _data/items.json
tidemark migrate [--list]                                      # run (or list) the pending one-time steps; the deploy script does it
```

New pages link `template/` by `file://` path, with the theme and the Vim keys default from the config, so they open from disk with no server.
The page's id is its file name, or its folder's name for an `index.html`, unless `--id` gives one; a page in `lessons_dir` gets the `lesson_theme`.
A lesson is made in two steps: `tidemark new <lessons_dir>/<YYYY-MM-DD>_<slug>/index.html --title T`, then `tidemark tags <path> --add lesson`.
They record the id of the agent session that wrote them (`$TIDEMARK_SESSION`, else pi's `$PI_SESSION_ID`, else Amp's `$AMP_CURRENT_THREAD_ID`) in `<meta name="tidemark-session">`, and the comment export repeats it, so an agent in a later session can look up the conversation behind the page.
The line lists the sessions oldest first; `session --add` of a session the line already names moves it to the end, so the last id is the newest.
A pi-subagents child never records its own session: the bash of a child has the child's `$PI_SESSION_ID`, so `tidemark` follows its session file's `parentSession` header to the first session that is no subagent (the one that dispatched it), and records nothing when that chain breaks.
A parent that wants a page credited to itself passes its id explicitly: `TIDEMARK_SESSION=<its $PI_SESSION_ID>` in the subagent's task, or `--session <id>`.
An Amp subagent's shell carries the thread id of the Amp thread that dispatched it, so its pages need nothing of the kind.
`open` opens a page under a configured root from the server once it serves the current version of the file (it waits up to 15 s for Syncthing), so its comments sync between devices; otherwise it opens the file and says why.
`url` prints the permanent link `<base_url>/p/<data-doc-id>`, which still reaches the page after a move or rename, when the page has its own `data-doc-id` and the server sends that link to this file.
It prints the path link with no note when the page has no `data-doc-id`, keeps the template's `report-slug`, or has an id with characters other than letters, digits and `. _ ~ -`.
It prints the path link with a note on stderr when the server is unreachable, does not find the page, or finds another page with the same id; `--direct` always prints the path link.
`open` opens the path link, since it checks that the server serves the current version of that file.
`open` and `url` warn when a page links `report.css` but not `report.js`, since such a page renders without its bar (search, comments, Export, Send to agent).

Tests: `uv run pytest` and `node --test tests/*.test.mjs`.
The browser tests (`tests/test_browser.py`) open pages in headless Chromium and WebKit through Playwright and need two things first:

- Both engines: `uv run playwright install chromium-headless-shell webkit`, once per machine and again when Playwright's version changes; the tests of a missing engine skip, and `tidemark shot` needs the Chromium.
  On a fresh Linux host add `--with-deps`, which also installs the system libraries the engines need (apt, with sudo).
- The app build: `scripts/build-ui.sh`, once per checkout and again after a change in `apps/ui` or in an ignore file such as `.gitignore`; without a build of the current sources, pytest stops at collection and names the script.

## Where things live

- Lessons: `<lessons_dir>/<YYYY-MM-DD>_<slug>/index.html` with its figures beside it, though a page anywhere under a root can carry the lesson tag.
  Older lessons link the template as `../_assets/`, a symlink in `lessons_dir` to `template/`; the server answers that address with the template although the link leaves the root.
- Server state (review sync, inbox, jobs, statuses and tags, Send to agent): the configured `data_dir`, by default `<lessons_dir>/_data/` and written `_data/` below; no file in it is listed or served, whichever symlink or root leads there.
- Send to agent: `_data/agents/<session>.json`, one per pi registered with the server; `_data/sends/<send id>.json` with the export beside it as `<send id>.md`.
- Round history: `_data/rounds/<page id>/`, one folder per page under the id Send to agent uses, with `rounds.json` (number, time, send ids, hash, size, URL and path of each round), `pages/<sha256>.html` (the page file's exact bytes, once per distinct content) and `exports/<n>.md` (the export round n sent).
- Status, tags, projects, topic and summary of every page: `_data/items.json`, keyed by the page's `data-doc-id` (its URL when it has none), so a page that keeps its id keeps them through a move; the lesson tag is the marker in the page's file.
  Only a change through the server's `PATCH api/items` writes it, from the app, `tidemark tags` or `tidemark meta`, and only the fields it sets.
  `tags` replaces a page's tags; `add_tags` and `remove_tags` change only the tags they name, on the tags stored when the server writes, so a tag set elsewhere meanwhile stays (`tidemark tags` and the app's Add to reading list and Add to task list send these).
  A `lesson.json` beside an older lesson is no longer read: `tidemark migrate` copied its fields into `items.json`.
  The older URL-keyed `_data/pages.json` is not read for the list: `tidemark migrate-items`, run once by hand with the server stopped (its `items.json` lock holds only within one process), copies the entry of each URL that names a page today into `items.json` under that page's key (`understood` becomes `done`, `learning` becomes `open`, a field `items.json` already has stays), prints and drops the URLs with no page now, and renames the file `pages.json.migrated`.
- Comments, answers and notes of every page the server serves: `_data/review/pages/`, one file per page, named by a hash of its `data-doc-id` (of its URL when it has none); a page opened as a file keeps them in that browser only.
- Projects: the open notes in `<vault>/02-areas/` and `<vault>/01-projects/`; the id is the note name.
  A note's folders are its `repo:` and the paths under `pages:` (one path or a list); a page under one of them, or under a folder a symlink directly inside one points to (a repo's `.sync` and `.agents`), belongs to that project, the deepest folder winning.
  Links set in the app replace the folder's: unlinking a page keeps it out of the project.

## Serve

The server publishes the configured roots and the library app (the one list of pages); it has no login.
Every page, a lesson included, has one address, its path under its root: `/<root>/<path>`.
In a browser tab that address opens the page in the app's reader (`/#/r/<url>`), with the query (`?round=N`, `?theme=`) and the section (`#some-heading`) kept, and a page of the kind `app` at its own place in the app (`/#/app/<url>`); no address shows a page without the app around it.
The server tells a tab by the header `Sec-Fetch-Dest: document`, which a browser sends to an https or localhost address, and answers it with a small document that goes on to the app; the reader's frame, a script and a client without the header (`curl`, an agent) get the page itself, and so does a tab while the app is not built.
Everything other than a page (a figure, a PDF, a pasted image) opens as itself.
Links from when lessons had addresses of their own still work: `/lessons/<slug>/`, a file below it and `/lessons/page-<hash>` answer with a temporary redirect, the query kept, and the app's `#/l/<slug>` opens the first of them.
The page is `<lessons_dir>/<slug>/index.html` (unless it has another `data-doc-id`), else the one page whose `data-doc-id` is the slug, else the one of that hash; with none or several the answer is 404, never a guess by a folder's name.
A file below it is served as any file of a page is, only when the page links or loads it.
Under a root it serves pages and the files they link, never hidden folders (`.git`, `.agents`, dotfiles) or build folders (`node_modules`, `dist`, ...), with one exception: a repo's `.sync/`, where agents save the pages a person reads.
A page with a `data-doc-id` of its own (the template's `report-slug` is none) is always listed, with its comments synced, whichever page links it.
An HTML file without one that a listed page links, in a folder below that page's folder at any depth, is part of the page: served but not listed; a file linked only from such a file stays listed.
A symlink is judged by the file it resolves to, so a link into a hidden folder or out of every root is refused, and a link to a servable page is listed once, under the target's own URL.

`/p/<id>` is a page's permanent link: a 302, never cached, to the address of the page whose `data-doc-id` is `<id>`, the query and the section kept, so a tab opens it in the app's reader as a link from the list does.
A permanent link clicked in a page open in the app's reader opens its page in that same reader, online and offline.
An ordinary link in such a page to another page of the library (a relative link) moves the reader's route to that page once the frame has loaded it, without loading it again or adding a history entry, so the app's title, the status in the page's bar and Copy link follow it, and Back and Forward move the route with the frame.
On an iPhone or iPad, a link to a PDF in such a page opens in a new tab, or in Safari from the Home Screen app, since the reader's frame would show only its first page there; a link with a `target` or `download` attribute keeps its behaviour, and the views of earlier rounds and their changes still show the PDF in the frame.
Before it answers, the server compares the modification times of every folder and page under the roots with those of its last scan, and rescans when one changed, so a page just written, moved, renamed or given another id resolves at once.
It also rereads the id in each page it found, and rescans when a page no longer carries it.
An unknown id gets a 404 page; an id that two pages share gets a 409 page listing both, since the server cannot choose between them.
The id must be sent as written: letters, digits and `. _ ~ -`, with no `%` escape, no `/` and no leading dot.

On a server, run `tidemark serve` as a service (a systemd user unit or a launchd agent), not in a terminal.

```bash
scripts/build-ui.sh               # apps/ui/dist, with the versions in the lockfile
tidemark serve                    # http://127.0.0.1:8320, or the config's host and port
```

On one machine, `http://127.0.0.1:8320/` is enough.
For other devices, publish it on a Tailscale tailnet only, never with Funnel or a public port, since anyone who reaches it can read every page:

```bash
tailscale serve --bg --https=8443 http://127.0.0.1:8320
```

Then set `base_url = "https://<machine>.<tailnet>.ts.net:8443"` in the config; HTTPS also lets the pages' Export button write to the clipboard.
For an address of your own, such as `https://tidemark.example.com`, point a DNS record at the machine's tailnet IP and put a reverse proxy there that gets its certificate by a DNS-01 challenge, Caddy with your DNS provider's module for instance; `base_url` is then that address.
The proxy has to pass `text/event-stream` responses through unbuffered, as Caddy's `reverse_proxy` does by default, or pages stop following their files.
An old address can stay alive as a redirect: `tailscale serve` on the old port to a loopback site of the proxy that answers `redir https://tidemark.example.com{uri} 308`.
The app's offline worker on the old address checks `/sw.js` for updates and cannot follow a redirect, so that path answers 200 (no-store) with a worker that deletes the caches, unregisters itself and calls `navigate()` on each open window to the same path on the new address.
On an iPhone, open the `base_url` address in Safari and use Share, Add to Home Screen.

### Deploy

`scripts/deploy.sh`, run on the server (`ssh homeserver code/side-projects/tidemark/scripts/deploy.sh`), brings the running service to the upstream main.
It builds the new version in a temporary worktree while the old service runs, since the service reads `template/` and `apps/ui/dist` from its checkout on every request, then backs up `dist` and `items.json` to `~/.local/state/tidemark/backups/<timestamp>/`, stops the service, switches the checkout and `dist`, starts it again and waits up to 20 s for a 200 from `/api/items`.
`tidemark migrate --list` also checks that each pending step can finish; when one cannot, it says why and the deploy ends with the service still running.
When it names pending steps, the deploy also pauses the Syncthing folders that hold the served roots, `_data` or a file to write, backs up all of `_data` and every listed file, runs the steps, and names any new `*.sync-conflict-*` file once Syncthing has resumed.
It refuses to start when the backups would lie in a Syncthing folder or Syncthing does not answer, and before the stop when a step names a path with a newline.
A failed build leaves the old service untouched.
Without pending steps, a failure or signal after the stop puts back the commit and `dist` and starts the service again; if that fails too, the old `dist` stays in the backup.
A Syncthing folder that does not resume is named at the end, and the deploy exits non-zero even when the new version runs.

A deploy with pending steps runs supervised: when it fails after the stop, it puts back and deletes nothing.
The service stays stopped and the folders paused, and it prints the failing step, the backup, the commit that ran before and the commands to go back, which are also the backup's `restore.sh`.
Until that is settled, as after a deploy killed outright (`kill -9`, power loss), the next run reports the unfinished backup and stops, and the unit does not start the service, after a reboot either: its `ExecCondition` looks for a backup with a `commit` and no `outcome` while no deploy holds `deploy.lock`.

- To go back, read `restore.sh` and run it with `bash`: it puts back `_data`, the listed files, the commit and `dist`, marks the backup as settled, starts the service and resumes the folders.
  Each run first moves what it replaces (`_data`, the listed files, `dist`) to a new folder `replaced.*` in the backup and prints its path, and the files the steps may have created are only listed.
  A `restore.sh` that was cut off does nothing and exits non-zero.
- To go on from the files as they are, or after restoring by hand, run the deploy with `TIDEMARK_PROCEED=1`: it runs the pending steps and resumes the folders.
  If that fails, everything stays stopped again, and the `restore.sh` of each unfinished backup, run newest first, lead back to the start.

The variables at the top of the script point it at a test setup.

An open page follows its file: `GET /api/pages/events?url=<page url>` is a Server-Sent Events stream that sends `change` with the file's new revision (the `X-Tidemark-Revision` header the page answers with) within about a second of a write, and `gone` when the file is deleted or moved.
The server polls the file every half second, one poller per file for all its readers, with a heartbeat every 20 seconds, and a page holds its stream only while visible; `review-sync.js` then fetches the page's new HTML and hands it to `bn.liveUpdate`, never reloading, so a comment being typed survives.
`report.js` rebuilds the page around the new `<main>` once the reader is not in a dialog, a menu or a selection, and keeps the scroll position, focus and caret, folds, open details, the panel, the search, highlight mode, the bar's settings and the answers (template README, Review rounds).

The app keeps itself and every page opened in it readable with no connection: a service worker (`apps/ui/public/sw.js`, served at `/sw.js`) asks the server first, for the app and for a page, and shows the saved copy when the server fails, cannot be reached or has not answered in full within 3 seconds.
While it shows Offline: saved copies, the app asks the server again every few seconds and is back online with the first answer.
An answer that comes later is saved for the next open, an open page follows its file as above, and the app loads its list again when it differs from the one shown.
A change made in the app or on a page (status, tags, title, an export) is written into the saved list as soon as the server has taken it, and into a list asked for before it that comes later; a list asked for after it is shown as the server sends it, with what changed on other devices.
A page the server answers with 404 or 410 when it is opened is no longer kept.
The template's files, images and fonts, and the app's theme, come from the saved copy first, with a newer one fetched in the background.
Download for offline in a page's More menu saves the page with the images it references.
Installed on the Home Screen or as a desktop app, and not in a browser tab, it also downloads every Open page with what it references, the pages changed last first and up to 150 MB, when the list loads and again on reconnecting or returning to the app, at most every 30 minutes; the Save Open pages offline switch (sidebar, or the phone's header menu) turns that off, for instance on a cellular-heavy day.
A page that leaves the Open list or no longer fits the 150 MB is removed again, unless it was opened or saved with Download for offline.
Offline, the address of a saved page opens it in the app's reader too, and a permanent link `/p/<id>` still opens: the worker redirects it, as the server would, to the saved page whose `data-doc-id` is `<id>`.
The reader is the root's, or the one at `/app/` when the worker saved only the phone entry point's app, as on a Web Clip.
A page that moved and was saved under both addresses opens at the one the server sent last, and so does an id two live pages share, where the server would answer 409; the worker shows its offline notice when no saved page has the id, when the saved copies' dates cannot tell them apart, and for the template's placeholder id `report-slug`.
Reset offline data (sidebar, or the phone's header menu) deletes everything saved on the device, Download for offline included, with the worker, and loads the app again from the server.
When the worker does not confirm it, as an older version of it does not, the app deletes what is saved and asks the reader to close every other Tidemark tab and the app and open it again; what that version saves meanwhile is deleted then, since each version keeps its caches under its own names.
The reset also works while the server does not answer, after a warning that nothing opens on the device until it does.
Service workers need HTTPS or localhost, so offline reading works behind `tailscale serve` or on `127.0.0.1`, not on a plain `http://` tailnet address.
A comment saved while another device's newer save is pending reaches the server the next time the page is opened on the same device.
If a tab is closed while its reader types and another tab of the same page on the same device holds newer data, the other device's comment can be lost.

## Send to agent

Send to agent hands a page's comment export to the agent session that wrote the page, queued until its current turn ends, from the desktop or the phone.
The targets are the ids in the page's session line, newest first: pi session ids (UUIDs) and Amp thread ids (`T-` and a UUID); any other id is skipped.
Routing is live first: a connected pi of an older session gets the send now rather than leaving it to wait for a newer session whose pi is registered but away (a sleeping Mac).
Only a send made in the server's first minute, while the pis reconnect, waits for the newest registered session instead of going to the first pi that comes back; after that minute it is routed live first like any other.

A pi reaches the server through the `tidemark-inbox` pi extension (in Sylvain's dotfiles, `pi/.config/pi/extensions/tidemark-inbox`).
On every session start it holds one stream, `GET /api/agents/listen`, naming its session, pid, host and harness (`paseo`, `herdr` for an hc terminal, else `pi`), and it reads the server's address from `base_url`.
The server keeps one stream per session, sends a heartbeat every 20 s, drops a stream the moment its socket closes, and tells an older stream of the same session `superseded` when a new pi takes it.
A pi loads extensions when it starts, so each running pi needs `/reload` or a restart once after the extension is installed.

An Amp thread reaches the server through the `tidemark-inbox` Amp plugin (in Sylvain's dotfiles, `amp/.config/amp/plugins/tidemark-inbox`, stowed to `~/.config/amp/plugins/`).
Its one process holds a stream for every thread it sees start, with the harness `herdr` in an hc terminal, else `amp`, and the plugin's pid.
It appends a send to its thread as a steering message, which Amp queues behind the work in progress and keeps in the thread, so the plugin reports the send started as soon as Amp accepts it.
An Amp thread with no stream and no registration has no live holder, so its send is `confirm`.
A running Amp picks up the plugin after `plugins: reload` from the command palette, or a restart.

`POST /api/send` with `{"page": <page id>, "id": <send id from the page>, "markdown": <the export>}` stores the send and answers at once with its route.
The page's Send to agent button (`template/agent-send.js`, in the More menu next to Export) posts the export Export builds (`bn.review.markdown()`), up to 600 kB, since the server cannot rebuild it: it depends on how each comment anchors in the reader's browser.
The server adds that script and the page's id to every page it serves with the review layer, unless the page's `data-doc-id` is shared; how the button shows each route is in `template/README.md`, "Send to agent".

- `live`: a pi holds one of the sessions; it gets the send, fetches the export, claims it and queues it as a follow-up; the claim names the pi's pid and host, so a retry whose first answer was lost is answered again for that same pi only.
- `pending`: a session's pi is registered but not connected (a live process on this machine, or another machine's pi that never closed its registration and was connected in the last 24 hours), a Paseo agent holding the session is running, or the server started less than a minute ago; the send goes to that pi when it connects, and one waiting for the start is routed again after that minute.
  A send waiting on a running Paseo agent is also checked every 30 s: once the agent is idle the server sends it with `paseo send --no-wait`, since a send to a running agent would abort its turn, and after 30 minutes of a busy agent it is stored as `confirm`.
  The server asks Paseo for the agent's status with `paseo inspect` for at most 5 s.
  Only an agent that Paseo has loaded counts as live (its inspect answer reports streaming), and only while it is idle or running.
  A closed agent, the stored record of an agent Paseo has not loaded, an unknown status or an inspect that times out leaves the send to `confirm`, both when it is posted and while it waits.
- `paseo`: an idle Paseo agent holds the session; the server sends the export to it with `paseo send`.
- `confirm`: nothing live holds the page's sessions, or the page names none; the server starts nothing and never resumes or imports a session by itself, even when the session's pi file is on this machine, since that session may live on in another agent.
  The page asks "No live session holds this page. Start a new one?"; No, its default button and Esc, copies the export to the clipboard to paste into the session the reader works in, and Yes posts `POST /api/send` with `"new": true`.
- `failed`: a delivery the server started did not go through; the Export button still works.
- `new`: what Yes or Start a new agent posts; it starts an agent of the config's `[harness] new_agent` on the export and adds its session to the page.
  By default it is an Amp thread: the server runs `[harness.amp] new` (`amp --execute <prompt> --stream-json`) in the page's folder, records the thread id the first stream line names, and leaves the command running to the end of the turn; an `--executor runner:<id>` in that command line runs the thread in an Amp runner, which keeps it going if the server restarts.
  With `new_agent = "paseo"` it starts a Paseo agent in the page's folder and records its pi session once Paseo stores it.
  With `new_agent = "pi"` it runs `[harness.pi] new`, by default `rex run ... -- pi --session-id <id> <prompt>`, which opens an interactive pi in a block of the Rex session `agents`; the server picks the new session's id, a fresh UUID, adds it to the page once the command succeeds, and the page's next send reaches that pi through its tidemark-inbox listener.

The page is listed as Sent when the delivery starts (the pi reports the queued message starting, the server's Paseo command succeeded, Amp named the new thread, or the new pi's Rex block opened), so it reads as Open again once the agent revises the file; a claim that is released or taken back leaves the page as it was.
An export that went out by hand marks it Sent too, since it is pasted into a session: Export Markdown, Download Markdown, No's copy and the offline copy post `POST /api/items/<id>/sent`; a copy the browser refused marks nothing.
The list reads the file of each Sent page again on every listing, so the agent's revision reopens it at once, and the app's page bar follows both changes.
A claimed send that never started goes back to pending when its pi releases it, or when the session registers again and the claiming pi is gone: a dead process on the server's machine, or a new pi on the claimer's own machine (the server cannot look into another machine's processes).
Two pi on the same session on one other machine can therefore both deliver a send; this gap is accepted.
A click while a send waits makes a new send, which cancels the page's send only while no agent has taken it yet (state `pending`); once a send is claimed, the page disables its buttons until the send is final, so a click cannot deliver the export twice.
`GET /api/sends?page=<page id>` lists a page's sends with their state: `pending`, `claimed`, `started`, `failed`, `cancelled` when a newer send of the page replaced one still pending, or `confirm` when a send found no live holder after waiting out the server's first minute or a busy Paseo agent, so the page asks as above.
The page reads the `none` and `held` of records stored before 2026-12-09 as `confirm`.
The Paseo command lines are the config's `[harness.paseo]` keys, Amp's is `[harness.amp] new` and pi's `[harness.pi] new`; each runs as an argument list with no shell, and only UUIDs, the hex page id and paths the server chose fill their placeholders.

### Round history

Each send the server stores keeps a numbered, timed round of its own: the page file's exact bytes when the reader clicked Send and the export it sent, under `_data/rounds/<page id>/`.
That includes a send that later ends as `failed`, or as `confirm` when no agent turns up after the start grace; a send answered at once with `confirm` keeps no round.
The same send id asked again (an HTTP retry) returns its round instead of adding one, and rounds with the same bytes share one stored copy, named by its sha256.
The page id is the one Send to agent uses: a `data-doc-id` fit for a permanent link, or else the id derived from the page's URL, whose rounds stay behind if the page moves.
`GET /api/rounds?page=<page id>` lists the rounds, newest first; `GET /api/rounds/<page id>/<n>` answers round n's page file as plain text and `GET /api/rounds/<page id>/<n>/export` its export.
`<page url>?round=N` shows round N read-only: a banner from the server reads "Round N of M" with its date and links to the live page, the rounds before and after it and the export.
The view is inert: it comes with a Content-Security-Policy sandbox that runs no script, so the archived page keeps no answers, sends nothing and writes nothing, and the service worker never caches it.
Its links still open, and a click on a linked Office or CSV file downloads it, in the compare view too.
The sandbox keeps the view's origin, so the app's reader can reach into it to print it and open its links (never together with `allow-scripts`).
The sandbox of the compare view below gives an opaque origin, for which a font is a cross-origin load, so the server sends every font file (`.woff`, `.woff2`, `.ttf`, `.otf`) under `/_template/` or a page's root with `Access-Control-Allow-Origin: *`, and no other file.
Earlier rounds in the More menu (`template/rounds.js`) lists them once the page has one, and `tidemark rounds <path>` prints them, from the server's `_data` when the server is down.

`<page url>?round=M&compare=N` shows round M with the changes since round N marked as the template marks a revised page: inserted words highlighted and deleted words struck through.
`<page url>?compare=N` does the same for the live page against round N.
The server passes round N's page into the view as a JSON block, `#bn-compare-base`, which `template/report.js` takes as its baseline in place of the stored one; the view stores nothing, starts with its marks on and offers no mark as read.
In the app both views have a route of their own (`#/r/<page>?round=N`, encoded), so Back returns to the page, and Copy link and Reload act on the view.
The compare view stays inert: its Content-Security-Policy sandbox has no same-origin, runs only the template's `report.js` by a nonce new on each response, and blocks every connection (`connect-src 'none'`), so the page's own scripts never run and nothing is sent or kept.
The round view links to the changes from the round before and to the changes since that round on the live page.
The Earlier rounds dialog links to the changes since the latest round, compares any two rounds picked in its From and To lists, and searches the rounds: `GET /api/rounds?page=<page id>&q=<words>` returns the rounds whose page text or export holds every word, newest first, each hit with a snippet.
The search folds case and matches parts of words, so `fix` also finds `fixed`.
`tidemark rounds <path> --diff N` prints the text changes from round N-1 to round N, `--diff N..M` from round N to round M, and `--diff N..` or `N..live` from round N to the page file now: `- ` and `+ ` lines for removed and added lines, and `~ ` lines with `[-old-]` and `{+new+}` around the words that changed.
`tidemark rounds <path> --grep WORDS` prints one line per hit, with the round, its date, `page` or `export` and the snippet, and `--json` prints them as a list.

## Agent skills

`skills/tidemark/` teaches an agent to write report pages (when to write one, structure, question cards, figures, editing a big page by parts, the comment round trip), and `skills/tutor/` to teach a topic through a lesson.
Both call the `tidemark` command, so the shim above must be on the agent's `PATH`.
An agent that reads skill folders gets them as symlinks, which keep them current with the checkout:

```bash
ln -s ~/code/tidemark/skills/tidemark ~/.claude/skills/tidemark      # Claude Code
ln -s ~/code/tidemark/skills/tutor ~/.claude/skills/tutor
ln -s ~/code/tidemark/skills/tidemark ~/.pi/agent/skills/tidemark    # pi
ln -s ~/code/tidemark/skills/tutor ~/.pi/agent/skills/tutor
```

An agent without skill folders gets a line in its instruction file (`AGENTS.md`) naming `skills/tidemark/SKILL.md` and `skills/tutor/SKILL.md` and when to read them.

## Not adapted yet

Starting a lesson or a revision from the app (`jobs.py`) still drives tuios, Suhyung's terminal manager; the server keeps the job runner off until it drives hc.

## License

MIT, copyright Sylvain Hellin and Suhyung Jang; see `LICENSE`.
The bundled fonts keep their own licence, the SIL Open Font License.
