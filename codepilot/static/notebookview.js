"use strict";
// A notebook opens as a notebook (spec notebooks): its cells in order, Markdown drawn, code highlighted, and under each
// code cell what it printed, drew or raised, as Jupyter shows them. A notebook tab is a file tab (id file:<path>) with
// tab.nb, as a Markdown file is one with a preview, so reload on change, restore, rename, delete, git marks and recent
// files are the file tab's; its JSON view is the file tab's own text view and Edit. Loaded after app.js, place.js and
// tabstate.js and uses their helpers; a11y.js owns the cells' keys.
//
// Nothing in a notebook runs in this page (it can approve commands): Markdown cells go through the Markdown preview
// (renderDoc), HTML outputs through its cleaning (cleanDocHtml), and with that script missing HTML is shown as text.
// Images come from the notebook's own endpoint, served so that an SVG can't run script here.

const isNotebook = (p) => /\.ipynb$/i.test(p || "");
const NB_TEXT_MAX = 2_000_000; // bytes: the JSON view's limit, the files endpoint's (server.py MAX_VIEW_BYTES)
const NB_TALL = 30 * 20; // px: an output taller than about 30 lines (a line is 20px) is cut, with Show all

// The notebook as the page draws it, and its text for the JSON view when that fits.
async function fetchNotebook(path) {
  const q = `path=${encodeURIComponent(path)}`;
  const nb = await api(`/api/sessions/${state.sid}/notebook?${q}`);
  const text = nb.size > NB_TEXT_MAX ? null : await api(`/api/sessions/${state.sid}/files?${q}`).catch(() => null);
  return { nb, content: text?.content ?? "", tooLarge: nb.size > NB_TEXT_MAX };
}

// openFile, for a notebook. cell: a cell's number, which it opens at (a reference like @a.ipynb:4). An open tab is
// shown; one being loaded again (Reload, a change applied) keeps its place.
async function openNotebook(path, cell, view) {
  if (!state.sid || !state.workspace) return toast("Open a folder first.", true);
  const id = "file:" + path, existing = state.tabs.find((t) => t.id === id);
  if (cell != null && !/^\d+$/.test(String(cell))) { // a cell's id (a change out of date names its cell so): its number
    const n = (existing?.nb ?? (await api(`/api/sessions/${state.sid}/notebook?path=${encodeURIComponent(path)}`).catch(() => null)))
      ?.cells?.find((c) => c.id === String(cell))?.n;
    cell = n || null;
  }
  cell = cell ? +cell : null;
  const at = cell ? { topCell: cell, topId: null, topOffset: 0, cell, cellSel: { a: cell, b: cell } } : {};
  if (existing?.nb && existing.content != null) {
    Object.assign(existing, at, view ? { view } : {});
    state.active = id; renderEditor(); return;
  }
  try {
    const got = await fetchNotebook(path);
    openTab({ id, kind: "file", path, title: base(path), tip: path, nb: got.nb, content: got.content, mtime: got.nb.mtime,
      tooLarge: got.tooLarge, ...(existing ? {} : { sel: null, topCell: 1, topOffset: 0 }), ...at, ...(view ? { view } : {}) });
  } catch (err) { toast(err.message, true); }
}

// The file changed on disk (checkDisk): drawn again, with the cell that was at the top still at the top. False when it
// was left alone for checkDisk to say so: the JSON view's unsaved edit.
async function reloadNotebook(tab, seen) {
  // A disk check that read the file before a change of yours was written, or while one is (notebookedit.js), says
  // nothing new: the change answers with the notebook itself.
  if (tab.nbWriting || nbOlder(seen, tab.mtime)) return true;
  if (tab.cellEdit) { // never redrawn under a cell being edited: it says so, and saving asks first (notebookedit.js)
    if (!tab.cellEdit.disk) { tab.cellEdit.disk = true; nbEditState(tab); }
    return true;
  }
  if (tab.dirty) return false;
  const got = await fetchNotebook(tab.path).catch(() => null);
  // Read before a change of yours that has been drawn since: it would put the older notebook back.
  if (!got || tab.nbWriting || tab.cellEdit || nbOlder(got.nb.mtime, tab.mtime)) return true;
  Object.assign(tab, { nb: got.nb, content: got.content, mtime: got.nb.mtime, tooLarge: got.tooLarge });
  if (tab.editing) tab.draft = got.content; // (the JSON editor: checkDisk reloads only a tab with no unsaved edits)
  if (tab.ed) tab.ed.setText(got.content);
  else if (state.active === tab.id) renderEditor();
  nbRunDone(tab); // notebookrun.js: after Run all, how it went
  return true;
}

// Whether mtime a (nanoseconds, as text) is older than b.
function nbOlder(a, b) {
  return /^\d+$/.test(a || "") && /^\d+$/.test(b || "") && BigInt(a) < BigInt(b);
}

