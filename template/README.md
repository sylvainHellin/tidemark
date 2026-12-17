# The page template

HTML template for every overview, report, dashboard and lesson an agent writes for its reader, with a review layer: the reader comments on text or on whole elements, answers question cards, and pastes the export back into the chat.
Its default look is the Basenord palette (Palette D) with Inter and Inter Display, with light and dark modes, page search, a live outline, collapsible sections and change marks since the last read; themes change the look (see Themes).

A page carries only content.
All styling lives in `report.css` (fonts embedded) and one theme stylesheet, and `report.js` builds the top bar, outline, search, question controls and comment panel when the page loads.
Report pages link these files by absolute `file://` path to this folder, so they open from disk in a Chrome-engine browser on the machine that holds the repo with no build step and no network access; Safari does not load those links for a page opened from disk and needs the server or the bundled copy; the server rewrites those links for the browsers it serves, and `bundle.py` makes a self-contained copy for anyone else.
Lesson pages link them as `../_assets/`, a symlink in the lessons folder to this folder, which the server also serves at `/lessons/_assets/`.

This README is the reference for the template itself; how an agent writes a good page (when to write one, structure, question cards, figures, the round trip) is the skill in `../skills/tidemark/`.

`example.html` is a filled example (a project catch-up); `screenshot-light.png`, `screenshot-dark.png` and the two `-narrow` variants show it.
`screenshot-comments.png` (1440 by 1100) shows the panel with one answered question, two comments and the General notes button marked for notes, and `screenshot-clear-dialog.png` shows the Clear all confirmation.
`scripts/panel_screenshots.py` takes `screenshot-comments.png` again and renders the panel and the notes dialog at iPad and phone sizes.

## Files

- `report.html`: the skeleton `tidemark new` copies, about 50 lines; `lesson.html`: the skeleton `tidemark lesson new` copies.
  Both link the assets relatively, so they render in this folder as they are, and the commands point the links at the template and the configured theme.
- `themes/`: `plain.css` (the look report.css defines, no overrides), `tum.css` (TUM corporate design), `basenord.css` (the Basenord brand, pinned).
- `report.css`: tokens, components, print styles and the embedded woff2 fonts (about 250 KB, almost all fonts).
- `report.js`: all behaviour, attached on `DOMContentLoaded` to plain semantic markup.
  The page loads it from `<head>` without `defer`, so the stored light or dark mode applies before the first paint.
- `review-sync.js`: mirrors a lesson's answers, comments and notes to the server, so they follow the reader between devices; the library app loads it.
- `rounds.js`: the Earlier rounds item of the More menu, which the server adds to a page that keeps rounds; it shows once the page has a round and lists each one with links to its read-only view (`?round=N`), its changes from the round before (`?round=N&compare=N-1`) and its export; it links to the changes since the latest round on the live page (`?compare=N`), compares two rounds picked in its From and To lists, and searches every round of the page for words, listing each hit with a snippet (main README, "Round history").
  In a compare view the server adds round N's page as the JSON block `#bn-compare-base`, and `report.js` marks the changes against it instead of the stored copy, without storing anything; there the marks start on and Mark as read is in neither the bar, the More menu nor the palette.
- `fonts/serif-kr.woff2`: a Korean serif subset for graded answers, loaded only when a Korean glyph needs it.
- `bundle.py`: inlines report.css, the theme and report.js into one page for sharing, with the favicon, fonts and local images as data URIs, and optionally prints it to PDF.
- `favicon.png`, `favicon.ico`, `apple-touch-icon.png`: the tab icon, the app's logo mark (three lines of text on a Basenord tile); `report.html` links `favicon.png`, and the server serves the other two at the site root.
  `icon/icon.svg` is the one source of every icon, the library app's included; `uv run template/icon/build.py [other.svg]` renders them all (needs the `resvg` CLI).
- `example.html`: the skeleton filled with real content and two question cards.
- `docs/`: the change-tracking design page with its figure source, and `demo.html`, which shows the change marks on one file (`?v=1`, then `?v=2`).

Verify a change to `report.js` in a Chrome-engine browser (Ardia, Chrome) and in Safari, there on a bundled copy or through the server.

## Themes

A theme is a stylesheet linked after `report.css` that overrides its tokens (colours, `--heading`, `--font`, `--font-display`, `--font-features`) and nothing else; `themes/tum.css` is the model for a new one.
`tidemark new` and `tidemark lesson new` link the theme the config names (`theme`, `lesson_theme`): a name from `themes/` or a path to any `.css` file; `tidemark new --theme <name>` overrides it for one page.
To switch an existing page, change its theme `<link>` line.

## Make a page

1. Create the page where the work lives, named `YYYY-MM-DD_<slug>.html`.
   `tidemark new <dest>/2026-10-16_catch-up-overview.html --title "Project catch-up"`
   It copies the skeleton, links the template and the theme, and sets `<title>`, the h1 and `data-doc-id` (default: the file stem).
2. Comments and answers are stored in the browser under `data-doc-id`, so they survive a rename or a move of the file; pass `--id` for a slug other than the file stem.
   When the agent's session id is known (`--session`, else `$TIDEMARK_SESSION`, else pi's `$PI_SESSION_ID`, else Amp's `$AMP_CURRENT_THREAD_ID`), `new` also writes `<meta name="tidemark-session" content="<id>">` after the charset line.
   An agent in another session that revises the page appends its own id with `tidemark session <path> --add`, so the line lists every session that wrote the page, oldest first, and the export names them.
3. Keep the title short, eight words at most naming the subject (`How BrowserOS neo works`), the same in `<title>` and the h1; the top bar, the tab and the library list show it.
4. Replace everything inside `<main>` with the content.
   Leave the `<link>` and `<script>` lines in `<head>` as they are, and add no `<style>` or `<script>` of your own.
   Adding `defer` to the script tag brings back a flash of the system theme on load when the stored mode differs from it.
