# Design

One module knows memories, `codepilot/memory.py`: their files, their index and their rules. It takes the home folder
and a clock, so tests use a temporary home and a fixed time. One module holds the model's tools,
`codepilot/memory_tools.py`. `prompts.py`, `agent.py`, `tools.py`, `context.py`, `server.py` and `app.js` get wiring
only.

The shape follows what has worked for the assistant that wrote this spec, whose own notes on this project are small
typed files, each with a reason, behind a one-line-per-memory index: kinds, "why" and "how to apply", update instead of
duplicate, never store what the code already records, absolute dates, and "check that a file a memory names still
exists before relying on it".

## 1. `codepilot/memory.py` (new)

- **Where.** `~/.codepilot/memory/global/` for global memories (scope "everywhere", whatever their kind);
  `~/.codepilot/memory/folders/<slug>-<digest>/` for a project, with the same slug and digest `store.notes_path` uses, so a folder keeps its memories when its notes are
  imported. Inside each: `<name>.md`, and `.history/` and `.pending/` folders.
- **A file.** Front matter, then the memory:

  ```markdown
  ---
  name: diagnose-before-building
  kind: correction
  description: For a reported bug, confirm the cause and a design before any code
  created: 2026-11-25
  updated: 2026-11-25
  used: 2026-11-29
  session: 3f2a91c0aa11
  ---
  Find and confirm the root cause, and show the design, before writing a fix.

  **Why:** they want the real fix, not a patch on the first symptom found.

  **How to apply:** reproduce, trace what really happens, write the cause into the spec, then code.
  ```

  `kind` is one of `you`, `correction`, `fact`, `lesson`, `pointer`; the scope is the folder the file is in, and is not
  written in it. An optional `overrides: <global name>` follows `description` in a project memory (1.4). The front
  matter has no comments: a description may hold a `#`. The file's name is the memory's name (the `name` line is for
  the reader): lower-case words and digits joined by `-`, at most 60 characters, so unique in its folder. A `you`
  memory in a project folder, or a `fact` or `pointer` in `global/`, is refused (1.3). `move(name, scope)` moves a
  file between the two, with history, and refuses a name already taken there. A file that can't be used (not UTF-8, no
  front matter, a bad name or kind, the wrong scope, no description, empty, or holding a secret) is listed in the
  Memory view with the reason, and never given to the model.
- `Memories(home, root, folders=(), clock=datetime.now)`: one object per session view, so tests pass a temporary home
  and a fixed clock. `root` is the session's main folder; a session with added folders keeps one project scope, its
  main folder's (`folders` are used only to check the paths a memory names). Without a folder only `global/` exists.