// ---- the bar
function notebookSwitch(current) {
  return `<span class="seg" role="group" aria-label="View"><button class="${current === "json" ? "" : "on"}" data-view-mode="notebook" title="The cells, as Jupyter shows them">${icon("list")}${lbl("Notebook")}</button><button class="${current === "json" ? "on" : ""}" data-view-mode="json" title="The file's JSON">${icon("file")}${lbl("JSON")}</button></span>`;
}

function notebookBar(tab) {
  const parts = tab.path.split("/"), nb = tab.nb, n = nb.cells?.length || 0;
  const what = nb.error ? "" : `${n === 1 ? "1 cell" : `${n} cells`}${nb.kernel ? ` · ${esc(nb.kernel)}` : ""}`;
  return `<div class="ed-bar"><span class="crumbs">${parts.slice(0, -1).map(esc).join(" › ")}${parts.length > 1 ? " › " : ""}<b>${esc(parts.at(-1))}</b></span>
      <span class="spacer"></span><span class="muted ed-count">${what}</span>
      ${notebookSwitch(tab.view === "json" ? "json" : "notebook")}
      ${nb.error || tab.view === "json" ? "" : `<button class="btn" id="nbRunAll" title="Run the whole notebook with your Jupyter, in a terminal">${icon("play")}${lbl("Run all")}</button><button class="btn" id="nbClearAll" title="Clear every cell's outputs and run number">${icon("x")}${lbl("Clear all outputs")}</button>`}
      <button class="btn" id="fAdd" title="Reference in chat">${icon("at")}${lbl("Add to chat")}</button>
      <button class="btn ghost" id="fReload" title="Reload from disk" aria-label="Reload from disk">${icon("refresh")}</button></div>`;
}

// ---- the tab
function renderNotebookTab(tab) {
  const nb = tab.nb, ed = $("#editor");
  // A change was applied while this tab wasn't the one shown (app.js reloadOpenFiles marks it): drawn as it was, then
  // again once the notebook is read, at the same place.
  if (tab.content == null) reloadNotebook(tab);
  if (tab.view === "json") { // (only for a notebook whose text is too large for the text view)
    ed.innerHTML = notebookBar(tab) + `<div class="ed-scroll nb-note" id="edScroll"><p>This notebook is too large to show as text (over 2 MB). The Notebook view shows its cells.</p></div>`;
  } else if (nb.error) {
    ed.innerHTML = notebookBar(tab) + `<div class="ed-scroll nb-note" id="edScroll"><p class="nb-why"><b>This file can't be shown as a notebook.</b> ${esc(nb.error)}</p>
      ${tab.tooLarge ? "" : `<button class="btn" id="nbAsJson">${icon("file")}Show the JSON</button>`}</div>`;
    $("#nbAsJson") && ($("#nbAsJson").onclick = () => { tab.view = "json"; renderEditor(); });
  } else {
    ed.innerHTML = notebookBar(tab) + `<div class="ed-scroll nb-scroll" id="edScroll"><div class="nb-cells" id="nbCells" role="list" aria-label="Cells of ${esc(base(tab.path))}">${nb.cells.map((c) => nbCellHtml(tab, c)).join("")}</div></div>`;
    nbAfterDraw(tab);
  }
  bindViewSwitch(tab);
  $("#fAdd").onclick = () => insertRef(tab.path, nbRange(tab));
  $("#fReload").onclick = async () => { tab.content = null; const id = tab.id; await openFile(tab.path); state.active = id; };
  $(".crumbs").title = "Right-click for path options";
  $(".crumbs").oncontextmenu = (e) => { e.preventDefault(); showMenu(e.clientX, e.clientY, pathMenu(tab.path, false)); };
}