5. Run `tidemark open <path>` and hand over the path; `tidemark url <path>` prints its server link.
   From a server session with `[remote_open]` configured, the page opens on the Mac a few seconds later, once the file sync has delivered it.

The page needs nothing else: no header, no outline markup, no wrapper divs, no ids.
Headings get ids from their text, tables get their frame, and code blocks get a Copy button at load time.

## Content conventions

- A page that teaches a concept, a method or how a system works carries `<meta name="tidemark-kind" content="lesson">` right after `<meta charset="utf-8">`; the library app shows it with the tag `lesson`, wherever it lives under the server's folders, and opens it in the same page reader as any other page, with Earlier and Later lesson in its More menu.
  Without the line, or with another `content`, the page is a report; `lesson.html` carries it, `report.html` does not, and adding or removing the `lesson` tag in the app writes or removes the line.
- Start with `p.eyebrow` (project and kind of report), the `h1` naming the subject, `p.lede` whose first sentence states the finding, and `p.meta` holding `<span>` items such as the date and the sources.
- Use `h2` for sections and `h3` for subsections; the outline is built from them.
  Headings inside callouts, cards, figures, key-figure cards, question cards and `details` stay out of the outline, as does any heading with class `bn-notoc`.
- Write plain `<table>` markup.
  A first row of `<th>` becomes a sticky header, rows are zebra-striped, and a table too wide for the column scrolls sideways inside a frame.
  A table with prose in its cells (any cell over 60 characters, `td.num` aside) turns into one card per row when the text column is narrower than 40em, or 55em for four or more columns: the first cell heads the card, each other cell shows its column name above it, and short values (24 characters at most) share a line.
  The widths are in em of the text column, not of the window, so a phone, an iPad in portrait, a narrow window and a large text size in the app all count.
  Use `td.num` for right-aligned figures and `td.nowrap` for identifiers.
- Write code blocks as `<pre data-lang="bash"><code>...</code></pre>`; `data-lang` is optional.
- Write formulas as MathML Core, which the browser lays out with no script: `<math display="block">` for a display formula, `<math>` inline, built from `mi`, `mn`, `mo`, `mfrac`, `msub`, `msup`, `msubsup`, `munder`, `mover`, `msqrt`, `mrow` and `mtext`; never LaTeX source or a script.
  A display formula gets room above and below and scrolls sideways when wider than the column; a comment or a change inside a formula marks the whole formula, and the export writes it as linear text (`score = ∑_(t ∈ q) idf(t)`).
- Use `.grid-2` or `.grid-3` for side-by-side columns, `.card` for a plain panel, `dl.fields` for label and value pairs, `details` for collapsible material, `blockquote` with a trailing `span.src` for quoted sources, and `p.src` for a source line under a block.

## Components

- Callouts: `<div class="callout note|warning|decision|success">` with an optional `<p class="callout-title">`, a panel in the page colour with a thin neutral border, its colour only in the icon and the title; with a title the icon sits on the title line and the text takes the full width.
  `warning` covers deadlines and risks, `decision` covers what the reader has to decide, `note` covers context and caveats, and `success` covers what is done.
  A `decision` callout holding an `<ol>` lists several decisions, each with its recommendation.
- Graded answers: inside a callout, a folded `<details class="qa">` holds the question in `div.qa-q` and the reader's verbatim answer in `div.qa-a`, each led by a `span.qa-k` label.
  In the explanation, `<q class="said">` quotes the answer and `<q class="asked">` the question; both render in serif (`--font-serif`), the answer in the accent colour and the question in neutral.
- Badges: `<span class="badge ok|info|warn|danger|neutral|accent">label</span>`; add `plain` to drop the dot.
  Use `ok` for done, `info` for in progress or with the agent, `warn` for waiting or at risk, `danger` for blocked or overdue, `neutral` for parked or later, and `accent` for anything that needs the reader.
- Key figures: a `div.kpis` holding `div.kpi` items, each with `span.kpi-label`, `span.kpi-value` and an optional `span.kpi-note` or `span.kpi-delta up|down`; they render as one strip between two rules, divided by hairlines.
  `.kpi.accent` sets one value in the accent colour, for the single figure that needs attention.
  Use them only on a page the reader comes back to for its numbers, never to count the page's own parts.
- Trees: `ul.tree` (nested `ul`) draws guide lines from each parent to its children, the top level in bold.
  `table.tree` keeps columns beside the nodes: `data-level="0"` to `"6"` on each `<tr>` indents its first cell and draws one guide per level; it never turns into cards.
- Label and value pairs: `dl.fields` with `dt` and `dd`; the labels take up to 13rem, and in a column narrower than 36em each label sits above its value.
- Figures: `<figure class="fig">` around an `<img>` (a `data:` URI keeps the page portable) or an inline `<svg>` with a `viewBox`, plus a `<figcaption>`.
  Figures are numbered automatically and enlarge on click; `fig bare` drops the frame.
  In the enlarged view the figure zooms up to 800 % (pinch, Ctrl or Cmd with the wheel, `+` `-` `0`, the buttons at the top right, or a click on it, which toggles 250 % and back) and pans (drag, or the wheel once zoomed); a click beside it, × or Esc closes it.
  Inline SVG can use the page tokens, for example `fill="currentColor"` or `stroke="var(--ocean)"`, so it follows the dark mode.

### Question cards

A question card asks the reader something the agent needs decided; the reader answers it in the page, and the answer travels with the export.

```html
<div class="question" data-id="queue-choice" data-type="single">
<p class="q-text">Which queue should the import service use?</p>
<div class="q-detail">
<ul>
  <li>The service already writes to Postgres; Redis would be a new server to run.</li>
  <li>The peak load is 40 jobs a minute, from <code>import_nightly</code>.</li>
</ul>
</div>
<ul>
  <li data-value="postgres">Postgres queue table (recommended)</li>
  <li data-value="rq">RQ with Redis</li>
</ul>
</div>
```

