"use strict";
// The memories codepilot keeps (spec workspace-memory): each one's line in the chat ("Remembered (correction,
// everywhere): …" with Show, Edit, Move, Forget and Undo; Keep and Discard while it waits), the chip for a memory it
// read, a memory's file in a tab, and the Memories section of the Memory view (memoryview.js draws the section; this
// fills it), with Tidy (5.2) and Promote (6.1, 6.2). Loaded after app.js and using its helpers. The server names a
// change by its id, never by a path.

const MEM_KINDS = { you: "about you", correction: "correction", fact: "project fact", lesson: "lesson", pointer: "pointer" };
const MEM_KIND_HEADS = { you: "About you", correction: "Corrections", fact: "Project facts", lesson: "Lessons", pointer: "Pointers" };
const MEM_SCOPES = { everywhere: "everywhere", project: "this project" };
const MEM_ONE_PLACE = { you: "everywhere", fact: "project", pointer: "project" }; // these kinds can't be moved
const MEM_MODES = [["on", "On", "Kept at once and shown in the chat, with Undo."],
  ["ask", "Ask first", "Each waits in the chat for Keep or Discard."], ["off", "Off", "Nothing is kept, and codepilot is given none."]];
const MEM_ACT_LABEL = { show: "Show", edit: "Edit", forget: "Forget", undo: "Undo", keep: "Keep", discard: "Discard", promote: "Promote" };
const MEM_FORGET_LABEL = { keep: "Forget", discard: "Leave it" }; // a tidy turn's removal waiting for you
const MEM_UNUSED = "Not read in 90 days. Tidy can propose removing it; nothing is removed without you.";

// The Memories section's state: the list as the server last sent it, and what you were doing (kept across redraws).
const memState = { sid: null, list: null, dirty: true, search: "", open: null, add: null };
const memLines = new WeakMap(); // a line in the chat -> what it shows

const memPost = (body) => api(`/api/sessions/${state.sid}/memory`, { method: "POST", body });
const memLabel = (m) => `${MEM_KINDS[m.kind] || m.kind}, ${MEM_SCOPES[m.scope] || m.scope}`;
const memOther = (scope) => (scope === "everywhere" ? "project" : "everywhere");
const memKey = (m) => `${m.scope}/${m.name}`;
function memNameFrom(text) {
  let name = "";
  for (const w of (String(text).toLowerCase().match(/[a-z0-9]+/g) || []).slice(0, 6)) {
    if (name.length + w.length + 1 > 60) break;
    name = name ? `${name}-${w}` : w;
  }
  return name;
}

// A change made anywhere changes the list: keep the one the server sent back, else fetch it when next shown.
function memSetList(list) {
  if (list) { memState.list = list; memState.sid = state.sid; memState.dirty = false; } else memState.dirty = true;
  if ($("#memList")) renderMemory(); // memoryview.js: the section's count too; what you were typing in keeps its caret
}

// -- the chat ----------------------------------------------------------------------------------------------------------

const MEM_TOOLS = new Set(["remember", "forget", "read_memory"]);

function onMemoryEvent(ev, replay) {
  endText();
  let el;
  if (ev.action === "read") {
    el = add(`<div class="skill-chip mem-chip" title="A memory codepilot read in full">${icon("brain")}memory: ${esc(ev.memory.name)}</div>`);
  } else {
    el = add(`<div class="mem-line" data-name="${esc(ev.memory.name)}"></div>`);
    const forgotten = ev.action === "pending" && ev.forget && ev.status === "kept"; // (a reload: accepted since)
    memLines.set(el, { action: forgotten ? "forgotten" : ev.action, status: forgotten ? "done" : ev.status || "done",
      memory: { ...ev.memory }, change: ev.change?.id || null, pending: ev.pending || null, prev: null,
      forget: !!ev.forget, reason: ev.reason || "", updates: ev.updates || "" });
    drawMemLine(el);
  }
  // Said once: the line takes the place of its step's row, as a change's card does (steps.js). Not explore's row: a
  // memory it read is shown after it.
  const step = ev.step && state.toolEls.get(ev.step);
  if (step?.isConnected && MEM_TOOLS.has(step.querySelector(".traw code")?.textContent)) step.replaceWith(el);
  if (!replay) memSetList(null);
}

