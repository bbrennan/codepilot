"use strict";
// Run the whole notebook (spec notebooks, task 6): Run all types your Jupyter's command (CODEPILOT_NOTEBOOK_RUN_CMD,
// told by the workspace endpoint) into a new terminal named for the notebook, which you can watch and stop with
// Ctrl+C: your shell, not codepilot's. Nothing waits for it. The notebook redraws when the file changes (checkDisk,
// notebookview.js), and that redraw says how many cells ran and failed, and brings the first that failed into view.
// Loaded after app.js, notebookview.js and notebookedit.js, and uses their helpers.

// A path as the shell reads it: as it is when it's plain, else in single quotes.
const nbShellQuote = (s) => (/^[\w@%+=:,./-]+$/.test(s) ? s : `'${s.replace(/'/g, `'\\''`)}'`);

async function nbRunAll(tab) {
  // Asked again when not known yet (a click before the page has it), or not found last time (installed since?).
  if (!state.wsInfo?.notebook_run?.found) await loadWorkspaceInfo();
  const run = state.wsInfo?.notebook_run;
  if (!run) return toast("Run all isn't available here.", true);
  if (!run.found) {
    await confirmDialog(`Run all needs ${run.program || "a command"}, which isn't on the path codepilot runs commands with`,
      `Run all runs: ${run.command} <notebook>. Install Jupyter's runner in the environment your notebook uses (pip install nbconvert ipykernel), or set CODEPILOT_NOTEBOOK_RUN_CMD to the command you use.`, "OK");
    return;
  }
  const e = tab.cellEdit;
  if (e?.dirty) { // it runs the file on disk: your cell first, or not at all
    if (!(await confirmDialog(`Save your changes to cell ${e.n} first?`, "Run all runs the notebook as it is on disk.", "Save and run"))) return;
    await nbSaveCell(tab);
    if (tab.cellEdit?.dirty) return;
  }
  // The run rewrites every output, and a notebook isn't redrawn under a cell being edited: the editor closes.
  if (tab.cellEdit && !(await nbLeave(tab, false))) return;
  if (!terminalsEnabled()) return toast("Run all needs the terminal, which is off (CODEPILOT_TERMINAL=0).", true);
  let t;
  try { t = await termApi("/api/terminals", { method: "POST", body: { cwd: null, sid: state.sid, name: `Run ${base(tab.path)}`.slice(0, 60) } }); }
  catch (err) { return toast(err.message, true); }
  terms.list.push(t); terms.active = t.id;
  if ($(".panel-body[data-ptab=terminal]").hidden || ide.classList.contains("no-panel")) showPanelTab("terminal");
  activateTerminal(t.id);
  const v = terms.views.get(t.id);
  if (!v?.ws) return toast("The terminal didn't connect, so the notebook wasn't run.", true);
  await new Promise((done) => (v.ws.readyState === 1 ? done() : v.ws.addEventListener("open", done, { once: true })));
  tab.runStarted = true; // (the next redraw from disk says how it went: nbRunDone)
  v.ws.send(JSON.stringify({ type: "input", data: `${run.command} ${nbShellQuote(tab.path)}\r` }));
}

// The notebook was redrawn from disk after Run all: how many cells ran and failed, read from the notebook itself
// (cells with a run number, cells with an error), and the first that failed in view.
function nbRunDone(tab) {
  if (!tab.runStarted) return;
  tab.runStarted = false;
  const code = tab.nb.cells.filter((c) => c.type === "code");
  const ran = code.filter((c) => c.count != null).length;
  const failed = code.filter((c) => c.outputs?.some((o) => o.kind === "error"));
  toast(`${ran === 1 ? "1 cell" : `${ran} cells`} ran, ${failed.length} failed${failed.length ? `: the first is cell ${failed[0].n}` : ""}.`);
  if (!failed.length || state.active !== tab.id) return;
  Object.assign(tab, { cell: failed[0].n, cellSel: { a: failed[0].n, b: failed[0].n } });
  const el = $(`#nbCells .nb-cell[data-cell="${failed[0].n}"]`);
  el?.scrollIntoView({ block: "start" });
  window.a11y?.notebookCell(failed[0].n, false);
}

// Ask codepilot about an error: the cell's reference and a question in the message box.
$("#editor").addEventListener("click", (e) => {
  const b = e.target.closest("[data-nb-ask]"), tab = activeFileTab(); if (!b || !tab?.nb) return;
  const c = tab.nb.cells[+b.dataset.nbAsk - 1], err = c?.outputs?.find((o) => o.kind === "error");
  setInput(`${refText(tab.path, `:${c.n}`)} fails with ${err?.ename || "an error"}${err?.evalue ? `: ${err.evalue}` : ""}. Why, and how do I fix it?`);
});
