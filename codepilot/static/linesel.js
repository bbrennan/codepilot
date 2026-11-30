"use strict";
// Selecting code is referencing it (spec chat-details): the lines a mouse selection touches in a file's read view
// become the tab's selected lines, the same state the line numbers set, so Add lines, Copy path and ⌘L all read it.
// Edit mode is untouched: the editor's selection is for editing. Loaded after app.js and using its helpers.
//
// Lines you dragged over are marked as such (tab.sel.drag), and tabstate.js keeps the mark with the tab: a click in
// the code or Escape clears them, so a stray double-click doesn't leave a line marked for good. Lines chosen from the
// line numbers have no mark and clear as they always have, from the numbers.

// The file tab whose read view (line numbers beside code) is on screen, or null: not Edit mode, not a preview.
function linesTab() {
  const tab = activeFileTab();
  return tab && !tab.editing && $("#codeWrap") ? tab : null;
}

// The line a point in the code is on: the line breaks in the code's text before it, plus one. Counted, not measured:
// a collapsed range at the start of a line can have an empty rectangle, and pixels change with zoom and fonts.
// col0: nothing of that line comes before the point.
function lineAt(code, node, offset) {
  const r = document.createRange();
  r.selectNodeContents(code); r.setEnd(node, offset);
  const before = r.toString();
  let line = 1;
  for (let i = before.indexOf("\n"); i >= 0; i = before.indexOf("\n", i + 1)) line++;
  return { line, col0: !before || before.endsWith("\n") };
}

// The lines the page's selection touches in the code, or null. Only the part inside the code counts: a drag that
// starts there can end over the toolbar, the line numbers, below the last line or outside the window. A selection that
// ends at the start of a line doesn't include that line (a triple-click selects a line with its line break).
function selectedLines(code) {
  const s = getSelection();
  if (!s.rangeCount || s.isCollapsed) return null;
  const r = s.getRangeAt(0).cloneRange(), all = document.createRange();
  all.selectNodeContents(code);
  if (r.compareBoundaryPoints(Range.START_TO_START, all) < 0) r.setStart(all.startContainer, all.startOffset);
  if (r.compareBoundaryPoints(Range.END_TO_END, all) > 0) r.setEnd(all.endContainer, all.endOffset);
  if (!r.toString()) return null; // (none of it is in the code)
  const a = lineAt(code, r.startContainer, r.startOffset), b = lineAt(code, r.endContainer, r.endOffset);
  return { a: a.line, b: b.col0 && b.line > a.line ? b.line - 1 : b.line };
}

// Show tab.sel where renderFileTab draws it, without drawing the tab again: a redraw would drop the page's selection,
// and ⌘C with it. The line numbers stay the list a11y.js made them: a row that says whether it's selected still does.
function showLines(tab) {
  const sel = tab.sel, rows = $("#gutter").children, wrap = $("#codeWrap");
  for (const row of rows) {
    const on = !!sel && +row.dataset.ln >= sel.a && +row.dataset.ln <= sel.b;
    row.classList.toggle("sel", on);
    if (row.hasAttribute("aria-selected")) row.setAttribute("aria-selected", String(on));
  }
  tab.flash = null; // as a click on a line number: the line a jump marked is no longer the point
  for (const hl of wrap.querySelectorAll(".line-hl")) hl.remove();
  if (sel) wrap.insertAdjacentHTML("afterbegin", `<div class="line-hl" style="top:${6 + (sel.a - 1) * LINE}px;height:${(sel.b - sel.a + 1) * LINE}px"></div>`);
  $("#editor .ed-count").textContent = sel ? `L ${sel.a}${sel.b > sel.a ? "–" + sel.b : ""}`
    : rows.length === 1 ? "1 line" : rows.length + " lines";
  const add = $("#fAdd .lbl"); if (add) add.textContent = sel ? "Add lines" : "Add to chat";
  saveTabsSoon(); // tabstate.js
}

// The mouse went down in the code, and comes up anywhere: on the document, since a drag can end outside the code.
// The selection is read once the browser has finished with the mouse-up: a click on selected text lets go of the
// selection only after the event.
let linesFromCode = false;
document.addEventListener("mousedown", (e) => {
  linesFromCode = e.button === 0 && !(isMac && e.ctrlKey) && !!e.target.closest?.("#codeWrap"); // (not a right-click)
}, true);
document.addEventListener("mouseup", (e) => {
  if (!linesFromCode || e.button !== 0) return;
  linesFromCode = false;
  const inCode = !!e.target.closest?.("#codeWrap");
  setTimeout(() => {
    const tab = linesTab(); if (!tab) return;
    const lines = selectedLines($("#codeWrap code"));
    if (lines) tab.sel = { ...lines, drag: true };
    else if (tab.sel?.drag && inCode && getSelection().isCollapsed) tab.sel = null; // a plain click in the code
    else return;
    showLines(tab);
  }, 0);
}, true);
// Escape clears them too, with the selection, when it isn't some box's own key (the message box, a menu, a dialog).
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !(e.target === document.body || e.target.closest?.("#editor"))) return;
  const tab = linesTab(); if (!tab?.sel?.drag) return;
  tab.sel = null; getSelection().removeAllRanges(); showLines(tab);
});

// The lines selected in the file being shown, as a path and a range (":5-10"), or null: no lines, Edit mode, a tab
// that isn't a file (the Review tab's sel is a change's id), or a file @ can't reach. A notebook's are cells.
function selectionRef() {
  const tab = linesTab(), sel = tab?.sel;
  if (!tab) return notebookRef(); // notebookview.js: a notebook's picked cells (":4", ":3-5")
  if (!sel || tab.global || tab.outside || tab.readonly) return null;
  return { path: tab.path, lines: `:${sel.a}${sel.b !== sel.a ? "-" + sel.b : ""}` };
}

// ⌘L, and the palette's command: the selected lines go into the message box, and the box has focus. With none it only
// focuses. Pressed again, a reference the box already holds isn't added again.
function focusChat() {
  ide.classList.remove("no-chat");
  const ref = selectionRef();
  if (ref && !` ${input.value.replace(/\s/g, " ")} `.includes(` ${refText(ref.path, ref.lines)} `)) insertRef(ref.path, ref.lines);
  input.focus();
}