`p.q-text` is the question itself, one short sentence in bold.
The optional `div.q-detail` right after it holds the evidence behind it in ordinary page markup (paragraphs, line breaks, lists, inline code, links), set in regular weight, the body font and the muted colour, slightly smaller than the question.
The page search finds words in it, and its filter keeps the card; the export and the panel's Questions section quote only the question, since the agent that wrote the page has the details.
The options are the card's own `ul` or `ol`; a list inside `q-detail` stays a list.

`data-type` is `single` (radio buttons), `multi` (checkboxes) or `text` (a free-text box, no list).
`data-id` is the stable key the export reports, and `data-value` on an option is optional: without it the option's text is its key, a line break (`<br>`) counted as a space and words the change view shows deleted left out, as in its label.

The recommended option says "(recommended)" in its text, usually at the end, or carries `data-recommended` on its `li`; either way `report.js` shows "(recommended)" in the accent colour, so it stands out at a glance; the row itself looks like the others.
The text stays as written, and the export repeats "(recommended)" with the chosen option.

A choice question also ends its list with Other, the reader's own option, typed into that row itself (typing chooses it); the radio or checkbox sits in the middle of every row, and the export reports what the reader wrote as `Other: <text>`, beside the ticked options of a `multi` card.
Leaving the row, or Enter in it, moves that text into the list as an own option: a dashed row, chosen at once, and Other is free for the next one (Shift+Enter breaks the line instead); a comment on Other moves with the text to the new option, a click on another option of a `single` card leaves that option chosen and the text in the list unchosen, and a click on the option the text names toggles it as usual.
Text that matches an option already in the list (its value, its label or the text an edit shows) chooses that option instead of adding a second one.
On a multi card the text goes in chosen even when the reader clicked Other's box after typing, which unticks it, since typing has ticked it already; to leave it unchosen, untick it in the list.
The export marks a chosen own option `(own option)` and lists the ones left unchosen as `Own options not chosen: ...`.
A card with nothing saved (no choice, text, comment or edit) takes no section in the export; the header line `Not answered: ...` names every card without an answer, also one that has only comments or edits, whose section then gives just those lines.
The text of every option, the agent's and the reader's own, is editable in the row, as Other is: a click on it puts the caret there and chooses the option (it never unchooses it), typing chooses it too, and the radio or checkbox and the row around the text toggle as before.
From the keyboard the text is a tab stop after its radio or checkbox: Enter or F2 opens it for editing with the caret at the end and chooses the option; Space on the radio or checkbox and Enter on a link act as before.
Text with markup (a link, code, bold) shows rendered until the click, then turns into plain text for editing (a line break becomes a space); a link still follows. Leaving the text unchanged shows it rendered again, edited text shows as plain text in its place, which the page search finds while the original it replaces is hidden from it and from the option's label; a search left open keeps its hits when the text comes back unchanged and searches again after an edit; "(recommended)" stays outside the text, a space after it as before.
Enter leaves the text (Shift+Enter breaks the line), with the same Vim keys and ways out as Other's box; focus leaving the page or its frame, as to another window, does not count as leaving it, and the reader's first click or focus back in the page leaves it then, the click landing where it was aimed.
An edit of the agent's option keeps the option's key and is saved as `edits: {value: text}`: the export shows a chosen one as its new text with `(edited from "<original>")`, lists the others as `Edited options not chosen: ...`, also for an option a revision removed, and an edit alone does not answer the card; emptying the text brings the original back, since a comment is the place to say an option is wrong.
Editing an own option renames it, with its choice, comment and place; emptying it removes it, and renaming it to another option's text merges it into that option once the reader leaves the text, so a reload before that loses neither comment.
Every option row, preset, own or Other, has a Comment button (a speech bubble) beside it that opens a box under the row for a remark on that option alone, whether it is chosen or not, and folds it again (the comment stays, the button shows it is there); the box is indented under the option, ends where the option ends, grows with its text, and is smaller and in the page comments' tint, so it does not read as one more option; the export lists them under `Comments on options:`, also one on an option a revision removed, and a comment alone does not count as an answer.
The card has no note field of its own: a remark goes on the option it concerns, or on Other.
`data-other="false"` on the card leaves Other out, for a question no answer outside the list can settle (yes or no, a choice between two builds).

### Items with a read and archived state

A page the agent rewrites on a schedule (a news radar, an inbox of findings) marks each entry with `data-item-id`, a stable id the agent keeps across revisions.

```html
<section class="entry" data-item-id="hf-qwen3-vl-8b">
<h3>Qwen3-VL-8B</h3>
<p>What it is, why it matters.</p>
<p class="src">Hugging Face, 1 December 2026</p>
</section>
```

`report.js` puts two buttons on the item's title line, its `.item-title`, else its first heading, else its first element.
Read folds the item to that line (Unread opens it again), and Archive hides it, with Undo in a toast; a Show archived button after the last item brings the archived ones back, dimmed, each with Unarchive.
The state is stored under the item id (`anno:<key>:items`), synced between devices with the comments, and never reset when the page changes, unlike the section folds.
Item headings stay out of the outline and fold only with Read.
`tidemark items <path>` prints the ids of the page's archived items, one per line (`--state read` or `all`, `--json` for the whole state), from the server, or from its data folder when the server is down, so the next run moves them off the page.

## Review round trip

1. The agent writes the page, with question cards for anything it needs decided, and hands over the path.
   A screenshot, render or figure mentioned on the page is displayed in it, with its path in the caption.
2. The reader reads it in the browser, comments, answers the cards, and writes general notes in the General notes dialog.
3. The reader presses Cmd+Shift+X, or chooses Export Markdown in the top bar's More menu, and pastes the result into the chat.
   Cmd+Shift+X works from anywhere on the page, a text box included, and behaves like the menu item.
   When the clipboard is blocked, Cmd+Shift+X and the menu item download the file instead; Download Markdown in the More menu always downloads it.
   On a page `tidemark serve` serves, Send to agent, above Export in the More menu, hands the same export straight to the agent session that wrote the page (see Send to agent below), so nothing needs pasting.
