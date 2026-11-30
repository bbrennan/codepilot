"use strict";
// Steps in plain words: each tool call in the chat reads as a verb and its object ("Read agent/core.py", "Ran the
// tests"), not as a tool name and its JSON, which stay one click away in the row. Live and on reload alike, since both
// go through toolEl. A tool without a phrasing here still reads "Used <tool> …".

const base_ = (p) => String(p || "").replace(/\/+$/, "").split("/").pop();
const firstLine = (s) => String(s || "").split("\n")[0].trim();
const STEP_TEXT = {
  open_workspace: (i) => ["Opened", base_(i.path)],
  list_files: (i) => ["Listed", `${i.pattern ? i.pattern + " " : ""}files in ${!i.path || i.path === "." ? "the workspace" : i.path}`],
  // Without end_line, read_file reads a window from start_line, not the rest of the file: say "from line", not "–end".
  read_file: (i) => ["Read", i.path + (i.end_line ? ` lines ${i.start_line || 1}–${i.end_line}`
    : i.start_line > 1 ? ` from line ${i.start_line}` : "")],
  read_notebook: (i) => ["Read", i.path + (i.cells ? ` cells ${i.cells}` : "") + (i.outputs === "full" ? " with its outputs" : "")],
  search_code: (i) => ["Searched for", i.pattern + (i.path && i.path !== "." ? ` in ${i.path}` : "")],
  git: (i) => ["Ran", `git ${i.args || ""}`.trim()],
  explore: (i) => ["Explored:", firstLine(i.task)],
  run_tests: (i) => ["Ran the tests", i.args || ""],
  run_checks: (i) => [i.kind && i.kind !== "all" ? `Ran the ${i.kind} checks` : "Ran the checks", i.paths || ""],
  run_command: (i) => ["Ran", firstLine(i.command) + (String(i.command || "").includes("\n") ? " …" : "")],
  list_traces: () => ["Listed the traces", ""],
  trace_outline: (i) => ["Outlined the trace", i.path],
  search_traces: (i) => ["Searched the traces for", i.query],
  read_trace: (i) => ["Read the trace", i.path],
  write_scratch: (i) => ["Wrote a scratch file", i.name],
  propose_edit: (i) => [i.old_text === "" ? "Proposed a new file" : "Proposed a change to", i.path],
  edit_notebook: (i) => i.action === "insert" ? ["Proposed new cells in", i.path]
    : [i.action === "delete" ? "Proposed deleting" : "Proposed a change to", `${i.path} cell ${i.cell}`],
  update_plan: (i) => Array.isArray(i.items)
    ? ["Updated the plan", `${i.items.filter((x) => x.status === "done").length} of ${i.items.length} done`]
    : ["Updated the plan", ""],
  load_skill: (i) => ["Loaded the skill", i.name],
  recall: (i) => ["Recalled", i.query],
  write_spec: (i) => ["Wrote", `${i.doc || "spec"}.md · ${String(i.content || "").split("\n").length} lines`],
  update_task: (i) => [`Marked task ${i.task}`, String(i.status || "").replace("_", " ")],
  verify_changes: () => ["Verified the pending changes", ""],
  view_image: (i) => ["Looked at", /^https?:/i.test(i.source || "") ? i.source : base_(i.source)],
  remember: (i) => [i.updates ? "Updated the memory" : "Remembered", i.updates || i.name], // memories.js adds its line
  read_memory: (i) => ["Read the memory", i.name],
  forget: (i) => ["Forgot the memory", i.name],
  library_docs: (i) => ["Looked up", `${i.library} docs`],
  web_fetch: (i) => ["Fetched", i.url],
  web_search: (i) => ["Searched the web for", i.query],
  github: (i) => ["Ran", `gh ${String(i.args || "").replace(/^gh /, "")}`],
  cloudwatch_logs: (i) => ["Searched the logs in", i.log_group],
};

// [verb, object] for a tool call. The object may be "" (nothing more to say).
function stepText(name, input) {
  const phrase = STEP_TEXT[name];
  if (phrase && input) {
    try {
      const [verb, object] = phrase(input);
      return [verb, String(object ?? "")];
    } catch { /* odd arguments: fall through to the generic form */ }
  }
  return [`Used ${name}`, input ? argSummary(name, input) : ""];
}

