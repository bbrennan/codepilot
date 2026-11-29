"use strict";
// The Memory & context view, and the token count in the status bar (renderUsage writes both, on every usage event).
// Loaded after app.js and using its helpers.

function renderMemory() {
  const c = state.context, w = state.wsInfo;
  const pct = ctxPct(c);
  $("#memoryView").innerHTML = `
    <details class="explain"><summary class="group-head" style="padding-left:2px">How memory works</summary><div class="hint" style="line-height:1.55">Each step resends this session's conversation (cached, so it's cheap). Before every model call codepilot checks the size: at ${c ? Math.round(c.prune_at * 100) : 60}% of the budget it clears old tool outputs, at ${c ? Math.round(c.compact_at * 100) : 80}% it summarises earlier turns, keeping recent turns, the plan and proposals exact. Workspace notes persist across every session on this folder.</div></details>
    <div class="group-head" style="padding-left:2px">Working memory</div>
    <div style="display:flex;align-items:center;gap:8px"><span class="meter" style="width:100%"><i class="${ctxClass(c)}" style="width:${pct}%"></i></span><span class="mono" style="font-size:var(--fs-sm)">${pct}%</span></div>
    <div class="hint">${c ? `~${fmtTok(c.tokens)} of a ${fmtTok(c.budget)}-token budget (model window ${fmtTok(c.window)})` : "—"}</div>
    <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px"><button class="btn" id="compactBtn" ${state.sid ? "" : "disabled"}>${icon("collapse")}Compact now</button><button class="btn" id="handoffBtn" ${state.sid ? "" : "disabled"} title="Start a fresh session on this folder, seeded with this one's summary">${icon("plus")}Continue in new session</button></div>
    <div class="group-head" style="padding-left:2px">Conversation summary</div>
    <div class="hint">${state.summary ? esc(state.summary).replace(/\n/g, "<br>") : "None yet — appears when the conversation gets long."}</div>
    <div class="group-head" style="padding-left:2px">Workspace notes</div>
    <textarea class="field mono" id="notesBox" rows="7" style="font-size:var(--fs-ui);resize:vertical" placeholder="${state.workspace ? "Facts codepilot should always know about this folder…" : "Open a folder to keep notes for it."}" ${state.workspace ? "" : "disabled"}></textarea>
    <div style="display:flex;gap:6px;align-items:center;margin-top:6px"><button class="btn" id="saveNotes" ${state.workspace ? "" : "disabled"}>Save notes</button><span class="hint wrap-any" id="notesPath" style="margin:0"></span></div>
    <div class="group-head" style="padding-left:2px">Always allowed in this session${allowPausedNote()}</div>
    <div class="hint" id="allowList">${(state.allow || []).length ? state.allow.map((r, i) => `<span class="allow-chip"><code>${esc(r.tool === "github" ? "gh " + r.prefix : r.prefix)}</code><button class="icon-btn sm" data-unallow="${i}" title="Ask again for these">${icon("x")}</button></span>`).join(" ") : "Nothing. Tick “always allow” when approving a command to skip asking for it in this session."}</div>
    <div class="group-head" style="padding-left:2px">Token usage</div><div id="usageTable" class="hint">—</div>
    <div class="group-head" style="padding-left:2px">Analysers (run_checks)</div>
    <div class="hint">${(w?.checks || []).length ? w.checks.map((c) => `<span class="mono">${esc(c.name)}</span> <span class="muted">${esc(c.kind)}</span>`).join(" · ") : "None detected. Install ruff / mypy / pyright, eslint / tsc, gitleaks, semgrep… and codepilot uses them automatically."}</div>
    <div class="group-head" style="padding-left:2px">Modes</div>
    ${(w?.modes || []).map((m) => `<div class="hint" style="margin:3px 0"><b style="color:var(--fg-2)">${esc(m.label)}</b>${m.builtin ? "" : ' <span class="proj">custom</span>'} — ${esc(m.description)}</div>`).join("")}
    <div class="hint">Add your own in <span class="mono">~/.codepilot/modes/*.md</span> or <span class="mono">.codepilot/modes/</span>.</div>
    <div class="group-head" style="padding-left:2px">Skills</div>
    ${(w?.skills || []).map((s) => `<div class="hint" style="margin:3px 0"><b class="mono" style="color:var(--fg-2)">${esc(s.name)}</b> — ${esc(s.description)}</div>`).join("") || `<div class="hint">—</div>`}
    <div class="group-head" style="padding-left:2px">Steering (always on)</div>
    <div class="hint">${w?.instructions ? `<pre class="mono" style="white-space:pre-wrap;margin:0;font-size:var(--fs-sm)">${esc(w.instructions)}</pre>` : "None yet."} <a href="#" id="memSteering">Manage in the Steering view</a></div>`;
  $("#memSteering") && ($("#memSteering").onclick = (e) => { e.preventDefault(); setView("steering"); });
  renderUsage(state.usage);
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
