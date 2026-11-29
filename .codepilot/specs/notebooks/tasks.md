# Tasks

One branch and PR per numbered task, in this order, each merged before the next starts. Tasks 1 to 4 are the spec's
core; 5 and 6 stand on them and either can be left for later.

- [x] 1. A notebook opens as a notebook (`feature/notebook-view`)
  - [x] 1.1 The format: `scan` and `view`
    - Test first (unit): spans and values on notebooks of each style; the sentences for files that aren't notebooks.
    - `codepilot/notebook.py` (new: `is_notebook`, `scan`, `view`, `NotebookError`); `docs/architecture.md`.
    - _Requirements: 1.1, 1.2, 1.6_
    - _Tests: tests/test_notebook.py (spans and values of each cell, its source, outputs and run number, on notebooks
      written as Jupyter does, with indent 2, CRLF, no final newline, keys unsorted, non-ASCII and `source` as one
      string; a byte order mark; not JSON with its line, a top-level list, no cells, format 3, a cell that isn't an
      object, conflict markers, each in a sentence; each kind of output in the view, colour codes removed, never an
      image's bytes; an output cut at 200 KB says so; Markdown output and a widget as "other", SVG, an attachment; an
      image saved in lines has its size and bytes; cells by number or id)_
  - [x] 1.2 The endpoints
    - Test first (unit): the notebook and its images; the image headers; over 2 MB opens; over 50 MB says so.
    - `server.py` (two routes, wiring only).
    - _Requirements: 1.2, 1.3, 1.6_
    - _Tests: tests/test_notebook_routes.py (the notebook as drawn, no image in it; each image by its own request with
      the raw endpoint's headers, an SVG with script among them; an attachment; only images, six ways; only a notebook
      in the session's folders, four ways; over 2 MB opens; over 50 MB says so; not JSON, conflict markers, format 3,
      not UTF-8 say why); tests/test_fuzz_api.py (both routes in the hostile-input sweep, unchanged)_
  - [x] 1.3 The notebook tab
    - Test first (Playwright): each kind of cell and output; script in an output or in Markdown does nothing; Show all;
      the JSON switch; redraw on a disk change keeps the place; keyboard; restore after a reload.
    - `static/notebookview.js` (new), `index.html`, `app.js` (`openFile`, one line in `renderFileTab`), `a11y.js`,
      `tabstate.js`, `app.css`; `docs/usage.md` (a "Notebooks" section).
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8_
    - _Tests: tests/e2e/test_notebook_ui.py (Markdown drawn, numbers, highlighting, run numbers, printed text, a table
      without its style, a chart no wider than its cell, an error without colour codes, a widget as text and "not shown
      here"; an attached image; a script, an onerror, an iframe, a form, a javascript: link, an SVG with script, an
      object and an embed do nothing, in an HTML output and in a Markdown cell (fails with the cleaning removed);
      without the cleaning script HTML is text; a web image in an HTML output loads as in Markdown preview; Show all;
      the JSON switch and back; a file that can't be read says why and offers the JSON; over 2 MB opens, its JSON says
      it's too large; a change on disk redraws with the same cell at the top, followed by id past an inserted cell; one
      tab stop, Up, Down, Home, End, the cell's own buttons, and the audit; back at its cell after a reload; opened
      once, and Reload; a rename keeps the tab, its place and its images; a delete closes it)_
  - [x] 1.4 Referencing cells
    - Test first (unit, Playwright): `@a.ipynb` and `@a.ipynb:3-5` attach the reading; Add to chat, Copy and ⌘L on a
      cell.
    - `notebook.py` (`reading`), `mentions.py` (wiring), `notebookview.js`, `linesel.js` (`refSelection`).
    - _Requirements: 1.9, 2.4_
    - _Tests: tests/test_notebook.py (the reading: each cell, outputs in short, a table read as its text, an image's type
      and size, an error's last frames, never base64; by number, range, open range and id, and refusals; full outputs;
      what didn't fit listed one line each); tests/test_mentions.py (`@a.ipynb`, `:3-4` and `:2` attach cells, never
      JSON, labels read back; one that can't be read attached as text with why; a cell it doesn't have says so);
      tests/e2e/test_notebook_ui.py (Add to chat on a cell, Shift for several, the bar's and a picked cell's; Copy;
      ⌘L, not twice); tests/e2e/test_line_select_ui.py (unchanged)_
