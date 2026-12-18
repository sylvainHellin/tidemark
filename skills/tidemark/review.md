# The review round trip

Read this when the reader's export comes back, pasted into the chat or delivered by Send to agent.

1. The reader comments on text or elements, answers the cards and writes general notes, then pastes the Markdown export into the chat.
   Each comment quotes its passage or names its element by CSS selector; each answer carries its card's `data-id`.
   The export's line "Written in agent sessions: ..." names the sessions that wrote the page.
   On a page `tidemark serve` serves, the reader can instead press Send to agent, which delivers the same export to the session that wrote the page as a follow-up message; a pasted export is handled the same way.
2. When those sessions are not the current one, read what they discussed first, then address every comment and answer; an ambiguous one gets a question back, not a guess.
   When the setup has a search over past sessions (a recall agent), hand it the ids, the page path and the comments, and work from its brief.
   Without one, a UUID is a pi session in `~/.pi/agent/sessions/*/*_<id>.jsonl` and an id `T-` and a UUID is an Amp thread, which `amp threads markdown <id>` prints; both run to hundreds of kilobytes, so read the user messages first, in a subagent when the harness has one.
3. Read the answers whole: the reader can add own options, edit an option's text and comment on a single option, which the export reports as `(own option)`, `Own options not chosen:`, `(edited from "...")`, `Edited options not chosen:` and `Comments on options:`.
   A card left untouched has no section in the export; its header line `Not answered: ...` lists the cards still open.
4. Revise the same file in place: rewrite what the comments point at, remove the answered cards, add cards for what is still open, run `tidemark session <path> --add` so the page lists this session too, and hand the path back.
5. Leave the stored comments alone: on its next load the revised page clears what the export carried and marks the blocks that changed.
   The server keeps a round of the page at each Send: `tidemark rounds <path>` lists them, and `<page url>?round=N` shows the page as round N saw it, read-only, when a comment refers to an earlier version.
   `tidemark rounds <path> --diff N..` prints what changed in the text since round N, and `--grep WORDS` finds the rounds where a phrase from a comment appeared; `<page url>?compare=N` shows those changes marked on the page.
   A tab that `tidemark serve` serves shows each write to the file within a second or two, in place, and waits while the reader has a selection, a dialog or a menu open: the reader keeps the scroll position, a comment being typed, the answers, folds and search; a hand-over never asks the reader to reload.
6. A decision settled in the export also goes wherever the project records its decisions.

When the reader asks to put a page on the task list or the reading list, run `tidemark tags <path> --add task-list` (or `reading-list`); without that request, leave a page's tags alone.
