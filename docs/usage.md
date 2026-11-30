# Using codepilot

- [The screen](#the-screen)
- [Start working on a folder](#start-working-on-a-folder)
- [Talking to it](#talking-to-it)
- [Modes](#modes)
- [Changes: proposals, Apply, Undo](#changes-proposals-apply-undo)
  - [Committing and discarding](#committing-and-discarding)
- [Approvals: commands, tests, checks](#approvals-commands-tests-checks)
- [Common workflows](#common-workflows)
- [Traces and logs](#traces-and-logs)
- [GitHub](#github)
- [Memory](#memory)
- [Steering](#steering)
- [Specs](#specs)
- [Model tiers and cost](#model-tiers-and-cost)
- [The terminal](#the-terminal)
- [Terminal mode](#terminal-mode)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Tips for good results](#tips-for-good-results)

## The screen

```
┌ title bar: folder · ⌘P search files · layout toggles ───────────────────────────────────────┐
│act│ sidebar          │ editor tabs (files, traces, diffs)            │ chat                  │
│bar│ Sessions         │                                               │ mode · tier           │
│   │ Explorer         │                                               │ transcript            │
│   │ Progress         │                                               │                       │
│   │ Search           ├───────────────────────────────────────────────┤ pinned plan line      │
│   │ Traces           │ bottom panel:                                 │ message box (@ and /) │
│   │ Changes · Memory │ Activity · Output (run) · Terminal            │                       │
└ status bar: provider · git branch · test command · GitHub user · context meter · tokens ────┘
```

- **Activity bar (far left):** switches the sidebar between Sessions, Explorer, Progress, Search, Traces, Changes and
  Memory. Click the active icon to collapse the sidebar. Progress's icon counts the plan or spec run under way ("2/5").
- **Editor:** opens files (with syntax highlighting), trace timelines and diffs as tabs. They come back after a reload
  or a restart, unsaved edits included (see [files and folders](#files-and-folders)).
- **Chat (right):** the conversation, with every tool call shown as a card you can expand. Its title switches
  sessions.
- **Bottom panel** (closed until you open it: ⌘J, the toggle in the title bar, or the Terminal menu; then it remembers):
  **Activity** lists every model call and tool call with timings and tokens. **Output**
  runs tests, analyser checks or any command yourself. **Terminal** holds your shells (see
  [the terminal](#the-terminal)).
- **Title bar:** the open folder, file search (⌘P), the **Terminal** menu, and buttons to show or hide the
  sidebar, bottom panel and chat, and to switch theme.
- **⌘P goes anywhere.** With nothing typed it lists the files you were last in, the one before this one on top, so
  ⌘P then Enter switches between two files (each folder has its own list). Type a name to find a file, and the
  sessions whose title or folder matches under **Sessions**. `name:12` opens a file at line 12; `:12` goes to line 12
  in the file shown, also while you edit it (the caret moves there and your unsaved text stays). Start with `>`, or
  press ⇧⌘P, for **commands**: the pane toggles and theme, each sidebar view, new session, file, folder or terminal,
  add a folder, save, close the tab or the other tabs, run tests or checks, stop, review or apply changes, compact,
  each mode and model tier, report a problem, restart the server. Type any words of a command's name, in any order
  ("tog side"); its shortcut is shown beside it, and one that can't run now (Save with nothing being edited, Stop
  with nothing running) isn't listed.
- **Status bar:** provider and region, git branch, detected test command, GitHub login, how full the
  session's memory is, and tokens used.

All panes resize by dragging their edges. The layout (sizes, hidden panes, the open sidebar view and
bottom-panel tab) and the theme are remembered per browser. Sizes always fit the window: when it gets smaller (say
a laptop leaves its external monitor), the sidebar and chat shrink toward their narrowest before the editor goes under
440px, and the bottom panel shrinks so the editor and the message box stay on screen; your sizes come back when the
window is big again. In a window 821–935px wide, where even that would leave the editor under 400px, the sidebar
steps aside until the window grows; your own choice to show or hide it is kept. Show it yourself (its icon, the
toggle, ⌘B) and it stays until you next resize the window. Under 821px the panes stack and the page scrolls down.

In a narrow editor or panel, toolbar buttons show icons instead of words (hover for the name), the path is shortened
first, and nothing is cut off. The Review tab puts its list of changes above the diff once the editor is 640px or
narrower. Each folder's open tabs and the Explorer's open
folders are remembered too (see [tabs come back](#tabs-come-back)).

## Start working on a folder

Either:
- click **Open folder…** (title bar or Explorer) and browse to the project, or
- just say it in chat: "Review ~/code/payments for bugs". codepilot asks before opening the folder.

**More than one folder.** A session can have folders besides its main one: another repo, a docs folder, a shared
library. Click the folder button in the title bar (it shows `payments +1` once there's more than one) → **Add
folder…**; or **Open folder in a new session…** to start fresh there. The button never replaces a session's folder.
Each folder is then a top-level entry in the Explorer, the main one first; right-click one to **Make main folder** or
**Remove from session** (from the session, not the disk). codepilot reads, searches and changes files in every folder,
and changes there are reviewed, applied and undone as usual; it names an added folder's files by their full path, and
follows each folder's steering (`AGENTS.md`, `CLAUDE.md`, `.codepilot/steering/`, …). **@** suggestions, Go to file
(⌘P) and the **Search** view find files in every folder, shown as `api/src/app.py`; **Changes** lists each folder's git
changes under its own heading. Tests, the terminal and specs use the main folder; **Verify** checks the main folder's
changes and says which ones in added folders it didn't. A folder that has moved or gone says so in the Explorer, with
**Remove from session**. You can't change folders while codepilot is working, and **Make main folder** waits until
you've saved or closed files with unsaved edits.

A session is one conversation about one folder at a time. Make as many as you like (**+** in the chat header);
they run independently, so one can keep working while you look at another. Each session keeps its full
history. To go back to one:
- **click the chat's title**: a list of your sessions opens under it, newest first, with each one's folder and age
  and **New session** at the top. Type to search by title or folder, then **Enter** (or **↑/↓** first) or click;
- or open **Sessions** in the sidebar (what codepilot shows the first time): sessions grouped by folder, the folder you
  used last first, with a search box.

**Deleting a session** (its conversation and history; its files are untouched) asks first, wherever you do it: the
trash button on a session in the chat title's list (on the row under the mouse or the keys) or in **Sessions** (on
hover), **Delete session** in a session's right-click menu in **Sessions**, or ⇧⌘P **Delete this session** for the one
you're in.

When a folder opens, codepilot reads:
- its steering: `.codepilot/steering/`, your global `~/.codepilot/steering/`, and other tools' files
  (`AGENTS.md`, `CLAUDE.md`, `.kiro/steering/`, `.cursor/rules/`, Copilot instructions). See
  [Steering](#steering)
- a map of its classes and functions, and its git status
- its memories, and your global ones (see [Memory](#memory))

## Files and folders

**Markdown files open as raw text**, like in VS Code, so you can read and **Edit** the source. Right-click
a file and choose **Open Preview**, or press **Preview** in its toolbar, to see it rendered like on GitHub:
headings, tables, task lists, links, images, highlighted code and **Mermaid diagrams** (**Source** goes back).
Links to other files in the repo open them (Markdown ones in preview), and `#section` links scroll within the document. While editing a Markdown file,
**Preview** shows your unsaved draft. **Drag files or folders from Finder/Explorer into the explorer** to add them to the workspace: onto a folder to put them in it, onto a file to put them beside it, onto empty space for the root. Nothing is replaced without asking, `.git` is off limits, and each file can be up to 100 MB. Image files open as images. Raw HTML in a document is cleaned before
display: scripts, event handlers, styles and forms are removed, so a document can't run code in codepilot.

You can manage files yourself, as in any IDE. Use the title-bar **File** menu, the **New File** and
**New Folder** buttons at the top of the Explorer, or right-click in the Explorer:

- **New File… / New Folder…** create the item in the selected folder (or next to the selected file).
  Right-click a folder to create inside it, or empty space to create at the top level. Type `/` in the
  name for subfolders, e.g. `utils/helpers.py`; missing folders are created. Existing files are never
  overwritten.
- **Edit:** the **Edit** button on an open file, or right-click → **Edit**, opens it in a code editor
  ([CodeMirror](https://codemirror.net), loaded the first time you edit): syntax highlighting for the languages the
  view highlights, line numbers, the caret's line marked, matching brackets, indentation as you type (four spaces, or
  a tab in a file indented with tabs; Tab and Shift+Tab indent and dedent the selected lines), its own undo and redo,
  and several cursors. There's no completion. A new file opens in it straight away. **Save** (⌘S) writes the file; a ●
  on the tab means unsaved changes, and closing the tab asks first. **Done** returns to the highlighted view, asking
  first if there are unsaved changes. If the file changed on disk since you opened it (you elsewhere, a tool, an
  applied proposal), your edits are kept and Save asks before overwriting. The file's line endings are kept.
  Edit and Done keep your place: the editor opens at the line you were reading, and Done returns to the line you
  were editing. Each tab remembers where it was when you switch away and back.
- **Find and replace** (⌘F, in the editor): **Match case**, **Whole word** and **Regular expression**; Enter and
  Shift+Enter go to the next and previous match, **Replace** changes the selected match and moves on, **Replace all**
  changes every one (each is one ⌘Z). Esc closes it and puts you back in the text. **Go to line** is ⌃G. Outside the
  editor, ⌘F is the browser's own find.
- **Leaving the editor by keyboard:** Tab indents, so it doesn't move on. F6 goes to the next pane, or press Esc and
  then Tab (within two seconds) to go to the next control.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/editor-dark.webp">
  <img alt="Editing agent/core.py: find and replace open at the top of the editor, searching for “sides”, with each match marked, the current one outlined, and the caret's line marked" src="assets/editor-light.webp" width="560">
</picture>

- **Files that aren't text.** A binary file (one with a zero byte in its first 8,000 bytes, as git decides) opens as
  its name and size, with no text view, **Edit** or **Ask**. A text file that isn't UTF-8 (Latin-1, say) is shown, with
  a line saying it can't be edited here: saving would write it back as UTF-8 and change every character UTF-8 can't
  read.
- **Rename…** (F2): a new name, or a workspace-relative path to move it. Open tabs follow the file.
- **Delete** (Delete or ⌘⌫): asks first, then moves the item to codepilot's trash
  (`~/.codepilot/trash`). **Undo** in the notification puts it back.

F2 and Delete work only while the Explorer has focus (you last clicked in it), so they never act from the
chat or editor. These are your own actions: they don't go through proposals or approvals, and they can't
reach outside the workspace folder.

**The Explorer and open files follow the disk.** Whatever changes the folder (the agent, a command in the
terminal, your other editor, git) shows up within about two seconds, and right after each agent step. An
open file reloads in place. If you have unsaved edits in it, they're kept and you're told it changed;
saving then asks before replacing the newer file. The ↻ button still forces a full reload.

**Git marks.** In a folder that is a git repository's root, a changed file has a letter at the end of its row and a
name in a matching colour: **M** modified, **U** untracked (new), **A** added, **R** renamed, **!** a conflict. A folder
that holds a change has a dot, open or closed, and so does an added folder's own row when its repository has changes.
Hover a letter for the word; a screen reader hears it ("core.py, modified"). Marks follow saves, applied and undone
changes, and commits, staging or resets you make in the terminal, within a disk check (about two seconds). One case
waits for the next reload of the list: a file that is neither open nor already changed, edited in place by a program
outside codepilot. ↻ in the Changes view reloads it.

### Search and replace

The **Search** view (its icon in the activity bar) looks through every folder of the session, main first:
the files git would list (`.gitignore` is honoured in a checkout), hidden folders such as `.github/` included, binary
files left out. What you type is matched as plain text, ignoring case. Three switches at the right of the box change
that, and are remembered: **Aa** match case, **ab** whole word, **.\*** regular expression (Python's syntax). Whole
word means no letter, digit or `_` right before or after the match, so `(foo` as a whole word finds `(foo` in
`x (foo)` but not in `a(foo`. **files to include** narrows it with a pattern such as `*.py` or `src/*`, about the
path inside its own folder or the file's name.

Each line with a match is listed under its file, with every match on it marked: what's marked is exactly what was
found. A file is matched line by line, so `^` and `$` are the start and end of a line and a pattern can't span lines.
A match is at least one character: `^` alone finds nothing, and `a*` finds runs of `a`. A very long line is shown cut
around its first match. An expression that isn't valid says why under the box (a screen reader hears it) and nothing
is searched. The list stops at 300 lines and says so; narrow the search to see the rest. Click a line, or press
Enter on it, to open the file there. This is your own search: codepilot's `search_code` tool is separate.

**Replace** (the chevron left of the box) adds a **Replace** field and a **Preview replace** button. Preview replace
writes nothing: it makes one change per file with matches, for you to review like codepilot's, and opens the Review
tab on them. Apply them one by one or with **Apply all**, reject them, and **Undo** an applied one, as any change; a
toast says how many matches in how many files. It uses the text, the switches and **files to include** as they are
when you press it, and covers every match in every file, even past the 300 lines the list shows (the status line and
the toast say so). It never applies by itself, even with **auto-apply edits** ticked or `CODEPILOT_AUTO_APPLY=1`. With
**.\*** on, `$1` to `$9` in the replacement are the expression's groups (one digit: `$10` is group 1 then `0`; a group
that took no part is empty, and naming one the expression doesn't have is refused). Any other `$`, and every
backslash, is itself; without **.\***, the replacement is plain text.

A file is changed line by line, as it was searched, and keeps its line endings, its byte order mark and whether it
ends with a newline. Some files with matches aren't changed, and are named under the button with the reason: binary
files, files that aren't UTF-8 (writing them back would corrupt them), files over 1 MB, files open with unsaved edits
(the search reads the disk: save first), and links to files outside the session's folders. More than 200 files is
refused with how to narrow it. A second preview replaces what the first left waiting.

These changes are yours, not codepilot's: they aren't rows in the chat or in Progress, codepilot doesn't wait on them
to carry on after a review and a spec run doesn't pause for them, **Verify** leaves them out, and Edit or Retry on a
message leaves them waiting (an applied one is offered for undo with the rest). codepilot is told, at your next
message, of each one you applied ("the user replaced text in …"), and of nothing else about them. Each change is the
whole file as previewed, so it applies only while the file is exactly as it was: once anything else changes the file
(you, codepilot, another program), it's out of date, and the Search view says so with **Preview again**. **Apply all**
applies codepilot's changes first and then yours: if codepilot changed the same file, yours is out of date, said in a
notification with **Preview again**, which takes codepilot's change in.

### Notebooks

A Jupyter notebook (`.ipynb`) opens as a notebook: its cells in order, Markdown drawn, code highlighted in the
notebook's language, and under each code cell what it saved when it last ran. Each cell shows its number, and a code
cell its run number (`[7]`, or `[ ]` if it hasn't run). The bar says how many cells there are and the kernel's name.

- **Outputs** are shown as Jupyter shows them: printed text and results as text; an error as its name, message and
  traceback (without the terminal's colour codes); PNG, JPEG, GIF and SVG charts as images no wider than the cell; a
  DataFrame's HTML table drawn, scrolling sideways inside its cell when it's wide. An output that needs script to
  draw (a widget, Plotly, Bokeh) is shown as its plain text, with its type and "not shown here". An output taller than
  about 30 lines is cut, with **Show all**. An image attached to a Markdown cell is shown.
- **Nothing in a notebook runs here.** Markdown cells and HTML outputs go through the same cleaning as Markdown
  preview: no script, no frame, no form, no `javascript:` link. If the cleaning script can't load, HTML outputs are
  shown as text. An image in an HTML output that comes from the web (`<img src="https://…">`) is loaded, as it is in
  Markdown preview: that site sees the request.
- **Notebook** and **JSON** switch views. JSON is the file's text, with **Edit** as for any file (over 2 MB it says
  it's too large to show as text; the Notebook view opens notebooks up to 50 MB). A file that can't be read as a
  notebook says why (not JSON, a merge conflict, a format older than 4) and offers the JSON.
- **When the file changes on disk** (Jupyter saving, git, a change of codepilot's applied), the notebook redraws with
  the cell that was at the top still at the top.
- **Referencing cells.** Each cell has **Add to chat**, which puts `@notebook.ipynb:4` (its number) in the message
  box, `:3-5` for cells picked with Shift, and **Copy** for its source. ⌘L does the same for the cells picked.
  `@notebook.ipynb` attaches the notebook as codepilot reads it (each cell's source, and its outputs in short: the
  first lines of text, an error's last frames, an image's type and size), never its JSON; `@notebook.ipynb:3-5`
  attaches cells 3 to 5.
- **codepilot reads cells, not JSON.** It reads a notebook as you see it: each cell's number, id, type and source,
  and its outputs in short (an image as its type and size, never its bytes as text). It can ask for some cells (one, a
  range, or by id) and for their outputs whole, with the images themselves, so it can look at a chart. A notebook too
  long to read at once is read as far as it fits, with the rest listed one line per cell for it to ask for. Its plain
  file tool refuses a notebook and points it at the notebook tool.
- **codepilot changes cells as changes you review.** It replaces a cell's source, inserts cells (after a cell, or
  at the top), or deletes a cell, and each change waits in Review like any other: Apply, Reject, Undo, auto-apply,
  Verify and undoing a turn work as they do for a file. Only the cells it names change: every other cell, the
  notebook's metadata, its key order, indentation, line endings and final newline stay byte for byte as they were.
  Changing a code cell's source clears its outputs and run number, and the change says so before you apply it
  ("outputs: 3, cleared"). A change that would leave the notebook broken isn't proposed. Inserting into a notebook
  that doesn't exist proposes a new one, as Jupyter would write it. A change goes out of date when its cell changes
  (you, Jupyter or git). An applied change shows in the open notebook at once, where you were, and **Open file** on
  a change opens the notebook at its cell. Its plain edit tool refuses a notebook, and **Preview replace** (Search)
  leaves notebooks out and names them with the other files it skipped. Wherever a mode stops codepilot proposing
  changes (Ask, Plan, Bug-hunt, Review, and a mode of yours that blocks `propose_edit`), it can't change cells either.
- **You change cells.** **Edit** on a cell (or Enter on it) opens its source in the code editor, in place: ⌘S saves
  it, and Escape or **Done** goes back to the cell (asking first if there are unsaved changes). One cell is edited at
  a time. A cell's **⋯** adds a code or Markdown cell below (which opens to be written), moves it up or down, clears
  its outputs, or deletes it, with **Undo** in the notice; **Clear all outputs** is in the bar. Your changes follow
  the same rules as codepilot's: only the cell changes, and saving a code cell's source clears its outputs. If the
  file changed on disk since it was shown, saving asks first, and then writes only your cell over it. While you edit
  a cell the notebook isn't redrawn under you: it says "changed on disk". An unsaved cell is kept when you switch tabs
  and when the page reloads (the tab shows ● as for any unsaved file). A change of codepilot's waiting for another cell
  still applies after you save; one waiting for the cell you changed goes out of date, and a notice says so.
- **Run all** in the bar runs the whole notebook with your own Jupyter, in a new terminal named for it, which you can
  watch and stop with Ctrl+C: `jupyter nbconvert --to notebook --execute --inplace --allow-errors <notebook>` (set
  `CODEPILOT_NOTEBOOK_RUN_CMD` for another; see [configuration.md](configuration.md)). Every cell runs, and a cell that
  fails keeps its error. When the run has written the file, the notebook redraws with the new outputs, says how many
  cells ran and how many failed, and brings the first failed cell into view. A cell being edited is saved first (Run
  all asks) and closed. If the command's program isn't installed, Run all says what to install instead of failing in
  the terminal. An error offers **Ask codepilot**, which puts the cell's reference and a question in the message box.
  There's no live kernel: one cell can't be run on its own, and nothing is kept between runs. codepilot is told the
  same command, so it can run a notebook through its command tool, which asks you first as for any command.
- **Changes to a notebook are shown by cell**, in Review, in a change's card in the chat and in the Changes view: each
  changed cell under a heading with its number and type (`cell 4 · code`), its source lines added and removed. A cell
  added, deleted or moved is shown as that. Outputs are never shown in a diff: a changed output is one line
  ("outputs: 3, cleared", "outputs changed").
- **By keyboard** the cells are one Tab stop: Up and Down move between them (Home, End), Shift extends the cells
  picked, and Tab goes into the current cell's buttons. A click picks a cell (Shift-click, several). After a reload
  the tab comes back at the cell it was on.

### Tabs come back

A reload, `make restart` or closing the window doesn't cost you your place. When the page loads, or you open a session
on a folder, that folder's tabs come back in their order with the same one active: files, images, binary files,
traces, specs, the working-tree diff, and **Review changes** when that session has changes to review. Each file is
where you left it: its top line, Preview or Source (and a Preview's scroll), its selected lines, and the editor if you
were editing. The Explorer opens the same folders. A file that's gone from disk is left out, unless you had unsaved
edits in it.

**Unsaved edits come back too**, in the editor and marked ●. If the file changed on disk since, your edit is kept,
you're told once, and Save asks before overwriting, as it does while a file is open. If the file was deleted, the tab
comes back with your edit, says the file is gone, and Save writes it again. The page asks "Leave site?" only when an
edit couldn't be kept: over a million characters, or the browser's storage full or blocked.

Tabs are kept per folder, not per session: sessions on the same folder share one set, and switching to a session on
another folder swaps them for that folder's, which come back when you return. A closed tab, or a saved or discarded
edit, is forgotten. They're stored in this browser (the app window has its own profile); a folder not opened for 30
days is forgotten, and so are all but the 20 most recent. **One limit:** two windows open on the same folder each
write that folder's tabs whole, so the last one to change wins, and unsaved edits typed in one can be replaced by the
other's when it next loads.

## Talking to it

Write as you would to a colleague. Be specific about the goal and what "done" looks like.

**Point at code:**
- Type `@` and pick a file from the autocomplete: `@src/billing/invoice.py`
- Reference lines: `@src/billing/invoice.py:40-80`
- Drag a file or folder from the Explorer into the message box.
- In an open file, select the lines you mean: drag over the code (or double-click a word, triple-click a line), or
  click a line number and shift-click another for a range. The toolbar shows them ("L 5–10"); **Add lines** or ⌘L
  puts the reference in the message box (`@src/app.py:5-10`). Copy still copies the text you selected. Lines you
  dragged over clear with a click in the code or Esc; lines chosen from the numbers stay until you click their number
  again, and both come back with the tab after a reload.
- Right-click any file for **Add to chat**, **Copy relative/absolute path** and **Copy @reference**.

Referenced files (or line ranges) are attached to your message automatically, so the assistant doesn't
have to go looking. Paths in its answers (`src/app.py:42`) are links that open the file at that line.

**Copy a reply:** hover over a reply (or Tab to it) and press the copy button at its end. You get the reply's
Markdown as codepilot wrote it, code fences and all, ready for a PR description or another prompt; the same
after a reload. A reply you stopped keeps its `_(stopped)_` at the end. One reply is one block of the
assistant's words: in a turn with steps, each block between steps is its own reply with its own Copy. A
code block names its language at its top right, as the reply wrote it (`py` stays `py`), beside its own Copy,
which copies only the code.

**Commands:** type `/` for a menu of commands and skills. Commands act in the app straight away, with no
model call:

| Command | What it does |
|---|---|
| `/help` | List commands and skills |
| `/new` | New session on this folder |
| `/plan`, `/build`, `/debug`, `/review`, `/ask`, `/bughunt`, `/spec` (and custom modes) | Switch mode; text after it is sent, e.g. `/debug the total is wrong` |
| `/mode <mode>` | Switch mode by name |
| `/model auto` · `fast` · `main` · `hard` · `<name>` | Switch the model for this session, e.g. `/model opus` |
| `/spec [quick] <what to build>` | Start a spec from a description; `quick` plans it in one reviewed pass |
| `/init [foundation]` | Draft a short `conventions.md` of what the code doesn't say; `foundation` drafts Kiro's `product.md`, `tech.md` and `structure.md` instead |
| `/compact [focus]` | Summarise the conversation to free context |
| `/retry` · `/undo` | Send your last message again · undo the last applied change |
| `/remember <text>` | Add a memory: the Memory view's form, filled in, to choose its kind and where |
| `/reflect` | Ask codepilot to look back over this session and keep at most five memories |
| `/tidy` | Ask codepilot to propose merges, rewrites and removals of the memories, for you to accept one by one |
| `/export` | Download the conversation as Markdown |
| `/terminal` · `/usage` · `/steering` | New terminal · context and tokens · steering docs |
| `/report` (or `/bug`) · `/restart` | Report a problem · restart the server |

Commands with no arguments run as soon as you pick them from the menu. A message that only starts with a
path (`/Users/me/app.py fails`) is sent as normal.

**Use a skill:** pick one from the same `/` menu, for example `/diagnose-bug the checkout total is wrong`.
See [skills-and-modes.md](skills-and-modes.md).

**Paste** with ⌘V, or with Ctrl+V on a Mac too, in the message box and every other text box (not the
terminal, where Ctrl+V belongs to the shell). For Ctrl+V the browser asks once to allow clipboard access;
if it was blocked, codepilot says how to allow it.

**Images:** paste a screenshot (⌘V, or Ctrl+V on a Mac too), drop image files on the message box, or click
the 🖼 button. Thumbnails appear above the box; ✕ removes one. Images are shrunk in the browser before
sending, and an image alone (no text) is fine. codepilot also attaches images you point at:
- an image link (`https://…/screen.png`);
- a local path, spaces and all: paste a macOS screenshot's path as it is
  (`~/Desktop/Screenshot 2026-10-25 at 3.14.15 PM.png`), quoted, or with `\ ` escapes;
- a workspace image, with or without `@` (`@"shots/login page.png"`, `docs/diagram.png`).

The assistant can also open images itself with `view_image`: one in the workspace (a screenshot a test
wrote, say), a URL, or a file elsewhere such as your Desktop, which asks you first. PNG, JPEG, GIF, WebP,
and HEIC on a Mac. Images too big to send (Retina screenshots often are) are shrunk automatically on a Mac;
elsewhere, paste them instead, since the browser shrinks what you paste. The model must support images
(Claude and GPT-4o-class models do; most small local models don't). To check that yours does, run
`uv run codepilot smoke --tier hard` (or `main`, `fast`).

**Earlier prompts:** press **↑** in the message box to bring back what you sent before, like a shell's
history: this session's prompts first, then ones from other sessions. **↓** goes forward, and past the
newest brings back what you were typing. In multi-line text, ↑ and ↓ move between lines first and recall
history only from the first or last line.

**Long pastes** (a trace, a log, a big JSON) are sent in full, but the chat shows only their first lines
with **Show all (N lines · size)** and **Copy**, so scrolling back through the conversation stays easy.

**While it works:** keep typing, and choose what your message does:

- **Queue** (Enter, or the **Queue** button): it waits, then runs as its own message once the current
  work finishes. Queue several and they run one after another.
- **Steer** (⌘Enter, Ctrl+Enter on Windows and Linux, or the **Steer** button): codepilot reads it at its
  next step, between tool calls, and carries on with it in mind ("use the v2 API instead", "keep it short").

A waiting message shows as *Steering* or *Queued*; **Run after instead** / **Steer now instead** switches
it, and **Edit** or **Remove** work until codepilot picks it up. **Stop** puts waiting messages back in
the box. A turn keeps running if you reload or close the page: open the session again and it picks up
where it is, with Stop, Steer and Queue working as before. If codepilot is waiting for you to approve a
command, writing a message instead declines the command, and your message goes to codepilot with that
decision, with everything you attached to it (images, `@files`, a skill, steering).

**Edit or retry:** hover over one of your messages for ✎ **Edit** and ↻ **Retry**. Both rewind the
conversation to that message: everything after it is removed, then the (edited) message is sent again. A
message that was queued and read in the middle of a turn is part of that turn, so it has no Edit or Retry
of its own: edit the message that started the turn instead. Messages summarised by compaction can't be edited.
An error in the chat has a **Retry** button too.

**Undo a turn's file changes.** If changes were applied from that message onwards, Edit and Retry list them and
offer **Also undo these file changes** (ticked). Untick it to rewind the conversation only. To undo the changes but
keep the conversation, hover over the message and click ↶ **Undo file changes from here**; codepilot is told what
you undid with your next message. Either way, a change is undone only if its file still holds exactly what
codepilot wrote. One you've edited since is listed as "left as is", and so are older changes to that file. Only
changes codepilot applied are covered: what commands, the terminal or other editors changed isn't undone.

**Notifications:** if you switch to another tab or app, codepilot shows a desktop notification when it
finishes or needs your approval (your browser asks permission the first time).

**Stop:** the stop button (or ⌘., Ctrl+. on Windows and Linux) halts a running turn at the next safe point.
In a narrow chat, Steer, Queue and Stop move to a line of their own under the switches rather than off the edge.

**What it did, step by step.** Each thing codepilot does is one row in plain words: "Read agent/core.py",
"Searched for `get_price`", "Ran the tests", "Wrote design.md" (spec steps have the Specs icon). Click a row for the
tool's name, its arguments and its output. Reads in a row fold into one line that says what they did ("Read 3 files,
searched twice"), which opens to the steps; an error never folds away. A change codepilot proposes is one row, with the
file, its +/− counts, **Apply** and **Reject**. A reopened session shows the same rows as it did live.

**The plan.** For multi-step work codepilot keeps a checklist. It shows in the **Progress** view of the sidebar, so it
doesn't scroll away while you keep talking: when a plan starts, the sidebar switches to Progress (once; if you go back to
the Explorer, it stays there). The card lists its steps: ○ to do, a spinner for the step in progress (only while
codepilot works), ✓ done. The work codepilot does goes under the step it was doing then; click a step to see it ("Read 3
files", "Ran the tests", the changes it proposed, with Apply and Reject). Work done after the plan was made but before
any step started is under **Before the plan**. codepilot's replies stay in the chat, and where the plan started the
chat has one line ("Plan · 1 of 2 done", later how it ended) with **View progress**. Progress lists the session's
plans and spec runs, newest first.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/plan-card-dark.webp">
  <img alt="A plan in the Progress view: 1 of 2 steps done, with a search filed under the finished step and a read and a proposed change under the step in progress" src="assets/plan-card-light.webp" width="400">
</picture>

While the plan is live, one line is pinned above the message box with its progress ("Plan · 2 of 5 done"); click it to
open Progress at the card, opened at the step in progress. It says what's really happening:
- while codepilot works, it says **working…**;
- while a command waits for you, it says **Waiting for your approval**;
- if a turn ends with steps left, it says **Paused at step 3 of 5**, with **Continue** (asks codepilot to carry on from
  that step) and **Dismiss** (puts the plan away; codepilot is told not to carry on with it).

A plan never just disappears: when every step is done its card says **✓ Plan complete**; when codepilot starts a
different plan, clears it, or you dismiss it, the card says **Plan replaced**, **Plan cleared** or **Plan dismissed**,
with the steps that weren't done still listed. A finished card folds to one line; click it to open it again.

After a reload, or after you edit an earlier message, the plan is the one from that point in the conversation.

## Modes

Pick a mode in the chat header. Each is a focused agent with its own instructions, tools and skills.

| Mode | Use it for | What it won't do |
|---|---|---|
| **Ask** | Questions, explanations, "how does X work?" | Run anything or propose edits |
| **Plan** | Larger changes: investigate, then agree a plan | Edit or run commands |
| **Build** (default) | Implementing changes end to end, verified by tests and checks | |
| **Debug** | A specific bug: reproduce, find the root cause, fix, add a regression test | |
| **Bug-hunt** | Searching for real bugs, each confirmed with evidence | Edit (switch to Debug to fix) |
| **Spec** | Bigger features and tricky bugs: requirements, design and tasks, each reviewed, then task by task ([specs.md](specs.md)) | Edit code before the task list is approved |
| **Review** | Reviewing changes or code against the intent and the repo's standards | Edit, unless asked |

You can switch mode mid-conversation, and you can add your own modes
([skills-and-modes.md](skills-and-modes.md#modes)).

## Changes: proposals, Apply, Undo

codepilot never writes to your files without you. Proposed changes collect in the **review bar** pinned
above the message box ("2 changes · +12 −3"), so they don't get lost as the chat scrolls. Each
one is also a single line in the chat; click it to see its diff.

- **Review** opens the **Review** tab: changed files on the left, the full diff on the right. Press
  <kbd>j</kbd>/<kbd>k</kbd> to move, <kbd>a</kbd> to apply and <kbd>r</kbd> to reject; after each decision
  it jumps to the next waiting change. To ask for something different, type it under the diff ("keep the
  old name as an alias"); that sends "About change #3 to …" to the chat.
- **Apply all** / **Reject all** in the bar decide everything at once.
- **It carries on by itself:** when you've decided every change it was waiting on and applied at least
  one, codepilot continues ("Continuing after your review"). It verifies what was applied, usually by
  running the relevant tests, and finishes the task. If you rejected everything, it waits for you.
- **Apply** writes it. codepilot then checks the file's syntax (and runs ruff on Python files, if
  installed) and tells the assistant what it found.
- **Reject** discards it. The assistant is told on your next message.
- **Undo** (on applied changes) restores the file exactly, as long as it hasn't changed since.
- Changes, Undo and the editor's **Save** keep a file's line endings: a Windows-style (`\r\n`) file stays that way, so
  git shows only the lines that changed. To undo every
  change from one message onwards at once, use ↶ on that message (see [Talking to it](#talking-to-it)).

Changes only wait while they can still be applied. One that can't be applied any more stops waiting, and
the assistant is told:
- **outdated:** its file changed, for example you applied a newer version or edited the file yourself;
- **superseded:** the assistant proposed a new version of the same lines;
- **discarded:** you edited or retried an earlier message, so the turn that proposed it is gone.

After a restart, every change appears where it was proposed, with its current status. Only changes still
waiting show in the review bar.

**Verify before you apply.** Changes waiting for review aren't on disk, so a test run in the workspace would test
the old code. **Verify** in the review bar copies the workspace (instantly on APFS, as copy-on-write), applies the
waiting changes to the copy, and runs your test command and analysers there. The result shows under the changes:
- **✓ verified** · tests pass · ruff clean;
- **✗ 2 newly failing**, with **Details** (commands, exit codes, output) and **Ask codepilot to fix**;
- **✓ no new failures** when something also fails without the changes;
- **⚠ inconclusive** when tests fail both with and without the changes and the output doesn't show which failures
  are new.

Nothing is applied and your folder isn't touched. When the changes waiting for review change, the result is marked
"changed since" until you verify again. With **auto-run tests** ticked, codepilot verifies by itself when a turn ends
with changes waiting, and the assistant can verify its own changes with the `verify_changes` tool before handing
them to you. It is told the result. A virtualenv in the folder is copied too and pointed at the copy, so the tests
import the changed code. If that couldn't be done, the result says so instead of passing. Set `CODEPILOT_VERIFY=0`
to turn it off.

Prefer speed? `CODEPILOT_AUTO_APPLY=1` writes changes immediately; every one can still be undone.

codepilot **never commits, pushes or changes branches on its own**. Its git tool only reads. When you ask for a
commit, branch, merge or push, it runs the git command with `run_command`, so you approve each one. Before it does,
the turn context tells it whether the branch is behind its upstream, and whether a merge or rebase is half done with
conflicted files. Commands run without a terminal: an editor or password prompt fails at once instead of hanging.

### Committing and discarding

The **Changes** view lists each repository's changed files under its own heading (the main folder, then each added
folder that is a repository's root), with the same letters as the Explorer and the words in a tooltip. Deleted files
are listed too (**D**). Click a file to open it; click a deleted one to see what was deleted, in the working-tree diff
(against the last commit, staged or not). Each file of a new folder is listed on its own. A very large untracked
folder (an un-ignored `node_modules`) shows its first 2,000 files and says how many there are; that folder usually
belongs in `.gitignore`.

**Commit.** Every file has a tick box, ticked by default, and the list says how many are ticked ("3 of 4"); the box
beside the count ticks or unticks them all. Write a message under the list and press **Commit** (or
<kbd>⌘</kbd><kbd>Enter</kbd> in the message box). It commits the ticked files as they are on disk, new and deleted ones
included, on the current branch, with your message exactly as you typed it and your own git identity. Anything you
staged in the terminal and didn't tick stays staged. Your hooks run. A toast shows the short hash and the subject.
- Commit can't be pressed with no message, nothing ticked, or while codepilot is working in that folder (in any
  session on it, including a turn waiting for your approval). The line under the button says which.
- If git refuses (a failing hook, no identity set, a merge in progress with only some files ticked), git's own words
  appear under the box, your message is kept, and the files and what's staged are exactly as they were. With every
  file ticked, a commit concludes a merge.
- <kbd>⌘</kbd><kbd>Enter</kbd> in the message box only ever commits; it never approves a command that's waiting.
- There is no staging area here, and no amend, push, pull, branches or stash: use the terminal for those.

**Discard.** Each file has a Discard button (shown on hover or focus). It asks first, naming the file and what is lost:
a file the last commit has goes back to it, staged changes included; a new file moves to codepilot's trash. If the file
is open with unsaved edits, those are lost too, and it says so. What you had is kept in `~/.codepilot/trash`, and
**Undo** in the notification puts it back, unless the file has changed since (then it says so and leaves the newer
file alone). Undo puts back the files, not what was staged: a staged file comes back unstaged. Afterwards an open tab
shows the file as it now is, or closes if the file is gone.

## Approvals: commands, tests, checks

| Action | Default |
|---|---|
| Reading files, searching, read-only git, traces | Runs freely |
| `run_tests` (the workspace's test command) | Asks. The "auto-run tests" box (or `CODEPILOT_AUTO_APPROVE_TESTS=1`) skips the prompt |
| `run_checks` (linters, type checkers, scanners) | Asks, with the same auto-run switch |
| `run_command` (any shell command) | Always asks, and shows the exact command |
| GitHub reads | Run freely |
| GitHub writes (comment, create, merge or close a PR, create an issue, re-run CI) | Always ask |
| Opening a different folder | Asks |

Approvals appear in the same **review bar** above the message box, with the exact command: **Run**
(or <kbd>⌘</kbd><kbd>⏎</kbd> from anywhere) or **Deny**. The chat keeps a one-line record ("Approved: …").
A pending approval is still there after a page reload. While it waits, its step reads "Wants to run …" (or "Wants to
run the tests", "Wants to open …"); once approved it reads "Ran …" like any step, and once denied "Didn't run …", with a
neutral mark rather than an error's.

**Always allow … in this session** (under the command) skips asking for commands that start the same way,
such as `pytest`, `npm test` or `make eval-bedrock`, until the session ends. For an interpreter it keeps the script:
approving `python scripts/check.py` allows that script (with any arguments), not every `python …`, and `python -m pytest`
allows that module. Inline code (`python -c`, `node -e`, `bash -c`) is never always allowed. It's never offered for commands
that chain or redirect (`;`, `&&`, `|`, `$( )`, `>`), and those always ask even when they start with an
allowed prefix. It's also never offered for `rm`, `sudo`, `git`, `curl` and similar, or for anything destructive
(`terraform destroy`, `kubectl delete`, ...), which also gets a red warning. **Memory → Always allowed in this
session** lists the rules; remove any of them there.

After a session reads content from outside your machine (a web page, a GitHub issue, a log), the chat header shows
**external content**. Until you **Clear…** it or start a new session, saved rules are paused and anything that could
send data out asks, including `web_search` and `library_docs`. The approval says why. Tests and analysers still auto-run.
Why: [security.md](security.md#prompt-injection).

Commands run on your machine, in the workspace folder, as you. Read them before approving. The assistant
also has a scratch folder (`~/.codepilot/scratch/<session>/`) for throwaway reproduction scripts, so it can
prove a bug without touching your code.

## Common workflows

**Review my changes.** "Review my uncommitted changes" or "review this branch against main". Use **Review**
mode for a pure review.

**Fix a failing test.** In **Debug** mode: "tests/test_cart.py::test_totals fails, fix it." It runs the
test (approve it), reads the code, reproduces the failure, proposes a fix plus a regression test, and
re-runs after you apply.

**Investigate a bug report.** Paste the report or the stack trace into **Debug** mode. It builds a
reproduction first (a test or scratch script), then fixes the root cause.

**Find bugs proactively.** **Bug-hunt** mode: "hunt for bugs in src/payments". It runs the analysers, explores
risky areas in parallel, and reports only bugs it could demonstrate.

**Build a feature.** Start in **Plan**: "add CSV export to the reports page". Agree the plan, switch to
**Build**, and it implements step by step with tests.

**Understand a codebase.** **Ask** mode: "map this codebase: entry points, main components, data flow".

**Security pass.** `/security-review src/api`.

## Traces and logs

The **Traces** view (the pulse icon) appears only when the open folder has trace or log files. It lists
JSON/JSONL trace and log files from folders named `traces/`, `logs/`, `eval_results/` or `results/` (add
more with `CODEPILOT_TRACE_DIRS`). Opening
one shows:

- record, span and error counts, total duration, and trace/session ids
- a **timeline** of spans, with failures in red (hover a bar for its attributes)
- the raw JSON as a collapsible tree

**Ask codepilot about this trace** starts an analysis: what happened, which step failed, and the code
responsible. This works with OpenTelemetry-style spans (AgentCore, Strands, LangGraph and others) and with
most structured JSON logs. With `CODEPILOT_LOG_GROUPS` set, it can also search CloudWatch Logs (read-only).

If your project has an end-to-end or eval command that writes results or traces, set `CODEPILOT_EVAL_CMD`.
It's pre-filled in **Output**, and the assistant can run it (with approval) to regenerate traces after a fix.

## GitHub

With `gh` logged in (status bar shows `github: <you>`), ask things like:
- "Summarise PR 42 and its review comments; which comments are still unaddressed?"
- "CI failed on my branch; read the failed job logs and fix the cause."
- "Find other repos in our org that call `get_price(`."
- "Draft a reply to the reviewer on PR 42" (posting it needs your approval).

## Memory

A session isn't a series of one-off prompts. It remembers in four layers:

1. **The conversation.** Every step includes the session's history: messages, tool calls and results. It's
   stored locally (`~/.codepilot/codepilot.db`) and survives restarts. Prompt caching keeps resending it
   cheap.
2. **Automatic context management.** Before **every** model call, including in the middle of a long task,
   codepilot estimates the request's size in tokens (calibrated from the provider's real counts) against the
   model's budget, which is its context window minus room for the reply:
   - **At 60%** (`CODEPILOT_PRUNE_AT`), bulky old tool outputs (file reads, test logs) outside the most recent
     context are replaced by one-line notes. The assistant can re-run a tool if it needs the output again.
   - **At 80%** (`CODEPILOT_COMPACT_AT`), earlier turns are rewritten into one structured summary (goal,
     decisions, work done, current state, next steps). Your latest turns stay word for word, and the plan,
     proposals, files touched, commands run, key identifiers, errors and the latest test results are carried
     over exactly. So are your own messages: your first message (the original task), your latest ten, and
     any that state a constraint ("never…", "don't…", "must…"), within about 1.5k tokens.
   - **If a provider still rejects a request as too long,** codepilot compacts harder and retries once.
   - **By hand:** type `/compact` (optionally with a focus, e.g. `/compact the API changes`) or click the
     context meter. **Memory → Continue in new session** starts a fresh session seeded with the summary.

   The status bar shows `context 42% · 78k/184k`. Hover for details; click to compact now.
3. **Recall.** Compaction never deletes anything: the original messages are archived in the database.
   When the assistant needs an exact detail the summary lacks (your exact words, a value, an error, a tool
   result), it searches them with the `recall` tool (BM25 keyword search, exact text back). With scope
   `workspace` it also searches earlier sessions on the same folder, e.g. "what did we decide about rounding
   last week?".
4. **Memories.** What codepilot learns about you and the project, kept across sessions as one Markdown file each
   in `~/.codepilot/memory/` (never in the repo). Each has a kind:
   - **About you**: how you work and like to be worked with.
   - **Correction**: something you told codepilot to do or stop doing, with why and how to apply it.
   - **Project fact**: how this project is built, run or tested, and where things are.
   - **Lesson**: what a bug or a failure taught, with why and how to avoid it.
   - **Pointer**: where to find something outside the code (a dashboard, a document, a ticket system).

   and a scope: **everywhere** (`global/`, given to every session in every folder: memories about you, and
   corrections and lessons about how you work or about a tool or language in general) or **this project**
   (`folders/<folder>-<hash>/`, given only to sessions on that folder: project facts and pointers, and corrections
   and lessons about this code). A session with added folders has one project: its main folder's. Where a project
   memory and a global one disagree (the same name, or the project's says it `overrides` the global one), the
   project's holds in that folder.

   codepilot saves a correction or a memory about you **at once** when you correct how it works or state a lasting
   preference, and a fact, lesson or pointer when it will matter later. You can also ask ("remember that the e2e
   tests need `make e2e-setup` once", "forget that", "that's wrong, it's…"). It updates a memory that says nearly the
   same thing instead of adding another, asks you when a new one contradicts one it has, and never saves secrets or
   email addresses (they're refused, saying what matched), an instruction for the task at hand, or what a steering doc
   says. What the code or git already records it saves only when you stated it or it took more than one try to find.
   When your message reads like a lasting correction ("always", "never", "don't", "stop", "from now on", "in this
   repo", and not a question), that turn's context reminds codepilot to save it now if it holds beyond the task; when
   it states a fact ("for context", "FYI", "heads up", "note that"), to keep it if it will matter in a later session. Every change and removal keeps the version before it in
   `.history/`, so Undo restores it exactly.

   At the start of a session codepilot is given memories about you and corrections in full, and a one-line index of
   the rest, most recently used first, within about 3,000 tokens; it reads one in full (`read_memory`) before acting
   on it. A memory naming a path in backticks that no longer exists is marked "may be out of date". What it is given
   stays the same for the session (so prompt caching stays warm); a memory saved, changed or forgotten meanwhile, by
   you, another session or an edit to its file, is told to codepilot at your next message. Every mode has all three
   memory tools (they never touch your code), and the `explore` sub-agent can read memories but not change them.

   The first time a folder is opened after the upgrade, its old notes file (`~/.codepilot/notes/<folder>-<hash>.md`)
   becomes project facts, one per line, and the file is kept as `<folder>-<hash>.imported.md`. A line holding a
   secret stays in that file and isn't imported.

   **In the chat**, each memory codepilot saves, updates or forgets gets one line in place of its step, for example
   "Remembered (correction, everywhere): Diagnose before building", with **Show** (the memory in a tab), **Edit** (in
   the editor; saving keeps the version before), **Move to this project** or **Move to everywhere** (not for a memory
   about you, a project fact or a pointer, which each have one place), and **Forget**; an update or a removal offers
   **Undo**, which puts the file back exactly, once. A memory codepilot reads in full shows as a chip, `memory: name`.
   After a reload each line comes back as things are now: undone, or no longer kept if it was forgotten or moved since.

   **How memories are kept** is a switch in the Memory view: **On** (the default) keeps each at once and shows it;
   **Ask first** shows each as "Wants to remember (…): …" with **Keep** and **Discard**, and saves nothing until you
   keep it; **Off** gives codepilot no memories at its next session and switches the three tools off at once. It is
   saved in `~/.codepilot/memory/settings.json`.

   **The Memories section** of the Memory view lists **Everywhere**, then **This project** (the session's main
   folder), each by kind with counts, with a search box. A row opens to the whole memory, its dates, the paths it
   names that no longer exist, and **Edit**, **Move**, **Promote** and **Forget** (Forget offers Undo). One not read
   for 90 days is marked "unused for 90 days" (a memory given in full at the start of a session counts as read then);
   nothing is removed for it. Memories waiting for Keep
   or Discard are listed first; a file that can't be used (no front matter, a bad kind, a secret) is listed with the
   reason, and never given to codepilot. When there are more than fit in what codepilot is given at the start, the
   section says how many were left out. **Add memory** is a form (kind, where, description, name, the memory, and why
   and how for a correction or a lesson); `/remember <text>` opens it filled in.

   **Learning at the moments that teach.** After a moment that usually teaches something, the result of the step
   that marked it ends with one sentence asking codepilot to consider saving a lesson or a fact ("otherwise carry
   on"); after something works that had failed, a sentence before the result asks it to save what it learned about
   this project on the way (how its code, a library or a tool behaves, the cause, the fix) as a lesson, unless it is
   general knowledge: a spec task marked done (the last one ends a spec run), tests passing after they failed in the same turn, a
   command working after the same program failed in the same turn, and Verify passing after it failed in the
   session. At most once a turn, never with memory Off, and it costs no extra model call. **Reflect on this session**
   in the Memory view, or `/reflect`, asks codepilot to look back over the whole session and keep at most five. When a
   session is compacted, or continued in a new session, the summary also suggests up to three memories: they wait in
   the chat (and in the Memory view) for **Keep** or **Discard** whatever the setting, since they were picked without
   you there, and are never kept in the summary itself. The summary is told which memories are already kept, and
   doesn't suggest them again.

   **Tidy** (the Memory view's button, or `/tidy`) asks codepilot to propose merges, rewrites and removals. Its
   message lists every memory with when it was last read and what is marked: unused for 90 days, may be out of date,
   left out of what a session is given. In that turn every change it proposes waits in the chat whatever the setting:
   "Wants to update db-port (…)" with **Keep** and **Discard**, "Wants to forget (…): test-port · merged into
   db-port" with **Forget** and **Leave it**. You accept each one by one, and nothing changes until you do; an accepted
   one offers Undo. Tidy is marked due ("Tidy is due: 30 memories saved since the last tidy.") when memories are left
   out of what codepilot is given, or 30 have been saved since the last tidy; starting one counts again from 0.

   **Promote** turns a memory that has proved itself into a [steering doc](steering.md#promoting-a-memory), an `auto`
   one with the memory's description, so codepilot loads it when the task matches and it is versioned with the code.
   A project memory's doc, `.codepilot/steering/<name>.md`, is a change you review in Review like any other; when you
   apply it the memory is forgotten, and the toast offers Undo (which brings the memory back; the doc stays until you
   undo the change). A global memory's doc goes to `~/.codepilot/steering/<name>.md`: it opens as an unsaved draft in
   the editor, and saving it forgets the memory, with Undo. A doc of that name is never overwritten.

Start a fresh session when you switch to an unrelated task. It's cheaper, and focus improves.

**The Memory view** (the activity bar's Memory & context) shows all of this in sections you can fold: click a heading,
or press Enter or Space on it. At first working memory, the conversation summary, memories, the commands
always allowed in this session and token usage are open; analysers, modes, skills and the always-on steering are
folded. Each heading says how many it holds (the percentage for working memory, the rules allowed, the analysers
found, the memories, the modes and skills, the always-on steering docs). The view remembers which you keep open, in
this browser.
Paths are shown with `~` for your home folder and wrap inside the sidebar.

## Steering

Steering docs are standing instructions codepilot always follows: coding standards, how to build and test,
architecture, things it must never do. They're Markdown files in `.codepilot/steering/` (this workspace;
commit them) or `~/.codepilot/steering/` (all your workspaces), in Kiro's format.

- Open the **Steering** view (the compass in the activity bar) to see every doc and create new ones.
  **Draft conventions** has codepilot propose a short `conventions.md` from the repo, and the view shows what
  always-on docs cost per message. Kiro's foundation docs are in the **+** menu.
- A doc can be **always** on (the default), apply **only to matching files** (`fileMatch`), load when you
  write **`#name`** in chat (`manual`), or load **when relevant** (`auto`).
- Edits apply from your next message. A **steering: name** chip in the chat shows when a doc loaded.

The full guide, with examples, is in [steering.md](steering.md).

## Specs

For bigger changes, open the **Specs** view (the list icon) → **New spec**, or switch to **Spec** mode and
describe what you want. codepilot writes **requirements** (EARS acceptance criteria), then a **design**,
then **tasks**, and you approve each in the **Spec** tab before the next. Then **Run** tasks one by one or
**Run all remaining**: the run is a card in Progress (with a line in the chat), one row per task with how it ended (done, paused and why, or
failed), its test result and the work its turn did. **Check spec vs code** and **Verify with evals** keep the spec and the code in
step. For a change that needs a plan but not three reviews, **Quick spec** (or `/spec quick ...`) writes all three
documents at once for one approval. Specs live in `.codepilot/specs/` in Kiro's format; other tools' spec folders aren't
listed. Full guide: [specs.md](specs.md).

## Web tools

Three built-in tools reach outside your machine. They're plain code in codepilot, not MCP servers, and
`CODEPILOT_WEB=0` turns them all off.

| Tool | What it does | Asks you? |
|---|---|---|
| `library_docs` | Current docs and code examples for a library or SDK, from [Context7](https://context7.com) (e.g. FastAPI, React, boto3, the Bedrock AgentCore SDK). Only the library name and question are sent | No |
| `web_fetch` | Reads a web page as text, or an image by URL | Yes, per site. "Always allow" covers that exact site for the session |
| `web_search` | Web results from Brave Search | No. Only offered when `BRAVE_API_KEY` is set (Brave's free tier: 2,000 queries a month) |

`web_fetch` never pre-approves any site, refuses redirects to a different site, and never fetches
cloud-metadata addresses. A fetched URL could carry data out, so read what you approve.
`CONTEXT7_API_KEY` (free from context7.com) raises Context7's rate limit.

## Model tiers and cost

Each provider has three tiers, **fast**, **main** and **hard**, plus **auto** (the default), which picks
one for each turn. The model dropdown in the chat header lists the tiers, then **only the models your
account can call** (found automatically by asking each one for a few tokens, and cached for 12 hours):
the newest of each family first, earlier versions under **Older versions**, and each version once even
when it's reachable several ways (Messages API, `us.` and `global.` profiles). Models that aren't enabled
are hidden; hover **Refresh model list** to see how many, and `codepilot models` lists them with the
reason. Pick a tier, or pin a specific model for the session.

**Each tier uses the newest model of its family on your account.** If `.env` says Sonnet 4.5 and Sonnet 4.6
is enabled, the main tier uses Sonnet 4.6 (hover the tier to see this). Set `CODEPILOT_LATEST_MODELS=0`
to use exactly the configured IDs. If a tier's family isn't enabled at all, it shows "(fallback)" and
uses the best enabled model of the next family. The `explore` sub-agent and memory summaries always use
**fast**.

**Auto** picks the model for each message by simple rules, and a chip in the chat shows its pick and why
("auto → claude-sonnet-5-5 · routine work"):

| Situation | Model |
|---|---|
| Routine work (most messages) | the newest **Sonnet** your account can use |
| Plan, Debug and Bug-hunt modes; big or structural changes (a long message, 3+ `@files`, "refactor", "architecture", "migrate"…); you write "think hard", "ultrathink" or "use opus"; the previous turn kept failing or ran out of steps | the newest **Opus** |
| A short question in Ask mode | the newest **Haiku** |

The model stays the same for the whole turn, which keeps prompt caching effective. If test or command runs
fail twice in one turn, Auto asks Opus once for a **second opinion** (shown as a card), and the next turn
starts on Opus. A specific tier or model you pick is used as-is. To compare Auto's cost and pass rate with a
fixed tier, run the benchmark with `--tier auto` ([benchmark.md](benchmark.md)).

Token use per model shows in **Memory → Token usage** and in the status bar. Costs are per token on your
provider's bill; prompt caching cuts the cost of the repeated context a lot. To compare models on your
kind of work, use the [benchmark](benchmark.md).

**Seeing the cost in dollars.** Copy `bench/prices.example.toml` to `~/.codepilot/prices.toml` and put in your prices
(check them: they change, and Bedrock's differ by region). The status bar then shows the session's cost
(`23.7k tokens · $0.31`); hover for the cost per model and today's total across all sessions. **Memory** and each model
call in **Activity** show dollars too, and **Run all remaining** gives an estimate from the tasks already run in that
session. A model with no price shows as `$?` and isn't counted, so it never looks free. Local models show as `local`.
Deleting a chat doesn't lower today's total: you were still billed for it.

**A daily cap.** Set `CODEPILOT_DAILY_BUDGET=5` (USD). You get a notice at 80%. At the cap the turn stops before its
next model call, and your message is kept. **Continue anyway today** lifts the cap until midnight, then send a message
to carry on. Usage with no price doesn't count towards the cap, and the notice and banner name it. The cap covers every
model call: `explore`, memory summaries and second opinions too. At the cap, **Compact now** shows the same banner, and
**Continue in new session** waits, since it needs a summary.

## The terminal

Real terminals, like VS Code's: your login shell with your usual prompt, PATH, aliases and credentials.
Interactive programs, colours, `git`, `vim`, `aws sso login` and so on all work. Open as many as you
like (up to 12 running at once).

- **Open one:** the **Terminal** menu in the title bar → **New Terminal** (in the session's folder),
  **New Terminal in Folder…** or **New Terminal in Home Folder**. Or click the **Terminal** tab in the
  bottom panel, or right-click a folder or file in the Explorer → **Open in Terminal**.
- **Switch:** the dropdown at the top of the Terminal panel (`1: zsh`, `2: dev server`, …), or pick one
  from the title-bar menu. The tab shows how many are open.
- **Toolbar:** **+** new terminal, ✎ rename (or double-click the dropdown), 🗑 kill, and a menu with
  everything else, including **Kill All Terminals**.
- **They keep running.** Terminals live in the codepilot server, not the page: reload the browser, switch
  panels or sessions, and each one is still there with its scrollback and state (a dev server keeps
  serving, `export`ed variables stay set). They end when you kill them, when the shell exits, or when
  codepilot stops.
- **Exiting:** `exit` closes the terminal. If the shell exits with an error code, the terminal stays open
  so you can read why; press any key to close it, or **Restart** for a new shell in the same folder.
- **Selection → chat:** select output (a stack trace, a failing test) and paste it into the chat as a code
  block.
- When you switch folders, existing terminals stay where they are; **+** opens one in the new folder.
- Shells run as you, so anything you type runs with your permissions. The assistant can't type into it;
  its commands go through `run_command` with your approval. Turn the terminal off with
  `CODEPILOT_TERMINAL=0` (see [security.md](security.md#the-terminal)).

## Terminal mode

Not the terminal panel: this runs the whole assistant in your terminal, without the browser.

```bash
uv run codepilot chat --repo ~/code/my-service [--tier hard]
```

The same agent in the terminal. Approvals are y/N prompts; use `/apply N` and `/reject N` for proposals,
and Ctrl-D to quit. `--session <id>` resumes a session.

## Help and problem reports

The **?** in the title bar has **Report a problem…**, **Documentation** and **Restart the server**.
A report can be downloaded as a file (full diagnostics, secrets removed) or opened as a pre-filled GitHub
issue (a short summary you review before submitting). Details: [troubleshooting](troubleshooting.md#getting-more-detail).

## Keyboard shortcuts

codepilot writes shortcuts the way your system does. On macOS: ⌘ Command, ⌥ Option, ⌃ Control, ⌫ Delete. On Windows
and Linux: ⌘ is Ctrl+, ⌥ is Alt+ and ⌃ is Ctrl+ (so ⌘P is Ctrl+P, ⌥W is Alt+W), and Delete in the Explorer is the Delete
key.

| Keys | Action |
|---|---|
| ⌃` | Toggle the terminal panel (the title-bar **Terminal** menu does everything without shortcuts) |
| ⌘P | Go to a file (the recent ones first), `name:line`, `:line` or a session |
| ⇧⌘P | Commands (⌘P, then `>`) |
| ⌘B | Toggle sidebar |
| ⌘J | Toggle bottom panel |
| ⌘L | Focus chat, adding the lines selected in the open file (in Edit mode, only focus) |
| F6 / Shift+F6 | Next / previous pane: sidebar, editor, bottom panel, chat (those shown) |
| ⌘C (Explorer) | Copy the focused file's or folder's path |
| F2 / Delete or ⌘⌫ (Explorer) | Rename / delete the focused file or folder |
| Shift+F10 or the menu key (Explorer) | The focused row's menu, as a right-click opens it |
| ⌘S | Save the file you're editing |
| ⌘F / ⌃G (editor) | Find and replace in the file / go to line |
| Tab / Shift+Tab (editor) | Indent / dedent; Esc then Tab, or F6, leaves the editor |
| ⌘Z / ⇧⌘Z (editor) | Undo / redo (on Windows, redo is Ctrl+Y) |
| ⌥⌘↓ / ⌥⌘↑, ⌘D (editor) | Another cursor below / above, the next match of the selection; Alt+drag selects a column |
| ↑ / ↓ (message box) | Earlier / later prompts |
| ⌥W | Close editor tab |
| Enter / Shift+Enter | Send / new line |
| Enter / ⌘Enter (while it works) | Queue a message to run after / steer the running work |
| ⌘. (while it works) | Stop the running work |
| `@` / `/` / `#` | Reference a file / run a command or skill / attach a steering doc |
| Esc | Close popups |

Everything you can click can also be reached with Tab and used with Enter or Space: rows in the sidebar's lists, the
Review list, links in replies, and a message's Edit, Retry and Undo (shown while one has focus). Lists that are one Tab
stop move with the arrow keys:

| Where | Keys |
|---|---|
| Explorer | ↑ ↓ move, Home / End first / last, → opens a folder or goes into it, ← closes it or goes to its folder, Enter or Space opens, typing jumps to a name |
| Editor and panel tabs | ← → show the next tab, Home / End the first / last; Delete closes an editor tab (asking first if it has unsaved edits) |
| Menus | Opening one puts focus on its first item; ↑ ↓, Home / End and a letter move; Enter runs; Esc closes and returns focus |
| ⌘P | Focus stays in its box: ↑ ↓ move through the list, Enter opens or runs the one you're on, Esc closes |
| Line numbers in a file | ↑ ↓, Page Up / Down, Home / End move; Enter or Space selects the line, Shift+Enter extends the selection |
| Review | j / k or ↓ / ↑ move, a applies, r rejects: from the Review itself or with nothing focused, never while you're in the Explorer, a tab strip, a menu or a dialog |

Dialogs (prompts, confirmations, Open folder, Report a problem, Go to file or command) keep Tab inside them, close with Esc, and
give focus back to what opened them. A confirmation for something that can't be undone (Delete, Discard) starts on
**Cancel**, so Enter cancels; Tab to the red button to confirm.

With a screen reader, codepilot says when a turn starts and finishes, when a command waits for you ("Wants to run: …",
as its step reads), when a turn stops with an error, and every notification (errors at once). Replies aren't read word by
word as they stream.

## Tips for good results

- **Say what done looks like:** "fix it and make sure `pytest tests/billing` passes".
- **Give it evidence:** a stack trace, a failing test, a trace file, the exact input.
- **Use the right mode:** Plan before big changes; Debug for bugs; Review for reviews.
- **Reference files** with `@` instead of describing where things are.
- **Install the analysers** for your language. Real lint and type errors beat guesses.
- **Teach it once:** put conventions in a [steering doc](steering.md) (or ask codepilot to "add that to
  steering"); for anything else it should keep, say "remember that…" (see [Memory](#memory)).
- **Read approvals,** especially `run_command`.
