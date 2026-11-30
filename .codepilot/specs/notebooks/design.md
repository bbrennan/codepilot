# Design

One new module knows the notebook format, `codepilot/notebook.py`, and it is pure: text in, text or data out, no disk,
no session. Everything else asks it. `server.py`, `tools.py`, `mentions.py`, `replace.py` and `app.js` get wiring only.

The idea that makes the rest cheap: **a cell edit is a text splice, so it is an ordinary proposal.** A proposal today
is "this exact text, found once in the file, becomes that text". A cell's raw JSON, with its id, is found once. So
Apply, Reject, Undo, auto-apply, Verify, turn checkpoints, "out of date" and the review flow need no change at all.

## 1. `codepilot/notebook.py` (new)

- `is_notebook(path) -> bool`: the name ends in `.ipynb`.
- `scan(text) -> Notebook`: one pass over the text with `json.JSONDecoder().raw_decode`, walking the top-level object
  and its `cells` list by hand so that it knows **where each cell is in the text**. (Built: the `cells` list is walked
  in the same pass as the top level, not decoded and then walked again, and conflict markers are looked for only when
  the text doesn't parse: a marker can't be inside valid JSON. On a 50 MB notebook `scan` takes about what
  `json.loads` does, 155 ms here.) For each cell: its parsed value, the
  span of the whole cell, and the spans of the values of `source`, `outputs` and `execution_count`. Also `nbformat`,
  `nbformat_minor`, the kernel's name and language, and the indentation in use. Raises `NotebookError` with a sentence a
  person can read: not JSON (with the line), conflict markers, no `cells` list, format older than 4.
- `reading(nb, cells=None, outputs="summary", limit) -> str`: what codepilot reads (requirement 2). One block per cell:

  ```
  [4] code · id 3f2a91c0 · ran as [7]
      1  df = load("sales.csv")
      2  df.describe()
  → text (12 lines, first 5): ...
  → image/png, 34 KB
  → error KeyError: 'region'  (last 3 frames) ...
  ```

  An output's short form prefers `text/plain` over `text/html`. `cells` is a number, a range (`3-5`, `4-`) or an id.
  With `outputs="full"` the named cells' text comes whole. (Built: `reading` stops at `limit` itself and lists what
  didn't fit, one line per cell (number, id, type, first line of source). A caller clipping the text afterwards can't
  know which cells it cut.) `attachment(text, start, end, limit)` is the same for an `@` reference.
- `images(nb, cell) -> list[bytes]`: a cell's image outputs, for `outputs="full"`.
- `view(nb) -> dict`: what the page draws (requirement 1): cells with source, run number and outputs as
  `{kind: "text" | "error" | "html" | "image" | "other", ...}`. Text and HTML are included up to 200 KB an output and
  say when they were cut. An image is `{mime, size, n}`: fetched by its own request, never inlined in this answer, and
  its size is worked out from the base64's length, not by decoding it. An output whose bundle has a type that needs
  script (a widget, Plotly) is "other" even when it also has HTML: that HTML is usually the script's loader.