4. The agent revises the same file in place, removes the question cards that are answered, and hands the path back.
   When the export names sessions other than its own, the agent reads what they discussed before it answers (through a recall search when the setup has one; the skill names the fallbacks), and adds its own id with `tidemark session <path> --add`.
5. On the next load the page sees that its content changed and clears what the last export carried, so no manual cleanup is needed (see Review rounds below).
   Clear all in the More menu still wipes everything at any time, after a confirmation dialog.
6. The revised page marks what changed since the version the reader exported, and folds the sections already read that did not change (see Changes since the last read below).

### Send to agent

Send to agent shows only on a page `tidemark serve` serves, in a tab of its own and in the app's page reader.
The server adds `agent-send.js` and the page's id to the page's head; a page opened as a file, or one whose `data-doc-id` another page also uses, has no Send button.
It also needs a target: an agent session in the page's `tidemark-session` line, or a server that can start a new agent (the command of its `[harness] new_agent` on its `PATH`, Amp by default).
It is an item of the top bar's More menu, after General notes.

A click posts the export Export Markdown builds to `POST /api/send` with the page's id and a send id made in the browser, and answers at once; the server's routes are in the main README, "Send to agent".
A status line follows under the top bar, with a close button, above any toast; a Sent line goes after eight seconds.
It reads Sending, then one of Queued in herdr t17 (a pi with the extension, or an Amp thread with the plugin, has it), Queued in Amp on homeserver (an Amp thread outside an hc terminal), Waiting for pi on sylvain-mac (that pi is away), Sending to Paseo agent 1a2b3c4d, Sent once the agent starts on it, Failed: and the server's reason, or Replaced by a newer send.
A line that is not final adds how long the send has waited, as in Waiting for pi on sylvain-mac for 12 min.
While a send is not final, the page asks `GET /api/sends?page=<id>` every three seconds, pauses while the tab is hidden and asks again when it comes back.
The buttons wait while the post is out and while an agent or the server has claimed the send, since a claimed send is already being delivered.
While no agent has taken the send yet, a click makes a new send, which replaces the waiting one.
When no live agent holds the page's sessions, the server starts nothing, and the page asks once for that send in a dialog, No live session holds this page, "Start a new one?".
No, the focused default that Enter, Esc and a click on the backdrop also choose, copies the export to the clipboard to paste into the session the reader works in, and the line reads Export copied: paste it into your session (Copy blocked: use Download .md when the browser refuses).
After a refused copy the line keeps a Copy button, since a click lets the browser copy where Esc may not.
While the clipboard write is out, the line reads Copying the export and the buttons wait.
The page records its review as sent, as Export does, only once the export went out: a live agent queued it, an agent started on it, or No copied it.
The review it records is the one the export carried, even when the reader changed it meanwhile.
Start a new one posts the export again with `"new": true`, which starts an agent of the server's `[harness] new_agent`, an Amp thread by default.
Behind the dialog the line reads No live session holds this page (This page records no agent session on a page without a session line), with a second button, Start a new agent; the line points to Export instead, and no dialog opens, when the server cannot start one.
Start a new agent also shows while a send waits for a pi that is away.
Without a network the export goes to the clipboard as with Export, and the line reads Offline: export copied.
A click after that sends again under the same send id, so the server stores the send once even when only its answer was lost; a click after a final state is a new send.
The send waiting for its final state sits in localStorage under `bn-send:<page id>`, so a reload picks its status up again.
An accepted send records the export snapshot as Export does, so the revised page clears what it carried.

### Review rounds

At load, `report.js` hashes the source of `<main>` before decorating it; that hash is the page revision.
A successful export (clipboard, the download fallback of Cmd+Shift+X and the menu item, Download Markdown or an accepted Send to agent) records a snapshot of what it carried: each comment's id and text, each answer's choice, text and comments, and the general notes.
When the page loads with a revision different from the one of that export, it removes every comment and answer still identical to the snapshot, and the exported notes when the current notes start with them.
Anything added or edited after the export stays, so feedback written while the agent works is never lost; nothing is cleared when there was no export, or when the content did not change.
A toast names what was cleared ("Page revised: cleared 2 comments and 1 answer from your last export."), shown for eight seconds.
The cleared items go to a one-level archive, and Restore cleared round, an item of the More menu shown while that archive holds something, merges them back; the next sweep or Clear all replaces or deletes that archive.
The snapshot, the revision and the archive sit in localStorage next to the comments, under `anno:<doc-id>:round` and `anno:<doc-id>:prev`.

Ways to comment:

- Text: select any text, then press Add comment or Cmd+Shift+M.
  The quote is highlighted and numbered.
  On a touch screen, a long press selects text and Add comment appears under the selection.
- Highlight: press Highlight in the top bar (Space i with Vim keys), then drag over text with a pen or the mouse; both ends widen to whole words, the passage shows in the comment colour as it is drawn, and the release opens the comment box on it.
  A finger still scrolls and its long press still selects, and a pen's touch neither scrolls the page nor calls up the system's text menu.
  A tap acts as a click (it opens the highlight, the figure or the link under it), a drag never also follows the link or opens the highlight it lies in, and controls in question cards keep their own behaviour.
  The mode stays on for the next passage until Highlight is pressed again, Space i, or Esc once nothing else is open (a dialog, a comment box, the panel, the outline, a figure or a change note closes first); Pick and Highlight turn each other off.
- Element: press Pick in the top bar or Cmd+Shift+E, then click a paragraph, list item, table cell or row, table, heading, figure, image, code block, callout, card or key figure.
  The element under the cursor is outlined while hovering; the arrow keys widen to the enclosing element (a cell to its row, a row to its table) and back, Enter or a click opens the comment box, and Esc leaves pick mode.
  A commented element keeps a dashed outline and a numbered badge.
