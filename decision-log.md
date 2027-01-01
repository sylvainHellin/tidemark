# Decision log

## 2027-01-01 - The page bar shows icons without names, and a ring shows how much of the page is left
Why: the names of Pick and Highlight and the status word took room on the iPad and the iPhone, and Sylvain could not tell, without scrolling down, whether a page was nearly finished or better continued later.
Rule: an action on the bar is its icon alone at every width, with its name as its label and tooltip; the More menu and the Customize bar dialog write the names. The Changes count stays, and the search is a field where there is room. The status is its 12 px dot alone.
Rule: Reading progress (`progress`) is a ring, the first action on every default bar; it fills with the share of the page above the screen's lower edge, follows the reader back up, and a press on it says the minutes left (the visible words at 200 a minute) and the percentage in the toast.
Rule: a bar choice stored before the ring existed gets it first on the bar; every other new action still joins the end of the menu.
Rejected: a number beside the ring (it takes the room the names gave back); the furthest point ever reached (a jump to the end through the outline would count the page as read).
Source: chat with Sylvain, 2027-01-01.
Status: accepted

## 2026-12-30 - Every address of a page opens it in the app
Why: Sylvain opened a lesson by its bare address and got it without the app's bar; he wants one way of serving pages, the same for everyone.
Rule: a browser tab that asks for a page's address (`Sec-Fetch-Dest: document`) gets a small document that calls `location.replace` with the app's reader route on that address, query and section kept; the reader's frame, fetches and clients without the header get the page itself, and so does every tab while the app is not built.
Rule: `/p/<id>` and the old lesson addresses only redirect to the page's address, and the page's address does the rest.
Rule: the service worker answers a tab at a page's address with the same document, online and offline, and never saves it; the server sends it `no-store`, and every answer at a page's address with `Vary: Sec-Fetch-Dest`.
Rule: nothing offers the page outside the app: Open the page alone and the house `report.js` drew are gone, and Cmd+P, the More menu and the palette print the reader's frame, a round, a compare view and a page of kind app included: the first keeps the page's origin without scripts, the second prints itself when the app asks (`report.js`).
Rejected: a 302 to the reader route, because a redirect whose Location has a fragment drops the section the browser was asked for; giving every page the app's bar without the app, because that is a second app to keep.
Known limit: a browser sends the header only to an https or localhost address, so a tab at a plain `http://` tailnet address gets the page itself.
Source: Sylvain, "I just want one single way of serving pages, which is the same for everyone", 2026-12-30.
Status: accepted

## 2026-12-30 - Code blocks are coloured by a small tokenizer of our own and CSS highlights
Why: Sylvain asked for syntax colours in code blocks; comments, copies, search hits and change marks read a block's text and split its text nodes, which elements added for colours would disturb.
Rule: `report.js` cuts a block into six classes (comment, string, keyword, number, name, reference) for the languages `template/README.md` lists, and paints them with the CSS Custom Highlight API: no element is added, and a browser without the API shows plain code.
Rule: a block is painted when it comes near the window or the page prints, and again whenever its nodes change; a text node over 6,000 characters is cut at line ends, or between two whole characters of a longer line, because WebKit paints a range in time that grows with the length of its node.
Rule: a highlight is made with all its ranges in one call, because WebKit's `add()` slows down with each range; past 50,000 pieces of one class on a page, and in a stretch of 20,000 characters without a place to cut, code stays plain.
Rule: `tidemark shot` calls `bn.paintCode()`, which colours the blocks far from the window; it sends no print event, which a page's own script could answer.
Rule: earlier rounds of a page show their code plain, because the server runs no scripts there.
Rule: the colours are `--code-*` variables in `report.css`, each a theme colour mixed towards the ink, with at least 4.5:1 on `--code-bg` in every theme and mode, and drawn further to the ink on a comment, a search hit or an added word, to the plain ink where two of them overlap (a test computes it); a new theme needs no code colours of its own.
Rule: a pattern of the tokenizer runs in linear time, and a test times each language on text made to be slow.
Rejected: highlight.js, Prism and Shiki, because they add a library to every page; a `<span>` per token, because it puts elements into text that comments and search wrap; colours written into the page by the agent, because they bloat the file and make every revision's diff noisy; a file of its own beside `report.js`, because every page, `bundle.py` and the saved offline files would have to load one more script.
Source: Sylvain's comment on the B-rep lesson, 2026-12-29.
Status: accepted

## 2026-12-23 - On a page with items, Mark as read by key or palette marks the item under the cursor
Why: on the news radar the command Mark as read cleared the page's change marks and left the entry as it was, while the entry's own Read button worked.
Rule: on a page with `data-item-id` elements, Space m r and the palette's Mark as read (Mark as unread on a read item) press the Read button of the item the page cursor is in, and the cursor goes to its title line; without Vim keys the item is the one holding the focus.
Rule: on such a page the change view's command is called Mark changes as read, in the palette, the bar and the More menu, and has no leader key, so a press outside an item clears nothing; other pages keep Mark as read on Space m r.
Source: Sylvain's report in the pi session of 2026-12-23.
Status: accepted

## 2026-12-22 - Tidemark's data folder is one setting, and nothing in it is a page
Why: the audit found round copies in `_data` listed as second pages and served as documents, which broke Send for the original page.
Rule: the config key `data_dir` (default `<lessons_dir>/_data`) names the folder for items, comments, rounds and sends; every reader and writer uses it.
Rule: the page walk and every document route skip that folder by folder identity, so other spellings and symlinks are caught too.
Rule: a `data_dir` equal to or above a page root or `lessons_dir` is a config error.
Rejected: moving the folder out of the lessons tree now (later units move data; this one only stops serving it).
Source: Tidemark audit 2026-12-22, unit S0, approved plan.
Status: accepted

## 2026-12-15 - Formulas are native MathML in the page, laid out by the browser
Why: Sylvain asked whether LaTeX renders in tidemark pages, after a lesson showed the BM25F formula as plain text in a `<pre>` block; Chrome 109+, Safari and Firefox lay out MathML Core natively, and his iPhone, iPad and Mac ship the STIX Two Math font.
Rule: an agent writes a formula as MathML Core elements in `<main>`, `<math display="block">` for a display formula and `<math>` inline; `report.css` sets a math font stack (STIX Two Math, Latin Modern Math, Cambria Math, DejaVu Math TeX Gyre, Noto Sans Math, `math`) at 1.1em in the text colour, gives a display formula vertical room, and lets it scroll sideways when wider than the column, in the page and in the library app reader.
Rule: no HTML element goes inside a `<math>`: a comment or a changed-block mark touching a formula marks the whole formula, the element picker can pick it, and the Markdown export writes it as linear text (`tf~/(k_1 + tf~)`).
Rejected: KaTeX and MathJax, because they add a JS library and a font set to every page; LaTeX source in the page, because the browser cannot render it without one; vendoring a math font file, because the reader's devices already have one.
Source: Sylvain's comment on the search-engine lesson, 2026-12-15.
Status: accepted

## 2026-12-15 - Start a new agent can open a pi session in a Rex block, with a session id the server picks
Why: Sylvain's night jobs now run as a pi orchestrator in a Rex block on the home server; when the session a page names is gone, the new agent should be a pi session there too, not an Amp thread.
Rule: `[harness] new_agent = "pi"` runs `[harness.pi] new`, by default `rex run -s agents --focus=false --keep-open --label tidemark-{page}-{session} -c {cwd} -- pi --session-id {session} --name 'Tidemark {page}' {prompt}`, in the page's folder, with the same one-line prompt as Amp's (the page path and the export file, far below any argv limit).
Rule: the server picks `{session}`, a fresh UUID; pi's `--session-id` creates the session with it, and once the command exits 0 the server adds it to the page and counts the send started, so the page's next send reaches that pi through its tidemark-inbox listener; a command that fails fails the send and adds nothing.
Rule: a `[harness.pi] new` without `{session}` is a config error; amp stays the default and the amp and paseo routes are unchanged.
Rejected: having the prompt tell pi to write `$PI_SESSION_ID` to a file the server polls, or to add itself with `tidemark session --add` (both depend on the agent following the prompt, and the page names no session until it does); reading the id from Rex's or pi's output (`rex run` prints only the block, an interactive pi prints no id).
Source: Sylvain's request through Jean-Claude, 2026-12-15.
Status: accepted

