# Big pages, read and edited by parts

Read this for a page over about 20 kB, or one several agents work on; a short page one agent works on is still read and written whole.

- `tidemark page outline <path>` lists each section (`sec:<heading id>`), question card (`q:<data-id>`) and item (`item:<data-item-id>`) with a short hash and its size, and `tidemark page get <path> <address>` prints one part's hash and its exact HTML.
- `--depth 1` keeps the outline to its top level (the h2 sections and any part outside them), `--json` prints it as JSON, `--find TEXT` (or `/RE/`) keeps the parts whose text matches along with the sections around them, which show as context, not as hits, and `sec:a/q:b` names a part inside a section when an id alone is ambiguous.
- An id marked `*` in the outline is derived from the heading text and not yet written into the page; reading never changes the file.
- Such a page is edited by parts too, never with a whole-file rewrite: `get` the part, then write it with the hash `get` printed.
  `set <path> <address> --if-hash H` replaces the part with the HTML on stdin (or `--file F`); `patch <path> <address> --if-hash H --old S --new S` replaces the one occurrence of S in the part; `insert <path> --before|--after ADDR` or `--into ADDR --first|--last` adds HTML and takes no hash; `delete` and `move ... --before|--after ADDR` (or `--into ADDR --first|--last`) take `--if-hash` as well.
- The hash covers the part's exact bytes, so exit 3 means someone changed the part since your `get`: `get` it again, redo the edit on the new text and write with the new hash, never a guessed one.
- A write refuses content that is not whole elements (exit 2) and a result with a fault `check` did not report before (exit 1, faults listed), and then leaves the file untouched; a successful write prints the new hash of each changed part.
- A section's new content starts with its heading; the first write touching a section writes its id into the heading, so `sec:<id>` stays the address after the heading is renamed.
