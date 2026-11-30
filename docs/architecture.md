# Architecture

codepilot is a small Python app: a model-agnostic agent loop, a set of sandboxed tools, a local web server
with a streaming API, and a single-page IDE front end with no build step.

```
browser (static/index.html, app.js, app.css)
   │  fetch + NDJSON streaming; WebSocket for the terminal; localhost only
   ▼
server.py (Starlette)  ──► agent.py ──► provider: bedrock.py | anthropic_api.py | openai_api.py | ollama.py
   │                          │
   │                          ├─► tools.py ──► files, search (rg), git, tests/commands, traces.py, checks.py,
   │                          │                github.py (gh), scratch, proposals
   │                          ├─► modes.py, skills.py, prompts.py, repomap.py, mentions.py
   ▼                          ▼
store.py (SQLite in ~/.codepilot): sessions, messages, proposals, usage, notes
```

## Modules

| Module | Responsibility |
|---|---|
| `config.py` | Reads `.env` and the environment into a frozen `Config` |
| `agent.py` | The loop: model → tool calls → results → model, with approvals, Stop, the `explore` sub-agent, memory compaction, and the frozen system prompt plus per-turn context |
| `bedrock.py` | Converse streaming, tool use, prompt-cache points, error explanations, TLS |
| `anthropic_api.py` | Anthropic Messages API via the official SDK; adaptive thinking, block binding, fallbacks, caching |
| `openai_api.py` | Chat Completions with function tools via the official SDK; any compatible endpoint |
| `ollama.py` | Local models via Ollama's chat API |
| `tools.py` | Tool definitions, schemas, approval rules, execution and argument coercion |
| `traces.py` | Format-agnostic span extraction from JSON/JSONL traces |
| `checks.py` | Detects and runs linters, type checkers and security scanners; post-apply quick check |
| `github.py` | `gh` command classification (read/write/refused) and execution |
| `gitcmd.py` | What the read-only git tool may run (e.g. `git branch` lists, but never deletes or creates) |
| `gitwork.py` | Your own git actions from the Changes view, never the model's: what changed (each file by its real name, with its kind), for the list and the Explorer's marks; Commit (the ticked files as they are on disk, the message as typed, hooks run, the index put back if git refuses); Discard (back to the last commit, or out of the index). Every path is literal and nothing takes git's optional locks |
| `gitkeep.py` | Discard's kept copy: what it throws away is moved (never read, a link never followed) to codepilot's trash, and Undo puts it back unless the file has changed since |
| `gitstate.py` | The git state in each turn context: upstream, ahead/behind, merge or rebase in progress, conflicts |
| `procenv.py` | How commands run: non-interactive (no editor, prompt, pager or stdin), killed as a process group on timeout |
| `modes.py` | Built-in and custom modes |
| `skills.py` | SKILL.md discovery and slash commands |
| `specs.py` | Specs (Kiro format): phases, approvals, task parsing |
| `task_tree.py` | A spec's tasks as a tree: sub-tasks are the work, and a heading's checkbox follows theirs |
| `spec_profiles.py` | How much review a spec gets (full or quick): what may be written and approved when, and the instructions |
| `spec_reminder.py` | The task reminder during long implementation turns |
| `spec_runs.py` | A spec run's card ("Run all remaining"), kept with the session so a reload draws it where it was |
| `task_tests.py` | A spec task is done when its tests pass: runs the tests a task names before `update_task` ticks it |
| `router.py` | Auto model routing: the per-turn rules, and failed-run detection for the second opinion |
| `steering.py` | Steering docs (Kiro format, plus Cursor, Copilot and other instruction files): discovery, inclusion modes, glob matching, `#[[file:]]` references |
| `memory.py` | Memories (spec workspace-memory): one Markdown file each, with a kind (about you, correction, project fact, lesson, pointer) and a reason, under `~/.codepilot/memory/`: `global/` for every folder, `folders/<slug>-<digest>/` for the session's main folder (the notes file's name, `store.folder_key`), so a session with added folders has one project scope. The folder is the scope, the file name the name, and a file edited by hand is read as it is. The rules (which kinds go where, why and how for a correction or lesson, no secrets or email addresses by `diagnostics.SECRET_PATTERNS`, 2,000 characters), every change and removal copied to `.history/` first so Undo is byte for byte, what a session is given (about you and corrections in full, an index of the rest, the project's winning over a global one, most recently used first within 3,000 tokens), paths that no longer exist, the one-time import of the old notes file, and `settings.json` (On, Ask first, Off) |
| `memory_tools.py` | codepilot's three memory tools (`remember`, `read_memory`, `forget`) on `memory.py`, always in the tool list (with memory Off each refuses), each adding a `memory` event kept with its call so a reload draws its line again, with what became of it; Ask first's waiting memories; what a session is given (`given`, the notes imported first) and told at each message of memories changed since its prompt was frozen (`turn_note`) |
| `memory_moments.py` | Learning at the moments that teach: which tool results mark one (a spec task done, tests or a command working after they failed in the turn, Verify passing after it failed in the session), and the sentence added to that result, at most once a turn (`agent._after_result` calls `apply`), more concrete after something works that had failed; the nudge in the turn context when your message reads like a lasting correction or states a fact (`nudge`, a rule on its words, never in the system prompt); and the memories a summary suggests, taken out of it and left waiting for Keep or Discard (`context.summarize` calls `candidates` and `propose`) |
| `memory_tidy.py` | Tidy: when it is due (memories left out of what a session is given, or 30 saved since the last tidy), the memories unused for 90 days, and a `/tidy` turn: its message lists every memory with its marks, and `agent._start_turn` records it so each `remember` and `forget` in it waits for the user (`memory_tools`) |
| `memory_promote.py` | Promote: a memory as an `auto` steering doc, proposed as a change you review (a project memory, `store.add_proposal` with `source="user"`, recorded in `.promotions/`) and forgotten when the apply endpoint applies it, or as a draft for `~/.codepilot/steering/` (a global one) |
| `memory_routes.py` | The Memory view's endpoints (`server.py` routes them): the list with stale marks and what is waiting, add, move, forget, undo by change id (once), keep and discard, a memory's file read and saved for Show and Edit, and the mode |
| `repomap.py` | Symbol map of the workspace (Python via `ast`, others via regex) |
| `mentions.py` | `@file` references and fuzzy file search |
| `prompts.py` | System prompt text and assembly |
| `context.py` | Context-window management: token estimates, tool-output pruning, summaries, overflow recovery |
| `store.py` | SQLite persistence with additive migrations. An applied change's file before and after (for Undo) is kept once by hash in `texts`, compressed, and one that differs from a near one in one place keeps only that place, so repeated edits to a large file (a notebook) don't cost two copies each |
| `verification.py` | Verification receipts: clone the workspace, re-point copied virtualenvs, apply pending changes, run tests and analysers, and name what newly fails |
| `approval_policy.py` | Which tool calls need a human right now: destructive commands, and sessions that read external content. Advisors feed one `advise` call, so a new check is added, not branched in |
| `deps_guard.py` | Package guard: what a command or manifest edit would install, and what PyPI, npm and crates.io say about it |
| `shellparse.py` | Reads a command line as the shell would: which programs it runs, through chains and wrappers like `sudo` |
| `pricing.py` | Tokens to dollars, shared by the app and the benchmark. A model with no price is unpriced, never $0 |
| `spend.py` | What this has cost, per session, per turn and today, and the optional daily cap |
| `plans.py` | The plan checklist's lifecycle: new, update, complete, clear and restore, the same live and on reload |
| `folders.py` | A session's folders: the main one plus added ones (checking a folder to add, making one main, telling the model) |
| `replace.py` | The Search view's matcher and file list, and Preview replace from the same two: literal unless regex is on, match case, whole word (no letter, digit or `_` either side), line by line with each ending kept; a match's spans for the highlight; a replacement as the user's own changes to review (`source = "user"`), one whole file each, never written there. Not the model's `search_code`, which may use ripgrep |
| `notebook.py` | The Jupyter notebook format, and the only module that knows it. Pure: text in, text or data out. `scan` reads a notebook once and knows where each cell and each cell's `source`, `outputs` and `execution_count` is in the text, so nothing ever rewrites a notebook's JSON; `view` is what the notebook tab draws (images by their own request, never inlined). A file that isn't a notebook (not JSON, a merge conflict, format 3) gets a sentence saying why |
| `notebook_tools.py` | codepilot's two notebook tools. `read_notebook`: cells as `notebook.reading` gives them, and with `outputs="full"` the cells' images attached as `view_image` attaches one. `edit_notebook`: `notebook.splice` and `check`, then the two pieces go to `tools.propose_edit` unchanged, so a cell edit is an ordinary proposal (review, Apply, Undo, auto-apply, Verify, turn undo). The model's `read_file` and `propose_edit` refuse a notebook in front of the code the notebook tool reuses, and a mode that blocks `propose_edit` blocks `edit_notebook` (`modes.py`) |
| `notebook_routes.py` | The notebook's endpoints (`server.py` routes them): the notebook as the page draws it, up to 50 MB; one image of it at a time, served as the raw endpoint serves one (no script can run in the page's origin); your own change to its cells (the same splice and check as codepilot's, written at once, asking first if the file changed since; a delete answers what Undo sends back); and the Changes view's notebook diffs by cell |
| `checkpoints.py` | Turn checkpoints: the changes applied from a message onwards, and undoing them together (guarded like Undo) |
| `static_files.py` | The `/static/` mount: every response says `Cache-Control: no-cache`, so an upgrade's scripts are always fetched together (unchanged ones answer 304). The page (served `no-store`) names each script and stylesheet by its content's version (`/static/steps.js?v=…`), so a copy cached before the header existed can never answer it; the manifest's link stays as it is |
| `server.py` | HTTP API, NDJSON streaming, localhost and CSRF guards, static files, terminal endpoints. Blocking filesystem and git work runs in worker threads so it can't stall streams or terminals |
| `terminal.py` | Server-side terminals: PTY shells with scrollback that outlive the page, bridged to xterm.js over WebSockets |
| `service.py` | `codepilot start/stop/status/logs` (background server) and the macOS launcher (`codepilot app`) |
| `window.py` | macOS app window: bring it back onto a display that's plugged in, and keep a Dock icon that opens it again |
| `bench.py` | Benchmark runner, grading, reports, comparison, task validation |
| `bench_memory.py` | The memory eval (`bench memory`): scripted sessions with planted corrections, facts and lessons, scored on time, late, missed and needless |
| `cli.py` | `serve`, `doctor`, `chat`, `bench` |

## One turn, step by step

1. `POST /api/sessions/{id}/chat` → `Agent.chat()`.
2. Before every model call (step 4 onwards), `context.py` checks the request's estimated size and prunes old
   tool outputs or summarises earlier turns if needed; a 'too long' error triggers one compact-and-retry.
3. The user message is stored, with attachments (`@file` contents, an invoked `/skill`) and a
   `<turn_context>` block (current mode, git state, proposal outcomes) appended.
4. `_loop()` sends the **frozen session system prompt**, the tool specs and the live messages to the
   provider, streaming text to the browser.
5. For each tool call: blocked by mode → error result; needs approval → the turn pauses
   (`approval_needed`) until `POST /approve` resumes it; otherwise the tool runs. Results go back as one
   user message.
6. The loop repeats until the model stops calling tools, the step limit is reached, or the user presses Stop.

Every function in the loop is a generator of **events** (`text`, `thinking`, `tool_call`, `tool_result`,
`proposal`, `approval_needed`, `plan`, `sub_tool`, `workspace`, `usage`, `context`, `notice`, `error`,
`done`, ...). The server streams them as NDJSON; the terminal chat and the benchmark consume the same
stream.

## Messages and providers

Messages are stored in the **Bedrock Converse** shape (`text`, `toolUse`, `toolResult`,
`reasoningContent`). Each provider converts to and from its own wire format, so the agent and storage are
provider-agnostic. Thinking blocks keep their signatures so they can be replayed unchanged.

**Why the system prompt is frozen:** the newest Claude models bind each reasoning block to the exact
conversation prefix that produced it (system prompt, tools, earlier messages), and prompt caching also
needs a stable prefix. So the system prompt is computed once per session and reused. Things that change
(mode, git status, proposal outcomes) go into the user message instead. At the rare boundaries that must
change the prefix (memory compaction, switching workspace), stored reasoning blocks are removed once. The
Anthropic provider also sends `prefix_mismatch_behavior: "drop_block"` so a mismatch degrades instead of
failing.

## Extending

- **A tool:** write `fn(ctx, **args) -> str` in `tools.py` (raise `ToolError` for model-visible errors),
  register a `Tool(...)` in `build_tools()` with a JSON schema, and set `needs_approval`, `read_only` and
  `needs_workspace` appropriately. Add a test.
- **A provider:** a class with `stream(model, system, messages, tools, max_tokens)` (yielding events and a
  final `{"type": "message", ...}`), `complete()` and `list_models()`. Then register it in
  `agent.make_llm()` and `config.PROVIDERS`.
- **A mode or skill:** Markdown files; see [skills-and-modes.md](skills-and-modes.md).
- **A benchmark task:** see [benchmark.md](benchmark.md#adding-a-task).

## Front end

`static/index.html` is the layout. `app.css` holds the theme tokens, with dark and light variants.
`app.js` is plain DOM with no framework or build step. `layout.js` fits the saved pane sizes to the window, keeping the editor 440px wide where it can and having the
sidebar step aside where it can't keep 400px; it loads
before `app.js` (which restores the layout before the first paint) and uses none of its helpers. `keys.js` writes
shortcuts one way per platform (`keyLabel("mod+p")` is ⌘P on a Mac, Ctrl+P elsewhere); it also loads before `app.js`,
which titles its buttons as it loads. A feature with its own UI gets its own classic script
(`palette.js`, `sessions.js`, `folders.js`, `gitview.js`, `searchview.js`, `notebookview.js`, `notebookedit.js`, `notebookrun.js`, `checkpoints.js`, `verify.js`, `steps.js`, `taskcard.js`, `progress.js`, `plan.js`, `specrun.js`, `policy.js`, `deps.js`, `cost.js`, `specs-quick.js`, `diff.js`, `place.js`, `editor.js`, `filekinds.js`, `tabstate.js`, `linesel.js`, `replies.js`, `memoryview.js`, `memories.js`, `a11y.js`), loaded after `app.js` and using its helpers, so `app.js` only wires it in. `editor.js` is Edit mode: the only script that touches CodeMirror (`window.CM`), loaded on the first Edit; `app.js`
mounts it in `#codeEdit` and talks to the handle it returns (text, place, read-only, paste, go to line). `palette.js` is
⌘P: files (the recent ones per folder first), `name:line`, `:line`, sessions, and commands after `>`; a command is
added with `registerCommand`, and those the app already keeps in a table (the activity bar's views, the File and
Terminal menus, the modes and model tiers, the slash commands that take no text) are listed from it. `searchview.js` is the Search view: its switches, results drawn from the server's spans, and Preview replace, whose changes are the user's own (`byCodepilot(p)` in `app.js` says whose a change is wherever the app asks whether codepilot is waiting on one). `gitview.js` is git where you work: the Changes view's list per repository, in plain letters, and the Explorer's marks (`markTree`, which `renderTree` ends with). `linesel.js` makes a mouse selection in a file's read view its selected lines (counted from the code's text, not measured) and owns ⌘L, which references them. `memoryview.js` draws Memory & context in folding sections (which are open is kept in `localStorage`, saved only when you fold or open one) and writes the status bar's token count on every usage event. `memories.js` is memories in the page: each one's line in the chat (it takes the place of its step's row, as a change's card does) with Show, Edit, Move, Forget, Undo, Keep and Discard, the chip for one read, a memory's file in a tab (`tab.outside`: its own save and reload, outside the workspace and the tab restore), and the Memory view's Memories section (mode switch, search, Add memory, the list by scope and kind); it names a change by its id and a memory by scope and name, never by a path. `replies.js` gives each reply Copy once it is complete (app.js calls `replyDone` from `endText` and for a reply from history), with the Markdown as stored. `tabstate.js` keeps each folder's open tabs, their place and unsaved edits in `localStorage` and reopens them
after a reload or a switch back to that folder. `a11y.js` loads last and makes everything work by keyboard
without changing how `app.js` draws: it decorates what was drawn (tab stops and roles, by selector, once a frame), owns
the keys of the tree, tab strips, menus, dialogs and F6, keeps focus on the same row when a list redraws, and speaks
through two live regions; `app.js` calls it as `window.a11y?.…` where it draws. It vendors highlight.js (BSD-3) for highlighting,
xterm.js (MIT) for the terminal, marked and DOMPurify for Markdown, Mermaid for diagrams (loaded when a document has
one), and CodeMirror 6 (MIT) for Edit mode (loaded on the first Edit). CodeMirror is the one vendored file that is
built: `tools/codemirror/` holds its pinned versions, the entry file and `build.sh`, outside the Python package, and
the app itself still has no build step. See [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