## 2026-12-11 - The app reloads itself onto a new version once the worker has saved it, at a moment that interrupts nothing
Why: Sylvain had to press Reload on "A new version of the app is ready" after each build; he wants the reload to happen by itself once the new version is fully downloaded.
Rule: once the worker has saved the new shell and the files it names (`tidemark:updated` with `shell`, now with a `version`, the FNV-1a of the shell's body), the app reloads with `location.reload()`, which keeps the route in the hash; it records the version in sessionStorage and never reloads a tab twice onto the same version.
Rule: it reloads at once when nothing is going on, else at the first check (every half second) that finds nothing: no focused text box, open dialog or menu, press or drag in the app or the page, no Download for offline running, and in the page nothing `bn.reloadBlock` reports (what live reload waits for, a finger on the screen, a comment typed and not saved, an image uploading, a Send to agent under way).
Rule: while the app is hidden it reloads through an interruption, but not when something would be lost (a comment typed and not saved, typed text in an open dialog, an image uploading, a Send to agent under way); for a page whose report.js predates `bn.reloadBlock` the app checks the page itself and counts typed text in its comment box (`.anno-pop`) as lost, rather than holding every reload for such a page; never offline, where it waits for the connection.
Rule: just before that reload the app saves the reader's place in the page in the frame (the blocks in view from `bn.scrollState`, else the scroll offset) in sessionStorage, keyed by the page's URL, and gives it back once when the frame shows that page again (`bn.scrollRestore`); a reload by hand or a fresh open starts at the top, and a place not given back within a minute is dropped.
Rule: a reload that waits shows a short notice with no button, once per version; the Reload button is gone for the app, and stays for "This page was updated".
Rejected: reloading when a new worker takes control (the worker's own update says nothing about the app's files); an idle timer after the last key or tap (the checks already wait for what a reload would interrupt).
Source: Sylvain's request in chat, 2026-12-11.
Status: accepted

## 2026-12-11 - An export by hand marks the page Sent; the agent's revision reopens it at once
Why: Sylvain exports Markdown mostly to paste it into the conversation with the agent, yet only Send to agent set Sent; and a Sent page revised by the agent stayed Sent in the list for up to five minutes, until the index rescanned.
Rule: Export Markdown, Download Markdown, No's copy, the offline copy and Copy on the line, once the copy or download went out, post `POST /api/items/<id>/sent`, which sets Sent from the server's clock; a refused copy, a confirm or nothing to export marks nothing, and a delivered send leaves the mark to the server, stamped with the delivery's start.
Rule: listing a Sent page reads its file's modification time again, so a revision after the mark lists it as Open at once.
Rule: the page fires `tidemark:item` when an export or a delivery marked it and when its live stream reports a new revision; the app reloads its list on it, so the status in the page bar follows.
Rejected: letting the status menu set Sent by hand (Sent means an agent has the page, which only a send or an export says).
Supersedes: "Sent is set when Send to agent starts delivering the export" in the 2026-11-22 entry.
Source: chat with Sylvain, 2026-12-11.
Status: accepted

## 2026-12-10 - A permanent link opens the page in the app's reader
Why: the `/p/<id>` link agents send opened the bare page, without the app's bar (All pages, the status, Tags and projects), while the same page picked from the list showed it; Sylvain wants one view.
Rule: `/p/<id>` answers a 302 to the page's own address, the query kept, which a browser tab opens in the app's reader (2026-12-30), so it shows the page as the list opens it.
Rule: `tidemark url` reads the page out of that redirect to check the link reaches this file.
Source: Sylvain's question in the LOC Christmas card session, 2026-12-10.
Status: accepted

## 2026-12-09 - The top bar is chosen per client: a Customize bar dialog, screen-dependent defaults, overflow into the More menu; change marks start off
Why: on the iPad the bar overflowed and pushed the More button off the screen, so its commands were out of reach; Sylvain rarely uses the change marks and never the change arrows or Mark as read, and his iPad, iPhone and Mac need different bars.
Rule: the outline button and the title sit at the left and the More button at the right end; every other action (Search, Changes, Pick, Highlight, Comments panel, General notes, Send to agent, Export Markdown, Download Markdown, Clear all, Previous change, Next change, Mark as read, Dark mode, Vim keys) sits either on the bar or in the More menu, in one order, and an action the page does not offer is in neither.
Rule: Customize bar, the last item of the More menu and the command `bar.customize`, opens a centred dialog with one row per action: its icon and name, an "On the bar" checkbox, Up and Down buttons, Reset to default and Done; changes apply at once.
Rule: localStorage `bn-bar` holds the order and the actions on the bar for the browser; unknown ids are dropped and new actions join the end of the menu.
Rule: without a stored choice, a phone (short side under 600 px) gets Reading progress, Highlight and the Comments panel on the bar, a tablet (under 1100 px wide or a touch screen) Reading progress, Search, Changes, Highlight and the Comments panel, a desktop Reading progress, Search, Changes, Pick, Highlight and the Comments panel.
Rule: while the chosen actions do not fit, the last ones move into the More menu and the title shortens to a minimum, measured again on every resize, so the More button stays on screen at every width.
Rule: in the app on a phone the bar is one row of icons (`reader.css`): equal distances up to 420 px wide, where the title is hidden, and up to 560 px one colour, except the status dot, which keeps its status colour; the bar holds the same actions at every text size.
Rule: the change marks start off, with the count still on the Changes action; the toggle and `d` are remembered for every page in localStorage `bn-chg-on`, and `[` and `]` show the marks without storing that choice.
Rule: the app's own bar and menu items (Back, the status, Tags and projects, Text size, Copy link and the rest) stay where the app puts them and are not in the dialog.
Rejected: a fixed bar with the change arrows (it overflows on the iPad and holds buttons Sylvain never uses); syncing the bar settings through the server (each device needs its own bar).
Source: chat with Sylvain, 2026-12-09.
Status: accepted

## 2026-12-09 - Send to agent never resumes a session no live agent holds; the page asks whether to start a new one, and No copies the export
Why: a send from a page whose pi session (01a1f9ea, of 20 November) no live agent held was resumed in Paseo, which then worked the export in parallel with the Amp thread Sylvain was using and collided with it on the same repo; a session with no live holder may well live on in another agent the server cannot see.
Rule: the server delivers only to a live holder: a registered pi with the extension, an Amp thread's listener, or an idle Paseo agent holding the session, with the pending, start-grace and busy-Paseo waits as before; otherwise it answers `confirm`, stores nothing and starts or imports nothing.
Rule: a send that waited and found no holder after the start grace, or a Paseo agent busy for 30 minutes, ends as `confirm` too.
Rule: a Paseo agent is live only when Paseo has loaded it (`paseo inspect` reports streaming) and it is idle or running; a closed agent, a stored record Paseo has not loaded, an unknown status or an inspect timeout ends in `confirm`, at the post, while the send waits and after the grace.
Rule: the page marks its review sent only once the export went out (a live queue took it, an agent started on it, or No's copy succeeded), with the review as the export carried it; a confirm, a failed send or a blocked copy marks nothing.
Rule: on `confirm` the page asks once per send, "No live session holds this page. Start a new one?"; No is the default, chosen also by Enter, Esc and a click on the backdrop, and copies the export to the clipboard with a short notice; Yes posts the export with `"new": true`, which starts an agent of `[harness] new_agent`, an Amp thread by default.
Rule: the `held` case (a pi without the extension may have the session open) folds into `confirm`, since nothing resumes on its own any more and such a pi is the session the copy serves; records stored before this entry as `none` or `held` read as `confirm`.
Rule: after a copy the browser refused (Esc is no user activation in Safari and Firefox), the status line keeps a Copy button that copies the same export on a click.
Rule: the resume config is gone; a config that still sets `pages_dir` or `[harness.paseo] import` loads, and those keys are ignored.
Rejected: resuming with the held and fresh-file guards (they cannot see an agent in another harness or on another machine); a Resume anyway button (it brings back the same collision by one click); Yes as the default (the expected answer is No, to paste into the session already open).
Supersedes: the resume rule of the 2026-11-22 entry.
Source: Sylvain's request in chat, 2026-12-09.
Status: accepted

## 2026-12-09 - The panel holds only questions and comments; general notes open in a centred dialog; commands live in the More menu
Why: on the iPad, a swipe over the panel's head, notes or buttons scrolled the page behind it, and the panel mixed reading the answers with export and agent commands.
Rule: the whole panel is one scroll container with its title row sticky at the top; it contains its own scrolling, also when its lists are shorter than the panel, and a gesture outside it still scrolls the page.
Rule: the panel head holds only the title, a General notes button (marked when the notes are not empty) and the close button.
Rule: the body holds a Questions section (only on a page with question cards, with the answered count) and then a Comments section (with its count); each header folds its list, and the folded state is kept for every page under one localStorage key; both start open.
Rule: General notes open in a centred dialog from that button, `n`, Space n or the More menu, with the cursor at the end; Esc, Cmd+Enter, Done or a click on the backdrop close it and give the focus back.
Rule: the bar keeps two buttons for the review, the panel button and the More menu; Send to agent, Export Markdown, Download Markdown, Restore cleared round, Clear all and Vim keys live in the More menu, and messages show as the toast under the bar.
Rejected: keeping smaller action buttons in the panel (they still take its head space and keep the page scrolling under a swipe over them).
Source: chat with Sylvain, 2026-12-09.
Status: accepted

## 2026-12-09 - Highlight in the page bar: a pen or mouse drag over text opens the comment box, and the panel button drops the comment count
Why: on the iPad, commenting on text with the Pencil meant timing a long press, then hitting Add comment under the system's Copy and Find menu, and a missed press scrolled the page.
Rule: Highlight sits after Pick; while it is on, a drag with a pen or a mouse selects whole words and its release opens the comment box through the same path as a text selection; a finger still scrolls and long-presses as before.
Rule: the mode ends with one highlight, as its comment box opens, the way pick mode ends with its pick, so the pen scrolls again whether the comment is saved or cancelled.
Rule: a tap or a drag that selects no text leaves the mode on; Highlight, Space i or Esc (once nothing else Esc closes is open) turn it off without a highlight; Pick and Highlight turn each other off.
Rule: text selection is turned off only during a drag, never for the whole mode, so a finger's long press still selects.
Rule: the panel button shows the comment symbol, or on a page with question cards the question symbol and the answered count, never the number of comments.
Rejected: a finger drag that highlights (the iPad would lose its one-finger scroll); a mode that stays on for the next passage (after a comment the pen drew new highlights where Sylvain wanted to scroll).
Source: Sylvain, "a highlight mode, that would then automatically open the comment component, would be useful", 2026-12-09; the end after one highlight: Sylvain, page comment export, 2026-12-27.
Status: accepted

## 2026-12-09 - All pages is a command on every served page, Space h with Vim keys, and the app's palette finds it by "home"
Why: Sylvain could reach the library's home only by clicking.
Rule: the page command `home` keeps the app's name, All pages; it moves the app to `#/`, and a page from disk does not offer it.
Rule: its leader key is Space h, beside Space b (Back to the list); the app's palette lists All pages from every view but the home list, also when "home" or "library" is typed.
Rejected: a `g h` sequence (g starts gg and gc on the page cursor); a bare key (the bare keys are Vim motions with Vim keys on).
Source: Sylvain, "could we add a command to go to the home page?", 2026-12-09.
Status: accepted

## 2026-12-07 - Tidemark moves to tidemark.hellin.me on the tailnet only, and gets an agent page CLI, live reload, round history and permanent links
Why: two tailnet ports for one server are history of the 2026-11-11 merge; agents and subagents need to edit big canvas pages section by section without reading the whole HTML.
Rule: the address is tidemark.hellin.me, an OVH A record to the home server's tailnet IP, with a Let's Encrypt certificate by DNS-01 through an OVH API key; no public port and no Funnel.
Rule: Caddy, downloaded from caddyserver.com's download page with the caddy-dns/ovh module, holds the address and proxies to 127.0.0.1:8095; it runs as the system unit caddy-tidemark.service as user sylvain with only CAP_NET_BIND_SERVICE, listening on the tailnet IP's ports 80 and 443 (Sylvain, 2026-12-09).
Rule: ports 15443 and 16443 redirect to the same path and query on the new address: `tailscale serve` points both at a Caddy site on 127.0.0.1:8097 that answers every request but /sw.js with a 308, which keeps a POST's method and body; links in the vault and synced files are rewritten.
Rule: on the old ports /sw.js answers 200 with a worker that deletes the old origin's caches, unregisters itself and sends open windows to the same path on the new address, since a browser's update check of the app's offline worker cannot follow a redirect and the old worker would go on serving stale pages whose API calls fail across origins (source beside the Caddyfile in dotfiles, 2026-12-09).
Rule: `tidemark page` addresses a section by an id the CLI writes from the heading text on first touch and keeps through renames, a question card by its data-id and an item by its data-item-id; a write checks a short content hash of the part it replaces.
Rule: pages stay HTML files; the CLI, live reload, round history and permanent links add to the server and CLI without a rewrite.
Rule: each stored Send to agent keeps a numbered round of its own, the page file's exact bytes at Send time and its export, under the id Send uses in `_data/rounds` (a permanent-link `data-doc-id`, else the URL-derived id), with identical bytes stored once; earlier rounds are listed under Earlier rounds in the More menu and by `tidemark rounds`, and shown read-only at `?round=N` under a CSP sandbox that runs no script; it keeps the page's origin, so the app's reader can reach into it, and therefore never gets `allow-scripts`.
Rule: the compare view of two rounds, or of a round and the live page (`?round=M&compare=N`, `?compare=N`), reuses report.js's change marks and runs only the template's report.js by a nonce new on each response, in a sandbox without same-origin and with `connect-src 'none'`, so it stores and sends nothing; the round search matches case-folded parts of words.
Rule: live reload rebuilds the open page around the new `<main>` (`bn.liveUpdate` in `report.js`): it saves the reader's state, takes the old build down, builds the page again and restores the state with the scroll last; no DOM morph library, because `report.js` decorates `<main>` and keeps its state in closures and localStorage.
Rejected: a public address with a login (the server trusts whoever reaches it and Send to agent starts agents); a Tailscale Services name (needs a tagged host); an extra Tailscale node (keeps the tail2702a7 name); headings whose address changes with their text.
Source: comment export of .sync/2026-12-07_how-tidemark-works.html, 2026-12-07.
Status: accepted

## 2026-12-05 - Pages are driven by keyboard: one command list, a Cmd+K palette, Space as leader and Vim motions under the Vim keys setting
Why: Sylvain reads and answers pages without the mouse and wants LazyVim-style control of the page and the app.
Rule: every page command lives in `bn.commands` (name, keys, availability, action); the palette (Cmd+K everywhere, `:` in Vim normal mode) and the ? dialog are built from it, and a command is reachable exactly when its button is.
Rule: one Vim keys setting covers the text boxes and the page; with it on, the page draws its own cursor (h j k l, w b e, 0 ^ $, { }, gg G, counts, / n N, v V, [[ ]], [c ]c, [d ]d, [q ]q, za zM zR, dd u), Space is the leader (Space c, d, n, ?, o, m o/d/a and the rest, with a hint), and the bare c, d, n and ? no longer open panels; with it off, keys behave as before.
Rule: with Vim keys on, [ and ] are pure prefixes with no timeout; a bare [ or ] steps through changes only with Vim keys off.
Rule: a keyboard comment goes through the same path as a mouse selection, so anchors and exports are identical.
Rule: a pasted or dropped image is stored in `<page>.assets/` next to the page and the comment carries its home-server path.
Rejected: a separate Vim mode toggle, Cmd+P, a second Vim setting, image storage in /var/tmp.
Source: Sylvain's answers on the keyboard control page, 2026-12-03, and "just do everything", 2026-12-04.
Status: accepted

## 2026-12-04 - The page bar's status button opens the status choices; tags and projects sit behind its last item and in the More menu
Why: Sylvain changes a page's status about nine times in ten and its tags or projects rarely, but the status button opened the whole Status and tags dialog.
Rule: a click on the status button drops a menu under it, drawn like the page's More menu: the settable statuses other than the current one (Open, Done, Archived), each with its dot, then a separator and Tags and projects…, which opens the Status and tags dialog; choosing a status sets it at once (PATCH api/items/<id>, as the dialog does), so the list and the bar follow.
Rule: the menu works from the keyboard as the More menu does (arrows, Home, End, Enter, Esc back to the button, Tab and a click outside close it), and Esc in it does not hide the bar.
Rule: the app also adds Tags and projects… to the page's More menu.
Source: chat with Sylvain, 2026-12-04.
Status: accepted

## 2026-12-03 - A question card keeps its bold line to one sentence and puts the evidence in div.q-detail under it
Why: long questions were hard to read, because the whole question, counts and file names included, sat in the bold `p.q-text`.
Rule: an optional `div.q-detail` right after `p.q-text` holds ordinary page markup (paragraphs, line breaks, lists, inline code, links) in regular weight, the body font, the muted colour and 0.9rem, close to the question above and the options below, in both themes, with no coloured stripe on one side.
Rule: the export, the Answers panel and the open-question lines quote `p.q-text` alone, since the agent that wrote the page already has the details; the page search and its filter cover the details, the element picker and the change view treat their paragraphs and list items as any other block, and a list in the details never becomes options, which are only the card's own `ul` or `ol`.
Rule: the question is one sentence of about 20 words at most; counts, file names and examples go in `q-detail`, as a list when there are several points (Tidemark skill, Question cards).
Rejected: sending the details with the export (the agent has them, and the answer stays short to read back).
Source: Jean-Claude's brief for Sylvain, 2026-12-03.
Status: accepted

## 2026-12-02 - A change to report.js is checked in a Chrome-engine browser and in Safari, and the Firefox-engine check is dropped
Why: the Mac has no Firefox-engine browser, so the README asked for a check that nobody could run.
Rule: the check runs in Ardia or Chrome and in Safari; Safari does not load the template's `file://` links for a page opened from disk, so it is checked there on a bundled copy or through the server.
Rejected: installing a Firefox-engine browser for the check (Sylvain chose the run without an install).
Source: Sylvain's answer in the Mac round artifact of 2026-12-01, through Jean-Claude, 2026-12-02; the browser run is in PERSO-153.
Status: accepted

## 2026-12-02 - Choice cards take the reader's own options into the list and a comment on any option; an option's text is not editable
Why: Sylvain wants question cards to work like Amp's question UI and to answer with more than one option of his own, or say why one option is wrong, without writing it all into the card's note.
Rule: Other is typed into its own row, as in Amp's question dialog (the same options plus Other with free text), and typing chooses it; leaving the row (focus elsewhere on the page, not another window), or Enter, moves the text into the list as an own option, chosen at once, a dashed row, and frees Other for the next one; a comment on Other moves with it, Other's Comment button keeps focus in the row so it does not move the text early, a click on another option of a single card keeps that choice and adds the text unchosen, and a click on the option the text names toggles it as usual; a click on a card lets the card act first and moves the text just after, a click outside the cards (an export) moves it first; a comment moved with it keeps the option's box open or folded as it was.
Rule: text matching an option already there (value or label, any case, "(recommended)" ignored) chooses that option instead of adding it twice.
Rule: an option's text is not a field: a click on it toggles the option as the row does, and a link in it follows; `edits` in an answer saved while it was one are neither shown nor exported, but stay in the stored answer when the card changes, and `sig()` counts them while the answer carries them, so an answer sent with them still matches its round and the next revision clears it.
Rule: an own option has a Remove button inside the right end of its row, so all rows keep one width; it takes the option away with its choice and comment, and to reword one the reader removes it and types it anew in Other.
Rule: a proposed option's key is its data-value, else its text, a line break as a space and without the change view's deleted words, as in its label.
Rule: every option row, preset, own or Other, has a Comment button beside it whose box is made on first use, under the row, indented, smaller and in the page comments' tint (`--anno`) so it does not read as an option; radios and buttons sit in the middle of the row; comments live in the answer as `optNotes: {value: text}` (Other's as `otherNote`), a comment on an option a revision removed carried over each time the card is saved until an own option takes its key, own options as `added: [text]`, and all count as saved content but not as an answer.
Rule: a card has no note field; a note saved before it went stays in the answer and the export, and Clear all removes it.
Rule: the export marks a chosen own option `(own option)`, lists unchosen ones as `Own options not chosen: ...` and the comments under `Comments on options:`, Other's last; the review-round signature adds own options and comments only when set, so rounds exported before them still match.
Rule: what leaving an answer box changes above the pointer (its Vim line hiding, Other's text moving into the list) waits until the press is over, so the click that left the box lands where it was aimed.
Rule: the Comment and Remove buttons and the comment boxes are named by `title`, not `aria-label`, so a label lookup for an option finds the option alone.
Rejected: a note field under the list beside the option comments (two places for one remark, and a different look); a second box under Other shown once it is chosen (two steps for one answer); comment boxes on every row from the start (a card would carry three times the fields, and `data-other="false"` cards would gain boxes); Enter keeping its line break in the Other box (Shift+Enter does that now); an Add to list button beside Other (one more click for what leaving the row already says); editing an option's text in its row (0 of 136 exports and 0 of 181 stored answers used it by 2026-12-22, while comments and own options were used); moving an answer saved while a line break ran an option's words together into that option's key (such pages are short-lived, so an answer on an option with `<br>` and no data-value saved before the fix is simply not restored).
Source: Sylvain's requests through Jean-Claude, 2026-12-02 and 2026-12-03; his decision on the audit page of 2026-12-22 that text editing goes.
Status: accepted

## 2026-12-02 - Items with data-item-id get Read and Archive, a state synced with the comments that survives page revisions
Why: Sylvain's news radar is one page an agent rewrites every morning; section folds reset whenever the content changes, so what he had read or dealt with came back every day.
Rule: an element with `data-item-id` gets Read (folds it to its title line: `.item-title`, else its first heading, else its first element) and Archive (hides it, Undo in a toast, a Show archived button after the last item).
Rule: the state is `anno:<key>:items` = `{id: {s: read|archived, at}}`, a sixth review part beside comments, answers and notes: review-sync.js syncs it, the server stores it in the page's review record, and a revision never resets it; unread or unarchived deletes the entry, and a clash between devices keeps the later change.
Rule: `tidemark items <path>` prints the archived ids (`--state read|all`, `--json`) from the server's API, or from the data folder when the server is down, so the next run moves those items off the page.
Rule: headings inside an item stay out of the outline and the section folds.
Rejected: keying the state by page revision as the section folds are (it resets daily); storing it in items.json beside the page status (that is per page, not per entry, and does not take part in the three-way merge); clearing item states with Clear all (they are not comments).
Source: Sylvain's answers on ~/Documents/perso/00-inbox/2026-12-02_news-radar.html, through Jean-Claude, 2026-12-02.
Status: accepted

## 2026-12-02 - Choice cards offer Other with the reader's own option, and the recommended option shows in the accent colour
Why: Sylvain wants to answer outside a card's list without writing it into the note, and to see the recommended option at a glance.
Rule: every single and multi card ends its list with Other, a row the reader types into, saved as the answer's `other` field next to `choice`, and the export reports it as `Other: <text>` (in a multi card, after the ticked options); an Other with text counts as answered, also in review-sync's merge.
Rule: `data-other="false"` on a card leaves Other out.
Rule: the first "(recommended)" in an option's text shows as "(recommended)" in `--accent`, and the row looks like the others; the page text stays as written, so a page's revision hash does not change.
Rejected: a fill or badge on the recommended row (too heavy beside the checked state's fill); a coloured stripe on one side of the row (Sylvain wants that style nowhere); matching "(recommended)" only at the end of the option (existing pages also write "X (recommended): why").
Source: Sylvain's request through Jean-Claude, 2026-12-02.
Status: accepted

## 2026-11-30 - Start a new agent starts an Amp thread by default, on the home server's Amp runner in Sylvain's config
Why: Sylvain is moving his agents from pi and Paseo to Amp, and a send with no open session still started a Paseo agent.
Rule: `[harness] new_agent` picks the harness of Start a new agent, `amp` by default; `paseo` keeps the former route.
Rule: `[harness.amp] new` runs `amp --execute <prompt> --stream-json` in the page's folder; the server records the thread id named by the first stream line on the page and counts the send started, then lets the command run to the end of the turn.
Rule: Sylvain's config adds `--executor runner:home-server --runner-dir /home/sylvain`: the runner serves only its listed folders, so the thread starts in the home folder and finds the page by the absolute path in its prompt, and stopping the client (a server restart) detaches the thread instead of ending it.
Rejected: polling Amp for the new thread (the stream JSON names it within seconds); stopping the client as soon as it names the thread (a thread run without a runner lives in that process).
Source: Sylvain's session, 2026-11-30.
Status: accepted

## 2026-11-30 - Tidemark stays Sylvain's own tool, made easy for others to self-host if they want, as one Python package an agent installs from INSTALL.md, with one command route to every agent harness
Why: Sylvain wants others to be able to use it (colleagues at the LLM round table, Suhyung), but not to turn it into a product: his time goes to features he uses himself.
Rule: work for others is limited to what makes a self-hosted install easy; no growth or marketing work.
Rule: a release is one Python package with the library app built in by CI, installed with `uv tool install`; the server needs neither Node nor a container.
Rule: the install is an instruction file for agents (INSTALL.md); the README's install line is a sentence to paste into an agent, and the same file updates an install.
Rule: Send to agent reaches every harness through one configured command per harness (resume the session headless with the export as prompt), run by a `tidemark relay` on the machine where the session lives.
Rule: the pi extension and the Amp plugin stay as optional live delivery: an open session gets the send queued inside it, anything else goes through the relay's command.
Rule: every user runs their own server (a VPS, a home server, a laptop); there is no hosted version.
Rule: agents keep writing pages as HTML; `tidemark outline` and `tidemark check`, images kept as files next to the page and a short reference card for agents make that cheaper and safer.
Rule: no native app until a feature needs native code (share sheet, notifications); the home-screen app stays.
Rejected: a container image as the main install (the only dependency is PyYAML, pinned in uv.lock); one adapter per harness, such as a Claude Code channel or a Codex app-server client (each needs its own setup); any hosted service run by Sylvain; a structured page source compiled to HTML or an MCP server for pages (one more format, or context in every session); retesting Plannotator first (the library, figures and offline phone reading are reason enough to keep building).
Source: comment exports of .sync/2026-11-30_agent-pages-product.html, rounds 1 to 4, 2026-11-30.
Status: accepted

## 2026-11-28 - Send to agent reaches Amp threads through an Amp plugin, and an Amp send counts as started once Amp accepts it
Why: Sylvain runs most agents in Amp, also inside herdr, and Send to agent only knew pi session ids (UUIDs).
Rule: a page's session line may hold Amp thread ids (`T-` and a UUID); `tidemark new` and `session --add` record `$AMP_CURRENT_THREAD_ID` after `$TIDEMARK_SESSION` and `$PI_SESSION_ID`, so a pi started from an Amp shell still records its own session.
Rule: the server registers and routes an Amp thread like a pi session (harness `amp`, or `herdr` with its terminal); with no stream and no registration the send is `none`, since an Amp thread has no Paseo agent or session file to resume.
Rule: the `tidemark-inbox` Amp plugin (Sylvain's dotfiles) listens for every thread its process sees start, appends a send with `appendUserMessage(..., {steer: true})` and reports it started as soon as the append succeeds, since Amp keeps queued messages in the thread rather than in the plugin's memory.
Rule: on dispose it releases only the claims it has not appended yet, then deletes each live thread's registration.
Rejected: matching the appended text against `agent.start` (a steering message may join a turn without one, and a plugin reload would lose the ledger); porting the pi extension's compaction gate (Amp exposes no compaction events).
Source: Sylvain's session, 2026-11-28.
Status: accepted

## 2026-11-22 - _data/pages.json is migrated once into items.json by tidemark migrate-items, and the list never reads it
Why: pages.json is keyed by URL while items.json is keyed by data-doc-id, so the read-time fallback lost a page's fields when the page moved and handed them to any new page written at the old URL; Sylvain's pages.json held only 3 entries, each {"status": "understood"}.
Rule: `tidemark migrate-items`, run by hand, copies the fields of each pages.json URL that names an indexed page into that page's items.json entry (understood -> done, learning -> open), never over a field the entry already has.
Rule: migrate-items runs once with the server stopped, since it is its own process and the items.json lock holds only within one process.
Rule: a URL with no page now, or whose data-doc-id several pages share, is printed and dropped; pages.json is then renamed pages.json.migrated, so a second run does nothing; the server never runs the migration at start.
Rejected: keeping the read-time fallback (it loses fields on a move); migrating at server start (an invisible write to Sylvain's data).
Source: review of 8ed9c1c..one-list, dispatch brief from Sylvain's session, 2026-11-22.
Status: accepted

## 2026-11-18 - What is served is decided by the file a path resolves to, after every symlink
Why: the hidden-folder check read only the requested path, so a harmless-looking link (notes/link.html -> ../.git/config, a folder link notes/g -> ../.git, a link out of every root) served private content; a review found it on 60550a8 and its parent.
Rule: a file is served only when its resolved path is inside a resolved root with no hidden() segment below it; reports.servable() is the one check for pages, assets, the listing and tidemark url and open.
Rule: a link to a servable page keeps working at the link's URL and is listed once, under the target's own URL, so the target's comments keep syncing.
Rule: the lessons folder's _assets link into the repo template keeps working, at its path under the root and at /lessons/_assets/, through the template route, which runs before this check.
Rejected: refusing every symlink (links between servable folders are legitimate); following links only inside one root (a link to a servable file in another root is harmless).
Source: dispatch brief from Sylvain's session, 2026-11-18.
Status: accepted

## 2026-11-18 - A repo's .sync folder under a root is served; every other hidden folder stays private
Why: the skills tell agents to save a page in the repo's .sync/, and ~/Documents/basenord became a git repo with a real .sync/ folder, which the server and tidemark url refused as hidden.
Rule: a path segment named exactly .sync passes the hidden-folder check in the server (pages, their assets, the index and the app's listing) and in tidemark url and open; reports.hidden() is the one check for both.
Rule: every other dot segment (.git, .agents, .stversions, dotfiles) and SKIP_DIRS stay refused, including below .sync (.sync/.cache); the CLI now refuses SKIP_DIRS as the server does.
Rule: the app groups a page in <area>/<repo>/.sync/ under <area>/<repo>, as it groups the code root's mirrored <org>/<repo>/sync/.
Rejected: serving .agents too (agent state, not for the reader); a config list of served dot folders (one fixed name is enough).
Source: chat with Sylvain, 2026-11-18.
Status: accepted

## 2026-11-16 - A page records the agent sessions that wrote it, and the export names them
Why: a comment export pasted into a new session lost the conversation behind the page, so the new agent answered without it.
Rule: tidemark new writes <meta name="tidemark-session" content="<ids>"> from --session, else $TIDEMARK_SESSION, else $PI_SESSION_ID; ids are space-separated, oldest first.
Rule: an agent revising the page from another session appends its id with tidemark session <path> --add; the export prints "Written in agent sessions: ..." under the file path.
Rule: existing pages get no backfill; the line appears once a session creates or revises them.
Rejected: only the creating session (a revising session holds context too); a server-side index of pages to sessions (the id has to travel with the file and the export).
Source: chat with Sylvain, 2026-11-16.
Status: accepted

## 2026-11-15 - Comments of every served page sync through the server, keyed by data-doc-id
Why: comments stayed in the browser of the device that wrote them, so a review could not continue on another machine.
Rule: the server adds review-sync.js to every page it serves and stores its state in <lessons_dir>/_data/review/pages/; a data-doc-id used by two pages is refused and logged.
Rule: the merge records deletions, so a comment deleted on one device does not come back from another.
Rule: tidemark open opens the server's copy once it serves the current file (15 s wait), else the file.
Rule: comments already stored in a browser from file:// pages are left there; no import or migration.
Rejected: sync code inside report.js (the public template must work as a plain file); keys by path (a move loses the comments); syncing only the app's Reports view (open shows pages outside it).
Source: chat with Sylvain, 2026-11-15.
Status: accepted

## 2026-11-11 - Lessons live in one central folder, ~/Documents/perso/03-resources/lessons, and the tutor skill writes there
Why: one place for the tutor's lessons and their figures; Syncthing already mirrors ~/Documents between the Mac and the home server.
Rule: the folder is a habit of the tutor skill, not a condition: the lesson tag marks a lesson wherever the page lives (2026-12-30).
Source: report comment export on 2026-11-10_tutor-library-review.html.
Status: accepted

## 2026-11-11 - Projects come from the vault's open 02-areas and 01-projects notes
Why: the vault is the single source of truth for projects; Suhyung's YAML registry does not exist here.
Rejected: no project grouping at first.
Source: report comment export on 2026-11-10_tutor-library-review.html.
Status: accepted

## 2026-11-11 - New lesson from the phone starts agents on the same Paseo runner as Send to agent, built after it
Why: the week of reading on the phone this waited for is over, and Send to agent brings the runner that replaces tuios in jobs.py.
Rejected: never building it; a separate runner for lessons.
Source: report comment export on 2026-11-10_tutor-library-review.html; updated by the comment export on 2026-11-21_agent-pages-next-steps.html.
Status: accepted

## 2026-11-11 - Suhyung's touch and IME fixes go into the report-html template; Vim keys stay on with a mouse and off on touch screens
Why: every report page becomes usable on the phone, and the lesson pages share one report.js with the template.
Rejected: his default of Vim keys off everywhere; keeping his fork inside the app only.
Source: report comment export on 2026-11-10_tutor-library-review.html.
Status: accepted

## 2026-11-11 - The code lives in the repo sylvainHellin/tidemark; Suhyung is credited in the README and the LICENSE
Why: the zip had no history or license; his share package was the first commit until the history was squashed for the public release on 2026-11-12, and GitHub never showed it under his name anyway.
Rejected: the names lesson-library, readback, folio and margin.
Source: report comment exports on 2026-11-10_tutor-library-review.html and 2026-11-11_page-kit-project.html; chat with Sylvain, 2026-11-12.
Status: accepted

## 2026-11-11 - Tidemark is one project: report template, themes, config, CLI, server with the library app, page and tutor skills, figure backends
Why: the pieces depend on each other but lived in four places (template in ~/Documents without git, CLI and report-web in dotfiles, skills in dotfiles, the app here), and Suhyung should be able to use and improve all of them.
Rule: machine values (base URL, roots, theme, Vim default on, figure backend tex-fig, matplotlib or none) live in a user config file, never in the repo; tex-fig stays its own repo, used only when the config picks it.
Rule: the first version moves everything at once, including the server merge that retires report-web.
Rejected: core first and the server merge second.
Source: report comment export on 2026-11-11_page-kit-project.html.
Status: accepted

## 2026-11-12 - Public under the MIT license, copyright Sylvain Hellin and Suhyung Jang, with the history squashed into one commit
Why: Suhyung agreed by mail on 2026-11-12; the old history held a real research report as the template's example (unpublished scope, colleagues' names), now an invented Tidepool page, and squashing removes it more simply than a filter-repo rewrite.
Rejected: publishing the history as it was; rewriting it file by file with filter-repo.
Source: Suhyung's mail of 2026-11-12; report comment export of 2026-11-12.
Status: accepted

## 2026-11-11 - Served from the home server on 127.0.0.1:8095 (systemd user unit tidemark.service), published on the tailnet only with tailscale serve on ports 15443 and 16443
Why: the server has no login, so Tailscale is the access control, as for report-web; HTTPS lets the Export button write to the clipboard.
Rule: one process for report pages, lessons and the app; 15443 keeps report-web's page links working and 16443 the phone app's, and the old lesson server port 8320 is gone.
Rejected: Funnel or any public port.
Source: report comment export on 2026-11-10_tutor-library-review.html.
Status: accepted

## 2026-12-27 - The icon is a message in a bottle on an even swell, on dark blue, with a bolder drawing for small sizes
Why: a page goes out and comes back with the reader's marks, as a bottle does, and people who know nothing of the project recognise the picture; the wave over two text lines looked basic next to Sylvain's other apps.
Rule: template/icon/icon.svg (from 180 px) and template/icon/icon-small.svg (browser tabs, the sidebar mark, the README) are the only sources; template/icon/build.py renders every size.
Rejected: the wavy tide line over two lines of text (the icon until now), the Basenord gull, open books and page waves, a paper boat, a kite, a letter t as a moon, a buoy; for the water, a handwritten loop (nobody gets it without the explanation), a brush stroke and a curling wave.
Source: chat with Sylvain and his comments on the icon contest page, 2026-12-27.
Status: accepted

## 2026-11-11 - A page title names the subject in eight words at most; the finding goes in the lede
Why: finding-style h1s ran to fifteen words and did not scan in a tab, a list or a link.
Rule: the same title in <title> and the h1, e.g. "How BrowserOS neo works".
Rejected: an h1 that states the finding.
Source: chat with Sylvain, 2026-11-11.
Status: accepted

## 2026-11-11 - agent-setup points to this repo for report pages and lessons instead of carrying its own template and tutor skill
Why: agent-setup is public for students, and since this repo went public on 2026-11-12 a pointer reaches them; two copies would drift.
Rule: agent-setup's README, TOOLS.md and skills README name this repo, and its pi settings example lists ~/code/tidemark/skills; this README's Install and Configure must keep working from a fresh clone with an empty config.
Rejected: keeping the copies in agent-setup (done only while this repo was private).
Source: chat with Sylvain, 2026-11-11 and 2026-11-18 (PERSO-299).
Status: accepted

## 2026-11-30 - The project is named Tidemark: one tool for the HTML pages an agent writes for a person to read and comment on
Why: a report and a lesson are two kinds of the same page, and the library app shows both, so one name covers the tool, the CLI, the skill and the app; Sylvain wanted a name of its own, and the line a tide leaves reads as the mark a reader leaves on an agent's page.
Rule: distribution, command and package tidemark, config ~/.config/tidemark/config.toml (TIDEMARK_CONFIG), variables TIDEMARK_SESSION and TIDEMARK_FIG_OUT, page meta names tidemark-session and tidemark-kind, skill tidemark next to tutor, app name Tidemark; other products using the name are accepted.
Rule: the former name agent-pages keeps working: the agent-pages command as an alias, the AGENT_PAGES_ variables, ~/.config/agent-pages/config.toml while ~/.config/tidemark/ has none, and the agent-pages-session and agent-pages-kind meta names, which a page loses when its line is rewritten.
Rule: internal names follow too: the service worker's caches (the old ones are deleted, so pages saved for offline are downloaded again) and messages, the repo sylvainHellin/tidemark, the checkout ~/code/side-projects/tidemark, its code-sync entry, the systemd unit tidemark.service and the inbox plugins tidemark-inbox; scripts/migrate_template_links.py moves existing pages to the new template folder and meta names.
Rejected: keeping the names pages (until 2026-11-11) and agent-pages (until 2026-11-30); Navette.
Source: chat with Sylvain, 2026-11-11; comment export of .sync/2026-11-30_agent-pages-product.html and chat, 2026-11-30.
Status: accepted

## 2026-11-11 - A page carries the lesson tag by a marker line in its head, wherever it lives
Why: many pages written outside the tutor skill teach a concept and belong with the lessons, and a marker inside the file travels with it through moves and Syncthing.
Rule: `<meta name="tidemark-kind" content="lesson">` gives a page under the server's roots the tag lesson; absent or any other value, it is a report.
Rule: a lesson's status, projects, tags, topic, summary and title override live in <lessons_dir>/_data/items.json under the page's data-doc-id (else its URL), never in the page file (2026-11-22: the older URL-keyed pages.json is migrated once by tidemark migrate-items).
Rule: the line is the page's lesson tag: adding or removing the tag lesson in the app writes or removes it (PATCH /api/items), for a page in the lessons folder too.
Rejected: moving pages into the lessons folder (links into repos break, the page leaves its work); guessing the kind from headings (wrong both ways, the eyebrows are free text).
Source: chat with Sylvain, 2026-11-11.
Status: accepted

## 2026-11-11 - The app follows the app theme of the config and shares light and dark with the pages
Why: the app's own zinc and teal look clashed with the themed pages it frames, and on the phone a lesson could not switch between light and dark once focus mode hid the page's bar.
Rule: app_theme in the config names the app's theme and defaults to lesson_theme, so the app can wear another look than the lessons (2026-11-12); Sylvain's own config puts both in Basenord, lessons included, since they are personal learning and nothing ties them to TUM (2026-11-12).
Rule: while a page fills the screen (the lesson reader, a report page), the app's bars borrow that page's own tokens, so the frame around a page never mixes two themes; the library views keep the app theme (2026-11-12).
Rule: the server serves the app theme's tokens renamed --pg-* at /api/theme.css, and apps/ui/src/index.css maps the shadcn tokens onto them; the app's own look stays only as the fallback when that stylesheet does not load.
Rule: one light or dark state for the app and the pages: the localStorage key bn-theme with the OS setting as fallback, as report.js; a switch in the app chrome sets it on the app and every open page, and the page's own button sets it on the app.
Rejected: linking the theme file as is (the page tokens --muted, --accent, --primary and --ring collide with shadcn's); loading report.css in the app (its page styles and 270 kB of fonts).
Source: chat with Sylvain, 2026-11-11.
Status: accepted

## 2026-11-22 - Every page is in one list with a status, Open, Sent, Done or Archived, and lesson is a tag
Why: Sylvain screens what still waits on him and what waits on an agent in one place; lessons and reports were two lists only because two older tools were merged on 2026-11-11.
Rule: the app opens on the Open pages, newest change first, with the month board one tap away; tags are free and editable on every page, and lesson is one of them.
Rule: Sent is set when Send to agent starts delivering the export; a Sent page goes back to Open when its file changes after that, ignoring writes the server made itself.
Rule: the status lives in items.json, never in the page file.
Rejected: keeping two kinds with a move between them; a Lesson switch as a special control (Sylvain asked for a general function, so it is a tag); naming the first status To review (Sylvain chose Open).
Source: report comment export on 2026-11-21_agent-pages-next-steps.html.
Status: accepted

## 2026-11-22 - Send to agent delivers a page's export into the pi session that wrote it, live if one holds it, else resumed in the Paseo workspace pages
Why: one button replaces copying the export into the right session; Export stays for any other place.
Rule: a running pi with the tidemark-inbox extension registers its session on start and holds one idle SSE stream to the server; no polling, and it deregisters on exit.
Rule: an export for a live session is queued as a follow-up, so a busy agent finishes its turn first; the session is always continued, never forked.
Rule: a session nobody holds is resumed with paseo import into the Paseo workspace pages (folder ~/pages); a session that may be held by a pi without the extension (a pi in its folder on this host, or its file written in the last 2 minutes) is not resumed without Resume anyway; a session with no file on the server offers Start a new agent.
Rule: a page records only harness names and session ids; the commands per harness ([harness.paseo] import, send, new, inspect) live in the user config and run as argv with no shell, so nothing from a page reaches a command except validated ids.
Rule: the page posts its export; a second click replaces only a send no agent has taken yet.
Rejected: a constant ping from every pi (Sylvain: wasteful for a rarely used button); a herdr space named pages (Paseo shows on the phone and the Mac); forking the session; storing a continue command in the page (the server would run page content).
Source: report comment export on 2026-11-21_agent-pages-next-steps.html; design reviewed in .agents/workflow/send-to-agent/state.md.
Status: accepted

## 2026-11-22 - Pages read offline through a hand-written service worker that keeps every page opened and downloads every Open page up to 150 MB
Why: on the train every reopen downloaded the page and the 400 kB template again, and with no signal nothing opened.
Rule: every file and page answers with an ETag and 304 when the copy is current; the worker serves its copy offline and revalidates online.
Rule: the app downloads every Open page when the list loads, newest change first, under a 150 MB budget, with a switch to turn it off; a page opened or downloaded by hand is never evicted, an auto-downloaded page is removed once it is no longer Open or falls past the budget.
Rejected: vite-plugin-pwa (a new dependency for what a short worker does); downloading on Wi-Fi only (iOS gives a web app no way to tell Wi-Fi from cellular).
Source: report comment export on 2026-11-21_agent-pages-next-steps.html; research .agents/research/2026-11-21-pwa-offline.md.
Status: accepted

## 2026-11-25 - The page bar keeps what is used while reading; actions clicked once per round and settings sit in a More menu
Why: the bar had grown to sixteen controls in the app's page reader, and Sylvain found it too busy.
Rule: the bar shows Back, the outline button, the title, search, the change marks, Pick, the comments and answers counter, the page's status and a More menu (three dots) at its right end.
Rule: the More menu holds Send to agent, Export Markdown, Clear all, the light or dark switch and Vim keys; the app adds Download for offline and Print to it (#bn-menu-app); Cmd+Shift+X and the comment panel keep Export, Send and Clear one step away.
Rule: the bar no longer names the current section next to the title; the outline highlights it instead.
Rule: the tags button left the page bar, since the status button opens the same Status and tags dialog.
Source: chat with Sylvain, 2026-11-25.
Status: accepted

## 2026-11-25 - Every page opens in one reader, the page reader, and lesson is only a tag
Why: the one list (2026-11-22) made lesson a tag, but a lesson still opened in its own reader with a second app bar above the page's bar, the title twice and two More menus.
Decision: `#/r/<url>` reads every page, lessons included; `#/l/<slug>` only goes on to it; text size, Hide the bar, Earlier and Later lesson and Copy link join the page's More menu; the lesson reader, its review bar, the app's copy of the review sync and the reader's revise-job state are removed (the page runs its own review sync, nothing in the app starts a revise job since Send to tutor went).
Rejected: keeping two readers and only folding the lesson reader's bar into the page's bar, since the hidden split between lessons and other pages would stay.
Status: accepted

## 2026-11-26 - The list header is two lines: search with the view controls, then status tabs with a Tags menu
Why: Sylvain found the top of the list ugly: a search field squeezed to a third of the line, pill chips for the status and two wrapping rows of tag chips (seven rows of chips on a phone), and a "168 pages, 42 changed this week" line floating in the middle.
Rule: the first line is the search field, as wide as the line allows, then Select and List / Month.
Rule: the status is a row of underlined tabs with their counts; the tags sit behind one Tags button at the end of that row, a searchable menu with counts, and the picked tags show under the tabs only while some are picked.
Rule: the list header shows no stats line, since All carries the total and the day headings show what changed lately; the board footer keeps its month counts.
Rejected: keeping the 12 most used tags as chips with "+N more" (they wrap into rows that push the list down, and most tags label one page).
Source: chat with Sylvain, 2026-11-26.
Status: accepted

## 2026-11-26 - A page belongs to the project whose folders hold it, the folders named in the vault note
Why: a project's page listed only the pages linked by hand, so the 27 pages in the OCDI repo's .sync showed under the tum/ocdi folder and one lesson under the project.
Rule: a project's folders are its note's `repo:` and the paths under `pages:`; a page under one of them, or under a folder a symlink directly inside one points to (a repo's .sync and .agents), belongs to that project, the deepest folder winning.
Rule: projects set by hand in the app (an entry with `projects` in items.json) replace the folder's, so unlinking a page keeps it out.
Rejected: a `[projects]` table in config.toml (a project described in two places, against the vault as the source of truth for projects).
Source: chat with Sylvain, 2026-11-26.
Status: accepted

## 2026-11-28 - Page components: quiet key figures, outline callouts, prose tables as cards in a narrow column
Why: Sylvain reads most agent output as pages on an iPhone, an iPad in both orientations and a Mac; the Reflect page ran up to 450 px past the screen, prose tables were cut on the phone, and nearly every page opened with key-figure cards because the skeleton did.
Rule: key figures are one quiet strip between two rules, used only on a page the reader comes back to for its numbers, never to count the page's own parts; the skeleton has none.
Rule: callouts are a panel in the page colour with a thin neutral border, their colour only in the icon and the title; no coloured side stripe on callouts or question cards.
Rule: a table with a cell over 60 characters becomes one card per row when the text column is narrower than 40em (55em with four or more columns), measured on the text column, so the iPad, a narrow window and the app's text size count; the app no longer stacks tables itself.
Rule: report.js numbers figures and questions, since the text column is a size container and CSS counters restart inside it.
Rejected: a tinted callout panel (too loud on a long page); removing key figures from the template (old pages would lose their styling); stacking only on a phone.
Source: review page 2026-11-28_page-design-review.html, Sylvain's answers of 2026-11-28.
Status: accepted

## 2026-11-30 - The link migration keeps each page's modification time
Why: the library lists pages by file modification time, and a Sent page goes back to Open when its file is newer than the send; the migration of 2026-11-30 rewrote 142 pages, stamped them all with that day, flooded the Open list and reopened Sent pages.
Rule: `scripts/migrate_template_links.py` restores the original access and modification time on every page it rewrites, as the server does for its own page writes.
Rejected: leaving the dates and repairing the statuses afterwards (the list order is lost too).
Source: Sylvain's choice in the Amp artifact "Tidemark page cleanup", 2026-11-30.
Status: accepted

## 2026-12-04 - Pages are driven by keyboard through one command list, a Space leader, a Cmd+K palette and page Vim motions
Why: Sylvain uses the mouse more than he likes on pages and wants every command reachable by key, as in Neovim, LazyVim and Obsidian's Vim mode.
Rule: `report.js` holds one command list (`bn.commands`); an entry is available exactly when the page offers it and runs exactly what its button or key does, and the `?` dialog is built from it.
Rule: Space is the leader key (Space c, d, n, ? and a Space sequence per command, with a hint after Space); Cmd+K opens the palette everywhere and `:` in Vim normal mode; the first palette covers the page and the app's page bar, the library and board come later; one Vim keys setting covers the boxes and the page.
Rule: an image pasted into a comment or the notes is stored in `<page>.assets/` next to the page and exported with its absolute home-server path.
Rejected: keeping the single keys c, d, n behind a separate page Vim mode; Cmd+P (takes printing) and Cmd+Shift+P (Firefox); a second Vim setting for the page; storing pasted images under /var/tmp.
Source: comment export of `.sync/2026-12-03_keyboard-control.html`, Sylvain's answers of 2026-12-04.
Status: accepted

## 2026-12-11 - The export gives a typed own option as the answer and leaves untouched cards out
Why: Sylvain's export read "No choice. Own options not chosen: ..." for an answer he had typed (on a multi card, clicking Other's box after typing unticks it), and listed every unanswered card as "No choice." or "No answer.", which costs the agent reading it lines for nothing.
Rule: on a multi card Other's text always goes into the list chosen when the reader leaves the row (unless the press that left it unticked the option the text names); on a single card it goes in chosen while Other is still chosen.
Rule: a card with nothing saved takes no section in the export; the header line `Not answered: ...` names every card without an answer, and a card with only comments or unchosen own options shows those lines with no "No choice." line.
Source: Sylvain's request in the tidemark session of 2026-12-11.
Status: accepted

## 2026-12-12 - The reading list and the task list are the tags reading-list and task-list
Why: Sylvain asked for a reading list with an Add to reading list action, then for a task list of the pages that still need his action (an answer, a comment, a decision), kept apart from the reading list.
Rule: a page is on the reading list when it carries the tag `reading-list`, and on the task list when it carries the tag `task-list`; both are set and cleared through `PATCH api/items/<id>` with `tags`.
Rule: the reading list is the route `#/reading` and the task list the route `#/tasks`, entered from the sidebar (Reading list below All pages, Task list below it), the phone header picker in the same order and the palette; like every list they open on the Open tab, so a page marked Done leaves sight and keeps its tag.
Rule: Space r puts the page on the reading list or takes it off, Space k does the same for the task list; Mark as read, which Sylvain never uses, sits at Space m r in the group Mark with the status keys.
Rule: an agent sets either tag only when Sylvain asks for it, with `tidemark tags <path> --add task-list` (or `reading-list`), which goes through the running server.
Rejected: a separate field in items.json with its own store (a second mechanism for what a tag already does, no ordering need beyond `changed`); agents tagging their own pages by default.
Source: Sylvain's request in Amp thread T-01a26c35-b028-7441-9259-e6a584f2be49, 2026-12-12; Sylvain's request in the pi session of 2026-12-17.
Status: accepted

## 2026-12-26 - A page can be an app of its own, outside every list
Why: Sylvain's reading stories for his son are a small web app he opens again and again; in the list they sat among the reports, under a bar with the file's path, and he asked for a dedicated entry as the reading list has.
Rule: a page with `<meta name="tidemark-kind" content="app">` is in no list and in the `apps` of `GET /api/items`; the library app gives it an entry below Lessons, named by its title, and opens it at `#/app/<url>` under a bar with only Back and the title.
Rule: the entry shows the icon the page names in `<meta name="tidemark-icon">`, from a short list in the app, else a window; Sylvain read the window as a dashboard (2026-12-27).
Rule: it keeps its URL, permanent link and review record (where it may store its state), and the installed app saves it for offline as it does the Open pages.
Rejected: a stories feature inside Tidemark (one family's content in a general tool; the marker serves any such page); a tag as for the reading list (a tagged page still shows in All pages).
Source: Sylvain's request in the pi session of 2026-12-26.
Status: accepted

## 2026-12-30 - The house above an app asks the app first
Why: the reading stories had two houses on the screen, their own over the picture and the one in Tidemark's bar, which left the app at once; Sylvain wants only the one in the bar.
Rule: a press on the house in the bar of `#/app/<url>` sends the app's window a cancelable `tidemark:home` event; an app that goes back a step inside itself calls `preventDefault()`, else the house leads to the list. A press with a modifier key opens the list as a link does. The frame carries `data-tidemark-home`, by which an app knows that it is asked and can leave out its own home button; an older Tidemark still open on a device lacks it.
Rejected: the app hiding its own house with the bar unchanged (a child in the middle of a story would land in the list of reports).
Source: Sylvain's request in the pi session of 2026-12-30.
Status: accepted

## 2026-12-30 - A lesson is a page like any other, with one address, one id, one entry and one comment record
Why: lessons had their own address, their own keys and a lesson.json beside the page, so every feature had a second branch for them, and a page that became a lesson lost sight of its comments; Sylvain wants one single way of serving pages, with lesson only a tag to find them.
Rule: a page has one URL (its path under a root), one id (its data-doc-id, else its URL), one entry in items.json and one record in review/pages/; nothing in the server or the CLI asks whether it is a lesson, except to filter the list by the tag, for the lesson jobs, and for the lesson_theme of a page `tidemark new` writes in lessons_dir.
Rule: a lessons_dir that no root serves (it lies in none, or in a folder its root hides) is served as the root `lessons`.
Rule: `/lessons/<slug>/...`, `/lessons/page-<hash>` and `#/l/<slug>` only redirect to the page, by a 302 that no browser keeps, the query kept, and `/api/lessons/<slug>/review` is another name of the page's comment record, for tabs open during the deploy; nothing writes these addresses any more.
Rule: `Index.lesson` alone says which page an old address names: `<lessons_dir>/<slug>/index.html` unless it has another data-doc-id, else the one page whose data-doc-id is the slug, else the one of the page-<hash>; none or several give 404.
Rule: `tidemark new`, `tidemark tags --add lesson` and `tidemark meta` make a lesson; `tidemark lesson new` and lesson.json are gone.
Rule: the migrate step lessons-are-pages moves the old entries, comments, rounds and sends to the page's own id. It reads everything first, and `tidemark migrate --list` does too, so a deploy ends before the service stops: when an old and a new record of one page differ, both have rounds, several pages share the id or a file cannot be read, it names them all and writes nothing. A record whose page is not served stays where it is and is listed.
Rejected: keeping /lessons/ as a second address of the same page (two addresses split links, offline copies and history); reading lesson.json as a fallback (two places for one field, and rules for which of them wins); matching an old link by a folder's name anywhere (another page of that name would get the lesson's comments); a migration that picks one of two records and sets the other aside (nobody looks at a file set aside).
Source: Sylvain's instruction in the pi session of 2026-12-30; plan of 2026-12-22, decision 1.
Status: accepted
