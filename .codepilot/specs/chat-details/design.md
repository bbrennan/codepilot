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

- **When.** A streamed reply is redrawn on every chunk (`curText.innerHTML = md(curBuf)`), so nothing added before it
  ends survives, and a reply with no link or code block has nothing to focus, so a button added on hover or focus
  could never be reached by Tab. The button is added when the reply is **complete**: `app.js` calls
  `replyDone(el, src)` from `endText()` (`if (curText) replyDone(curText, curBuf)`) and from the `assistant` case
  (`replyDone(add(…), ev.text)`). It keeps the source on the element (`el._src`) and appends a `.reply-actions` strip
  with one button (`aria-label` and `title` "Copy reply"). CSS shows it on hover and on focus inside the reply.
- **The text** is the same live and after a reload: the `text` chunks joined, against the stored `assistant` event.
  A stopped reply is stored with `_(stopped)_` (`agent.py`), and the live view appends the same, so Copy includes it
  both ways: it tells whoever reads the copy that the reply was cut off.
- **Where.** At the reply's end, right-aligned, in the flow, mostly inside the reply's own bottom margin (about 18px a reply).
  At the top right, like the user message's strip, it is off screen once you've read a long reply, and on a reply that
  starts with a code block it sits over that block's Copy and language label.
- **Not the class `copy`.** `chatClick` treats any `.copy` as a code block's button and reads the `code` beside it.
  The reply's button is `.reply-copy`, its click delegated on the document, so it works wherever a reply is drawn.
  (Replies are never filed under a step in Progress: `taskcard.js` files tool steps and `steps.js` moves only
  thinking. Progress binds `chatClick` too, so code blocks' Copy works there.)
- **The code button** goes through `copyText(code, "code")`: it wrote to the clipboard with no fallback and said
  "Copied" when that failed. It gets `aria-label="Copy code"`.
- **The language label.** `md()` writes the fence's first word, as written (`py` stays `py`), escaped:
  `<pre data-lang="…">`, empty when there is none. CSS draws it with `attr(data-lang)` at the top right, left of
  Copy, in `--faint` at `--fs-xs`, on the code's background. `md()` is also the second-opinion card's renderer
  (`advisor`) and `renderDoc`'s fallback when the vendored parser is missing; the code-block styles, which sat under
  `.msg.assistant`, now cover the card too (`:is(.msg.assistant, .card.advisor .md) pre`).

## 3. `static/memoryview.js` (new): Memory in folding sections

`renderMemory` and `renderUsage` move here unchanged in the first commit. `renderUsage` also writes the status bar's
token count and runs on every usage event with the Memory view closed, so the file is loaded on every page, after
`app.js`. Nothing calls either while `app.js` itself is loading; the first callers are in `init()` after its first
`await` (`setView` with Memory remembered, `openSession`), and later `policy.js` and stream events. That `await` could
return before a later script had run (the parser waits for it while `/api/config` answers): holding a script back
with `page.route` shows "renderMemory is not defined", and on `develop` already "pruneTabRecords is not defined" for
`tabstate.js`. `init()` now waits for `DOMContentLoaded` together with the config.

Then each section becomes `<details class="mem-sec" data-sec="notes">` with its heading as the `<summary>`:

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
| Steering (always on) | `steering` | no | always-on docs |

- **Saved: what you did, not what a redraw did.** Open sections are in `localStorage["cp-memory-open"]` (a list of
  keys). A section drawn open also fires `toggle`, a task later; a toggle is saved only when it differs from what is
  stored, which a redraw's never does. A fold made just before a redraw (its toggle not yet arrived, and lost with
  the old element) is taken from the old element at the start of the redraw. Nothing is stored until you fold or open
  one. A stored value that isn't a list, or names a section that no longer exists, gives the first-use state.
- **A redraw keeps your place**: the folds, the heading you were on (focus), and what you were looking at (that
  heading, else the first in view, stays where it was on screen; not `scrollTop`, since what is above it can grow).
- **The steering count** is the always-on docs in `state.steering`, which the Steering view already loads and which
  lists each doc's `inclusion` from the same discovery as the always-on text. The folder information has only that
  text, cut at 4,000 characters, so it isn't counted from there; no endpoint or field is added. Memory is drawn again
  when steering arrives.
- The "How memory works" disclosure that exists today stays first. The "paused while…" note stays in the "Always
  allowed" heading and wraps there, folded or not. An unsaved draft in the notes box survives a fold and a re-render
  (`state.notesDraft`, already there).
- **Paths.** Already met: the notes path goes through `tilde()` and wraps (`test_copy_ui.py`), and so do the price
  hints' paths, except "Not counted: no price for … in <path>", which now wraps. The always-on steering text, the
  modes hint and the view's buttons wrap too, so nothing runs past a 180px sidebar.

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
- `tests/e2e/test_reply_copy_ui.py` (new; `test_copy_ui.py` is about wording, not the clipboard): hover a reply,
  Copy, the clipboard holds the Markdown with its fence, live and after a reload; Tab reaches the button on a reply
  with nothing else to focus; no button while streaming; a stopped reply; each reply of a turn with steps; the label
  as written, escaped, and nothing without one; the code button copies only the code, through `copyText`'s fallback;
  the second-opinion card; where the button sits on an 80-line reply and replies with code first, alone and last,
  with the chat at its narrowest, overlapping nothing; the two names (2.x).
- `tests/e2e/test_memory_view_ui.py` (new): the first-use open and folded sections with their counts, nothing stored;
  a fold remembered after a reload; folding by keyboard; bad stored values; a redraw (an allow rule removed, a taint
  and a usage event) keeps folds, place and focus, and stores nothing of its own; a fold just before a redraw; the
  notes draft; start-up with a script held back; every section at a 180 and 200px sidebar, with long paths, and the
  folded "paused while…" heading (3.x). The keyboard audit visits Memory folded and open. The notes path's `~` and
  wrapping were already covered in `test_copy_ui.py`.