- General notes: a text box for anything not tied to one place, in a dialog centred on the page.
  The General notes button in the panel's head (marked with a dot while the notes are not empty), General notes in the More menu, `n` and Space `n` open it with the cursor at the end of the notes, whether the panel is open or not.
  The box shows about nine lines, grows with its content up to half the visible height (the part above an on-screen keyboard), and can be resized by hand.
  Notes are saved as they are typed; Esc (with Vim keys on, the Esc from normal mode), Cmd+Enter (or Ctrl+Enter, also with Done focused), Done or a click on the backdrop close the dialog and put the focus back where it was.
  The dialog fits the visible part of the screen, so Done stays above an on-screen keyboard.
  Page shortcuts are off while it is open, except Cmd+K, which opens the palette over it, and the Cmd chords of other commands, such as Cmd+Shift+X.

Cmd+Enter (or Ctrl+Enter) or Ctrl+S saves a comment and closes its box.
Clicking a highlight, a badge or an entry in the panel reopens it for editing or deletion.

An image pasted (Cmd+V or Ctrl+V) or dropped into the comment box, the general notes or the answer box of a free-text question card goes to the server, which saves it beside the page in `<page-stem>.assets/` (PNG, JPEG, GIF or WebP, up to 10 MB).
The box gets `![image](<absolute path on the server>)` at the cursor and a thumbnail strip under it, so the comment, note or answer keeps the image across reloads and devices, and the export (and Send to agent) gives an agent a path it can open, an answer's image under that answer.
While the image uploads, the box is read-only and dimmed; the path then replaces what was selected at paste time (in Vim normal mode it goes after the character under the cursor), and one Ctrl+Z takes it out again.
A failed upload leaves the text as it was and says why.
Restore or Clear all during an upload unlocks the general notes or the answer box and leaves the image out of them; the file stays on the server.
Saving a comment during an upload turns Save into "Uploading…" and saves once the path is in; Cancel drops the image.
On a page opened from disk there is no server to keep the image, so a pasted image only shows a notice; pasting text works as before everywhere.

