# Requirements: notebooks you can read, change and run

## Introduction

Roadmap 5, item 1. The owner works mainly in Python and wants notebooks to work throughout. Today nothing in codepilot
knows what a `.ipynb` file is:

- **The tab shows JSON.** Cells, charts and tables are escaped strings and base64. A notebook over 2 MB doesn't open.
- **codepilot reads the JSON, outputs included.** One chart is tens of thousands of tokens; a real notebook doesn't fit.
- **codepilot edits the JSON as text.** A wrong quote or comma breaks the file, and nothing checks it.
- **Review and the Changes view diff JSON.** A one-line change to a cell is buried under its output's base64, and one
  notebook's diff can use up the 2 MB the Changes view has for every file.

The failures other tools are criticised for (`reports/AI coding IDE UX review 2026.md`) are all of this kind: edits
with no undo, a tool that rewrote the whole file and dropped cell ids, a view that didn't refresh, outputs filling the
context. None is about the model. So the rule here is: **nobody edits notebook JSON as text, not codepilot and not the
page; a change touches only the cells it names; and every change by codepilot is reviewed and undone like any other.**

Out of scope:

- A live kernel: running one cell, state kept between runs, a variables pane, interrupt and restart. Requirement 6 runs
  the whole notebook with your own Jupyter instead. Decide on a kernel after using this.
- Outputs that need script to draw (widgets, Plotly, Bokeh, JavaScript). Their plain-text form is shown.
- Math typeset from LaTeX. It is shown as written.
- `# %%` cells in `.py` files, and notebooks older than format 4.
- Searching by cell. Search still lists a notebook's raw lines.
- "New file" offering a notebook (its own idea in ROADMAP.md). codepilot can create one (4.6).

## 1. A notebook opens as a notebook

**User story:** As the developer, I want to open a notebook and see what Jupyter would show me, so that I can read my
own work without leaving codepilot.

