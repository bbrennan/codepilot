"use strict";
// The Memory & context view, and the token count in the status bar (renderUsage writes both, on every usage event).
// Loaded after app.js and using its helpers.
//
// Each section folds (spec chat-details). Which are open is kept in this browser (localStorage, cp-memory-open: a list
// of keys); at first the things you act on are open and the long lists are folded, each with a count. Only what you do
// is saved: a section drawn open also fires a toggle, a task later, and that one says what was drawn, not a choice.

const MEM_KEY = "cp-memory-open";
// In the order they're drawn. first: open on first use.
const MEM_SECTIONS = [
  { key: "memory", first: true }, { key: "summary", first: true }, { key: "notes", first: true },
  { key: "allow", first: true }, { key: "usage", first: true },
  { key: "checks" }, { key: "modes" }, { key: "skills" }, { key: "steering" },
];

// The open sections: what you chose, or the first-use state when nothing usable is stored (not a list, or a list
// naming a section that isn't drawn any more).
function memOpen() {
  let v = null;
  try { v = JSON.parse(localStorage.getItem(MEM_KEY)); } catch { /* not JSON, or storage blocked */ }
  const keys = MEM_SECTIONS.map((s) => s.key);
  return Array.isArray(v) && v.every((k) => keys.includes(k)) ? new Set(v) : new Set(MEM_SECTIONS.filter((s) => s.first).map((s) => s.key));
}

// A section shown open or folded: saved when it differs from what was stored, which a redraw's own toggle never does.
function memNoteFold(d) {
  const open = memOpen(), key = d.dataset.sec;
  if (open.has(key) === d.open) return;
  d.open ? open.add(key) : open.delete(key);
  try { localStorage.setItem(MEM_KEY, JSON.stringify(MEM_SECTIONS.map((s) => s.key).filter((k) => open.has(k)))); } catch { /* not kept */ }
}
// (toggle doesn't bubble.) A toggle that arrives after a redraw replaced its section was saved by the redraw.
$("#memoryView").addEventListener("toggle", (e) => { if (e.target.matches?.("details.mem-sec")) memNoteFold(e.target); }, true);

// The always-on steering docs, from what the Steering view loaded (one list, with each doc's inclusion); none known yet:
// no count.
const memSteeringCount = () => (state.steering?.docs ? state.steering.docs.filter((d) => d.inclusion === "always").length : null);

function memSection(open, key, title, count, body) {
  return `<details class="mem-sec" data-sec="${key}"${open.has(key) ? " open" : ""}><summary class="group-head">`
    + `<span class="mem-title">${title}</span>${count != null ? `<span class="mem-count">${esc(String(count))}</span>` : ""}</summary>${body}</details>`;
}