The panel holds only the questions and the comments.
Its head is one row: the title, the General notes button and the close button.
Below it come two sections, Questions (only on a page with question cards, its header showing the answered count, as in "1/2") and Comments (its header showing the number of comments), the comments in document order.
Each section header is a button that folds and unfolds its list; both start open, and the browser remembers which are folded for every page (localStorage `bn-panel-sections`).
The whole panel scrolls as one, with its head staying at the top, and a scroll or swipe over it never scrolls the page behind it, even when its lists are short; the page still scrolls under a gesture outside it.
The panel button in the top bar ("Questions and comments", `c`) carries only symbols: the comment symbol, or on a page with question cards the question symbol and the answered count in its place ("0/2").
The top bar holds the outline button and the title at its left, the More menu (three dots) at its right end at every width, and between them the actions this browser puts on the bar (see The top bar below); every other action sits in the More menu.
The arrow keys, Home and End move through the menu, and Esc, Tab or a click outside close it.
The result of an item ("Copied to clipboard as Markdown.", "Nothing to export yet.") shows for three seconds in a small toast under the bar (under the send status line when one shows), beside the panel when the panel is open.
Cards and export headings name the section only when it is a heading other than the h1, so a comment near the page title carries no section label.
The Questions section has one card per question that carries a choice, a text or a comment: the question number, its section, the question text, the chosen options (with the reader's own under Other) and the comments on single options.
A card with comments but no choice is marked "no choice yet".
A question with nothing saved shows as a single muted line, "Question 1, open", and clicking a card or a line scrolls to the question card and flashes it.
Answers saved for question cards that a revision has since removed are counted in one line at the end.

The export runs in this order: the page title and file path, the agent sessions that wrote the page (from its `tidemark-session` line, when it has one), the general notes, the comments in document order, and one answer per question card (its `data-id`, the question, the choice or text and the comments on options).
Each comment heading names its section when it has one; the body quotes the selected text or the first 120 characters of the element, and an element comment adds a CSS selector such as `main > table:nth-of-type(1) > tbody > tr:nth-of-type(3) > td:nth-of-type(1)`.
The selector is written against the page source as the browser parses it (so a table row path includes `tbody`), with the wrappers and controls added by `report.js` left out; an element with an id is addressed by it, as in `h3#smaller-lessons`.

Comments, answers and notes persist in the browser's localStorage under the page's `data-doc-id` (the file path when it is missing), until a revised page sweeps the exported ones or Clear all deletes them.
When `tidemark serve` serves the page, it adds `review-sync.js`, which mirrors that state to the server under the same key, so it follows the reader to other devices; a deletion stays deleted when two devices merge.
A `data-doc-id` used by two pages is not synced (the server logs both paths): give each page its own id.
`review-sync.js` also listens to `/api/pages/events?url=<page url>` while the page is visible: when the page's file changes on disk, it fetches the new HTML past every cache and, if the answer's `X-Tidemark-Revision` is the announced one, passes it to `window.bn.liveUpdate(html)`; it never reloads, and without that hook it only logs once to the console.
The hook contract: `liveUpdate` updates the open page in place and may return a promise; the version counts as shown once that promise resolves (or the call returns), a throw or a rejection means "not applied" and is retried at the next reconnect, and a second call never starts before the first has settled.
`report.js` provides the hook.
It waits while the reader is in a dialog (the general notes and Earlier rounds included), the palette, the figure viewer, a menu, a leader key, an input method composition, a held mouse button (until the drop, for a link or an image dragged) or a touch or pen highlight drag, the element picker, a text selection in the page or an image uploading into a box.
Then it takes the page's listeners, commands and added nodes down, puts the new `<main>` in place of the old one and builds the page again.
The reader keeps the folded sections, open details, the outline, the panel, the search with its filter, highlight mode, the focus with its caret (a box in Vim NORMAL stays in NORMAL) and a comment being typed; answers, notes, the bar's settings, the panel's folded sections and the change marks' toggle come back from storage.
The scroll comes back last: the first block that was in view and is still on the page stays at the same height on screen.
When the text under a comment being typed is gone, the box stays open with the draft, a note in it says the text is no longer on the page, and a toast says the draft stays in the comment box.
After each update the page's window gets a `tidemark:live-update` event; the library app listens to it to put its buttons back into the new bar and to take the new title, and `rounds.js` to put Earlier rounds into the new More menu.
Over plain HTTP/1.1, the pages of one origin share four streams (the browser keeps six connections per host); a visible page past them waits in line and gets the next free slot in the order the pages asked, and a page opened from `file://` does not listen.
The cap and the order rely on the browser's Web Locks API (`navigator.locks`, in every current browser, but only over HTTPS or on localhost); a page without it, a plain `http://` tailnet address included, opens a stream for every visible page, with no cap.
Clear all opens an in-page dialog, "Clear all comments?", that lists what it deletes: the number of comments, the number of saved answers (every question with a choice, a text or a comment, including questions no longer on the page) and the general notes, each only when present.
Cancel has the focus, and Esc or a click on the backdrop also cancels; the red Clear all button deletes.
Tab stays inside the dialog, page shortcuts are off while it is open, and it never prints.

### The top bar

The actions are Search, Changes (the change marks toggle with the count of changes), Pick, Highlight, Comments panel, General notes, Send to agent, Export Markdown, Download Markdown, Clear all, Previous change, Next change, Mark as read, Dark mode and Vim keys.
Each one sits either on the bar as an icon button or in the More menu, both in one order.
An action the page does not offer is in neither place: Send to agent on a page opened from disk, and Changes, Previous change, Next change and Mark as read on a page without changes since the last read.
With Search off the bar, `/` and the palette still search, and the Search item of the menu opens the search field over the bar.
While the actions on the bar do not fit, the last ones in the order move into the More menu, and the title shortens down to a minimum width; the bar measures itself again on every resize and orientation change, so the More button never leaves the screen.

Customize bar..., the last item of the More menu, and the palette command `bar.customize` open a centred dialog with one row per action; a compare view, which cannot store anything, offers neither.
A row shows the action's icon and name, an "On the bar" checkbox, and Up and Down buttons that move it in the order.
Every change applies at once, and Reset to default goes back to the defaults for the screen.
Tab moves through the rows, Space ticks a box, and Done, Esc or a click on the backdrop close the dialog and give the focus back; on a touch screen every control is at least 40 px.
The browser keeps the choice for every page in localStorage `bn-bar` (the order and the actions on the bar), so an iPad, a phone and a desktop each keep their own.
A stored id the page no longer knows is dropped, and an action added later joins the end of the menu.

Without a stored choice, the defaults follow the screen:

- A phone (the screen's short side under 600 px) has Highlight and the Comments panel on the bar.
- A tablet (a screen under 1100 px wide, or a touch screen) has Search, Changes, Highlight and the Comments panel.
- A desktop has Search, Changes, Pick, Highlight and the Comments panel.

The More menu lists the actions left off the bar in the same order: Search, Changes and Pick when the screen leaves them off, then General notes, Send to agent, Export Markdown, Download Markdown and Clear all.
Restore cleared round (while there is a cleared round to restore) and Earlier rounds (on a page the server serves, once it has a round) follow Clear all wherever it sits, then come Previous change, Next change, Mark as read, Dark mode and Vim keys.
When the app shows the page, it puts Back before the outline button and its status before the More button, and adds its own menu items after Vim keys (Tags and projects, Text size, Hide the bar, Copy link, Download for offline, Open the page alone); none of them is in the dialog.
Customize bar... is the last item.

### Shortcuts

The single keys work only while no text box has focus, so typing and Vim keys never trigger them; they ignore Cmd, Ctrl and Alt combinations.
Single keys sidestep the browser's own Cmd+Shift shortcuts on macOS, such as Cmd+Shift+N for an incognito window in Chrome.
In the app they work as soon as the page opens, before any click, as do the Cmd shortcuts below: while nothing in the app has focus, the app hands a single key, Enter or a Cmd, Ctrl or Alt combination to the page, which takes the focus when it uses the key.
Cmd+K, Esc and Tab stay the app's, and a combination the page does not use, such as Cmd+L, goes to the browser.
The arrows, Page Up and Down, Home, End and Space scroll the page from the start as well, and the page takes the focus with the first of them.

- `n`: open the General notes dialog with the cursor at the end of the notes.
- `c`: open or close the panel of questions and comments.
- `/`: focus the search.
- `?`: list every shortcut in a dialog; `?` or Esc closes it.
- `]` and `[`: jump to the next or previous change since the last read (`]d` and `[d` with Vim keys on).
- `d`: show or hide the change marks.
- Cmd+Shift+M: comment on the selected text.
- Cmd+Shift+E: start or leave pick mode.
- Cmd+Shift+X: export comments, answers and notes as Markdown to the clipboard (a download when the clipboard is blocked).
- Cmd+Enter: save a comment, close the General notes dialog, or leave an answer box.
- Ctrl+S: save a comment.
- Esc: leave pick mode, the search, a comment box, the General notes dialog or the panel; close the outline, a figure or a change note.

Every page command sits in one command list in `report.js`, with an id, a name, its keys (none for most), when it can run and what it does.
The keys above run through that list and the `?` dialog is built from it in the list's order (a command's `order`; `]` and `[` share one row, Ctrl+S has its own through `keyHelp`, and the Alt+click row for the section chevrons sits before `] [`), so a new key shows up there without a second edit.
`window.bn.commands` exposes the list read-only: `bn.commands.find(c => c.id === 'changes.read').run()` marks the page read.
`when()` is true exactly when the page offers the action, its button shown, enabled and not behind a dialog or the figure viewer, and `run()` does what that button or key does, nothing while `when()` is false; Close and Save send Esc and Cmd+Enter to the focused element, so they take the same path as the keys.
Commands without a key: `toc` (contents), `top`, `search.next`, `search.prev`, `search.filter`, `theme`, `home`, `changes.read`, `send`, `send.again` (start a new agent), `download`, `clear`, `restore` (the cleared round), `vim` and `bar.customize`.
The palette and the `?` dialog list every command wherever its action sits, on the bar or in the More menu.
`home`, named All pages as the app's list of every page is, goes to the library's home on a page the server serves: in the app it moves the app to its list (`#/`), on a page opened alone it opens the server's root; a page opened from disk does not offer it, and its `?` dialog leaves out Space `h`.
The command comes with the page template (`report.js`), so a served HTML page that does not load it has no `home` command; in the app the reader's Back link still leads back.

Cmd+K (Ctrl+K outside macOS) opens the command palette on every page, also from a text box; with Vim keys on, `:` opens it too while no text box has focus.
It does not open over a dialog or the figure viewer, and keys an input method is composing with stay with the input method.
It lists the commands whose `when()` is true, each with its name and keys, the ones run last first (localStorage `bn-palette-recent`).
Typing filters them: letters in order in the name or the id, or the typed text in the help.
Up and Down or Ctrl+N and Ctrl+P move (with Vim keys also Ctrl+J and Ctrl+K), Enter runs the command, Esc or Cmd+K closes the palette and puts focus and the page's selection back where they were.
`bn.palette.open()`, `bn.palette.close()` and `bn.palette.isOpen()` drive it from a script.

`bn.addCommand({ id, name, run, when, help, keys, leader, order })` adds a command from outside the page to the same list, so the palette and `bn.commands` show it like the page's own; only `id`, `name` and `run` are required.
The same id replaces an entry, and the returned function removes it.
A `leader` the page's own commands already use stays theirs: the added command keeps its place in the palette but not the Space sequence.
The app adds its page-bar actions this way: Back to the list, Copy link, Larger and Smaller text, Earlier and Later lesson, Download for offline, Open the page alone, Status: Open, Done or Archived, which sets the status through the app's own API, Add to reading list and Add to task list (`apps/ui/src/lib/page-commands.ts`).
Cmd+K while focus is in the app, outside the page, opens the page's palette as well.

### Vim keys

A small Vim mode works in the comment box, the general notes and the answer boxes of question cards (free text, Other and the comments on options).
It is on by default with a mouse or trackpad and off by default on a touch screen (`pointer: coarse`).
With `vim_default = false` in the config, `tidemark new` and `tidemark lesson new` write `data-vim-default="off"` on the `<html>` element, which turns the default off on every device.
The Vim keys item of the More menu, ticked while on, switches it; the browser remembers the setting for every page, and it wins over the default.
A comment box opens in insert mode, Esc switches to normal mode, and a tag on the line below the text box shows the mode.
A box that regains focus always starts in insert mode, so letters typed into a box left in normal mode never run as commands (IME input such as Hangul bypasses the key handler and would otherwise mix with them).
Normal mode knows `h j k l`, `w b e`, `0 ^ $`, `gg G`, `i a I A o O`, `x`, `dd dw cw D C`, `u` (one level) and `p` (the last deletion).
Cmd+Enter works in either mode: it saves a comment (as does Ctrl+S), closes the General notes dialog, and in an answer box it switches to normal mode and leaves the box.
In an answer box the mode tag shows only while the box has focus, and Esc in normal mode (or any Esc with Vim keys off) leaves the box, so the single keys work again.
Esc in normal mode closes the comment box only when its text is unchanged; otherwise the hint asks for Cmd+Enter, Ctrl+S or Cancel.

With Vim keys on, the reading text in `main` also has a cursor: a quiet accent block on one character, drawn without a blink.
It starts on the first line below the bar, and a click in the text puts it there.
`h l` move it by a character, `j k` by a visual line, `w b e` by a word, `0 ^ $` to the line's edges, `{ }` to the previous or next block (paragraph, list item, heading, table row, code block) and `gg G` to the top and bottom; a count such as `3j` repeats a motion.
Ctrl+D and Ctrl+U scroll half a page and Ctrl+F nearly a whole page, and the cursor moves along so it keeps its place on the screen.
`/` focuses the search, Enter puts the cursor on the first match from it (Shift+Enter the last one before it) and gives the page back, and `n N` go to the next and previous match from the cursor, wrapping around.
The view scrolls to keep the cursor in sight, the cursor follows its character through a resize, and it skips folded sections, closed details and hidden text.
The cursor never enters the bar, the outline, the panel or a text box, and Esc out of a box leaves it where it was.
`v` selects from the cursor by character and `V` by whole block; the motions extend the selection, which shows as the page's own, and Esc or a second `v` or `V` leaves.
In a selection, `c` or Enter opens the comment box on it exactly as a mouse selection and Add comment do, and `y` copies it and puts the cursor at its start.
`]` and `[` are only prefixes there, as in Vim, and wait for the next key without a time limit: `]c` and `[c` go to the start of the next or previous commented passage, opening its folded section or closed details, and `]d` and `[d` step through the changes; any other key drops the prefix and acts on its own.
On a commented passage Enter opens its comment and `dd` deletes it as the comment box's Delete does, and `u` brings back the last deleted comment with its text and anchor; on a link Enter follows it, and on a figure it opens the figure as a click does.
`]]` and `[[` go to the next and previous section heading: a folded section's heading counts, the headings its fold hides do not.
`za` folds or opens the section the cursor is in as its chevron does, `zM` folds every section and `zR` opens them all; a fold that hides the cursor takes it to the heading of the outermost folded section around it.
`]q` and `[q` go to the next and previous question card, and `i` or Enter on a card focuses its first option, or its answer box on a free-text card.
On a focused option `j k` move between the options, Space chooses one (a radio selects, a checkbox toggles), `i` edits its text (Other's box on Other), `gc` opens its comment, and Esc gives the keys back to the page cursor, on the card.
A text box in a card keeps its own keys, Cmd+Enter and Esc among them; with Vim keys off a card has only its usual keys.
Because `d`, `n` and `?` are Vim keys there, Space followed by `c`, `d`, `n` or `?` opens the panel, the change marks, the general notes or the shortcuts, and the bare keys do nothing; with Vim keys off the bare keys work as listed under Shortcuts.
Space `h` goes home to All pages, as Space `b` goes back to the list a page was opened from in the app; the `?` dialog lists every Space sequence.
Space `m` opens the group Mark: `m r` marks a revised page as read, and in the app `m o`, `m d` and `m a` set the status; Space `r` adds the page to the reading list in the app, or takes it off, and Space `k` does the same for the task list.

## Reading it

- The page follows the system light or dark setting; Dark mode or Light mode in the More menu switches it and remembers the choice.
  `?theme=dark` or `?theme=light` in the URL forces a mode without storing it, which is how the screenshots are taken.
- `/` focuses the search; Enter and Shift+Enter step through the matches, and Esc clears them.
  Matching ignores case and accents and spans inline formatting.
  The outline shows a match count per section, and the funnel button hides table rows, question cards, `section.entry` blocks and `[data-filter-item]` elements without a match.
- The outline highlights the current section while scrolling; below 1100 px it collapses into the list button in the top bar.
- Every h2 and h3 in the outline collapses: a chevron in the left gutter, shown on hover, hides everything up to the next heading of the same or a higher level.
  Alt+click on a chevron collapses or expands every section at that level, and a collapsed section keeps its chevron visible and gets a ▸ in the outline.
  Below 720 px the chevron sits inline before the heading text, since there is no gutter.
  Nothing is wrapped, so comment selectors and the page revision ignore the folding.
  A search match, a comment opened from the panel, an answer card, an outline link or a `#hash` link opens the collapsed sections around its target.
  The state is stored per page under `bn-fold:<doc-id>` and holds only while the content is unchanged: a revised page opens with only its unchanged sections folded (see Changes since the last read).
  `bnFold.collapseAll()` and `bnFold.expandAll()` in the console set every section at once.
- Changes since the last read are marked; see the next section.
- Focus shows as a ring in the primary colour drawn with `box-shadow`, so it follows each element's corner radius: the search bar carries it as a whole, never the input inside it.
- Printing drops the top bar, outline, search, dialogs, every comment mark and control and every change mark, prints collapsed sections expanded, keeps the question cards with their answers, and prints in the light palette.

### Changes since the last read

The browser keeps the text of the version the reader last read, and a revised page compares itself against it at load.

- The unit is the block: heading, paragraph, list item, table row, code block, quote, caption, `summary`, key figure, callout or card.
  Blocks are aligned in order (exact LCS for small pages, patience anchors on unique blocks for long ones), and an unmatched new block pairs with an unmatched old one of the same tag when they share at least 40 % of their words.
- Inside a changed block, added words are highlighted in green and removed words sit inline, struck through in red.
  A changed or new block gets a bar in the left gutter, accent for changed and green for new; removed blocks show as a red minus chip where they were, and clicking it shows their text.
- The outline shows a change count per section, and when the reference was marked read (not a first-visit reference) and something changed, sections without any change collapse on load; folds the reader set on this exact version win.
- The marks start off: a revised page opens clean, and the Changes action shows the count of changes while there are any.
  Changes (or `d`) shows or hides every mark, and the browser remembers that choice for every page (localStorage `bn-chg-on`), so once the marks are on, pages open with them on.
  Previous change and Next change (`[` and `]`) step through the changes and show the marks without changing that choice, and Mark as read marks the version as read; the three sit in the More menu by default (see The top bar), and the keys and the palette run them wherever they sit.
- While the marks are off, the outline shows no change counts and no section collapses for being unchanged.
- A version counts as read on a successful export or on Mark as read; both store the current text as the new baseline and remove the marks.
- The first visit stores the page as baseline and marks nothing.
- Struck-through words are display only: search, comment quotes, selectors and the export ignore them, and the page revision is hashed before they are added.
- The baseline sits in localStorage under `bn-read:<doc-id>`, per browser and device; `bn-read-lru` keeps the 40 most recently opened pages and evicts the oldest, since Chrome shares one storage across all `file://` pages.
  Zen and Firefox keep a separate storage per `file://` page, so there the baseline follows the file path: two files with the same doc id never compare against each other, and a copied or renamed page starts from scratch.
- `docs/demo.html?v=1` and then `?v=2` show the feature on one file; an inline script swaps in the second version before `report.js` reads the page.
- `bnChanges.state()` in the console lists the stops, and `bnChanges.markRead()` marks the page as read.

## Share a page

The `file://` links resolve only on the machine that holds the repo at that path.
For anyone else, bundle the page into one file that carries the stylesheet, theme, script, fonts and the page's local images inline:

```bash
uv run <repo>/template/bundle.py page.html -o page.standalone.html
uv run <repo>/template/bundle.py page.html --pdf    # also prints page.pdf
```

Without `-o` the output goes next to the page as `<name>.standalone.html`.
The script uses the standard library only and reads `report.css`, the theme and `report.js` from the linked path, or from its own folder when that path does not exist.
Images referenced by a relative or `file://` path become data URIs; one that cannot be found stays linked and is named in a warning.
`--pdf [FILE]` prints the bundled page with headless Chrome or Chromium (`CHROME` overrides the binary), for readers who should get a document rather than a page; the print stylesheet wraps long code lines.

## Fonts

Inter Regular and SemiBold and Inter Display SemiBold are embedded in `report.css` as Latin-subset woff2 (about 220 KB), taken from the Basenord Obsidian theme build, under the family names `Report Inter` and `Report Inter Display`.
Characters outside the subset, such as Greek or CJK, fall back to the system sans stack, and code uses the system monospace font.