function nbCellHtml(tab, c) {
  const run = c.type === "code" ? `<span class="nb-count" title="${c.count == null ? "Not run" : `Ran as [${c.count}]`}">[${c.count ?? " "}]</span>` : "";
  const body = c.type === "markdown" ? `<div class="nb-md md-doc">${nbMarkdown(tab, c)}</div>`
    : c.type === "code" ? `<pre class="nb-src"><code>${nbHighlight(c.source, tab.nb.language)}</code></pre>`
      : `<pre class="nb-src nb-raw">${esc(c.source)}</pre>`;
  const outs = c.outputs?.length ? `<div class="nb-outs">${c.outputs.map((o, i) => nbOutputHtml(tab, c, o, i)).join("")}</div>` : "";
  const on = tab.cellSel && c.n >= tab.cellSel.a && c.n <= tab.cellSel.b;
  return `<div class="nb-cell${on ? " sel" : ""}" role="listitem" data-cell="${c.n}" data-kind="${esc(c.type)}"${c.id ? ` data-cell-id="${esc(c.id)}"` : ""} aria-label="Cell ${c.n}, ${esc(c.type)}">
    <div class="nb-rail" aria-hidden="true"><span class="nb-n">${c.n}</span>${run}</div>
    <div class="nb-body">${body}${outs}</div>
    <div class="nb-acts"><button class="icon-btn sm" data-nb-edit="${c.n}" title="Edit cell ${c.n} (Enter)" aria-label="Edit cell ${c.n}">${icon("edit")}</button><button class="icon-btn sm" data-nb-add="${c.n}" title="Add cell ${c.n} to chat" aria-label="Add cell ${c.n} to chat">${icon("at")}</button><button class="icon-btn sm" data-nb-copy="${c.n}" title="Copy cell ${c.n}'s source" aria-label="Copy cell ${c.n}'s source">${icon("copy")}</button><button class="icon-btn sm nb-menu" data-nb-menu="${c.n}" title="More: add, move, clear, delete" aria-label="More actions for cell ${c.n}" aria-haspopup="menu">⋯</button></div>
  </div>`;
}

// Code in the notebook's language, highlighted as the read view highlights a file of it.
function nbHighlight(text, language) {
  const lang = String(language || "python").toLowerCase();
  if (window.hljs && text.length < 400000 && hljs.getLanguage(lang)) {
    try { return hljs.highlight(text, { language: lang, ignoreIllegals: true }).value; } catch { /* plain */ }
  }
  return esc(text);
}

// A Markdown cell, by the Markdown preview's own path. An image attached to the cell (attachment:name) is the
// notebook's, so it's asked of the cell. The cleaning drops an attachment: address, and renderDoc would take any other
// for a file beside the notebook: it goes through both as a data: placeholder holding the name, then is pointed here.
const NB_ATT = "data:image/x-nb-attachment;name=";
function nbMarkdown(tab, c) {
  if (!c.attachments?.length) return renderDoc(c.source, dirOf(tab.path));
  const src = c.source.replace(/\(\s*<?attachment:([^)\s>]+)>?/g, (_, name) => `(${NB_ATT}${encodeURIComponent(name)},)`);
  const wrap = document.createElement("div"); wrap.innerHTML = renderDoc(src, dirOf(tab.path));
  for (const img of wrap.querySelectorAll("img[src]")) {
    const src2 = img.getAttribute("src");
    if (src2.startsWith(NB_ATT)) img.setAttribute("src", nbImageUrl(tab, c.n, `att=${src2.slice(NB_ATT.length, -1)}`));
  }
  return wrap.innerHTML;
}

const nbImageUrl = (tab, n, which) => `/api/sessions/${state.sid}/notebook/output?path=${encodeURIComponent(tab.path)}`
  + `&cell=${n}&${which}&v=${encodeURIComponent(tab.nb.mtime || "")}`; // (v: a new image once the file changes)

function nbOutputHtml(tab, c, o, i) {
  const cut = o.cut ? `<div class="nb-cut muted">The first ${fmtBytes(o.text.length)} of this output are shown here.</div>` : "";
  let inner;
  if (o.kind === "text") inner = `<pre class="nb-text${o.stream === "stderr" ? " err" : ""}">${esc(o.text)}</pre>`;
  else if (o.kind === "error") inner = `<pre class="nb-error"><b>${esc(o.ename)}</b>${o.evalue ? `: ${esc(o.evalue)}` : ""}${o.text ? "\n" + esc(o.text) : ""}</pre><button class="btn sm nb-ask" data-nb-ask="${c.n}">${icon("sparkle")}Ask codepilot</button>`;
  else if (o.kind === "html") inner = `<div class="nb-html">${window.DOMPurify ? cleanDocHtml(o.text, dirOf(tab.path)).innerHTML : `<pre class="nb-text">${esc(o.text)}</pre>`}</div>`;
  else if (o.kind === "image") inner = `<img class="nb-img" src="${esc(nbImageUrl(tab, c.n, `n=${o.n}`))}" alt="Output ${i + 1} of cell ${c.n} (${esc(o.mime)})">`;
  else inner = `<pre class="nb-text">${esc(o.text)}</pre><div class="nb-other muted">${esc(o.mime)}: not shown here</div>`;
  return `<div class="nb-out" data-kind="${o.kind}">${inner}${cut}</div>`;
}

// ---- after a draw: tall outputs, the place, the keys
function nbAfterDraw(tab) {
  const list = $("#nbCells"), scroll = $("#edScroll");
  for (const out of list.querySelectorAll(".nb-out")) nbFold(tab, out);
  for (const img of list.querySelectorAll(".nb-img, .nb-html img, .nb-md img")) img.addEventListener("load", () => nbFold(tab, img.closest(".nb-out")));
  nbShowPlace(tab, scroll);
  nbTrackPlace(tab, scroll);
  renderMermaid(list);
  nbEditMount(tab); // notebookedit.js: the cell being edited
  window.a11y?.notebookRendered(tab);
}

