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
- A page that teaches a concept, a method or how a system works carries `<meta name="tidemark-kind" content="lesson">` in its `<head>`, right after `<meta charset="utf-8">`, whichever skill writes it and wherever the page lives (`tidemark tags <path> --add lesson` writes the line), so the reader finds it under the tag `lesson`; a report that answers a question, plans, reviews or decides does not.
- A self-contained web app the reader uses again and again (not a report) carries `content="app"` in the same line instead: it leaves every list and gets its own entry in the app's sidebar, named by its `<title>`; only on the reader's request.
- A follow-up on the same topic revises the existing page in place instead of starting a second one; the page marks what changed since the reader's last visit.

## Make it

1. `tidemark new <dir>/YYYY-MM-DD_<slug>.html --title "..."`, next to the work it belongs to (the repo, the project folder).
   `--theme <name|path.css>` overrides the configured theme for one page; `--id` sets the page's `data-doc-id` (its storage key and permanent link id) when it should differ from the file stem.
   It records the current agent session (`$TIDEMARK_SESSION`, else pi's `$PI_SESSION_ID`, else Amp's `$AMP_CURRENT_THREAD_ID`; `--session <id>` when the harness exposes none) in `<meta name="tidemark-session">`, and Send to agent later delivers the reader's comments to that session.
   In a pi subagent it records the session that dispatched the subagent, never the subagent's own; a parent that writes pages through a subagent passes `TIDEMARK_SESSION=<its own $PI_SESSION_ID>` in the task to make that explicit.
2. Replace everything inside `<main>`; leave `<head>` as it is, and add no `<style>`, `<script>`, wrapper divs or ids.
   A page's mockups or sub-pages go in a folder below the page's folder, are linked from it and carry no `data-doc-id`, so the server serves them as part of the page and does not list them; one with a `data-doc-id` of its own is listed as a page of its own.
3. `tidemark url <path>` prints the server link of a page under a configured root, starting with the config's `base_url`; the hand-over, notes, mails and other devices get that link, never a `file://` path or an address typed by hand.
   A page with its own `data-doc-id` (a URL-safe slug) gets the permanent link `/p/<data-doc-id>` once the server finds it, which survives a move or rename and opens offline on a device whose app saved the page.
   Without one (or with the template's `report-slug`), with `--direct`, or when the server lookup fails (unreachable, page not found, id shared; reason on stderr), it prints the path link.
4. Leave opening the page to the reader: `tidemark open <path>` is for a person at the keyboard, since a tab that pops up unasked interrupts them.
5. `uv run REPO/template/bundle.py <page.html>` writes a self-contained copy for someone without the repo, with fonts and local images inline; `--pdf` also prints it to PDF.

## Structure

- The title names the subject in eight words at most, the same in `<title>` and the `h1`, so it scans in a tab, a list or a link: `How BrowserOS neo works`, `Options for the offsite venue`.
  The finding goes in the first sentence of the lede, never in the title.
- Open with `p.eyebrow` (project and kind of page), the `h1`, a `p.lede` of two or three sentences (what the page holds, what it rests on, what the reader does with it) and `p.meta` with the date and the sources.
- `h2` sections and `h3` subsections build the outline, the search counts and the folding; headings inside callouts, cards and `details` stay out of the outline.
- What needs the reader comes first: a `callout decision` or `callout warning` near the top.
- Key figures (`div.kpis`) only on a page the reader returns to for its numbers (a status board, a dashboard, a measurement), at most four, each a value the reader acts on or compares across visits.
  Counts of the page's own parts (sessions read, questions asked, fixes shipped, sections) never go in a key figure: the lede says them in a clause or leaves them out.
- A first read takes ten minutes at most; detail goes into `details` blocks or a later round.
- One idea per paragraph; a comparison across more than two attributes is a `<table>` (`td.num` for numbers).
- A table holds tabular data only: short values compared across rows; items that each carry a title and a few sentences go in a numbered list or `h3` blocks, the title on its own line and the description below.
  A sentence in some cells is fine up to three or four columns: on a narrow screen the table turns into one card per row.
- A hierarchy (a taxonomy, a class tree, a folder tree) is a `ul.tree` of nested lists, or a `table.tree` with `data-level` on each row when every node carries columns (counts, labels); never box-drawing characters or a `<style>` of the page's own.
- Label and value pairs (target, evidence, rationale) are a `dl.fields`; a value may hold a code block or a list.
- A code block is `<pre data-lang="python"><code>…</code></pre>` with plain text inside: `data-lang` gives it its colours (languages in `template/README.md`), and no span or colour goes into the code.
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
- A card about images, a table or a draft sits directly below them, never in a closing "Questions" section, so the reader answers without scrolling back to match labels to pictures.
- `data-id` is a stable slug, kept across revisions while the question stays open.

## Pages rewritten on a schedule

- A page an agent rewrites every run (a radar, an inbox of findings) gives each entry a `data-item-id` that stays the same across runs; the reader marks it read or archives it, and that state survives the rewrite (template README, Items with a read and archived state).
- Each run first reads `tidemark items <path>` and moves the archived items off the page before adding new ones.

## Other parts of this skill

- `figures.md`: before adding a figure (existing visuals first, then `tidemark fig build` on a `.tex` or `.py` source).
- `parts.md`: a page over about 20 kB or one several agents work on, read and edited by parts (`tidemark page outline`, `get`, `set`, `patch`); a short page one agent works on is read whole.
- `review.md`: when the reader's export comes back, pasted or by Send to agent, and when the reader asks to put a page on the task list or the reading list.

## Before the hand-over

- Every image path resolves and every tag is closed; `<main>` holds content only.
- `tidemark page check <path>` lists a missing `<html>` or `<main>`, duplicate ids, a missing or misplaced `data-doc-id`, unclosed or stray tags inside `<main>` and incomplete question cards, one per line, and exits 1 when it finds any; tags outside `<main>` are yours to check.
- A revision of a page the reader has open is written to the same file: the served tab updates in place, so the hand-over never asks the reader to reload.
- Look at the result: `tidemark shot <path>` waits until the page has loaded and prints the paths of PNG pictures, the page in readable parts from top to bottom.
  Add `--mode both` (light and dark) for a page with figures, `--width 390` for a phone, `--full` for one picture of the whole page.
  stderr names every image or file that did not load and whatever is still cut off; a long table is shown to its last row, a closed `details` block stays closed.