function drawMemLine(el) {
  const st = memLines.get(el), m = st.memory;
  let what, acts = [], note = "", labels = MEM_ACT_LABEL;
  if (st.status === "undone") what = `Undone: ${m.description || m.name}`;
  else if (st.status === "discarded") what = st.forget ? `Left as it is: ${m.name}` : `Not kept: ${m.description}`;
  else if (st.action === "pending" && st.status === "waiting" && st.forget) {
    what = `Wants to forget (${memLabel(m)}): ${m.name}${st.reason ? ` · ${st.reason}` : ""}`; acts = ["keep", "discard"]; labels = MEM_FORGET_LABEL;
  } else if (st.action === "pending" && st.status === "waiting") {
    what = `Wants to ${st.updates ? `update ${st.updates}` : "remember"} (${memLabel(m)}): ${m.description}`; acts = ["keep", "discard"];
  }
  else if (st.action === "forgotten") { what = `Forgot (${memLabel(m)}): ${m.name}`; acts = st.change ? ["undo"] : []; }
  else {
    what = `${st.action === "updated" ? "Updated" : "Remembered"} (${memLabel(m)}): ${m.description}`;
    if (st.status === "gone") note = "no longer kept: forgotten or moved since";
    else acts = ["show", "edit", ...(MEM_ONE_PLACE[m.kind] ? [] : ["move"]), st.action === "updated" ? "undo" : "forget"];
  }
  el.dataset.scope = m.scope;
  el.innerHTML = `${icon("brain")}<span class="mem-what">${esc(what)}</span>${note ? `<span class="muted mem-note">· ${esc(note)}</span>` : ""}
    <span class="mem-acts">${acts.map((a) => `<button class="btn sm ghost" data-mem-act="${a}">${esc(a === "move" ? `Move to ${MEM_SCOPES[memOther(m.scope)]}` : labels[a])}</button>`).join("")}</span>`;
}

$("#transcript").addEventListener("click", async (e) => {
  const b = e.target.closest(".mem-line [data-mem-act]"); if (!b) return;
  const el = b.closest(".mem-line"), st = memLines.get(el), m = st.memory, what = b.dataset.memAct;
  if (what === "show" || what === "edit") return openMemoryFile(m.scope, m.name, what === "edit");
  b.disabled = true;
  try {
    let next = st;
    if (what === "move") {
      const d = await memPost({ action: "move", name: m.name, scope: m.scope, to: memOther(m.scope) });
      next = { ...st, memory: { ...m, scope: memOther(m.scope) } }; memSetList(d.list);
    } else if (what === "forget") {
      const d = await memPost({ action: "forget", name: m.name, scope: m.scope });
      next = { action: "forgotten", status: "done", memory: m, change: d.change.id, pending: null, prev: st }; memSetList(d.list);
    } else if (what === "undo") {
      const d = await memPost({ action: "undo", change: st.change });
      next = st.prev || { ...st, status: "undone" }; memSetList(d.list); // Forget here, then Undo: the line as it was
    } else if (what === "keep") {
      const d = await memPost({ action: "keep", pending: st.pending });
      next = st.forget ? { ...st, action: "forgotten", status: "done", change: d.change.id } // Undo: "Undone"
        : { ...st, action: "saved", status: "kept", change: d.change.id };
      memSetList(d.list);
    } else if (what === "discard") {
      const d = await memPost({ action: "discard", pending: st.pending });
      next = { ...st, status: "discarded" }; memSetList(d.list);
    }
    memLines.set(el, next); drawMemLine(el);
  } catch (err) { b.disabled = false; toast(err.message, true); }
});

// -- a memory's file in a tab (outside the workspace, as a global steering doc is) -------------------------------------

async function openMemoryFile(scope, name, edit) {
  if (!state.sid) return;
  const url = `/api/sessions/${state.sid}/memory/file?scope=${encodeURIComponent(scope)}&name=${encodeURIComponent(name)}`;
  try {
    const d = await api(url);
    const id = `memory:${scope}:${name}`;
    openTab({ id, kind: "file", path: `${scope === "everywhere" ? "memory (everywhere)" : "memory (this project)"}/${d.label}`,
      title: d.label, tip: d.path, content: d.content, mtime: d.mtime, view: edit ? null : "preview", editing: false,
      draft: null, dirty: false, outside: {
        save: (tab, force) => api(`/api/sessions/${state.sid}/memory/file`, { method: "PUT",
          body: { scope, name, content: tab.draft, base_mtime: tab.mtime, force } }).then((r) => { memSetList(null); return r; }),
        reload: () => openMemoryFile(scope, name, false),
      } });
    if (edit) editFile(id);
  } catch (err) { toast(err.message, true); }
}