// Cut an output taller than about 30 lines, with Show all (remembered for the tab while it's open).
function nbFold(tab, out) {
  if (!out || out.querySelector(".nb-more") || !out.isConnected) return;
  const key = `${out.closest(".nb-cell").dataset.cell}:${[...out.parentElement.children].indexOf(out)}`;
  if (tab.nbShown?.has(key) || out.scrollHeight <= NB_TALL + 40) return;
  out.classList.add("folded");
  out.insertAdjacentHTML("beforeend", `<button class="btn sm nb-more" data-nb-more="${key}">Show all</button>`);
}

// The place: the cell at the top of the view (by id where cells have them, so one added above doesn't move you) and
// how far into it. Kept on the tab, and by tabstate.js.
function nbShowPlace(tab, scroll) {
  const list = scroll.querySelector(".nb-cells");
  const el = (tab.topId && list.querySelector(`.nb-cell[data-cell-id="${CSS.escape(tab.topId)}"]`))
    || list.querySelector(`.nb-cell[data-cell="${tab.topCell || 1}"]`);
  scroll.scrollTop = el && el !== list.firstElementChild ? el.offsetTop - list.offsetTop + (tab.topOffset || 0) : tab.topOffset || 0;
}
function nbTrackPlace(tab, scroll) {
  scroll.addEventListener("scroll", () => {
    if (!scroll.isConnected) return; // (as place.js: an event that comes once the view has gone is no place)
    const list = scroll.querySelector(".nb-cells"), top = scroll.scrollTop + list.offsetTop;
    const el = [...list.children].find((c) => c.offsetTop + c.offsetHeight > top) || list.firstElementChild;
    if (!el) return;
    Object.assign(tab, { topCell: +el.dataset.cell, topId: el.dataset.cellId || null, topOffset: Math.max(0, Math.round(top - el.offsetTop)) });
    saveTabsSoon(); // tabstate.js
  });
}

// The cells a reference names: the selected ones, as ":4" or ":3-5".
function nbRange(tab) {
  const s = tab.cellSel;
  return s ? `:${s.a}${s.b !== s.a ? "-" + s.b : ""}` : "";
}

// The current cell (a11y.js moves it with the keys), and with Shift the cells from the last one picked to it.
function nbPick(tab, n, extend, focus = true) {
  const from = extend && tab.cellSel ? (n < tab.cellSel.a ? tab.cellSel.b : n > tab.cellSel.b ? tab.cellSel.a : tab.cell || n) : n;
  tab.cell = n;
  tab.cellSel = { a: Math.min(from, n), b: Math.max(from, n) };
  for (const el of $$("#nbCells .nb-cell")) el.classList.toggle("sel", +el.dataset.cell >= tab.cellSel.a && +el.dataset.cell <= tab.cellSel.b);
  window.a11y?.notebookCell(n, focus);
  saveTabsSoon();
}

$("#editor").addEventListener("click", (e) => {
  const tab = activeFileTab(); if (!tab?.nb || !e.target.closest("#nbCells")) return;
  const more = e.target.closest("[data-nb-more]");
  if (more) { (tab.nbShown ||= new Set()).add(more.dataset.nbMore); more.parentElement.classList.remove("folded"); more.remove(); return; }
  const add = e.target.closest("[data-nb-add]"), copy = e.target.closest("[data-nb-copy]");
  if (add) { const n = +add.dataset.nbAdd, s = tab.cellSel; insertRef(tab.path, s && n >= s.a && n <= s.b ? nbRange(tab) : `:${n}`); return; }
  if (copy) { copyText(tab.nb.cells[+copy.dataset.nbCopy - 1]?.source ?? "", "the cell's source"); return; }
  const cell = e.target.closest(".nb-cell");
  if (cell && !e.target.closest("a, button, input, .nb-html, .nb-edit") && !String(getSelection())) nbPick(tab, +cell.dataset.cell, e.shiftKey);
});

// ⌘L on a notebook: its selected cells, as linesel.js answers for a file's lines.
function notebookRef() {
  const tab = activeFileTab();
  if (!tab?.nb || tab.view === "json" || !$("#nbCells") || !tab.cellSel || tab.global || tab.readonly) return null;
  return { path: tab.path, lines: nbRange(tab) };
}

// The cell a change is to, from its diff's first heading ("cell 4 · code", or "cell 3f2a91c0 · code" once out of date):
// Open file on a change to a notebook opens it there. Nothing for any other file.
function changeCell(p) {
  if (!isNotebook(p?.path)) return undefined;
  return /^@@ [^@]*@@ cell (\S+) ·/m.exec(p.diff || "")?.[1];
}
