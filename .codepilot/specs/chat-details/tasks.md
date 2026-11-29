# Tasks

One branch and PR per task. After ui-review-fixes task 2 (`place.js`) and keyboard-access task 1.

- [x] 1. Selecting code selects its lines, and ⌘L references them (`feature/select-lines`)
  - Test first (Playwright): a drag sets the lines and keeps the selection; column 0; ⌘L with and without lines; the
    tooltip.
  - `static/linesel.js` (new), `index.html`, `app.js` (the `mod+l` branch calls `focusChat()`; the gutter's title; a
    reference's lines after its quotes), `palette.js` (the command calls `focusChat()`); `docs/usage.md` (Talking to
    it: referencing lines; Keyboard shortcuts), `docs/architecture.md` (script list).
  - _Requirements: 1.1, 1.2, 1.3_
  - _Tests: tests/e2e/test_line_select_ui.py (a drag from line 5 to 10 marks 5–10 in the bar, the gutter and the
    highlight, in place, with the page's selection kept; ending at column 0 of line 11 gives 5–10; a double-click is
    one line, a triple-click that line only; a drag upwards; drags ending over the toolbar, over the line numbers,
    below the last line and outside the window use what is inside the code; one starting outside selects nothing;
    Markdown preview and Edit mode select no lines; a click in the code and Escape clear dragged lines, not from the
    message box; lines from the numbers stay, and a Shift-click makes dragged lines theirs; dragged lines come back
    after a reload and a click still clears them; the tooltip, with the listbox still named "Line numbers"; the
    listbox's `aria-selected` and active descendant through a drag, Enter, Shift+Enter and Space; ⌘L puts the lines
    in the box once, after what is typed, a single line without a range; ⌘L with none, on the Review tab and in Edit
    mode only focuses; the palette's command does the same; the sent message attaches exactly those lines, from Add
    lines and from ⌘L, for a plain path and one with spaces (failed before: the range was inside the quotes); the
    welcome page's shortcut list); test_palette_ui.py (the command's new title, by keyLabel)_
- [x] 2. Copy a reply, and code blocks that say their language (`feature/reply-copy`)
  - Test first (Playwright): Copy by mouse and by keyboard; the clipboard's text; the language label; the names.
  - `static/replies.js` (new), `index.html`, `app.js` (`endText` and the `assistant` case call `replyDone`; `md()`
    writes the label and names the code button; `chatClick` copies code through `copyText`), `app.css`;
    `docs/usage.md` (Talking to it: Copy a reply), `docs/architecture.md` (script list).
  - _Requirements: 2.1, 2.2, 2.3_
  - _Tests: tests/e2e/test_reply_copy_ui.py (new: Copy by mouse gives the reply's Markdown with its fence, live and
    after a reload, saying "Copied reply"; hidden until hover or focus, and Shift+Tab reaches it on a reply with no
    link or code, Enter copies; no button while a reply streams, one when it ends; a stopped reply copies with
    `_(stopped)_`, the same after a reload; each reply of a turn with steps has its own Copy; the label is the fence's
    first word as written (`python`, `py`, `sh` from `sh  extra`), escaped, nothing without one; the code button
    copies only the code, says "Copied code", and goes through `copyText`'s fallback when the clipboard refuses; the
    second-opinion card's block is styled, labelled and copies; the reply's Copy is in view at the end of an 80-line
    reply and of replies with code first, alone and last, at 1024×700 with the chat at 300px, overlapping neither the
    code's Copy, the label, the code nor the words, and the label never covers code; replies stay in the chat during
    a plan, and Copy works wherever a reply is drawn; both names, "Copy reply" and "Copy code")_
- [x] 3. Memory & context in folding sections (`feature/memory-sections`)
  - Test first (Playwright): what is open at first; a fold remembered; the notes draft kept; paths with `~` that wrap.
  - `static/memoryview.js` (new: `renderMemory` and `renderUsage` moved, then the sections), `index.html`, `app.js`
    (the block removed; `init()` waits for every script; Memory redrawn when steering loads), `cost.js` (a price
    hint's path wraps), `app.css`; `docs/usage.md` (Memory), `docs/architecture.md` (script list).
  - _Requirements: 3.1, 3.2, 3.3_
  - _Tests: tests/e2e/test_memory_view_ui.py (new: "How memory works" still first and folded; the nine sections in
    order, working memory, summary, notes, allow list and usage open and the rest folded, with nothing stored; counts
    for working memory (a percentage), rules, analysers, modes and skills as the folder reports them, and the always-on
    steering docs as the Steering view lists them; a fold and an opened section remembered after a reload; folding
    by Enter and Space; a stored value that isn't a list of sections, or names one that no longer exists, gives the
    first-use state, and `[]` folds all; an allow rule removed, a taint and a usage event keep the folds, the first
    heading in view where it was on screen and the focus on its heading, and store nothing of their own; a fold made
    just before a redraw is kept (failed without taking it from the old element); the notes draft survives a fold and
    a redraw; start-up with Memory remembered and `memoryview.js` or `tabstate.js` held back draws Memory and the
    status bar's tokens with no error (both failed before: "renderMemory is not defined", "pruneTabRecords is not
    defined"); every section at a 180 and 200px sidebar, all open, with an unpriced model's path, a long steering
    line and the folded "paused while…" heading, nothing past the edge or cut off); test_keyboard_access_ui.py (the
    audit visits Memory folded and open). 3.3's notes path was already met: test_copy_ui.py
    (test_the_memory_view_is_compact_and_nothing_is_cut_off, test_a_long_notes_path_wraps_inside_the_sidebar)._