// -- the Memory view's Memories section (4.3) --------------------------------------------------------------------------

function renderMemories() {
  if (!$("#memList")) return;
  if (memState.sid !== state.sid) { memState.list = null; memState.open = null; memState.dirty = true; }
  drawMemories();
  if (state.sid && memState.dirty && !memState.loading) {
    memState.loading = true;
    const sid = state.sid;
    api(`/api/sessions/${sid}/memory`).then((d) => { if (state.sid === sid) memSetList(d); })
      .catch((err) => toast(err.message, true)).finally(() => { memState.loading = false; });
  }
}

function memMatches(m, q) {
  return !q || [m.name, m.description, m.text, m.why, m.how].some((v) => (v || "").toLowerCase().includes(q));
}

function memRowHtml(m) {
  const key = memKey(m), open = memState.open === key;
  const meta = m.error ? `<span class="mem-bad">Can't be used: ${esc(m.error)}</span>`
    : `<span class="mem-meta mono">${esc(m.name)} · ${esc(m.updated || "")}</span>${m.stale.length ? `<span class="mem-stale" title="${esc("Not found: " + m.stale.join(", "))}">may be out of date</span>` : ""}${m.unused ? `<span class="mem-unused" title="${esc(MEM_UNUSED)}">unused for 90 days</span>` : ""}`;
  const row = `<div class="mem-row${open ? " open" : ""}" data-name="${esc(m.name)}" data-scope="${esc(m.scope)}" aria-expanded="${open}">
    <span class="mem-desc">${esc(m.description || m.name)}</span>${meta}</div>`;
  if (!open || m.error) return row;
  const body = [m.text, m.why && `**Why:** ${m.why}`, m.how && `**How to apply:** ${m.how}`].filter(Boolean).join("\n\n");
  const acts = ["edit", ...(MEM_ONE_PLACE[m.kind] ? [] : ["move"]), "promote", "forget"];
  const tips = { promote: `Make it a steering doc in ${m.scope === "everywhere" ? "~/.codepilot/steering/" : ".codepilot/steering/"}, loaded when its description matches the task; the memory goes once it is saved` };
  return row + `<div class="mem-detail" data-key="${esc(key)}"><div class="md">${md(body)}</div>
    ${m.stale.length ? `<div class="hint">Not found in this session's folders: ${m.stale.map((p) => `<code>${esc(p)}</code>`).join(", ")}</div>` : ""}
    <div class="hint">${esc(MEM_KINDS[m.kind])} · saved ${esc(m.created)}${m.used ? ` · last read ${esc(m.used)}` : ""}</div>
    <div class="mem-acts">${acts.map((a) => `<button class="btn sm" data-mem-act="${a}"${tips[a] ? ` title="${esc(tips[a])}"` : ""}>${a === "promote" ? icon("up") : ""}${esc(a === "move" ? `Move to ${MEM_SCOPES[memOther(m.scope)]}` : MEM_ACT_LABEL[a])}</button>`).join("")}</div></div>`;
}

function memGroupHtml(scope, title, rows) {
  const kinds = Object.keys(MEM_KINDS).map((k) => [k, rows.filter((m) => m.kind === k)]).filter(([, r]) => r.length);
  const odd = rows.filter((m) => !MEM_KINDS[m.kind]); // a file that can't be used, with no kind to file it under
  return `<div class="mem-group" data-scope="${scope}"><div class="mem-group-head">${esc(title)} <span class="mem-count">${rows.length}</span></div>
    ${kinds.map(([k, r]) => `<div class="mem-kind" data-kind="${k}"><div class="mem-kind-head"><span class="mem-kind-name">${MEM_KIND_HEADS[k]}</span> <span class="mem-count">${r.length}</span></div>${r.map(memRowHtml).join("")}</div>`).join("")}
    ${odd.length ? `<div class="mem-kind" data-kind=""><div class="mem-kind-head"><span class="mem-kind-name">Can't be used</span> <span class="mem-count">${odd.length}</span></div>${odd.map(memRowHtml).join("")}</div>` : ""}
    ${rows.length ? "" : `<div class="hint">None yet.</div>`}</div>`;
}

function memAddHtml() {
  const a = memState.add, list = memState.list, fixed = MEM_ONE_PLACE[a.kind];
  const opt = (v, label, sel) => `<option value="${v}"${v === sel ? " selected" : ""}>${esc(label)}</option>`;
  return `<form id="memAddForm" class="mem-form" novalidate>
    <label>Kind <select class="field" name="kind">${Object.keys(MEM_KINDS).map((k) => opt(k, MEM_KIND_HEADS[k].replace(/s$/, ""), a.kind)).join("")}</select></label>
    <label>Where <select class="field" name="scope"${fixed ? " disabled" : ""}>${opt("everywhere", "Everywhere", a.scope)}${list?.project ? opt("project", "This project", a.scope) : ""}</select></label>
    <label>Description <input class="field" name="description" value="${esc(a.description)}" placeholder="One line: what it says"></label>
    <label>Name <input class="field mono" name="name" value="${esc(a.name)}" placeholder="lower-case-words"></label>
    <label>Memory <textarea class="field" name="text" rows="3">${esc(a.text)}</textarea></label>
    <label class="mem-why"${["correction", "lesson"].includes(a.kind) ? "" : " hidden"}>Why it holds <textarea class="field" name="why" rows="2">${esc(a.why)}</textarea></label>
    <label class="mem-why"${["correction", "lesson"].includes(a.kind) ? "" : " hidden"}>How to apply it <textarea class="field" name="how" rows="2">${esc(a.how)}</textarea></label>
    <div id="memAddError" class="mem-err" role="alert">${esc(a.error || "")}</div>
    <div class="mem-acts"><button class="btn primary" id="memAddSave" type="submit">Save</button><button class="btn" id="memAddCancel" type="button">Cancel</button></div></form>`;
}

// What has focus in the section, to put it back after a redraw: a row, a field (with its caret), or a button.
function memFocus(box) {
  const el = box.contains(document.activeElement) ? document.activeElement : null;
  if (!el) return null;
  const row = el.closest(".mem-row");
  const sel = row ? `.mem-row[data-name="${CSS.escape(row.dataset.name)}"][data-scope="${CSS.escape(row.dataset.scope)}"]`
    : el.id ? `#${CSS.escape(el.id)}` : el.name ? `#memAddForm [name="${CSS.escape(el.name)}"]`
      : el.dataset.mode ? `.mem-mode [data-mode="${el.dataset.mode}"]` : null;
  return sel && { sel, start: el.selectionStart ?? null, end: el.selectionEnd ?? null };
}
function memRefocus(box, f) {
  const el = f && box.querySelector(f.sel); if (!el) return;
  el.focus({ preventScroll: true });
  if (f.start != null && el.setSelectionRange) el.setSelectionRange(f.start, f.end);
}

