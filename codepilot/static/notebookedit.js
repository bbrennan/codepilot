"use strict";
// You change cells (spec notebooks, task 5): Edit (or Enter) opens a cell's source in the code editor, in place, and
// ⌘S saves it; a cell's ⋯ adds a cell below, deletes (Undo in the notice), moves and clears outputs; the bar clears
// every output. Every change is one POST …/notebook/edit, the same splice and check as codepilot's (notebook.py): only
// the cell changes, and a waiting change of codepilot's to another cell stays valid. Loaded after notebookview.js and
// editor.js, and uses their helpers.
//
// One cell is edited at a time: tab.cellEdit = { key (its id, else its number), n, source (as saved), text (as typed),
// base (the file's mtime it was opened on), dirty, saved, disk (changed on disk since) }. The tab is marked unsaved
// while the text differs, so closing it, and tabstate.js, treat it as any unsaved edit.

const NB_LANG = { python: "python", javascript: "javascript", typescript: "typescript", sql: "sql", bash: "shell",
  sh: "shell", markdown: "markdown" }; // (as editor.js names them; a language it hasn't is plain text)

// Edit cell n, leaving the one being edited first (asking if it has unsaved changes).
async function nbEdit(tab, n) {
  const c = tab.nb?.cells?.[n - 1]; if (!c || tab.nb.error) return;
  if (tab.cellEdit?.n === n) return tab.cellEdit.view?.ed?.focus();
  if (tab.cellEdit && !(await nbLeave(tab, false))) return;
  tab.cellEdit = { key: c.id || String(n), n, source: c.source, text: c.source, base: tab.mtime, dirty: false };
  Object.assign(tab, { cell: n, cellSel: { a: n, b: n } });
  nbEditDirty(tab);
  renderEditor();
}

// Leave the cell being edited. False when you chose to keep its unsaved changes. back: put focus on the cell.
async function nbLeave(tab, back = true) {
  const e = tab.cellEdit; if (!e) return true;
  if (e.dirty && !(await confirmDialog(`Discard your changes to cell ${e.n}?`, "Save first to keep them.", "Discard"))) {
    e.view?.ed?.focus(); return false;
  }
  tab.cellEdit = null; nbEditDirty(tab);
  if (e.disk) await reloadNotebook(tab); else if (state.active === tab.id) renderEditor();
  if (back && state.active === tab.id) window.a11y?.notebookCell(e.n, true);
  return true;
}

function nbEditDirty(tab) {
  const e = tab.cellEdit, dirty = !!e && e.text !== e.source;
  if (e) { e.dirty = dirty; if (dirty) e.saved = false; }
  if (dirty !== !!tab.dirty) { tab.dirty = dirty; renderTabs(); }
  nbEditState(tab);
  saveTabsSoon(); // tabstate.js: the draft
}
function nbEditState(tab) {
  const e = tab.cellEdit, el = $("#nbCells .nb-edit-state"); if (!e || !el) return;
  el.textContent = (e.dirty ? "Unsaved changes" : e.saved ? "Saved" : "Editing") + (e.disk ? " · changed on disk" : "");
}

// notebookview.js calls this after every draw: the cell being edited gets the editor where its source was.
function nbEditMount(tab) {
  const e = tab.cellEdit; if (!e) return;
  const el = $(`#nbCells .nb-cell[data-cell="${e.n}"]`), src = el?.querySelector(".nb-src, .nb-md");
  if (!src) return;
  src.outerHTML = `<div class="nb-edit"><div class="nb-edit-bar"><span class="muted nb-edit-state"></span><span class="spacer"></span>
    <button class="btn sm primary" data-nb-save title="Save (${keyLabel("mod+s")})">Save</button>
    <button class="btn sm" data-nb-done title="Back to the cell (Escape)">Done</button></div><div class="code-edit nb-edit-host" id="codeEdit"></div></div>`;
  nbEditState(tab);
  const host = el.querySelector("#codeEdit"), kind = tab.nb.cells[e.n - 1]?.type;
  // The editor reads its text and place from a tab-shaped object (editor.js): the cell's own, kept with the edit.
  const view = e.view ||= { path: tab.path, label: `${tab.path} cell ${e.n}`, topLine: 1, caret: null };
  Object.assign(view, { content: e.source, draft: e.text,
    lang: kind === "markdown" ? "markdown" : kind === "code" ? NB_LANG[String(tab.nb.language).toLowerCase()] ?? null : null });
  loadEditor().then(() => {
    if (!host.isConnected || tab.cellEdit !== e) return;
    mountEditor(host, view, { change: (text) => { e.text = text; nbEditDirty(tab); } }).focus();
  }, (err) => toast(`The editor couldn't load (${err.message}).`, true));
}

