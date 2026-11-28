"use strict";
// The Search view (spec search-replace): the box, the file filter and the results. Loaded after app.js, and uses its
// helpers.

const runGrep = debounce(async () => {
  const q = $("#grepInput").value.trim();
  if (!q || !state.sid) { $("#grepResults").innerHTML = ""; $("#grepStatus").textContent = ""; return; }
  $("#grepStatus").textContent = "Searching…";
  try {
    const d = await api(`/api/sessions/${state.sid}/grep?q=${encodeURIComponent(q)}&glob=${encodeURIComponent($("#grepGlob").value.trim())}`);
    const byFile = new Map();
    for (const r of d.results) { if (!byFile.has(r.path)) byFile.set(r.path, []); byFile.get(r.path).push(r); }
    $("#grepStatus").textContent = `${d.results.length} result${d.results.length === 1 ? "" : "s"} in ${byFile.size} file${byFile.size === 1 ? "" : "s"}${d.truncated ? " (limited)" : ""}`;
    let rx; try { rx = new RegExp(q, "gi"); } catch { rx = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"); }
    $("#grepResults").innerHTML = [...byFile].map(([path, hits]) => `<div class="grep-file" style="--ln-w:${String(Math.max(...hits.map((h) => h.line))).length}ch"><div class="row" data-gfile="${esc(path)}">${fileIcon(path)}<span class="name">${esc(base(path))}</span><span class="meta">${esc(dirOf(shownPath(path)))}</span></div>
      ${hits.map((h) => `<div class="grep-hit" data-gpath="${esc(h.path)}" data-gline="${h.line}"><b>${h.line}</b>${esc(h.text.trim()).replace(rx, (m) => `<mark>${m}</mark>`)}</div>`).join("")}</div>`).join("");
  } catch (err) { $("#grepStatus").textContent = err.message; }
}, 250);
$("#grepInput").addEventListener("input", runGrep);
$("#grepGlob").addEventListener("input", runGrep);
$("#grepResults").addEventListener("click", (e) => {
  const h = e.target.closest("[data-gpath]"); if (h) return openFile(h.dataset.gpath, +h.dataset.gline);
  const f = e.target.closest("[data-gfile]"); if (f) openFile(f.dataset.gfile);
});