function drawMemories() {
  const box = $("#memList"); if (!box) return;
  if (!state.sid) { box.innerHTML = `<div class="hint">Open a session to see what codepilot remembers.</div>`; return; }
  const list = memState.list;
  if (!list) { box.innerHTML = `<div class="hint">Loading…</div>`; return; }
  const f = memFocus(box);
  box.innerHTML = `
    <div class="mem-mode" role="group" aria-label="Keep memories">${MEM_MODES.map(([v, label, tip]) => `<button class="btn sm" data-mode="${v}" aria-pressed="${list.mode === v}" title="${esc(tip)}">${label}</button>`).join("")}</div>
    <div class="hint">${esc(MEM_MODES.find(([v]) => v === list.mode)?.[2] || "")}</div>
    <div class="mem-tools"><input class="field" id="memSearch" type="search" placeholder="Search memories" aria-label="Search memories" value="${esc(memState.search)}">
      <button class="btn" id="memAddBtn" type="button">${icon("plus")}Add memory</button>
      <button class="btn" id="memReflect" type="button" title="Ask codepilot to look back over this session and keep at most five memories (/reflect)">${icon("sparkle")}Reflect on this session</button>
      ${memTidyButton(list)}</div>
    ${memTidyHint(list.tidy)}
    ${memState.add ? memAddHtml() : ""}
    <div id="memRows"></div>`;
  drawMemRows();
  memRefocus(box, f);
}