// One change to the notebook: the server splices, checks and writes it, and answers the notebook as drawn.
async function nbChange(tab, body, force = false) {
  tab.nbWriting = (tab.nbWriting || 0) + 1; // (a disk check meanwhile leaves the notebook alone: notebookview.js)
  try {
    const d = await api(`/api/sessions/${state.sid}/notebook/edit`, { method: "POST",
      body: { path: tab.path, base_mtime: tab.cellEdit?.base ?? tab.mtime, ...body, force } });
    tab.nbWriting--;
    nbChanged(tab, d);
    return d;
  } catch (err) {
    tab.nbWriting--;
    if (err.status === 409 && !force && await confirmDialog(`${base(tab.path)} changed on disk since it was shown`,
      "Saving writes this change over it. Every other cell stays as it is on disk.", "Save anyway")) return nbChange(tab, body, true);
    if (err.status !== 409) toast(err.message, true);
    return null;
  }
}
function nbChanged(tab, d) {
  const { outdated, undo, ...nb } = d;
  Object.assign(tab, { nb, mtime: d.mtime, tooLarge: d.size > NB_TEXT_MAX });
  if (tab.cellEdit) tab.cellEdit.base = d.mtime;
  // The JSON view's text, fetched again: the change was made on the server.
  if (d.size <= NB_TEXT_MAX) api(`/api/sessions/${state.sid}/files?path=${encodeURIComponent(tab.path)}`).then((f) => { tab.content = f.content ?? ""; }, () => {});
  for (const id of outdated || []) {
    const p = state.proposals.get(id); if (!p) continue;
    p.status = "outdated"; refreshProposalViews(id);
    toast(`codepilot's change #${id} to ${base(tab.path)} is out of date: it was to the text you changed.`);
  }
  if (state.active === tab.id) renderEditor(); // (at the same place, the cell being edited still edited)
  loadGit();
}

async function nbSaveCell(tab) {
  const e = tab.cellEdit; if (!e) return;
  const d = await nbChange(tab, { action: "replace", cell: e.key, source: e.text });
  if (!d || tab.cellEdit !== e) return;
  Object.assign(e, { source: e.text, saved: true, disk: false });
  nbEditDirty(tab);
}

// A cell's ⋯ menu, and the bar's Clear all outputs.
async function nbAction(tab, n, what) {
  if (tab.cellEdit && !(await nbLeave(tab, false))) return;
  const c = n ? tab.nb.cells[n - 1] : null, key = c ? c.id || String(n) : "";
  if (what === "code" || what === "markdown") {
    const d = await nbChange(tab, { action: "insert", cell: key, cells: [{ cell_type: what, source: "" }] });
    if (d) nbEdit(tab, n + 1); // (a new cell opens to be written)
  } else if (what === "delete") {
    const d = await nbChange(tab, { action: "delete", cell: key });
    if (d) toast(`Deleted cell ${n}`, false, { label: "Undo", run: () => nbChange(tab, d.undo) });
  } else if (what === "up" || what === "down") {
    const d = await nbChange(tab, { action: "move", cell: key, direction: what });
    if (d) { tab.cell = n + (what === "up" ? -1 : 1); tab.cellSel = { a: tab.cell, b: tab.cell }; renderEditor(); }
  } else if (what === "clear") await nbChange(tab, { action: "clear", cell: key });
}

function nbMenu(tab, n, x, y) {
  const c = tab.nb.cells[n - 1], last = n === tab.nb.cells.length;
  showMenu(x, y, [
    { label: "Edit", icon: "edit", run: () => nbEdit(tab, n) },
    { label: "Add code below", icon: "plus", run: () => nbAction(tab, n, "code") },
    { label: "Add Markdown below", icon: "plus", run: () => nbAction(tab, n, "markdown") },
    ...(n > 1 ? [{ label: "Move up", icon: "up", run: () => nbAction(tab, n, "up") }] : []),
    ...(last ? [] : [{ label: "Move down", icon: "chevron", run: () => nbAction(tab, n, "down") }]),
    ...(c?.type === "code" && (c.outputs?.length || c.count != null) ? [{ label: "Clear outputs", icon: "x", run: () => nbAction(tab, n, "clear") }] : []),
    { label: "Delete", icon: "trash", run: () => nbAction(tab, n, "delete") },
  ]);
}

$("#editor").addEventListener("click", (e) => {
  const tab = activeFileTab(); if (!tab?.nb || !e.target.closest("#editor")) return;
  const b = e.target.closest("[data-nb-edit], [data-nb-menu], [data-nb-save], [data-nb-done], #nbClearAll, #nbRunAll");
  if (!b) return;
  if (b.id === "nbRunAll") return nbRunAll(tab); // notebookrun.js
  if (b.id === "nbClearAll") return nbAction(tab, null, "clear");
  if (b.dataset.nbSave != null) return nbSaveCell(tab);
  if (b.dataset.nbDone != null) return nbLeave(tab);
  if (b.dataset.nbEdit) return nbEdit(tab, +b.dataset.nbEdit);
  const r = b.getBoundingClientRect();
  nbMenu(tab, +b.dataset.nbMenu, r.left, r.bottom);
});

// ⌘S and Escape in the cell's editor are the cell's: nothing else hears them (app.js would otherwise take ⌘S for the
// file's Save, and Escape for the page's). Escape in the editor's own find box is the find box's.
document.addEventListener("keydown", (e) => {
  const tab = activeFileTab();
  if (!tab?.cellEdit || !e.target.closest?.(".nb-edit") || e.isComposing) return;
  const mod = isMac ? e.metaKey : e.ctrlKey;
  if (mod && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "s") { e.preventDefault(); e.stopPropagation(); nbSaveCell(tab); }
  else if (e.key === "Escape" && !mod && !e.target.closest(".cm-panels")) { e.preventDefault(); e.stopPropagation(); nbLeave(tab); }
}, true);