// A step that waits for your approval says so ("Wants to run rm -rf build"), with no spinner: nothing runs yet. Approved,
// it reads as any step ("Ran …"); denied, it says it didn't run, with a neutral mark rather than an error's, live and on
// reload alike (agent.py stores a denied call's result starting with DECLINED). Only the row's verb and status change.
const WAITING_TEXT = {
  run_command: () => "Wants to run",
  github: () => "Wants to run",
  run_tests: () => "Wants to run the tests",
  run_checks: (i) => i.kind && i.kind !== "all" ? `Wants to run the ${i.kind} checks` : "Wants to run the checks",
  open_workspace: () => "Wants to open",
};
const DECLINED = "The user declined this tool call";
const waitingVerb = (tool) => (WAITING_TEXT[tool.name] || (() => `Wants to use ${tool.name}`))(tool.input || {});
const stepVerb = (el) => el.querySelector(":scope > summary .tverb");
const stepStatus = (el) => el.querySelector(":scope > summary .st");

function stepWaiting(el, tool) {
  if (!el) return;
  if (!el.classList.contains("waiting")) el.dataset.verb = stepVerb(el).textContent;
  el.classList.add("waiting");
  stepVerb(el).textContent = waitingVerb(tool);
  stepStatus(el).className = "st waiting"; stepStatus(el).innerHTML = icon("alert");
}
function stepApproved(el) {
  if (!el?.classList.contains("waiting")) return;
  el.classList.remove("waiting");
  stepVerb(el).textContent = el.dataset.verb;
  stepStatus(el).className = "st"; stepStatus(el).innerHTML = '<span class="spinner"></span>';
}
function stepDenied(el, tool) {
  if (!el) return;
  el.classList.remove("waiting"); el.classList.add("denied");
  stepVerb(el).textContent = waitingVerb(tool).replace(/^Wants to /, "Didn't ");
  stepStatus(el).className = "st denied"; stepStatus(el).innerHTML = icon("x");
}
// A result that says the call was declined: the row reads as denied. True when it was one.
function deniedResult(el, ev) {
  if (!ev.is_error || !String(ev.output).startsWith(DECLINED)) return false;
  stepDenied(el, ev);
  return true;
}

// One row per change: a propose_edit step that made a change gives its place to the change's own row (file, +/−,
// Apply/Reject), which says what the step would. Live, the change arrives before the step's result; on reload, after
// it; so whichever comes second makes the swap. Anything the result adds after its first line (what the checks found
// after an auto-apply, a package that doesn't exist) moves into the change row. A step that failed stays, error and all.
function changeStepDone(el, ev) {
  const m = ["propose_edit", "edit_notebook"].includes(ev.name) && !ev.is_error && /^(?:Proposed|Applied) change #(\d+)[^\n]*\n?([\s\S]*)/.exec(ev.output);
  if (!m) return;
  el.dataset.change = m[1]; el.dataset.note = readerNote(m[2]);
  foldChangeStep(m[1]);
}
// What a result says to you: without the steering docs added for the model (agent.py's _exec), which the "steering: …"
// chip already names.
function readerNote(text) {
  return String(text).replace(/<steering\b[^>]*>[\s\S]*?<\/steering>/g, "")
    .replace(/^Follow the steering above when working on these files\.$/m, "").trim();
}
function foldChangeStep(id) {
  const step = document.querySelector(`${CHAT_AND_PROGRESS} details.tool[data-change="${id}"]`);
  const card = document.querySelector(`${CHAT_AND_PROGRESS} .card.prop[data-prop="${id}"]`);
  if (!step || !card) return;
  if (step.dataset.note) card.insertAdjacentHTML("beforeend", `<pre class="step-note">${esc(step.dataset.note)}</pre>`);
  if (step.dataset.filed) { card.dataset.filed = "1"; card._turn = step._turn; } // filed in a task card: so is the change
  step.replaceWith(card);
}

// Reads grouped: read-only steps in a row (nothing between them but thinking) fold into one row that says what they did
// ("Read 3 files, searched twice") and opens to the steps. An error never folds: it stands alone and splits the run.
// Live, several calls made at once arrive before their results, so a group can exist before one of its steps fails.
const READ_STEPS = new Set(["read_file", "read_notebook", "list_files", "search_code", "git", "list_traces", "trace_outline",
  "search_traces", "read_trace", "recall"]);
const TRACE_STEPS = ["list_traces", "trace_outline", "search_traces", "read_trace"];
const times = (n) => n === 1 ? "once" : n === 2 ? "twice" : `${n} times`;