// Tidy (5.2): offered when memories are left out of what codepilot is given, or 30 were saved since the last tidy.
function memTidyButton(list) {
  const t = list.tidy || {}, off = list.mode === "off";
  const tip = off ? "Memory is off" : "Ask codepilot to propose merges, rewrites and removals, for you to accept one by one (/tidy)";
  return `<button class="btn${t.due ? " due" : ""}" id="memTidy" type="button" title="${esc(tip)}"${off ? " disabled" : ""}>${icon("list")}Tidy</button>`;
}
function memTidyHint(t) {
  if (!t) return "";
  const why = [t.left_out ? `${t.left_out} left out of what codepilot is given` : "",
    t.since_tidy >= 30 ? `${t.since_tidy} memories saved since the last tidy` : "",
    t.unused?.length ? `${t.unused.length} unused for 90 days` : ""].filter(Boolean);
  return why.length ? `<div class="hint mem-tidy-due${t.due ? " due" : ""}" id="memTidyDue">${t.due ? "Tidy is due" : "Tidy"}: ${esc(why.join("; "))}.</div>` : "";
}

// Promote (6.1, 6.2): a project memory's steering doc waits in Review; a global one's opens as a draft to save.
async function memPromote(m) {
  try {
    const d = await memPost({ action: "promote", name: m.name, scope: m.scope });
    memSetList(d.list);
    if (d.proposal) {
      state.proposals.set(d.proposal.id, d.proposal); renderProposalList(); renderReviewBar(); openReview(d.proposal.id);
      toast(`Review ${d.proposal.path}: once you apply it, the memory ${m.name} is forgotten`);
    } else if (d.draft) memPromoteDraft(m, d.draft);
  } catch (err) { toast(err.message, true); }
}
function memPromoteDraft(m, d) {
  const id = "global:" + d.name;
  openTab({ id, kind: "file", path: d.label, title: `${d.name}.md`, tip: d.path, content: "", mtime: "0", editing: false,
    draft: d.content, dirty: true, outside: {
      // Saved through the Steering view's endpoint: "0" never matches, so a doc made meanwhile is a conflict to confirm.
      save: async (tab, force) => {
        const r = await api("/api/steering/global", { method: "PUT", body: { name: d.name, content: tab.draft, base_mtime: "0", force } });
        tab.outside = null; tab.global = d.name; tab.tip = d.path; // an ordinary global steering doc from now on
        memForgetPromoted(m, d.label);
        return r;
      },
      reload: () => openGlobalSteering(d.name, true),
    } });
  editFile(id);
}
function memSaidPromoted(name, label, change) {
  memSetList(null);
  toast(`${name} is ${label} now: the memory is forgotten`, false, { label: "Undo", run: () => memAct(() => memPost({ action: "undo", change })) });
}
function memForgetPromoted(m, label) {
  memPost({ action: "forget", name: m.name, scope: m.scope }).then((d) => { memSetList(d.list); memSaidPromoted(m.name, label, d.change.id); })
    .catch((err) => toast(err.message, true));
}
window.memoryPromoted = (r) => memSaidPromoted(r.name, r.path, r.change); // app.js: a promotion applied in Review

// The list itself: search redraws only this, so the search box keeps its caret as you type.
function drawMemRows() {
  const rows = $("#memRows"), list = memState.list; if (!rows || !list) return;
  const f = memFocus(rows);
  const q = memState.search.trim().toLowerCase();
  const shown = list.memories.filter((m) => memMatches(m, q));
  rows.innerHTML = `
    ${list.left_out ? `<div class="hint mem-left">${list.left_out} older memories aren't given to codepilot at the start of a session: they're over its budget. It can still read one by name.</div>` : ""}
    ${list.pending.length ? `<div class="mem-group" data-scope="pending"><div class="mem-group-head">Waiting for you <span class="mem-count">${list.pending.length}</span></div>
      ${list.pending.map((p) => { const gone = p.action === "forget", l = gone ? MEM_FORGET_LABEL : MEM_ACT_LABEL;
        return `<div class="mem-pending" data-pending="${esc(p.id)}"><span class="mem-desc">${esc(gone ? `Forget ${p.memory.name}` : p.memory.description)}</span>
        <span class="mem-meta">${esc(memLabel(p.memory))}${p.updates ? ` · updates ${esc(p.updates)}` : ""}${gone && p.reason ? ` · ${esc(p.reason)}` : ""}</span>
        <span class="mem-acts"><button class="btn sm" data-mem-act="keep">${l.keep}</button><button class="btn sm ghost" data-mem-act="discard">${l.discard}</button></span></div>`; }).join("")}</div>` : ""}
    ${memGroupHtml("everywhere", "Everywhere", shown.filter((m) => m.scope === "everywhere"))}
    ${list.project ? memGroupHtml("project", `This project (${list.project.name})`, shown.filter((m) => m.scope === "project")) : ""}`;
  memRefocus(rows, f);
}

