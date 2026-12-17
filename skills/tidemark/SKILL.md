---
name: tidemark
description: "Write an HTML report page the reader opens in a browser, comments on, answers and exports back into the chat: for any answer beyond a short chat reply (tables, figures, a concept, an audit, a plan, several questions), with the tidemark CLI (tidemark new, open, url, fig build)."
---
# Pages

A page is an HTML file whose `<main>` holds only content; the shared template adds the top bar, outline, search, comments, question controls and the Markdown export when the page loads.
`REPO` below is the tidemark checkout: the folder two levels above the real path of this file (resolve the symlink with `realpath`).
`REPO/template/README.md` is the reference for every class and for what the reader can do; read its sections Make a page, Content conventions and Components before the first page of a session.
`tidemark --help` lists the commands, and `tidemark config` prints the effective configuration (`~/.config/tidemark/config.toml`, keys in `REPO/config.example.toml`).

## When to write a page

- Anything beyond a short chat answer: explanations with figures, audits, comparisons, research syntheses, plans, dashboards, and any batch of more than two questions for the reader.
- Markdown stays right for short records and for files another program reads; a document that leaves as a PDF belongs in a typeset format.
- A page that teaches a topic until the reader can explain it is a lesson: use the `tutor` skill.
- A page that teaches a concept, a method or how a system works carries `<meta name="tidemark-kind" content="lesson">` in its `<head>`, right after `<meta charset="utf-8">`, whichever skill writes it, so the app lists it with the lessons; a report that answers a question, plans, reviews or decides does not.
- A follow-up on the same topic revises the existing page in place instead of starting a second one; the page marks what changed since the reader's last visit.

## Make it

1. `tidemark new <dir>/YYYY-MM-DD_<slug>.html --title "..."`, next to the work it belongs to (the repo, the project folder).
   `--theme <name|path.css>` overrides the configured theme for one page; `--id` sets the storage key when the file stem is not the slug.
   It records the current agent session (`$TIDEMARK_SESSION`, else pi's `$PI_SESSION_ID`, else Amp's `$AMP_CURRENT_THREAD_ID`; `--session <id>` when the harness exposes none) in `<meta name="tidemark-session">`, and Send to agent later delivers the reader's comments to that session.
   In a pi subagent it records the session that dispatched the subagent, never the subagent's own; a parent that writes pages through a subagent passes `TIDEMARK_SESSION=<its own $PI_SESSION_ID>` in the task to make that explicit.
2. Replace everything inside `<main>`; leave `<head>` as it is, and add no `<style>`, `<script>`, wrapper divs or ids.
   A page's mockups or sub-pages go in a folder below the page's folder and are linked from it, so the server serves them as part of the page and does not list them.
3. `tidemark url <path>` prints the server link of a page under a configured root, starting with the config's `base_url`; the hand-over, notes, mails and other devices get that link, never a `file://` path or an address typed by hand.
   It is the permanent link `/p/<data-doc-id>`, which survives a move or rename, when the page has its own `data-doc-id` and the server finds it; it also opens offline on a device whose app saved the page.
   A page with no `data-doc-id`, or with the template's `report-slug`, gets the path link with no note; a failed server lookup (server unreachable, page not found, id shared with another page) gives the path link with the reason on stderr.
   `--direct` prints the path link always.
4. Leave opening the page to the reader: `tidemark open <path>` is for a person at the keyboard, since a tab that pops up unasked interrupts them.
5. `uv run REPO/template/bundle.py <page.html>` writes a self-contained copy for someone without the repo, with fonts and local images inline; `--pdf` also prints it to PDF.

## Structure

- The title names the subject in eight words at most, the same in `<title>` and the `h1`, so it scans in a tab, a list or a link: `How BrowserOS neo works`, `Options for the LOC Day venue`, `Review of Suhyung's tutor app`.
  The finding goes in the first sentence of the lede, never in the title: wrong `Agents drive one shared browser on the home server and keep what they learn in plain files`.