function renderMemory() {
  const c = state.context, w = state.wsInfo, view = $("#memoryView");
  const pct = ctxPct(c);
  // What you did here survives the redraw: a fold whose toggle hasn't arrived yet, the heading you were on, and what
  // you were looking at (that heading, else the first in view, stays where it was on screen, however much above it
  // grew or shrank).
  for (const d of view.querySelectorAll("details.mem-sec")) memNoteFold(d);
  const at = document.activeElement?.closest?.("#memoryView details.mem-sec > summary")?.parentElement.dataset.sec;
  const top = view.scrollTop, vt = view.getBoundingClientRect().top;
  const seen = top && ((at && view.querySelector(`details.mem-sec[data-sec="${at}"] > summary`))
    || [...view.querySelectorAll("details.mem-sec > summary")].find((h) => h.getBoundingClientRect().bottom > vt));
  const anchor = seen && { sec: seen.parentElement.dataset.sec, y: seen.getBoundingClientRect().top - vt };
  const open = memOpen(), sec = (...a) => memSection(open, ...a);
  view.innerHTML = `
    <details class="explain"><summary class="group-head" style="padding-left:2px">How memory works</summary><div class="hint" style="line-height:1.55">Each step resends this session's conversation (cached, so it's cheap). Before every model call codepilot checks the size: at ${c ? Math.round(c.prune_at * 100) : 60}% of the budget it clears old tool outputs, at ${c ? Math.round(c.compact_at * 100) : 80}% it summarises earlier turns, keeping recent turns, the plan and proposals exact. Workspace notes persist across every session on this folder.</div></details>
    ${sec("memory", "Working memory", `${pct}%`, `
    <div style="display:flex;align-items:center;gap:8px"><span class="meter" style="width:100%"><i class="${ctxClass(c)}" style="width:${pct}%"></i></span><span class="mono" style="font-size:var(--fs-sm)">${pct}%</span></div>
    <div class="hint">${c ? `~${fmtTok(c.tokens)} of a ${fmtTok(c.budget)}-token budget (model window ${fmtTok(c.window)})` : "—"}</div>
    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px"><button class="btn" id="compactBtn" ${state.sid ? "" : "disabled"}>${icon("collapse")}Compact now</button><button class="btn" id="handoffBtn" ${state.sid ? "" : "disabled"} title="Start a fresh session on this folder, seeded with this one's summary">${icon("plus")}Continue in new session</button></div>`)}
    ${sec("summary", "Conversation summary", null, `
    <div class="hint">${state.summary ? esc(state.summary).replace(/\n/g, "<br>") : "None yet — appears when the conversation gets long."}</div>`)}
    ${sec("notes", "Workspace notes", null, `
    <textarea class="field mono" id="notesBox" rows="7" style="font-size:var(--fs-ui);resize:vertical" placeholder="${state.workspace ? "Facts codepilot should always know about this folder…" : "Open a folder to keep notes for it."}" ${state.workspace ? "" : "disabled"}></textarea>
    <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:6px"><button class="btn" id="saveNotes" ${state.workspace ? "" : "disabled"}>Save notes</button><span class="hint wrap-any" id="notesPath" style="margin:0"></span></div>`)}
    ${sec("allow", `Always allowed in this session${allowPausedNote()}`, (state.allow || []).length, `
    <div class="hint" id="allowList">${(state.allow || []).length ? state.allow.map((r, i) => `<span class="allow-chip"><code>${esc(r.tool === "github" ? "gh " + r.prefix : r.prefix)}</code><button class="icon-btn sm" data-unallow="${i}" title="Ask again for these">${icon("x")}</button></span>`).join(" ") : "Nothing. Tick “always allow” when approving a command to skip asking for it in this session."}</div>`)}
    ${sec("usage", "Token usage", null, `<div id="usageTable" class="hint">—</div>`)}
    ${sec("checks", "Analysers (run_checks)", (w?.checks || []).length, `
    <div class="hint">${(w?.checks || []).length ? w.checks.map((c) => `<span class="mono">${esc(c.name)}</span> <span class="muted">${esc(c.kind)}</span>`).join(" · ") : "None detected. Install ruff / mypy / pyright, eslint / tsc, gitleaks, semgrep… and codepilot uses them automatically."}</div>`)}
    ${sec("modes", "Modes", (w?.modes || []).length, `
    ${(w?.modes || []).map((m) => `<div class="hint" style="margin:3px 0"><b style="color:var(--fg-2)">${esc(m.label)}</b>${m.builtin ? "" : ' <span class="proj">custom</span>'} — ${esc(m.description)}</div>`).join("")}
    <div class="hint wrap-any">Add your own in <span class="mono">~/.codepilot/modes/*.md</span> or <span class="mono">.codepilot/modes/</span>.</div>`)}
    ${sec("skills", "Skills", (w?.skills || []).length, `
    ${(w?.skills || []).map((s) => `<div class="hint" style="margin:3px 0"><b class="mono" style="color:var(--fg-2)">${esc(s.name)}</b> — ${esc(s.description)}</div>`).join("") || `<div class="hint">—</div>`}`)}
    ${sec("steering", "Steering (always on)", memSteeringCount(), `
    <div class="hint">${w?.instructions ? `<pre class="mono wrap-any" style="white-space:pre-wrap;margin:0;font-size:var(--fs-sm)">${esc(w.instructions)}</pre>` : "None yet."} <a href="#" id="memSteering">Manage in the Steering view</a></div>`)}`;
  renderUsage(state.usage);
  view.scrollTop = top;
  const head = (sec) => sec && view.querySelector(`details.mem-sec[data-sec="${sec}"] > summary`);
  if (anchor && head(anchor.sec)) view.scrollTop += head(anchor.sec).getBoundingClientRect().top - vt - anchor.y;
  head(at)?.focus({ preventScroll: true });
  $("#memSteering") && ($("#memSteering").onclick = (e) => { e.preventDefault(); setView("steering"); });
  $("#allowList").onclick = async (e) => {
    const b = e.target.closest("[data-unallow]"); if (!b || !state.sid) return;
    const keep = state.allow.filter((_, i) => i !== +b.dataset.unallow);
    const d = await api(`/api/sessions/${state.sid}`, { method: "PATCH", body: { allow: keep } }).catch((err) => toast(err.message, true));
    if (d) { state.allow = d.allow || []; renderMemory(); }
  };
  $("#compactBtn") && ($("#compactBtn").onclick = compactNow);
  $("#handoffBtn") && ($("#handoffBtn").onclick = handoff);
  if (state.workspace && state.sid) {
    // Unsaved edits survive re-renders of this view and aren't overwritten by the saved notes arriving late.
    const key = state.workspace;
    if (state.notesDraft?.key === key) $("#notesBox").value = state.notesDraft.text;
    $("#notesBox").oninput = () => { state.notesDraft = { key, text: $("#notesBox").value }; };
    api(`/api/sessions/${state.sid}/notes`).then((n) => { if (state.notesDraft?.key !== key) $("#notesBox").value = n.notes; $("#notesPath").textContent = tilde(n.path); $("#notesPath").title = n.path; }).catch(() => {});
    $("#saveNotes").onclick = async () => { await api(`/api/sessions/${state.sid}/notes`, { method: "PUT", body: { notes: $("#notesBox").value } }); state.notesDraft = null; toast("Notes saved"); };
  }
}
function renderUsage(u) {
  state.usage = u;
  const rows = (u && u.by_model) || [];
  const tot = rows.reduce((a, r) => a + (r.input || 0) + (r.output || 0), 0);
  $("#sbTokens").textContent = `${fmtTok(tot)} tokens${costText(u)}`; $("#sbTokens").title = costTip(u);
  const el = $("#usageTable"); if (!el) return;
  el.innerHTML = (rows.length ? rows.map((r) => `<div class="mono" style="font-size:var(--fs-sm)">${esc(shortModel(r.model))}: ${r.calls} calls · in ${fmtTok(r.input)} · out ${fmtTok(r.output)}${r.cache_read ? ` · cache ${fmtTok(r.cache_read)}` : ""}${costCell(r, u)}</div>`).join("") : "—") + costFooter(u);
}