1.1 WHEN a `.ipynb` file is opened THEN its tab SHALL show its cells in order: Markdown cells rendered, code cells
highlighted in the notebook's language, and under each code cell its saved outputs. Each cell SHALL show its number,
and a code cell its run number (`[7]`, or `[ ]` when it has not run).
1.2 Saved outputs SHALL be shown as follows. Printed text and plain results: as text. An error: its name, its message
and its traceback, without colour codes. PNG, JPEG, GIF and SVG: as an image no wider than the cell. HTML (a DataFrame's
table): drawn, through the same cleaning as Markdown preview, scrolling sideways inside its cell when it is wide.
Anything else: its plain-text form with the words "not shown here" and its type. An image attached to a Markdown cell
SHALL be shown.
1.3 Nothing in a notebook SHALL be able to run script, load a frame or submit a form in codepilot's page.
1.4 An output taller than about 30 lines SHALL be cut, with **Show all** to see the rest.
1.5 The tab's bar SHALL show the number of cells and the kernel's name, and offer **Notebook** and **JSON** (the text
view and Edit that exist today), **Add to chat** and **Reload**.
1.6 A file the view can't read SHALL say why in plain words (not JSON, a merge conflict, an old format) and offer the
JSON view. Notebooks SHALL open up to 50 MB; a larger one SHALL say so.
1.7 WHEN the file changes on disk (a change of codepilot's applied, Jupyter saving, git) THEN an open notebook SHALL
redraw with the cell that was at the top still at the top. It SHALL not redraw over a cell being edited (5.5).
1.8 The cells SHALL be one stop for the Tab key: Up and Down move between cells, and each cell's buttons are reached
from it. After a reload the tab SHALL come back at the cell it was on.
1.9 Each cell SHALL offer **Add to chat**, which puts `@path:4` in the message box (the cell's number; `@path:3-5` for
several), and **Copy** for its source. ⌘L on a cell SHALL do the same as Add to chat.

## 2. codepilot reads cells, not JSON

**User story:** As the developer, I want codepilot to read a notebook the way I do, so that it can work on one without
filling its memory with pictures.

2.1 A notebook tool SHALL give codepilot each cell's number, id, type and source, and for each output a short form:
the first lines of text, an error's name, message and last frames, and for an image its type and size. It SHALL never
return base64.
2.2 codepilot SHALL be able to ask for some cells only (one, a range, or by id), and for those cells' outputs in full:
the whole text up to the usual limit, and the images themselves, so that it can look at a chart.
2.3 WHEN a notebook is too long to return whole THEN the cells that didn't fit SHALL be listed, one line each, so that
codepilot can ask for them.
2.4 `@notebook.ipynb` in a message SHALL attach the same reading, and `@notebook.ipynb:3-5` cells 3 to 5.
2.5 WHEN codepilot uses the plain file tool on a notebook THEN it SHALL be told to use the notebook tool, and SHALL get
no JSON.

## 3. Changes to a notebook are shown by cell

**User story:** As the developer, I want a notebook's diff to show what changed in which cell, so that I can review
one in seconds.

3.1 Every diff of a notebook (a change waiting in Review, its card in the chat, an applied change) SHALL show changed
cells only, each under a heading with its number and type, as added and removed source lines.
3.2 An output SHALL never be shown in a diff. A changed output SHALL be one line saying what happened ("outputs: 3,
cleared", "outputs changed").
3.3 A cell that was added, deleted or moved SHALL be shown as that, not as changes to every cell after it.
3.4 The Changes view SHALL show a notebook's diff against the last commit in the same form, and a notebook's diff SHALL
take none of the room the other files' diffs have.

## 4. codepilot changes cells safely

**User story:** As the developer, I want codepilot's notebook edits to be as safe as its file edits, so that I can
let it work on a notebook I care about.

4.1 A notebook tool SHALL let codepilot replace one cell's source, insert one or more cells after a cell or at the
top, and delete a cell. Cells SHALL be named by id, or by number in a notebook that has no ids.
4.2 Each edit SHALL be a change waiting for review, like any other: Apply, Reject, Undo, auto-apply edits, Verify and
undoing a turn's changes SHALL work as they do for a file.
4.3 An edit SHALL change only the cells it names. Every other cell, the notebook's metadata, the order of keys, the
indentation, the line endings and the final newline SHALL stay byte for byte as they were.
4.4 WHEN a code cell's source is changed THEN its outputs and run number SHALL be cleared, and the change SHALL say so
before it is applied.
4.5 Before codepilot is told an edit was accepted, the result SHALL be checked: it is JSON, it is a notebook, and cell
ids are unique. WHEN the check fails THEN nothing SHALL be proposed and codepilot SHALL be told which cell is at fault.
4.6 Inserting cells into a path that doesn't exist SHALL create a notebook that Jupyter opens without a warning.
4.7 The plain edit tool SHALL refuse a notebook and name the notebook tool. **Preview replace** (Search) SHALL leave
notebooks out and name them with the other files it skipped.
4.8 WHEN an edit is applied THEN an open notebook SHALL show it without a reload (1.7), and **Open file** on the
change SHALL open the notebook at that cell.

## 5. You change cells

**User story:** As the developer, I want to fix a cell myself without opening Jupyter, so that a small change is a
small job.

5.1 **Edit** on a cell (or Enter on it) SHALL open its source in the code editor, in place. ⌘S SHALL save it, and
Escape or **Done** SHALL leave. One cell is edited at a time.
5.2 A cell SHALL offer: add a code or a Markdown cell below, delete (with **Undo** in the notice), move up, move down,
and clear its outputs. The bar SHALL offer **Clear all outputs**.
5.3 Your changes SHALL be written under the same rules as codepilot's (4.3, 4.4, 4.5).
5.4 WHEN the file changed on disk since it was shown THEN saving SHALL ask first, as saving a file does.
5.5 An unsaved cell edit SHALL be kept when you switch tabs and when the page reloads, and SHALL ask before it is
thrown away.
5.6 A change of codepilot's waiting for another cell SHALL stay valid after you save. One waiting for the cell you
changed SHALL become out of date and say so.

## 6. Run the whole notebook

**User story:** As the developer, I want to run a notebook and see its new outputs here, so that changing a cell and
checking the result is one loop.

6.1 **Run all** in the bar SHALL run the notebook with your own Jupyter in a terminal you can watch and stop. The
command SHALL be `CODEPILOT_NOTEBOOK_RUN_CMD`, by default `jupyter nbconvert --to notebook --execute --inplace
--allow-errors` followed by the path.
6.2 WHEN the run has written the file THEN the notebook SHALL show the new outputs (1.7), say how many cells ran and
how many failed, and bring the first failed cell into view.
6.3 An error output SHALL offer **Ask codepilot**, which puts the cell's reference and a question in the message box.
6.4 WHEN the command's program can't be found THEN Run all SHALL say what to install, not fail in the terminal.
6.5 WHEN a cell has unsaved edits THEN Run all SHALL ask to save them first.
6.6 codepilot SHALL be told the same command, so it can run a notebook through the command tool, which asks first as
for any command.