// One file however the path was spelled ("a.py", "./a.py", the full path, " x/../a.py"), as read_file resolves it.
function fileKey(path) {
  let p = String(path || "").trim();
  const root = String(state.workspace || "").replace(/\/+$/, "");
  if (root && (p === root || p.startsWith(root + "/"))) p = p.slice(root.length);
  const out = [];
  for (const seg of p.split("/")) { if (seg === "..") out.pop(); else if (seg && seg !== ".") out.push(seg); }
  return out.join("/") || ".";
}

// What a run of read-only steps did, in words. Files are counted once each: seven reads of one file read one file.
function readsSummary(steps) {
  const of = (...names) => steps.filter((s) => names.includes(s.dataset.read));
  const parts = [], files = of("read_file", "read_notebook"), keys = new Set(files.map((s) => fileKey(s.dataset.obj)));
  if (files.length) parts.push(keys.size === 1 ? `read ${fileKey(files[0].dataset.obj)}${files.length > 1 ? " " + times(files.length) : ""}` : `read ${keys.size} files`);
  const n = (name) => of(name).length;
  if (n("search_code")) parts.push(`searched ${times(n("search_code"))}`);
  if (n("list_files")) parts.push(n("list_files") === 1 ? "listed a folder" : `listed ${n("list_files")} folders`);
  if (n("git")) parts.push(`ran git ${times(n("git"))}`);
  if (of(...TRACE_STEPS).length) parts.push("looked through the traces");
  if (n("recall")) parts.push(`looked back in the history ${times(n("recall"))}`);
  const said = parts.join(", ");
  return said.charAt(0).toUpperCase() + said.slice(1);
}

const groupSteps = (g) => [...g.querySelectorAll(":scope > .group-steps > details.tool")];
const foldable = (el) => !!el?.matches("details.tool[data-read]") && !el.querySelector(":scope > summary .st.err");

function newReadGroup() {
  const d = document.createElement("div");
  d.innerHTML = `<details class="tool step-group"><summary><span class="ticon">${icon("eye")}</span><span class="tverb"></span>
    <span class="targ"></span><span class="st"></span></summary><div class="group-steps"></div></details>`;
  return d.firstElementChild;
}

// Its words and status follow its steps: spinning while one runs. One step left is no group: unwrap it.
function refreshReadGroup(g) {
  const steps = groupSteps(g);
  if (steps.length < 2) { g.replaceWith(...g.querySelector(":scope > .group-steps").childNodes); return; }
  g.querySelector(":scope > summary .tverb").textContent = readsSummary(steps);
  const running = steps.some((s) => s.querySelector(":scope > summary .st .spinner"));
  g.querySelector(":scope > summary .st").innerHTML = running ? '<span class="spinner"></span>' : icon("check");
  g.querySelector(":scope > summary .st").className = "st" + (running ? "" : " ok");
}

function readStepAdded(el, ev) {
  if (!READ_STEPS.has(ev.name)) return;
  el.dataset.read = ev.name; el.dataset.obj = ["read_file", "read_notebook"].includes(ev.name) ? String(ev.input?.path || "") : "";
  let prev = el.previousElementSibling; const thinking = [];
  while (prev?.matches(".thinking")) { thinking.unshift(prev); prev = prev.previousElementSibling; }
  // Filed under a task card, rows that were apart in the chat (words or a message between them) are next to each other.
  const last = prev?.matches("details.step-group") ? groupSteps(prev).at(-1) : prev;
  if (last && "_tail" in el && last._tail !== el._tail) return;
  let g = prev?.matches("details.step-group") ? prev : null;
  if (!g && foldable(prev)) { g = newReadGroup(); prev.before(g); g.querySelector(".group-steps").append(prev); }
  if (!g) return;
  g.querySelector(":scope > .group-steps").append(...thinking, el);
  refreshReadGroup(g);
}

function readStepDone(el, ev) {
  const g = el.parentElement?.closest("details.step-group");
  if (!g) return;
  if (ev.is_error) { // the failed step stands alone after what came before it; what came after it is a run of its own
    const after = []; for (let n = el.nextSibling; n; n = n.nextSibling) after.push(n);
    g.after(el);
    if (after.length) { const g2 = newReadGroup(); el.after(g2); g2.querySelector(".group-steps").append(...after); refreshReadGroup(g2); }
  }
  refreshReadGroup(g);
}
