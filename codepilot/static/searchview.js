"use strict";
// The Search view (spec search-replace): the box with its three switches (match case, whole word, regular
// expression), the file filter and the results. What matches, and where on each line, is the server's answer
// (replace.py), so the highlight is exactly what was found. Loaded after app.js, and uses its helpers.

// The switches are kept, as one record, for every folder and session.
const searchPrefs = (() => { try { return { case: false, word: false, regex: false, ...JSON.parse(localStorage.getItem("cp-search") || "{}") }; } catch { return { case: false, word: false, regex: false }; } })();
const SEARCH_SWITCHES = { case: "#grepCase", word: "#grepWord", regex: "#grepRegex" };
function saveSearchPrefs() { store("cp-search", JSON.stringify(searchPrefs)); }
function drawSwitches() { for (const [k, sel] of Object.entries(SEARCH_SWITCHES)) $(sel).setAttribute("aria-pressed", String(!!searchPrefs[k])); }

// The query as it is now, as the server reads it.
function searchQuery() {
  const q = new URLSearchParams({ q: $("#grepInput").value, glob: $("#grepGlob").value.trim() });
  for (const k of Object.keys(SEARCH_SWITCHES)) if (searchPrefs[k]) q.set(k, "1");
  return q;
}

function grepSay(text, bad = false) {
  const st = $("#grepStatus");
  const changed = st.textContent !== text || st.classList.contains("err") !== bad;
  st.textContent = text; st.classList.toggle("err", bad);
  if (bad) $("#grepInput").setAttribute("aria-invalid", "true"); else $("#grepInput").removeAttribute("aria-invalid");
  if (bad && changed) window.a11y?.announce(text); // (said once, not at every key typed while it stays wrong)
}

// A hit's line, without its indent, with each matched part marked: the spans are about the line as sent. A line whose
// first match is far along starts a little before it, after "…", so the sidebar's width doesn't hide what matched.
const HIT_BEFORE = 12;
function hitHtml(h) {
  let lead = h.text.length - h.text.trimStart().length, text = h.text.trim(), html = "";
  const first = (h.spans?.[0]?.[0] ?? 0) - lead;
  if (first > HIT_BEFORE + 8 || (h.cut && first > 0)) {
    const from = Math.max(0, first - HIT_BEFORE);
    text = text.slice(from); lead += from; html = `<span class="muted">…</span>`;
  } else if (h.cut) html = `<span class="muted">…</span>`;
  let at = 0;
  for (const [s0, e0] of h.spans || []) {
    const s = Math.max(s0 - lead, at), e = Math.min(e0 - lead, text.length);
    if (e <= s) continue;
    html += esc(text.slice(at, s)) + `<mark>${esc(text.slice(s, e))}</mark>`; at = e;
  }
  return html + esc(text.slice(at));
}

function grepSummary(d, files) { // (plural: cost.js)
  if (!d.results.length) return d.matches_empty ? "No results: this expression matches empty text, and a result is at least one character." : "No results";
  const head = `${plural(d.results.length, "result")} in ${plural(files, "file")}`;
  return d.truncated ? `${head}: the list stops at ${d.results.length}` : head;
}

// Every search gets a number; an answer that isn't the newest one's, or is for a session no longer shown, is dropped
// (a slow answer could otherwise replace a newer one, or show another session's files).
let grepSeq = 0;
const runGrep = debounce(async () => {
  const seq = ++grepSeq, sid = state.sid, q = searchQuery();
  if (!q.get("q").trim() || !sid) { $("#grepResults").innerHTML = ""; grepSay(""); return; }
  grepSay("Searching…");
  let d;
  try { d = await api(`/api/sessions/${sid}/grep?${q}`); }
  catch (err) {
    if (seq !== grepSeq || sid !== state.sid) return;
    $("#grepResults").innerHTML = ""; grepSay(err.message, err.status === 400); return;
  }
  if (seq !== grepSeq || sid !== state.sid || d.cancelled) return;
  const byFile = new Map();
  for (const r of d.results) { if (!byFile.has(r.path)) byFile.set(r.path, []); byFile.get(r.path).push(r); }
  grepSay(grepSummary(d, byFile.size));
  $("#grepResults").innerHTML = [...byFile].map(([path, hits]) => `<div class="grep-file" style="--ln-w:${String(Math.max(...hits.map((h) => h.line))).length}ch"><div class="row" data-gfile="${esc(path)}">${fileIcon(path)}<span class="name">${esc(base(path))}</span><span class="meta">${esc(dirOf(shownPath(path)))}</span></div>
    ${hits.map((h) => `<div class="grep-hit" data-gpath="${esc(h.path)}" data-gline="${h.line}"><b>${h.line}</b><span class="ht">${hitHtml(h)}</span></div>`).join("")}</div>`).join("");
}, 250);

// Another session: what's in the box is searched there instead, and nothing still on its way from the last one is drawn.
function searchSessionChanged() { grepSeq++; $("#grepResults").innerHTML = ""; grepSay(""); runGrep(); }

for (const [k, sel] of Object.entries(SEARCH_SWITCHES)) {
  $(sel).addEventListener("click", () => { searchPrefs[k] = !searchPrefs[k]; saveSearchPrefs(); drawSwitches(); runGrep(); });
}
drawSwitches();
$("#grepInput").addEventListener("input", runGrep);
$("#grepGlob").addEventListener("input", runGrep);
$("#grepResults").addEventListener("click", (e) => {
  const h = e.target.closest("[data-gpath]"); if (h) return openFile(h.dataset.gpath, +h.dataset.gline);
  const f = e.target.closest("[data-gfile]"); if (f) openFile(f.dataset.gfile);
});
