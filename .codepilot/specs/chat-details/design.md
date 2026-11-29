# Design

Three small scripts, each loaded after `app.js`; `app.js` gets one call or one attribute per feature.

## 1. `static/linesel.js` (new): a selection is a line range

- `mouseup` on the **document** (a drag that starts in `#codeWrap` can end over the toolbar, the line numbers, below
  the last line or outside the window), after a `mousedown` in `#codeWrap`. The page's selection is clipped to the
  code's `<code>` element, and each end's line is **counted**: the line breaks in the code's text before it, plus one.
  Not measured: a collapsed range at the start of a line can report an empty rectangle, and pixels change with zoom
  and fonts. A selection ending at column 0 of a line doesn't include that line, so a triple-click is its own line
  only. Read on the next task after the mouse-up: a click on selected text lets go of it only after the event.
- Set `tab.sel = { a, b, drag: true }` and update the toolbar and gutter **in place** (toggle `.sel` on the gutter's
  rows and their `aria-selected` where `a11y.js` wrote one, move the `.line-hl` block, rewrite the count and the Add
  button's text, save the tabs): a re-render would drop the browser's selection, and with it ⌘C. The gutter stays the
  listbox `a11y.js` made it (its name, its active descendant, Enter, Space and Shift).
- **Clearing.** `tabstate.js` saves `sel` with the tab, so a stray double-click would otherwise leave a line marked
  for good. Lines from a drag (`drag: true`) clear with a plain click in the code or Escape (when focus is on the
  page or in the editor pane, not in the message box or a dialog). Lines chosen from the line numbers have no mark and
  clear as before, from the numbers; Shift-click on a number extends dragged lines into lines from the numbers.
- ⌘L: one function, `focusChat()` in `linesel.js`, called by the `mod+l` branch of `app.js`'s `keydown` handler and
  by the palette's "Focus chat, adding selected lines" command (`palette.js`). It inserts the reference when the
  active tab is a **file** in its read view with `tab.sel` (the Review tab's `sel` is a change's id) and the box
  doesn't already hold that reference, so pressing it twice adds it once; then it focuses the box as now.
- **A reference's lines go after its quotes.** `refText(path, lines)` and `insertRef(path, lines)` take the range
  apart from the path: Add lines used to write `@"with spaces.py:5-10"`, and `@"plain.py:5-10"` for any path, which
  `mentions.py` reads as a file of that name, so the lines were never attached.
- `renderFileTab` writes `title="Click to reference this line in chat; Shift-click for a range"` on `#gutter` (one
  attribute). It is the listbox's description; its name stays "Line numbers" (`aria-label`). The welcome text ("or
  select lines in a file") is now true and stays; the welcome page's shortcut list, the palette's title and
  `docs/usage.md` say what ⌘L does.
- Edit mode is untouched: the editor's selection is for editing, and ⌘L there only focuses the box.

## 2. `static/replies.js` (new): copy a reply, name a code block

- The source: `app.js` keeps a reply's Markdown on its element. Two one-line changes: in `endText()`
  `if (curText) curText._src = curBuf;` and in the `assistant` case of `render()` `el._src = ev.text`.
- `replies.js` adds, on `mouseover` or `focusin` of a `.msg.assistant` that has none, a `.msg-actions` strip with one
  button (`aria-label="Copy reply"`, `title="Copy reply"`), using the user message's strip styles; `.msg.assistant`
  gets `position: relative`. The click calls `copyText(el._src, "reply")`. A reply still streaming has no `_src` yet
  and so no button.
- `md()` (app.js:1224) writes the fence's language on the block: `<pre data-lang="${esc(lang)}">`, and the existing
  copy button gets `aria-label="Copy code"`. CSS shows it: `pre[data-lang]:not([data-lang=""])::before { content:
  attr(data-lang); … }` at the top right, left of Copy, in `--faint` at `--fs-xs`. No script needed for the label.

## 3. `static/memoryview.js` (new): Memory in folding sections

`renderMemory` and `renderUsage` (app.js:1080–1132) move here unchanged in the first commit. Then each section becomes
`<details class="mem-sec" data-sec="notes">` with its heading as the `<summary>`:

| Section | Key | Open at first | Count in the heading |
|---|---|---|---|
| Working memory | `memory` | yes | the percentage |
| Conversation summary | `summary` | yes | none |
| Workspace notes | `notes` | yes | none |
| Always allowed in this session | `allow` | yes | rules |
| Token usage | `usage` | yes | none |
| Analysers | `checks` | no | detected |
| Modes | `modes` | no | modes |
| Skills | `skills` | no | skills |
| Steering (always on) | `steering` | no | docs |

Open and closed states are in `localStorage["cp-memory-open"]` (a list of keys), written on each `toggle` event. The
"How memory works" disclosure that exists today stays first. An unsaved draft in the notes box survives a fold and a
re-render (`state.notesDraft`, already there). Paths go through `tilde()` and their elements get
`overflow-wrap: anywhere` (the notes path, the prices hint).

## Decisions

- **Selection sets the same state the gutter does.** One notion of "selected lines"; Add lines, Copy path and ⌘L all
  read it.
- **⌘L does both jobs.** Cursor and VS Code use it for "add selection to chat"; with nothing selected it is today's
  "focus chat", so nothing is taken away.
- **Copy gives Markdown, not rendered text.** It is what you paste into a PR description or another prompt.
- **Folding, not new views.** Moving skills or modes elsewhere is a navigation change to make after using this.

## Tests

- `tests/e2e/test_line_select_ui.py` (new, on a 40-line file the test writes): drag from line 5 to line 10: the bar
  reads "L 5–10" and "Add lines", the gutter rows are marked, and the page's selection is still there; a drag ending
  at column 0 of line 11 gives 5–10; a double-click, a triple-click and a drag upwards; drags ending over the
  toolbar, the line numbers, below the last line and outside the window; clearing; a reload; the listbox; ⌘L puts
  `@long.py:5-10` in the box once and focuses it, and the sent message attaches those lines; ⌘L with nothing
  selected, on the Review tab and in Edit mode only focuses; the palette's command; the gutter's tooltip (1.x).
- `tests/e2e/test_copy_ui.py`: hover a reply, Copy, the clipboard holds the Markdown with its fence; Tab reaches the
  button; a `python` block shows "python" and a block with no language shows nothing; the two names (2.x).
- `tests/e2e/test_memory_view_ui.py` (new): the first-use open and folded sections with their counts; fold Notes,
  reload, it is still folded; type in Notes, fold and unfold, the draft is there; the notes path starts with `~` and
  its box is no wider than the sidebar (3.x).