- Open with `p.eyebrow` (project and kind of page), the `h1`, a `p.lede` of two or three sentences (what the page holds, what it rests on, what the reader does with it) and `p.meta` with the date and the sources.
- `h2` sections and `h3` subsections build the outline, the search counts and the folding; headings inside callouts, cards and `details` stay out of the outline.
- What needs the reader comes first: a `callout decision` or `callout warning` near the top.
- Key figures (`div.kpis`) only on a page the reader returns to for its numbers (a status board, a dashboard, a measurement), at most four, each a value the reader acts on or compares across visits.
  Counts of the page's own parts (sessions read, questions asked, fixes shipped, sections) never go in a key figure: the lede says them in a clause or leaves them out.
- A first read takes ten minutes at most; detail goes into `details` blocks or a later round.
- One idea per paragraph; a comparison across more than two attributes is a `<table>` (`td.num` for numbers).
- A table holds tabular data only: short values compared across rows. Items that each carry a title and a few sentences of explanation go in a numbered list or `h3` blocks, the title on its own line and the description below, since a table squeezes the prose into a narrow column of three words per line.
  A table with a sentence in some cells is still fine for up to three or four columns: on a phone or a narrow window it turns into one card per row on its own, the column names above the values.
- A hierarchy (a taxonomy, a class tree, a folder tree) is a `ul.tree` of nested lists, or a `table.tree` with `data-level` on each row when every node carries columns (counts, labels); never box-drawing characters or a `<style>` of the page's own.
- Label and value pairs (target, evidence, rationale) are a `dl.fields`; a value may hold a code block or a list.
- A formula is MathML Core written into the page (`<math display="block">` or inline `<math>`, with `mi mn mo mfrac msub msup msubsup munder mover msqrt mrow mtext`), never LaTeX source, a `<pre>` block or a script; a fence such as `idf(t)` goes in its own `mrow`, else its brackets stretch to the height of the fraction beside it.
- A screenshot, render or figure the text mentions is displayed on the page, with its source path in the caption.
- Claims carry their source: a link, `p.src` under the block, or a `blockquote` ending in `span.src`.

## Question cards

- Ask through `div.question` cards (`data-type` single, multi or text; markup under Question cards in the template README), never in prose the reader has to answer somewhere else.
- Each card stands on its own: the problem in one sentence, options that state their trade-off, and the recommended option marked "(recommended)", which the page shows in the accent colour.
  The reader does not hold the project's ticket or decision numbers in memory, so name things in words.
- The question in `p.q-text` is one sentence of about 20 words at most; the evidence behind it (counts, file names, examples) goes in a `div.q-detail` right after it, as a list when there are several points.
  The export quotes the question line alone, so that line makes sense without the details.
- Every choice card gets an Other option with a box for the reader's own answer; `data-other="false"` on the card leaves it out where an answer outside the list makes no sense.
  The reader can also add own options to the list, edit the text of any option and comment on any single option; the export reports them as `(own option)`, `Own options not chosen:`, `(edited from "...")`, `Edited options not chosen:` and `Comments on options:`, so read those lines when the answers come back.
  A card left untouched has no section in the export; its header line `Not answered: ...` lists the cards still open.
- A card about images, a table or a draft sits directly below them, never in a closing "Questions" section, so the reader answers without scrolling back to match labels to pictures.
- `data-id` is a stable slug, kept across revisions while the question stays open.

## Pages rewritten on a schedule

- A page an agent rewrites every run (a radar, an inbox of findings) gives each entry a `data-item-id` that stays the same across runs; the reader marks it read or archives it, and that state survives the rewrite (template README, Items with a read and archived state).
- Each run first reads `tidemark items <path>` and moves the archived items off the page before adding new ones.

## Big pages