- `list() -> list[Memory]` (global first; a file that can't be used carries `error`), `get(name, scope=None)` (the
  project's wins), `save(memory, *, updates="") -> Change`, `forget(name) -> Change`, `move(name, to) -> Change`,
  `undo(change) -> Change`. Saving over an existing name is an update too (3.5), and keeps `created`. Every change
  first copies each file it touches into its folder's `.history/` with the time in its name; a `Change` lists those
  (file, copy) pairs, relative to `~/.codepilot/memory/`, and `undo` puts each back byte for byte (4.5), keeping what is
  there first. `undo` refuses a change naming any file that isn't a memory or a history copy, since the page sends
  changes back. Writes go to a temporary file and are renamed into place.
- `check(memory)`: the name, kind, scope rule, a one-line description, why and how for a correction or lesson (1.1),
  `diagnostics.SECRET_PATTERNS` (the email pattern included) on every field, and the size limit (2,000 characters for
  the text with its why and how). Raises `MemoryRefused` naming what matched, cut to four characters (1.7). The
  patterns refuse `token: x` or `secret: x` written as an assignment, but not words such as "token budget",
  "max_tokens" or "API keys live in .env". A hand-edited file holding a secret is listed with that reason and never
  given to the model.
- `stale(memory, folders) -> list[str]`: the text in backticks that looks like a path (has a `/`, a known source or
  document suffix, or is a dotfile such as `.env`; not a glob, a URL or anything with spaces) and exists in none of the
  session's folders (5.1). `~` paths and absolute paths are checked where they point. `os.path.join` and `make test`
  are not paths.
- `given(budget) -> Given`: the text for the system prompt (2.1): memories about you and corrections in full (global
  first, then the project's), then an index of the rest, one line each with its name, kind, scope, date and
  description. Where a project memory and a global one share a name, or the project one says it `overrides` a global
  one, only the project's is given and the global one is named as overridden (1.4). "(may be out of date)" where
  `stale` finds something. Most recently used first; what passes `budget` is left out and counted (2.4). The budget is
  3,000 tokens, counted as `context.py` estimates a request before a reply calibrates it (a third of a token per
  character).
- `mark_used(name)`: sets `used` to today by changing only that line, with no history (5.4).
- (Task 3.) Every change gets an id and is recorded in `.changes/<id>.json`; `undo_id(id)` undoes it once.
  `propose`, `pending`, `keep` and `discard`: Ask first's waiting memories, in `.pending/<id>.json`, checked when
  proposed and again when kept, each keeping what became of it (`kept` with its change, or `discarded`); a project's
  are seen only in that folder. `write_file(name, scope, content, base_mtime)`: a memory's file saved from the editor,
  with history, refused with `Conflict` if it changed on disk since it was opened.
- `import_notes(notes_path)`: each line of the folder's notes file (`store.notes_path`) becomes a `fact` with a name
  made from its first six words (`name_from`, `free_name` for a clash), and the notes file is renamed to
  `<name>.imported.md` (`.imported-2.md` and so on if that is taken) (1.6). Headings, blank lines and lines already kept
  as a fact are skipped; a line holding a secret is skipped and reported by its line number, and stays in the renamed
  file. It runs whenever the notes file exists, so notes written again later are imported next time rather than lost.
- `store.folder_key(repo)`: the slug and digest, now shared by `notes_path` and the project folder.
- `settings(home)` and `set_settings(home, ...)`: `~/.codepilot/memory/settings.json`, `{"mode": "on" | "ask" |
  "off", "tidied": "<date>", "since_tidy": n}`. On is the default when the file doesn't exist or can't be read, and a
  bad value falls back to its default. Each new memory (not an update) adds one to `since_tidy`.

## 2. `codepilot/memory_tools.py` (new): the model's tools

- `remember(kind, name, description, text, scope, why="", how="", updates="", overrides="")` replaces today's
  one-argument `remember`. `scope` is `everywhere` or `project`; the description tells the model the kinds and the rule
  in 1.3. It checks (1.7), then saves, or with `updates` changes that memory (3.5), and says which it changed and any
  new name. With the setting **Ask first**, it writes the memory to `.pending/` and answers "Waiting for the user to
  keep it" (task 3, with Keep and Discard).
- `read_memory(name, scope="")`: the whole memory, with "may be out of date" and the missing paths, and its `used`
  date set to today (5.4). `scope` reads a global memory a project one overrides. Read-only, so the `explore`
  sub-agent and every mode get it.
- `forget(name, reason)`: forgets, with Undo.
- **Off.** The three tools are always in the tool list, whatever the setting: the list is sent with every request,
  and taking tools out when the setting changes would change it within a session (the cache and the byte-identical
  rule). With Off each tool refuses ("Memory is off…"), as a tool a mode blocks does, and nothing is given at the next
  session. (The spec said Off offers no tool; that would break 2.3's frozen prompt and tool list.)
- **Modes.** Every built-in mode keeps all three: they never touch the code, and a correction can come in any mode
  (3.1), Ask and Plan included. `modes.BLOCKED_TOGETHER` gains `remember -> forget`, so a custom mode that blocks
  `remember` can't forget either; `read_memory` stays. The `explore` sub-agent gets `read_memory` only (it takes
  read-only tools).
- Each call adds a `memory` event to the turn: `{action: "saved" | "updated" | "forgotten" | "pending" | "read",
  memory: {name, kind, scope, description}, change}`, `forget`'s with its `reason`, which the page shows (4.1, 2.5).
- `tools.py` wiring: today's `remember` entry is replaced by `memory_tools.tool_entries(cfg)` (built inside
  `build_tools`, as `notebook_tools` is), and `store.add_note`, its only caller gone, is removed.
  `context.NEVER_CLEAR` gets `read_memory`.

## 3. What the model is told

- `prompts.build_system` takes `memories` where it took `notes`, in the same dynamic block after the cache point.
  `agent._system` passes `memory_tools.given(home, root, folders, notes_path)`, which imports the folder's notes file
  first if it exists (1.6) and gives "" when memory is Off. The session's system prompt is frozen in
  `context_state["system"]` and rebuilt only at a boundary (`_session_system`, keyed on the folders, the summary and
  the steering fingerprints), so 2.3 holds with no new code, and memory changes are deliberately **not** in its key.
  Tested: the system prompt and the tool list are byte-identical across a turn that saves a memory.
- The static prompt's `remember` line becomes a short rule block (3.1, 3.5, 3.6, 5.3): save a correction at once; read
  a memory before acting on it; update rather than duplicate; ask the user when a new memory contradicts one; never
  save task-only instructions, what code or git records, or what steering says; never secrets. The static prompt
  changes once, with this spec, and stays byte-identical within a session.
- `agent._turn_context`: the memories saved, changed or forgotten since the prompt was frozen, one line each (2.3), and
  "Memory is now off / on" when the setting changes. There is no change log: `_session_system` records a snapshot of
  what the session can see (`memory_tools.frozen`: each memory's digest, without its `used` line, so a read is not a
  change), and `memory_tools.turn_note` compares the files with it at each message. So a change by the user, by hand,
  or by another session is told, and the model's own change, already in its tool result, is counted as told for the
  memories it touched only. A session from before memories starts counting at its next message.
- **Moments (3.2)** are a sentence added to the result of the tool that marks one, so they cost no extra model call:
  `update_task` to done (the last task ends a spec run, so that moment is the same one), `verify_changes` passing
  after a failure in the same session, `run_tests` passing after it failed in the same turn, and `run_command`
  succeeding after a failure of the same program in the same turn (the programs `shellparse.simple_commands` finds,
  not counting `cd`, `export` and the like). All four tools exist under these names after notebooks. The sentence: "If
  this taught something that will matter in later sessions, save it with remember; otherwise carry on." At most once
  per turn, and never with memory Off. The rules live in `codepilot/memory_moments.py` (new): `moment` is pure (given
  what happened, which sentence, if any), and `apply` keeps its state in the session's context state (the turn's in
  `context_state["turn"]`, which `agent._start_turn` starts afresh, Verify's for the session). **Corrected:** the
  spec had each tool call it in one line; instead `agent._after_result`, which every tool result already passes
  through (after an approval too), calls `apply` in one line, so `tools.py` is untouched and the turn's state is
  where the agent keeps it.
- **Saving what it should (after use).** The real session of task 4 found codepilot under-saving: corrections kept
  late (often only at `/reflect`), facts it was told and lessons from the bugs it fixed never kept, and no moment
  sentence followed by a save. So: (1) `memory_moments.nudge`, a rule on the words of your message ("always",
  "never", "don't", "stop", "from now on", "in this repo", "I'd rather"; not a question, not words in backticks),
  adds one line to that turn's context asking codepilot to save a lasting correction now; it is never in the system
  prompt, which stays byte-identical (tested), costs no model call, and is off with memory Off. A message that states
  a fact ("for context", "FYI", "heads up", "note that") gets `FACT_NUDGE` instead: in the eval, facts given as
  context were never kept until it came. (2) After something
  works that had failed (tests, a command, Verify), the moment sentence is `memory_moments.FIXED`, put before the
  output: save what was learned about this project on the way as a lesson, unless it is general knowledge, and say so
  in one line. Measured: at the end of a passing result the model read past it, and "could a later session trip on
  it" let it call a project's own quirk "a standard pattern"; a spec task done keeps the general sentence. (3)
  Rule 3.6 is loosened: what the code or git already records may be saved when you stated it or it took more than
  one try to find. `codepilot bench memory` (`bench_memory.py`, `bench/memory/`) measures each against scripted
  sessions with planted memories.
- **Reflect (3.3)**: `/reflect` is a bundled, user-only skill (`skills_bundled/reflect/SKILL.md`,
  `disable-model-invocation: true`): a slash command that sends its fixed request with the message and shows a
  "skill: reflect" chip, added the way skills are, with no new code in `agent.py`. The Memory view's **Reflect on this
  session** sends `/reflect`.
- **Compaction (3.4)**: `prompts.SUMMARIZE` ends with a section, `prompts.WORTH_REMEMBERING`, asking for at most three
  candidates as a JSON list in the `remember` tool's fields. `context.summarize` takes the section out of the summary
  (`memory_moments.candidates`; a list that can't be read is none) and writes each of the first three to `.pending/`
  (`memory_moments.propose`), whatever the setting (none with Off): they were picked without the conversation going
  on, so you choose. One that breaks a rule (a secret, the wrong scope) is dropped, not replaced. The summary's request
  names the memories already kept, and a candidate with one of their names is dropped (in the real session the
  summary suggested a memory that was already kept: it never saw the list). Each is shown as a
  "Wants to remember" line with Keep and Discard, and listed in the Memory view. Handoff gets them through the same
  summary.

## 4. Server wiring (`server.py`, routed to `codepilot/memory_routes.py`)

The endpoints live in `memory_routes.py` (new), as the notebook's live in `notebook_routes.py`; `server.py` routes
them through one small wrapper (a refusal is a 400 with why, an unknown session a 404, file work in a worker thread).
They don't need a folder: without one a session sees its global memories only.

- `GET /api/sessions/{sid}/memory` → `{mode, memories: [...], pending: [...], left_out, tidy, project}`: the global
  memories and the session's main folder's, each with its `stale` paths, whether it is `unused` (5.4) and any
  `error`, never its path. `tidy` (task 5) is `memory_tidy.due`: `{due, left_out, since_tidy, unused, tidied}`.
  Asking for the list imports the folder's notes file first, so a folder opened here before any turn still gets them
  (1.6).
- `POST /api/sessions/{sid}/memory` `{action: "add" | "move" | "forget" | "undo" | "keep" | "discard" | "promote",
  ...}` → the change (its id, for Undo) and the new list. There is no `edit` action: Edit opens the memory's file in
  the editor (below). Undo names a change by its id: each change is recorded in `~/.codepilot/memory/.changes/<id>.json`
  with whether it was undone, so Undo runs once and a page never sends a file's path.
- **Promote (task 5, `codepilot/memory_promote.py`).** The doc is the memory as an `auto` steering doc with its
  description (`doc`). For a project memory, `promote` adds it as a new file, `.codepilot/steering/<name>.md`, with
  `store.add_proposal(..., source="user")` as `replace.propose` does, and records which memory it promotes in
  `~/.codepilot/memory/.promotions/<proposal id>.json`; the answer carries the proposal, which the page opens in
  Review. The apply endpoint calls `memory_promote.applied` in one line, which forgets the memory and answers with
  its change, for the toast's Undo (6.1); a rejected one leaves the memory. A doc of that name, or a promotion of the
  same memory still waiting, is refused. **Corrected:** the spec said "through the code `propose_edit` uses", but that
  is codepilot's own path (it auto-applies with auto-apply on, and supersedes codepilot's earlier versions); yours
  is `store.add_proposal` with `source="user"`, which waits for review whatever auto-apply says. `source="user"` had
  meant "a replacement": a new preview superseded every waiting one, and codepilot was told "the user replaced text
  in…". So `replace.is_replacement` (the reason it writes) now tells a replacement from your other changes: a preview
  leaves a promotion waiting, and codepilot is told "the user created .codepilot/steering/x.md themselves". **A global
  memory (6.2)** can't be a change applied in a workspace (`apply_proposal` writes inside one), so `promote` answers
  with the doc as a draft instead, which the page opens unsaved in the editor; saving it writes
  `~/.codepilot/steering/<name>.md` through `/api/steering/global`, as the Steering view does (a doc made meanwhile is
  a conflict to confirm), and then forgets the memory, with Undo. Reviewing the draft is the review, saving it the
  apply.
- `GET /api/sessions/{sid}/memory/file?scope=&name=` and `PUT` `{scope, name, content, base_mtime, force}`: a memory's
  file for Show and Edit, as `/api/steering/global` serves a global steering doc. A save keeps the version before in
  history (Undo names its change), and answers 409 if the file changed since it was opened.
- `PUT /api/memory/settings` `{mode}`.
- **Tidy (task 5, `codepilot/memory_tidy.py`).** **Corrected:** the spec had `POST …/memory/tidy` start a turn, but a
  turn is streamed by the chat endpoint the page already drives, so Tidy is a bundled user-only skill like
  `/reflect` (`skills_bundled/tidy/SKILL.md`), and the Memory view's **Tidy** sends `/tidy`. Its message carries every
  memory with its dates and marks (unused for 90 days, may be out of date, left out of what a session is given),
  added by `memory_tidy.start` in one line of `agent._chat_once`, which also starts `since_tidy` again and records
  `tidied`. `agent._start_turn` records `turn.tidy`, so in that turn every `remember` goes to `.pending/` and every
  `forget` too (`Memories.propose_forget`, a waiting entry with `action: "forget"`), whatever the setting, and each
  is accepted one by one (5.2). Keep applies it (a forget with Undo); Discard leaves the memory. Tidy is `due` when
  `given().left_out` > 0 or `since_tidy` >= 30, never with memory Off. A memory is unused when its `used` date (set
  by `read_memory`, by saving, and, **corrected**, at the start of each session for the memories given in full, which
  codepilot reads then) is over 90 days old; it is marked, never removed (5.4).
- The same request checks as the other endpoints that write (the `X-Codepilot` header, JSON bodies, the fuzz sweep).
- **The `notes` endpoint is removed, with `store.read_notes`.** Its readers were the Memory view's notes box (with
  its draft) and the `/remember` slash command; the box became the Memories section and `/remember` opens Add memory
  filled in, so nothing calls it. A notes file written by hand is still imported (when a prompt is built and when the
  list is asked for). (The spec said the endpoint stays "for the import"; the import never needed it.)

