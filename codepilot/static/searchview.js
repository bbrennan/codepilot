"use strict";
// The Search view (spec search-replace): the box with its three switches (match case, whole word, regular
// expression), the file filter and the results. What matches, and where on each line, is the server's answer
// (replace.py), so the highlight is exactly what was found. Replace (the chevron) makes your changes to review: one per
// file, waiting in the Review tab like codepilot's, never written until you apply them. Loaded after app.js, and uses
// its helpers.

// The switches are kept, as one record, for every folder and session.
const searchPrefs = (() => { try { return { case: false, word: false, regex: false, open: false, ...JSON.parse(localStorage.getItem("cp-search") || "{}") }; } catch { return { case: false, word: false, regex: false, open: false }; } })();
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
  return d.truncated ? `${head}: the list stops at ${d.results.length}; Preview replace covers every match` : head;
}

let grepShown = null; // what the list shows: for which query, how many lines, and whether it stopped

// Every search gets a number; an answer that isn't the newest one's, or is for a session no longer shown, is dropped
// (a slow answer could otherwise replace a newer one, or show another session's files).
let grepSeq = 0;
const runGrep = debounce(async () => {
  const seq = ++grepSeq, sid = state.sid, q = searchQuery();
  if (!q.get("q").trim() || !sid) { $("#grepResults").innerHTML = ""; grepSay(""); grepShown = null; replaceReady(); return; }
  grepSay("Searching…");
  let d;
  try { d = await api(`/api/sessions/${sid}/grep?${q}`); }
  catch (err) {
    if (seq !== grepSeq || sid !== state.sid) return;
    $("#grepResults").innerHTML = ""; grepSay(err.message, err.status === 400); grepShown = null; replaceReady(); return;
  }
  if (seq !== grepSeq || sid !== state.sid || d.cancelled) return;
  grepShown = { query: String(q), hits: d.results.length, truncated: d.truncated }; replaceReady();
  const byFile = new Map();
  for (const r of d.results) { if (!byFile.has(r.path)) byFile.set(r.path, []); byFile.get(r.path).push(r); }
  grepSay(grepSummary(d, byFile.size));
  $("#grepResults").innerHTML = [...byFile].map(([path, hits]) => `<div class="grep-file" style="--ln-w:${String(Math.max(...hits.map((h) => h.line))).length}ch"><div class="row" data-gfile="${esc(path)}">${fileIcon(path)}<span class="name">${esc(base(path))}</span><span class="meta">${esc(dirOf(shownPath(path)))}</span></div>
    ${hits.map((h) => `<div class="grep-hit" data-gpath="${esc(h.path)}" data-gline="${h.line}"><b>${h.line}</b><span class="ht">${hitHtml(h)}</span></div>`).join("")}</div>`).join("");
}, 250);

// Another session: what's in the box is searched there instead, and nothing still on its way from the last one is drawn.
function searchSessionChanged() { grepSeq++; grepShown = null; $("#grepResults").innerHTML = ""; grepSay(""); runGrep(); replaceChangesChanged(); }

for (const [k, sel] of Object.entries(SEARCH_SWITCHES)) {
  $(sel).addEventListener("click", () => { searchPrefs[k] = !searchPrefs[k]; saveSearchPrefs(); drawSwitches(); runGrep(); });
}
drawSwitches();
for (const el of ["#grepInput", "#grepGlob"]) $(el).addEventListener("input", () => { replaceReady(); runGrep(); });
$("#grepResults").addEventListener("click", (e) => {
  const h = e.target.closest("[data-gpath]"); if (h) return openFile(h.dataset.gpath, +h.dataset.gline);
  const f = e.target.closest("[data-gfile]"); if (f) openFile(f.dataset.gfile);
});

// ---- Replace: Preview replace makes the changes, for review --------------------------------------------------------

// The last preview of this session (what it asked, and the changes it made), kept so "Preview again" can ask it again
// after a reload: a whole-file change goes out of date as soon as anything else changes the file.
const lastReplaceKey = () => `cp-replace:${state.sid}`;
function lastReplace() { try { return JSON.parse(localStorage.getItem(lastReplaceKey()) || "null"); } catch { return null; } }

function drawReplaceOpen() {
  $("#replaceToggle").setAttribute("aria-expanded", String(!!searchPrefs.open));
  $("#replaceRow").hidden = !searchPrefs.open;
}
// The button waits for text, and for results unless the list is out of date (the server decides then: it plans anew).
function replaceReady() {
  const q = searchQuery(), shownNow = grepShown && grepShown.query === String(q);
  $("#replaceBtn").disabled = !state.sid || !q.get("q").trim() || (shownNow && !grepShown.hits);
}