- `splice(text, edit) -> tuple[str, str]`: the smallest piece of the file an edit touches, before and after
  (requirement 4.3). `edit` is `replace` (cell, source), `insert` (after a cell or at the top, cells), `delete` (cell),
  `move` (cell, up or down) or `clear` (a cell's outputs, or all).
  - Replace: the piece is the cell's own span. Inside it only the values of `source`, and for a code cell `outputs`
    (to `[]`) and `execution_count` (to `null`), are rewritten. `source` is written the way it was: a list of lines if
    it was a list, one string if it was a string, at the cell's indentation, non-ASCII as characters.
  - Insert: the piece is the cell it goes after (or the first cell, or the empty `"cells": []`), and the new text is
    that cell, a comma, and the new cells written at the file's indentation with the keys in Jupyter's order. (Built:
    the piece runs on to the end of the next cell, or past the list's `]` after the last cell, or from its `[` before
    the first. As designed, an insert's piece was a replace's, and a delete's could be too. A newer change with the
    same old text replaces a waiting one (`propose_edit`), so "insert after c1" then "change c1" dropped the insert.) New cells
    get an id when the notebook's format has ids (4.5 and later); a notebook without ids is not given any.
  - Delete: the cell and one neighbouring comma.
  - The file's line endings are kept (`textfile.like`).
- `check(text) -> None`: after a splice, the whole result is scanned again: JSON, a notebook, each cell with a known
  type and a `source`, code cells with `outputs` and `execution_count`, ids unique. `NotebookError` names the cell.
- `new(cells) -> str`: a notebook that didn't exist: format 4.5, a `python3` kernelspec, ids, indent 1, a final
  newline: what Jupyter itself writes.
- `diff(rel, before, after) -> str`: a unified diff by cell (requirement 3). Cells are matched by id, and without ids by
  comparing type and source in order (`difflib.SequenceMatcher`). (Built: **each changed cell's hunks** are a unified
  diff of its source with three lines of context, every one headed with the cell where a diff names a function:
  `@@ -1,3 +1,4 @@ cell 4 · code`. One hunk for the whole cell would show every line of a long cell for a one-line
  change.) `diff.js` already reads that text. Lines are source
  lines. An added or deleted cell is a hunk of only `+` or only `-` lines headed `cell 5 · markdown · added`; a moved
  one is a single line. Outputs are one line, `outputs: 3, cleared` or `outputs changed`, and only when they differ.
  (Built: these lines are written as `\ …`, which `diff.js` already draws as a note, as it draws "\ No newline at end
  of file". The run number is said in the same line, `run [1] → [5]`, and a cell's own metadata as `cell metadata
  changed`. The notebook's metadata is `metadata changed` under a `notebook` heading, and a change of formatting alone
  is said once. A fragment has no numbers, so its cells are headed by id: `cell 3f2a91c0 · code`.)
  Either side may be a whole notebook, one cell's JSON, or empty (a new file): proposals keep fragments, not files.
  If a side can't be read as any of these the answer is the plain text diff.

## 2. `codepilot/notebook_tools.py` (new): the model's two tools

- `read_notebook(path, cells="", outputs="summary")` → `notebook.reading`, stopping at `tools.MAX_OUTPUT` itself (so
  it can list what didn't fit). With `outputs="full"` the result is a `WithImages` carrying up to
  `images.MAX_PER_MESSAGE` images through `images.block`, as `view_image` does. (Built: `images.block` refuses SVG, so
  an SVG output is named in the text, not attached.) Its description ends with the run command (requirement 6.6): the configuration is fixed for the
  life of the server, so the tool list stays the same within a session.
- `edit_notebook(path, action, cell="", source="", cells=None, reason="")`: reads the file, `splice`, `check`, then
  hands the two texts to the code that `propose_edit` runs today. (Built: `cell` is also the cell an insert goes after,
  `""` for the top. In a notebook with ids a bare number is refused, with the id to use. Proved first: propose, Apply,
  Reject, Undo, a newer edit replacing a waiting one, either order, out of date, auto-apply, Verify and undoing a turn
  all pass through `tools.propose_edit` and the proposal code unchanged.) So a newer edit of the same cell replaces the waiting
  one, auto-apply applies it and runs the quick check, and the model hears "Proposed change #12" or "Applied". On a
  path that doesn't exist, `insert` proposes a new file from `notebook.new` (old text empty, as for any new file).
- Built: places that pick out tools by name needed the notebook tools beside the file tools. `read_notebook` in
  `agent._file_steering` (a fileMatch steering doc loads when a notebook is read), the compaction summary's files
  (`context.py`), and the chat's step words and read grouping (`steps.js`, the icon in `app.js`).
- Built: `unified_diff`'s text diff moved, unchanged, to `textfile.unified`, which `notebook.diff` falls back to. Every
  caller of `unified_diff` was checked: `propose_edit` and the four paths in `server._proposal_json` (applied: before
  and after; your replacement: the whole file; waiting: against the file; out of date: the change's own fragments).
  The only other diff of a file is the Changes view's `git diff` (3.2). The model's own read-only `git` tool can still
  print a notebook's JSON diff (`git diff a.ipynb`): the requirements don't cover it, so it's left as it is.
- `tools.py` wiring: the two `Tool` entries in `build_tools`; `read_file` and the model's `propose_edit` raise
  `ToolError("… is a notebook: use read_notebook / edit_notebook")` first (one line each, in front of the function, not
  inside the path the notebook tool reuses); `unified_diff` asks `notebook.diff` when the path is a notebook, which
  covers every place a proposal's diff is made (`propose_edit`, `_proposal_json`, `proposal_view`).

- Built: modes and specs switch tools off by name, so `edit_notebook` had to be named with `propose_edit`.
  `modes.py` blocks it wherever `propose_edit` is blocked (custom modes too), and `agent._spec_blocks` names both;
  without this Plan mode let `edit_notebook` propose a change. Other places that pick out `propose_edit` by name took
  `edit_notebook` too: `agent.history_events` (a change redrawn where it was proposed after a reopen), fileMatch
  steering, the summary's files, and `steps.js` (the step's words, and its place given to the change's row).
- Built: **the database.** An applied change keeps the whole file before and after, for Undo. Ten edits to a 4.8 MB
  notebook grew the database by 78.6 MB, over the 50 MB this design set. The owner chose to share texts in the store:
  `store.py` keeps each whole-file text once, by hash and zlib-compressed, in `texts`, and one that differs from a near
  one in one place keeps only that place (chains of at most 16). The same ten edits cost 5.8 MB.
  `Proposal.before_text`/`after_text` read as before, so no other code changed; older rows keep theirs in their columns.

## 3. Server wiring (`server.py`)

The two notebook endpoints' code is in `codepilot/notebook_routes.py` (built so: `server.py` has a one-line handler
for each and the routes). It keeps the last notebook read, by path, mtime and size, so a tab of 40 charts isn't read
40 times.

- `GET /api/sessions/{sid}/notebook?path=` → `{path, mtime, size, cells, kernel, language, nbformat}` from
  `notebook.view`, or `{path, mtime, size, error}`. Its own limit, 50 MB, not `MAX_VIEW_BYTES`. Runs in a worker thread.
  (`size` tells the page whether the JSON view can be had: over 2 MB the files endpoint refuses.)
- `GET /api/sessions/{sid}/notebook/output?path=&cell=&n=` (or `&att=name`, a Markdown cell's attachment) → one
  image's bytes, with the headers `raw_file` sends
  (`Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; sandbox`, `nosniff`), so an SVG can't run
  script in the page's origin. Only image types are served.
- `POST /api/sessions/{sid}/notebook/edit` `{path, base_mtime, force, action, …}` (task 5) → `splice`, `check`,
  `textfile.write`, then `retire_stale_proposals`; answers the new `mtime` and view. `409` "changed on disk" as `fs`
  save does. Delete also answers the deleted cell's JSON, which Undo sends back as an insert at the same place.
- `git_view`: notebooks are left out of the one `git diff` (a pathspec exclude), and each changed notebook's diff is
  made by `notebook.diff` from `git show HEAD:path` and the file, and appended in the same form (`diff --git a/… b/…`).
  (Built: in `notebook_routes.git_diffs`. The exclude is `:(exclude,icase)*.ipynb`; the changed notebooks come from
  `git diff --name-status -z --no-renames`, so a renamed one shows as deleted and added, and an untracked one isn't
  shown, as for any file. Each notebook's diff is capped at a million characters, outside the 2 MB the rest has.)
  The page needs no change. This also ends one notebook using up the 2 MB the view has.
- `workspace_info` gains `notebook_run: {command, found}` (task 6): `found` is whether the command's first word is on
  the path codepilot gives commands (`procenv.env`).
- `mentions.attachment_block`: a notebook is attached as `notebook.reading`, and `:3-5` means cells
  (`<file path="a.ipynb" cells="3-5">`). `replace.plan`: a notebook goes to `skipped` with the reason "notebook".
- `config.py`: `notebook_run_cmd` from `CODEPILOT_NOTEBOOK_RUN_CMD`; `docs/configuration.md`.

## 4. `static/notebookview.js` (new): the notebook tab

A notebook tab is a file tab with a notebook view, as a Markdown file is a file tab with a preview: the same tab id
(`file:<path>`), so reload on change, restore, rename, delete, git marks and recent files all keep working.

- `openFile`: for a notebook, ask the notebook endpoint and open the tab with `tab.nb`. (Built: one line at the top of
  `openFile`, before the open-tab check, because for a notebook `line` is a cell.) `renderFileTab`: one line,
  `if (tab.nb && (tab.view !== "json" || tab.tooLarge)) return renderNotebookTab(tab)`, and the JSON view's bar gets
  the Notebook / JSON switch. The JSON view asks the `files` endpoint as today (and says "too large to show as text"
  over 2 MB). `checkDisk` gets one line too: a notebook that changed on disk reloads as a notebook (the files endpoint
  would refuse one over 2 MB, and its cells would not be redrawn).
- The bar: crumbs, "23 cells · python3", the Notebook / JSON switch (`viewSwitch`'s pattern), Add to chat, Reload, and
  later Clear all outputs and Run all.
- A cell: a narrow rail with its number and run number; the source (`highlight` with the notebook's language) or the
  rendered Markdown (`renderDoc`, the Markdown preview's path, with `attachment:` images taken from the cell); outputs
  below; buttons that show on hover and on focus inside the cell. (Built: DOMPurify drops an `attachment:` address and
  `renderDoc` takes any other for a file beside the notebook, so the name goes through both as a `data:image/`
  placeholder and is then pointed at the cell's attachment.)
- Outputs: text in a `<pre>` with colour codes removed. HTML through the same cleaning as `renderDoc`; with the vendor
  script missing it is shown as text, never as HTML. (Built: `renderDoc`'s cleaning is moved, unchanged, into
  `cleanDocHtml` in `app.js`, which both call. Passing an output's HTML through `renderDoc` itself would parse it as
  Markdown, and a DataFrame's indented lines would become code blocks.) An image from the web in an HTML output is
  loaded, as it is in Markdown preview: the page has no policy against it, and both behave the same. An image is
  `<img src="…/notebook/output?…">`. A tall output gets `max-height` and **Show all**.
- The place: `tab.topCell` and an offset, written on scroll and used on every redraw and by `tabstate.js`. (Built:
  the top cell's id is kept too, so a cell added above it, by Jupyter or git, doesn't move what you were reading.)
- Keyboard lives in `a11y.js`, as for the line numbers: the cell list is one tab stop with a current cell.
- `selectionRef` in `linesel.js` (the design called it `refSelection`) answers `path:4` when the current tab is a
  notebook with a current cell, by asking `notebookRef` in `notebookview.js`.

## 5. `static/notebookedit.js` (new, task 5): your own changes

(Built: Undo of a delete is a new splice action, `restore`, which puts the deleted cell's own text back after the cell
before it: an `insert` would give it a new id and drop its outputs. A cell's buttons are a row over its top right
corner: in a column, a short cell's lay under its neighbour's. ⌘S and Escape in the cell's editor are taken in the
capture phase and stopped, so `app.js`'s ⌘S (the file's Save) never runs; ⌘L stays `app.js`'s and `selectionRef`
answers the cell. Two races between the disk check and your writes were found and fixed: a check that read the file
before your save says nothing, and a notebook read before your change, or while it's written, never replaces it.
`checkDisk` asks the notebook first, so a cell being edited is marked even with unsaved text.)

- Edit mounts the code editor in the cell. `editor.js`'s `mountEditor(host, tab, opts)` takes any host, allows one
  editor at a time, and reads its text, caret and top line from the `tab` it is given: a cell passes its own small
  object of that shape (its source as `content`, the notebook's language for highlighting), so `editor.js` stays the
  only script that touches CodeMirror. The draft is `tab.cellDraft = {cell, text}`, recorded by `tabstate.js` as an
  unsaved file edit is.
- Every action is one `POST …/notebook/edit`; the answer redraws the notebook in place.
- While a cell is being edited, a disk change marks the tab "changed on disk" and doesn't redraw (requirement 1.7).

## 6. Run all (task 6)

- The button opens a new terminal named for the notebook (`POST /api/terminals`, then the page's own connection to
  it, as the + button does) and types the command into it with the path quoted for the shell. A terminal, not the Output panel: Output answers only when the command ends, can't be
  stopped and uses codepilot's environment; a terminal streams, stops with Ctrl+C and is your own shell.
- Nothing waits for the command to end. The notebook redraws when the file changes (requirement 1.7), and the summary
  ("23 cells ran, 1 failed") is read from the notebook: cells with a run number, cells with an error output.
- `--allow-errors` is in the default so that a failing cell's error is saved in the notebook and shown in its cell.
  Without it nbconvert stops and writes nothing. (Checked with real nbconvert 7.17.2: so it does, exit 1. With it,
  **every cell runs, including those after the failing one**, exit 0, unlike Jupyter's own Run All, which stops at the
  error. nbconvert also rewrites the file in its own layout, keeping ids, and writes each cell's timing into its
  metadata, so every cell shows as changed in git; `--NotebookClient.record_timing=False` leaves that out.
  requirements.md fixes the default, so it's documented, not added.)
- Built: in a new `static/notebookrun.js`. The page asks `workspace_info` again when `notebook_run` isn't known yet or
  wasn't found (a click before the answer, Jupyter installed since). `notebook_run` also names the `program`. A cell
  being edited is saved first if Run all is told to, then closed: the notebook isn't redrawn under an edited cell.

## Decisions

- **Cell edits are text splices kept as ordinary proposals.** No new table, no new review flow, and Undo is the one
  that exists. The cost is that a change is tied to the cell's exact text: it goes out of date when that cell changes.
- **Nobody rewrites the file.** Not the model's tool, not your own Save. Only the named cells' bytes change, so a
  notebook's git diff is the change you made.
- **Changing code clears its output, whoever changes it.** An output always belongs to the code above it. Review says
  so before you apply, and Run all brings outputs back.
- **Two tools for the model, not branches in `read_file` and `propose_edit`.** Those two only refuse a notebook.
- **Cells are named by id to the model and by number to you.** Ids survive an insert; numbers are what you see.
- **HTML outputs are cleaned, not framed.** The Markdown preview already draws untrusted HTML this way.
- **Run all uses your Jupyter in a terminal.** No new Python dependency and no kernel to manage.
- **No new dependency at all.** No `nbformat`, no `jupyter_client`, no vendored script.

## Risks to measure while building

- An applied proposal keeps the whole file before and after, for Undo. For a 5 MB notebook that is 10 MB a change.
  Measure the database after ten edits to such a notebook. If it grows by more than 50 MB, stop and ask.
- `scan` on a 50 MB notebook: measure. It should take well under a second.
- A cell whose JSON is not unique in the file (two identical cells in a notebook without ids): widen the piece to the
  neighbouring cell until it is found once.

Measured (task 4): ten edits to a 4.8 MB notebook grew the database by 78.6 MB, so the store now keeps texts once
(above): 5.8 MB. `scan` on a 50.4 MB notebook takes 155 ms (`json.loads` 142 ms), and `scan` + `view` 252 ms.

## Tests

- `tests/test_notebook.py` (new): `scan` spans on notebooks written by Jupyter, by VS Code (indent 1 and 2, CRLF, no
  final newline, non-ASCII, `source` as one string); every `splice` leaves all other bytes equal (compared as text
  around the piece); replace clears outputs and the run number of a code cell only; insert at the top, the end and into
  an empty notebook; delete the first, a middle and the last cell; ids only where the format has them; `check` on a
  duplicate id and a missing `source`; `new` is read back by `scan`; `reading` never contains base64 and lists what
  didn't fit; `diff` by id and without ids, an added, deleted and moved cell, outputs as one line, fragments;
  conflict markers and format 3 give their sentences.
- `tests/test_notebook_tools.py` (new): both tools through `execute`; a proposal applies, undoes and goes out of date as
  a file's does; auto-apply; two waiting edits to different cells both apply, in either order; a second edit of one
  cell replaces the first; `read_file` and `propose_edit` refuse; images come back as images; the tool list and the
  system prompt are byte-identical before and after a turn.
- `tests/test_server.py` (built: the notebook endpoints in `tests/test_notebook_routes.py`, beside the module): the three endpoints; the image headers; a notebook over 2 MB opens; `git` puts a notebook's
  diff by cell beside other files' diffs; `@a.ipynb:3-5`; Preview replace skips a notebook and names it.
- `tests/e2e/test_notebook_ui.py` (new): a fixture notebook made in the test (Markdown, code, a table, a PNG, an error,
  a widget): what each shows; a `<script>` and an `onerror` in an HTML output and in Markdown do nothing (the page logs
  no error and a marker never appears); Show all; the JSON switch; keyboard; Add to chat and ⌘L; the place kept across
  a redraw and a reload; a change applied in Review appears without a reload; the Review diff's cell headings.
- `tests/e2e/test_notebook_edit_ui.py` (new, task 5) and `tests/e2e/test_notebook_run_ui.py` (new, task 6, with a fake
  `jupyter` on the test's path that rewrites the notebook; a held-back write with `page.route` is not possible for a
  terminal, so the test waits on the redraw).