async function memAct(fn, done) {
  try { const d = await fn(); memSetList(d.list); done?.(d); } catch (err) { toast(err.message, true); }
}

function memoryAdd(text) { // /remember <text>, and Add memory: the form, filled in
  const proj = !!memState.list?.project || !!state.workspace;
  memState.add = { kind: proj ? "fact" : "correction", scope: proj ? "project" : "everywhere", name: memNameFrom(text || ""),
    named: false, description: (text || "").slice(0, 200), text: text || "", why: "", how: "", error: "" };
  setView("memory");
  const sec = $("#memoryView details.mem-sec[data-sec=memories]"); if (sec && !sec.open) sec.open = true;
  renderMemories();
  $("#memAddForm [name=description]")?.focus();
}

$("#memoryView").addEventListener("input", (e) => {
  if (e.target.id === "memSearch") { memState.search = e.target.value; drawMemRows(); return; }
  const f = e.target.closest("#memAddForm"); if (!f || !memState.add) return;
  const a = memState.add, k = e.target.name;
  if (k in a) a[k] = e.target.value;
  if (k === "name") a.named = !!e.target.value;
  if (k === "description" && !a.named) { a.name = memNameFrom(e.target.value); f.querySelector("[name=name]").value = a.name; }
});
$("#memoryView").addEventListener("change", (e) => {
  if (e.target.closest("#memAddForm") && e.target.name === "kind") {
    const a = memState.add; a.kind = e.target.value;
    if (MEM_ONE_PLACE[a.kind]) a.scope = MEM_ONE_PLACE[a.kind];
    drawMemories(); $("#memAddForm [name=kind]")?.focus();
  } else if (e.target.closest("#memAddForm") && e.target.name === "scope") memState.add.scope = e.target.value;
});
$("#memoryView").addEventListener("submit", (e) => {
  if (e.target.id !== "memAddForm") return;
  e.preventDefault();
  const a = memState.add;
  memPost({ action: "add", memory: { kind: a.kind, scope: a.scope, name: a.name, description: a.description, text: a.text, why: a.why, how: a.how } })
    .then((d) => { memState.add = null; memSetList(d.list); toast(`Remembered ${d.change.name}`); })
    .catch((err) => { a.error = err.message; const el = $("#memAddError"); if (el) el.textContent = err.message; });
});
$("#memoryView").addEventListener("click", (e) => {
  if (!e.target.closest("#memList")) return;
  const mode = e.target.closest(".mem-mode [data-mode]");
  if (mode) return memAct(() => api("/api/memory/settings", { method: "PUT", body: { mode: mode.dataset.mode } })
    .then((s) => ({ list: { ...memState.list, mode: s.mode } })));
  if (e.target.closest("#memAddBtn")) { if (!memState.add) memoryAdd(""); else drawMemories(); return; }
  if (e.target.closest("#memReflect")) { setInput("/reflect"); send(); return; } // the reflect skill (3.3)
  if (e.target.closest("#memTidy")) { setInput("/tidy"); send(); return; } // the tidy skill (5.2)
  if (e.target.closest("#memAddCancel")) { memState.add = null; drawMemories(); return; }
  const b = e.target.closest("[data-mem-act]");
  const pending = b?.closest(".mem-pending");
  if (pending) return memAct(() => memPost({ action: b.dataset.memAct, pending: pending.dataset.pending }));
  const detail = b?.closest(".mem-detail");
  if (detail) {
    const m = memState.list.memories.find((x) => memKey(x) === detail.dataset.key); if (!m) return;
    if (b.dataset.memAct === "edit") return openMemoryFile(m.scope, m.name, true);
    if (b.dataset.memAct === "promote") return memPromote(m);
    if (b.dataset.memAct === "move") return memAct(() => memPost({ action: "move", name: m.name, scope: m.scope, to: memOther(m.scope) }),
      () => { memState.open = memKey({ ...m, scope: memOther(m.scope) }); drawMemories(); });
    if (b.dataset.memAct === "forget") return memAct(() => memPost({ action: "forget", name: m.name, scope: m.scope }),
      (d) => toast(`Forgot ${m.name}`, false, { label: "Undo", run: () => memAct(() => memPost({ action: "undo", change: d.change.id })) }));
  }
  const row = e.target.closest(".mem-row");
  if (row) { const key = memKey(row.dataset); memState.open = memState.open === key ? null : key; drawMemRows(); }
});