// Open tabs with unsaved edits: the preview reads the disk, so these are named, not changed.
const unsavedPaths = () => state.tabs.filter((t) => t.kind === "file" && t.dirty && t.path).map((t) => t.path);

async function previewReplace(again = null) {
  const sid = state.sid; if (!sid) return;
  const q = searchQuery();
  const ask = again || { q: q.get("q"), with: $("#replaceInput").value, glob: q.get("glob"), regex: !!searchPrefs.regex, case: !!searchPrefs.case, word: !!searchPrefs.word };
  const listStopped = !again && grepShown?.query === String(q) && grepShown.truncated;
  $("#replaceBtn").disabled = true;
  let d;
  try { d = await api(`/api/sessions/${sid}/replace`, { method: "POST", body: { ...ask, unsaved: unsavedPaths() } }); }
  catch (err) { if (sid === state.sid) { replaceSay(err.message, true); replaceReady(); } return; }
  if (sid !== state.sid) return; // you've moved on: it's in that session's Review when you go back
  for (const p of [...d.superseded, ...d.proposals]) state.proposals.set(p.id, p);
  if (d.proposals.length) store(lastReplaceKey(), JSON.stringify({ ask, ids: d.proposals.map((p) => p.id) }));
  drawSkipped(d.skipped);
  renderProposalList(); renderReviewBar(); replaceReady();
  if (!d.proposals.length) { replaceSay(d.skipped.length ? "Nothing to change in the files that can be changed." : "No matches to replace."); return; }
  replaceSay("");
  openReview(d.proposals[0].id);
  toast(`${plural(d.matches, "change")} in ${plural(d.files, "file")} to review${listStopped ? ": more than the list shows" : ""}`);
}

function replaceSay(text, bad = false) {
  const el = $("#replaceNote");
  el.textContent = text; el.classList.toggle("err", bad);
  if (bad) window.a11y?.announce(text);
}
function drawSkipped(skipped) {
  $("#replaceSkipped").innerHTML = skipped.length
    ? `<div class="muted">${plural(skipped.length, "file")} not changed:</div>${skipped.map((s) => `<div class="rs-row" title="${esc(s.path)}: ${esc(s.why)}"><span class="name">${esc(shownPath(s.path))}</span><span class="why">${esc(s.why)}</span></div>`).join("")}`
    : "";
}

// Your changes from the last preview that can no longer be applied: said under the button, with Preview again.
function staleReplacements() {
  const last = lastReplace(); if (!last) return [];
  return last.ids.map((id) => state.proposals.get(id)).filter((p) => p && (p.status === "outdated" || p.status === "failed"));
}
function replaceChangesChanged() {
  const stale = staleReplacements(), note = $("#replaceNote");
  if (!stale.length) { if (note.dataset.stale) { note.innerHTML = ""; delete note.dataset.stale; } return; }
  note.dataset.stale = "1"; note.classList.remove("err");
  note.innerHTML = `${esc(stale.map((p) => shownPath(p.path)).join(", "))} changed since your preview, so ${stale.length === 1 ? "that change is" : "those changes are"} out of date. <button class="btn sm" id="replaceAgain">Preview again</button>`;
  $("#replaceAgain").onclick = () => previewReplace(lastReplace()?.ask);
}
function previewAgainAction() { const last = lastReplace(); return last ? { label: "Preview again", run: () => previewReplace(last.ask) } : undefined; }

// (app.js calls these as window.…: function declarations, since a top-level const isn't on window.)
// Apply all: codepilot's changes first, then yours. Yours is the whole file, and goes out of date when anything else
// changes that file; previewing it again is free and takes in codepilot's change, while a change of codepilot's that
// went out of date would need another turn to make again.
function applyOrder(list) { return [...list.filter(byCodepilot), ...list.filter((p) => !byCodepilot(p))]; }
function afterApplyAll(list) {
  const stale = list.filter((p) => p.source === "user" && state.proposals.get(p.id)?.status === "outdated");
  if (!stale.length) return;
  toast(`Your replacement went out of date in ${stale.map((p) => shownPath(p.path)).join(", ")}: codepilot's change to ${stale.length === 1 ? "it" : "them"} was applied first`, true, previewAgainAction());
}
// A failed Apply of yours: the toast offers to preview it again.
function replaceFailAction(p) { return p && !byCodepilot(p) ? previewAgainAction() : undefined; }

$("#replaceToggle").addEventListener("click", () => {
  searchPrefs.open = !searchPrefs.open; saveSearchPrefs(); drawReplaceOpen();
  if (searchPrefs.open) $("#replaceInput").focus();
});
$("#replaceBtn").addEventListener("click", () => previewReplace());
$("#replaceInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing && !$("#replaceBtn").disabled) { e.preventDefault(); previewReplace(); } });
drawReplaceOpen(); replaceReady();