- [x] 2. codepilot reads cells, not JSON (`feature/notebook-read`)
  - Test first (unit): the reading's short forms; cells by number, range and id; full outputs with images; what
    didn't fit is listed; `read_file` refuses a notebook; the system prompt and tool list are stable.
  - `codepilot/notebook_tools.py` (new: `read_notebook`), `notebook.py` (`images`), `tools.py` (one `Tool` entry, one
    line in front of `read_file`); `docs/usage.md`, `docs/architecture.md`.
  - _Requirements: 2.1, 2.2, 2.3, 2.5_
  - _Tests: tests/test_notebook_tools.py (cells, never base64; one, a range, an id, a number, and a cell it hasn't; full
    outputs with the chart attached and an SVG named, not sent; no more images than a message holds; a long notebook
    lists what didn't fit; refusals: not JSON, not a notebook, missing, outside the folder; `read_file` refuses a
    notebook and names the tool; the explore sub-agent reads one and can't edit; the tool list and system prompt the
    same before and after a turn; a fileMatch steering doc loads when a notebook is read; a summary names the
    notebooks read); tests/e2e/test_notebook_ui.py (the step says which cells, and folds with other reads)_
- [x] 3. Diffs by cell (`feature/notebook-diff`)
  - [x] 3.1 `notebook.diff`, and every proposal diff of a notebook
    - Test first (unit, Playwright): by id and without; added, deleted, moved; outputs as one line; fragments; the
      Review tab and the chat card show cell headings.
    - `notebook.py` (`diff`), `tools.py` (`unified_diff` asks it), `diff.js` or `app.css` only if the heading needs it.
    - _Requirements: 3.1, 3.2, 3.3_
    - _Tests: tests/test_notebook.py (a changed cell's hunks under its number and type, outputs cleared in one line;
      outputs and the run number only said; added, deleted and moved cells, with ids and without; nothing changed is
      no diff, and formatting alone is said once; a new and a deleted notebook; the notebook's metadata in one line;
      a proposal's fragments by cell, headed by id; what isn't a notebook or cells as text);
      tests/test_notebook_tools.py (each way a proposal's diff is made: waiting, applied, out of date);
      tests/e2e/test_notebook_ui.py (Review and the chat card show the cell heading and the outputs line, no outputs;
      fails with `unified_diff` as it was)_
  - [x] 3.2 The Changes view
    - Test first (unit, Playwright): a changed notebook's diff by cell beside another file's; a 3 MB notebook change
      doesn't cut the other file's diff.
    - `server.py` (`git_view` wiring).
    - _Requirements: 3.4_
    - _Tests: tests/test_notebook_routes.py (a changed notebook by cell beside another file's diff; a deleted and a
      staged new notebook; a 3 MB notebook change takes none of the other files' room, and its diff is small; one that
      isn't a notebook (conflict markers) is git's text); tests/e2e/test_notebook_ui.py (the working tree diff names
      both files and heads the notebook's change with its cell; fails with `git_view` as it was)_
- [x] 4. codepilot changes cells safely (`feature/notebook-edit`)
  - [x] 4.1 `splice`, `check` and `new`
    - Test first (unit): every action leaves all other bytes equal; outputs cleared for code only; ids; the check's
      failures; a new notebook.
    - `notebook.py`.
    - _Requirements: 4.3, 4.4, 4.5, 4.6_
    - _Tests: tests/test_notebook.py (replace, insert at the top, after a cell and at the end, delete the first, a
      middle and the last cell, each with every other byte equal, in five styles; a source written as it was, a list or
      one string, non-ASCII as itself; outputs and run number cleared for code only; ids only from format 4.5; a cell
      whose JSON isn't unique spliced with its neighbour; no two kinds of edit of one cell share a piece; a one-line
      notebook stays on one line; the only cell; refusals; check names the cell for a duplicate id, an unknown type, no
      source, code without outputs; a new notebook as Jupyter writes it); real nbformat 5.11.1 reads and validates
      `new()` and every splice without a warning (by hand, in a throwaway environment)_
  - [x] 4.2 The tool, as proposals
    - Test first (unit, Playwright): propose, apply, undo, out of date, auto-apply; two cells' edits apply in either
      order; `propose_edit` refuses a notebook; Preview replace skips one; an applied edit shows in the open notebook
      and Open file goes to the cell. Measure the database growth named in design.md.
    - `notebook_tools.py` (`edit_notebook`), `tools.py` (one `Tool` entry, one line in front of the model's
      `propose_edit`), `replace.py` (skip), `notebookview.js`; `docs/usage.md`.
    - _Requirements: 4.1, 4.2, 4.7, 4.8_
    - _Tests: tests/test_notebook_tools.py (proposed, applied and undone to the byte, CRLF; rejected; a second edit of
      one cell replaces the first; two cells' edits apply in either order; an insert and an edit of the cell it follows
      are two changes; out of date when the cell changes on disk; auto-apply; Verify applies the edit in the copy, and
      the opposite; undoing a turn of two edits; propose_edit refuses a notebook; wherever propose_edit is off,
      edit_notebook is too, custom modes included; Plan mode refuses an edit; a spec not yet approved refuses one; a
      reopened session draws the change where it was proposed; the summary names the notebook; Preview replace leaves
      a notebook out and names it); tests/test_store_texts.py (texts kept exactly, six kinds; ten edits to a 5 MB file
      cost about one copy; 120 edits read back exactly and quickly; texts shared; a session's texts dropped with it, a
      shared one kept; an old database still reads); tests/test_modes_checks_github.py (a custom mode's blocked set
      gains edit_notebook); tests/e2e/test_notebook_ui.py (the edit step's words and its place given to the change; a
      change applied in Review shows in the open notebook at the same place; one applied from its card; Open file
      opens the notebook at the change's cell)_
- [x] 5. You change cells (`feature/notebook-cells`)
  - Test first (unit, Playwright): edit and save one cell; the file's other bytes are equal; add, delete with Undo,
    move, clear; changed on disk asks; the draft survives a tab switch and a reload; a waiting change for another cell
    stays, one for this cell goes out of date.
  - `static/notebookedit.js` (new), `server.py` (one route), `notebook.py` (`move`, `clear`), `tabstate.js`, `a11y.js`,
    `app.css`; `docs/usage.md`.
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6_
  - _Tests: tests/test_notebook.py (move up and down swaps only the two cells, in five styles; the first can't go up,
    the last down; clear one cell's outputs or all; a deleted cell put back byte for byte in four styles, and the only
    cell); tests/test_notebook_routes.py (saving writes that cell only and answers the notebook, outputs cleared;
    changed on disk is a 409, and force writes only that cell over the file as it is; add, delete, Undo to the byte,
    move, clear one and all; a waiting change of codepilot's to another cell still applies, one to this cell goes out
    of date and is named; five refusals write nothing; the hostile-input sweep); tests/e2e/test_notebook_edit_ui.py
    (edit, ⌘S once and no other handler's save, every other byte equal, outputs gone, Escape back to the cell; Enter
    edits, Done asks and keeps or discards; one cell at a time; ⌘L references the cell; add Markdown below opens it,
    delete and Undo to the byte, move up and down, clear one and all; changed on disk says so without a redraw and
    saving asks; the draft survives a tab switch and a reload; codepilot's waiting changes kept and outdated; the place
    kept through a save; a disk check read before your save doesn't say the file changed, held back with page.route and
    failing without the fix); tests/e2e/test_notebook_ui.py (the keyboard test with the new buttons, unchanged
    otherwise)_
- [x] 6. Run the whole notebook (`feature/notebook-run`)
  - Test first (unit, Playwright with a fake `jupyter`): the command and its quoting; not found says what to install;
    the summary and the first failed cell in view; Ask codepilot on an error; unsaved edits ask first; the tool's
    description names the command.
  - `config.py`, `server.py` (`workspace_info` wiring), `notebook_tools.py`, `notebookview.js`;
    `docs/configuration.md`, `docs/usage.md`.
  - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6_
  - _Tests: tests/test_notebook_tools.py (the command's default and CODEPILOT_NOTEBOOK_RUN_CMD; read_notebook's
    description ends with it; the page told the command, its program, and whether it's found, with a fake program put
    on PATH); tests/e2e/test_notebook_run_ui.py (with a fake `jupyter` that writes outputs and an error as nbconvert
    does: the command typed into a terminal named for the notebook, a path with a space quoted; the summary and the
    first failed cell in view; not installed says what to install and opens no terminal; unsaved edits saved first, or
    nothing runs; Ask codepilot on an error); the default command checked against real nbconvert 7.17.2 by hand: with
    --allow-errors every cell runs and the error is saved, exit 0; without it nothing is written, exit 1_