## 5. The page

- `static/memories.js` (new): the chat line for each `memory` event (4.1), with Show, Edit, Move, Forget and Undo;
  Keep and Discard for a pending one; the chip for a memory read (2.5). The line takes the place of its step's row, as
  a change's card does (`steps.js`), so it is said once; a refusal has no line and its step shows why. Each event is
  kept with its tool call in the session's context state, and `agent.history_events` draws it again after a reload
  with what became of it (undone, kept, discarded, or no longer kept). Show opens the memory in a tab, Edit in the
  editor, as a global steering doc does: the tab has `outside` (its own save and reload), so it has no @, no disk
  check and isn't reopened by the tab restore.
- `static/memoryview.js`: the "Workspace notes" section becomes "Memories", filled by `memories.js`: the mode switch
  (On, Ask first, Off), search, what is waiting, **Everywhere**, then **This project**, each by kind with counts, each
  row with its date and "may be out of date", opening to the whole memory with Edit, Move and Forget; Add memory (a
  form, `/remember` fills it in). A redraw keeps what has focus and the caret in a field; search redraws only the
  list. **Reflect on this session** (task 4) and **Tidy** (task 5, marked due with why: "Tidy is due: 30 memories
  saved since the last tidy."), and "unused for 90 days" on a row. **Promote** in a row's detail. A tidy turn's
  waiting forget is a "Wants to forget (…): name · reason" line with **Forget** and **Leave it**; a waiting update
  says which memory it updates. First-use folding as for notes.
- `steps.js` words the three tools' steps.
- Keyboard: the list is rows like any other (`.mem-row` in `a11y.js`'s `A11Y_BUTTONS`).

## Decisions

- **Kept at once, always shown, with Undo (On by default).** Asking each time is another approval prompt, which the
  owner has said they are tired of. Ask first and Off are there for when that's wrong.
- **Files, not database rows.** You can read, edit and back them up, and codepilot reads them as they are.
- **In `~/.codepilot`, not the project.** They are personal, and the repo may be public. Promote is the way in.
- **Two scopes, one rule for choosing.** Global memory holds you and the lessons that hold in any project; project
  memory holds this code. Facts and pointers are always the project's. The project wins where they disagree. codepilot
  chooses and shows its choice, and one click moves a memory, so a wrong choice costs nothing.
- **Corrections in full, the rest by index.** Corrections are what stop a mistake repeating; facts and lessons are
  read when the task touches them.
- **No embeddings.** An index the model reads, and `recall` for the conversations themselves.
- **Moments are a sentence in a tool result, not a model call.** Learning costs nothing when there's nothing to learn.
- **Nothing is deleted without you.** Tidy proposes; stale and unused memories are marked, not removed.
- **Compaction suggests, you choose.** Its candidates always wait for Keep or Discard.

## Risks to measure while building

- Over-saving: with the scripted model this can't be measured. Write a manual check into the PR of task 4: one real
  session of an hour on this repo with Bedrock, and the memories it kept, each judged useful or not. If more than half
  are not, stop and ask before tuning the rule block. (Done: 7 of 9 useful. It under-saved instead, so the fix
  above, measured with `codepilot bench memory`: on time, late, missed and needless against planted memories.)
- The prompt's size: `given` at 50, 200 and 500 memories, in tokens and in the time to build it.

## Tests

- `tests/test_memory.py` (new): read and write each kind in each scope; the kinds a scope refuses; `move` with
  history; a project memory overriding a global one; names; a bad file listed with its reason; `save` over an
  existing one keeps history, `undo` is exact; `forget` and `undo`; secrets and emails refused with what matched;
  `stale` with paths in the main and an added folder; `given` puts you and corrections first, the index after, most
  recently used first, cuts at the budget and counts the rest; `import_notes` once only; settings with no file.
- `tests/test_memory_tools.py` (new): each tool through `execute`; `updates`; Ask first writes pending; Off offers no
  tool; events; `read_memory` sets `used`; `explore` gets `read_memory` only; the system prompt and the tool list are
  byte-identical before and after a turn that saves; the next turn context names the change; each moment's sentence
  once per turn, and none without a moment; compaction's candidates parsed out of the summary into pending.
- `tests/test_server.py`: the endpoints. (Task 5's are in `tests/test_memory_tidy.py` and
  `tests/test_memory_promote.py`: a tidy turn's changes are all pending, accepted one by one; promote proposes a
  steering doc and forgets the memory when it is applied, with Undo.)
- `tests/e2e/test_memory_ui.py` (new): the chat line with its scope, and Show, Edit, Move, Forget, Undo; a global
  memory seen from a second folder and a project one not; Keep and Discard; the mode switch;
  the Memory view's list, search, Add, stale mark and Tidy "due"; the "memories read" chip; keyboard and the audit;
  the sidebar at 200px.