- A page over about 20 kB, or one several agents work on, is read by parts: `tidemark page outline <path>` lists each section (`sec:<heading id>`), question card (`q:<data-id>`) and item (`item:<data-item-id>`) with a short hash and its size, and `tidemark page get <path> <address>` prints one part's hash and its exact HTML.
- `--depth 1` keeps the outline to its top level (the h2 sections and any part outside them), `--json` prints it as JSON, `--find TEXT` (or `/RE/`) keeps the parts whose text matches, and `sec:a/q:b` names a part inside a section when an id alone is ambiguous.
- An id marked `*` in the outline is derived from the heading text and not yet written into the page; reading never changes the file.
- `tidemark page check <path>` after an edit lists duplicate ids, unclosed tags in `<main>` and incomplete question cards, one per line, and exits 1 when it finds any.
- Such a page is edited by parts too, never with a whole-file rewrite: `get` the part, then write it with the hash `get` printed.
  `set <path> <address> --if-hash H` replaces the part with the HTML on stdin (or `--file F`); `patch <path> <address> --if-hash H --old S --new S` replaces the one occurrence of S in the part; `insert <path> --before|--after ADDR` or `--into ADDR --first|--last` adds HTML and takes no hash; `delete` and `move ... --before|--after ADDR` (or `--into ADDR --first|--last`) take `--if-hash` as well.
- The hash covers the part's exact bytes, so exit 3 means someone changed the part since your `get`: `get` it again, redo the edit on the new text and write with the new hash, never a guessed one.
- A write refuses content that is not whole elements (exit 2) and a result with a fault `check` did not report before (exit 1, faults listed), and then leaves the file untouched; a successful write prints the new hash of each changed part.
- A section's new content starts with its heading; the first write touching a section writes its id into the heading, so `sec:<id>` stays the address after the heading is renamed.
- A short page is still read whole.
- A tab that `tidemark serve` serves shows each write to the file within a second or two, in place, and waits while the reader has a selection, a dialog or a menu open: the reader keeps the scroll position, a comment being typed, the answers, folds and search; a hand-over never asks the reader to reload.

## Figures

Read `figures.md` next to this file before adding one: existing visuals first, then `tidemark fig build` with the configured backend.

## The review round trip

1. The reader comments on text or elements, answers the cards and writes general notes, then pastes the Markdown export into the chat.
   Each comment quotes its passage or names its element by CSS selector; each answer carries its card's `data-id`.
   The export's line "Written in agent sessions: ..." names the sessions that wrote the page.
   On a page `tidemark serve` serves, the reader can instead press Send to agent, which delivers the same export to the session that wrote the page as a follow-up message; a pasted export is handled the same way.
2. When those sessions are not the current one, read what they discussed first, then address every comment and answer; an ambiguous one gets a question back, not a guess.
   When the setup has a search over past sessions (a recall agent), hand it the ids, the page path and the comments, and work from its brief.
   Without one, a UUID is a pi session in `~/.pi/agent/sessions/*/*_<id>.jsonl` and an id `T-` and a UUID is an Amp thread, which `amp threads markdown <id>` prints; both run to hundreds of kilobytes, so read the user messages first, in a subagent when the harness has one.
3. Revise the same file in place: rewrite what the comments point at, remove the answered cards, add cards for what is still open, run `tidemark session <path> --add` so the page lists this session too, and hand the path back.
4. Leave the stored comments alone: on its next load the revised page clears what the export carried and marks the blocks that changed.
   The server keeps a round of the page at each Send: `tidemark rounds <path>` lists them, and `<page url>?round=N` shows the page as round N saw it, read-only, when a comment refers to an earlier version.
   `tidemark rounds <path> --diff N..` prints what changed in the text since round N, and `--grep WORDS` finds the rounds where a phrase from a comment appeared; `<page url>?compare=N` shows those changes marked on the page.
5. A decision settled in the export also goes wherever the project records its decisions.

When the reader asks to put a page on the task list or the reading list, run `tidemark tags <path> --add task-list` (or `reading-list`); without that request, leave a page's tags alone.

## Before the hand-over

- Every image path resolves and every tag is closed; `<main>` holds content only.
- Look at the result when a browser or screenshot tool is available, in light and dark mode for a page with figures.
