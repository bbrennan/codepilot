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
- [ ] 2. Copy a reply, and code blocks that say their language (`feature/reply-copy`)
  - Test first (Playwright): Copy by mouse and by keyboard; the clipboard's text; the language label; the names.
  - `static/replies.js` (new), `index.html`, `app.js` (`endText`, the `assistant` case, `md()`: one line each),
    `app.css`.
  - _Requirements: 2.1, 2.2, 2.3_
- [ ] 3. Memory & context in folding sections (`feature/memory-sections`)
  - Test first (Playwright): what is open at first; a fold remembered; the notes draft kept; paths with `~` that wrap.
  - `static/memoryview.js` (new: `renderMemory` and `renderUsage` moved, then the sections), `index.html`, `app.js`
    (the block removed), `app.css`; `docs/usage.md` (Memory), `docs/architecture.md` (script list).
  - _Requirements: 3.1, 3.2, 3.3_
