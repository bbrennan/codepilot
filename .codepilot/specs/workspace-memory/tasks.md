# Tasks

One branch and PR per numbered task, in this order, each merged before the next starts. After the `notebooks` spec.

- [x] 1. Memories as files (`feature/memory-store`)
  - Test first (unit): each kind read and written in each scope; the kinds a scope refuses; move; a project memory
    overriding a global one; names; a bad file; history and exact undo; forget and undo;
    secrets refused; stale paths; `given` order and budget; notes imported once; settings.
  - `codepilot/memory.py` (new), `store.py` (`folder_key`, shared with `notes_path`); `docs/architecture.md`.
  - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 2.4, 4.5, 4.6, 5.1_
  - _Tests: tests/test_memory.py (each of the five kinds written and read back in each scope it may have, the file
    exactly as written; the project folder named as the notes file is; `you` refused in a project, `fact` and
    `pointer` everywhere; why and how needed for a correction or lesson; unknown kind or scope, an empty or two-line
    description, empty text; no folder, only global; ten bad names and one of 60; a name from a text and a free one;
    saving over a name updates it, keeps `created` and history; `updates` renames, refuses a missing memory and a
    taken name; Undo byte for byte after a hand edit with CRLF and a dash, after a rename, of a new memory; forget and
    Undo; a change through JSON and back; Undo refused when its copy is gone; two changes in one instant; no temporary
    file left; move with history and Undo, refused for a kind or a taken name; a hand-edited file read as it is; six
    bad files listed with their reasons and never given; the file name is the name; other files ignored; six secrets
    and emails refused saying what, in every field, never repeated whole; seven ordinary phrases ("token budget",
    `max_tokens=4096`, "API keys live in .env") kept; 2,000 characters with why and how; stale paths in the main and
    an added folder, not a command, a dotted name, a URL, a glob or a placeholder; `~` paths and dotfiles; `given`:
    about you and corrections in full, global first, then the index; empty; most recently used first; `mark_used`
    changes one line with no history; a project memory overriding a global one by name and by `overrides`, which must
    name a global one; stale marks; the cut at the budget keeps the newest and counts the rest; 3,000 tokens by
    default; notes imported once, renamed and kept, again after they are written again, a secret's line skipped by its
    number, a long line kept whole, no file; settings without a file, saved, a bad file or value; new memories counted
    for Tidy)_
- [x] 2. What codepilot is given, and its three tools (`feature/memory-prompt`)
  - Test first (unit): the system block in place of notes; frozen for the session; the next turn context names a
    change; `remember` with `updates`, `read_memory`, `forget`; Off refuses each tool, the tool list unchanged; events;
    the system prompt and tool list byte-identical within a session; `explore` gets `read_memory` only.
  - `codepilot/memory_tools.py` (new), `prompts.py` (the rule block, the memories block), `agent.py` (`_system`,
    `_session_system`, `_turn_context`: wiring), `tools.py` (the three entries), `context.py` (`NEVER_CLEAR`),
    `modes.py` (`BLOCKED_TOGETHER`), `store.py` (`add_note` removed); `docs/usage.md` (Memory),
    `docs/configuration.md`, `docs/security.md`, `docs/skills-and-modes.md`.
  - _Requirements: 1.3, 1.8, 2.1, 2.2, 2.3, 3.1, 3.5, 3.6, 4.4, 5.3_
  - _Tests: tests/test_memory_tools.py (remember saves and says kind and scope, with its event and change; `updates`
    renames and says which; a secret refused saying what, never repeating it; the wrong scope for a kind; no folder,
    only global; the tool's description gives the kinds and the scope rule; read_memory gives the whole memory, sets
    `used`, adds a read event; an unknown name; an overridden global one by scope; forget with its reason and a change
    that undoes exactly; an unknown name; Off: each of the three refuses and saves nothing, the tool list is the same
    and nothing is given; every built-in mode keeps all three; a custom mode blocking remember blocks forget but not
    read_memory; explore gets read_memory only and its read is shown; read_memory never cleared; the static rule block;
    the memories block where the notes were, before the summary; notes imported when the first prompt is built; an
    added folder's memories not given; the system prompt and tool list byte-identical across a turn that saves; the
    model not told again of its own change; the next turn names a forget, a change and another session's save, once;
    Off and On mid-session told in the turn context, the system prompt unchanged)_
- [x] 3. Every memory in the chat and in the Memory view (`feature/memory-view`)
  - Test first (unit, Playwright): the chat line with its scope, and Show, Edit, Move, Forget, Undo; a global memory
    seen from a second folder; the "memories read" chip; Ask first's
    Keep and Discard; the mode switch; the Memory view's list, search, Add memory, stale marks; keyboard and the
    audit; the sidebar at 200px.
  - `static/memories.js` (new), `memoryview.js` (the notes section replaced), `codepilot/memory_routes.py` (new: the
    endpoints), `server.py` (routing them; the `notes` endpoint removed), `memory.py` (change ids, Ask first,
    a file saved from the editor), `memory_tools.py` (Ask first, events kept for a reload), `agent.py`
    (`history_events`: wiring), `store.py` (`read_notes` removed), `app.js` (the event, `/remember`, `tab.outside`),
    `steps.js`, `tabstate.js`, `linesel.js`, `index.html`, `a11y.js`, `app.css`; `docs/usage.md`,
    `docs/architecture.md`, `docs/configuration.md` (the settings file, with task 2).
  - _Requirements: 1.3, 1.8, 2.5, 4.1, 4.2, 4.3, 4.4, 4.5_
  - _Tests: tests/test_memory.py (each change recorded by id and undone once; four hostile ids; forget, move and undo
    recorded; Ask first waits until kept, with its session; discard saves nothing; checked when proposed and when kept;
    a proposal that updates another; a project's proposals only in that folder; a file saved from the editor with
    history and Undo; a file changed since refused unless forced; a broken file kept and shown bad; no such file or a
    bad name refused); tests/test_memory_tools.py (Ask first waits and saves nothing; a refusal said at once; a reload
    draws each line after its step; an undone change undone, a forgotten one gone, a waiting one kept or discarded);
    tests/test_memory_routes.py (the list, global then project, with stale marks and no paths; a global memory seen
    from another folder; no folder, global only; a bad file with its reason; left out counted; notes imported when the
    list is asked for; add, and four refusals with why; unknown fields ignored; move, forget, undo once; undo of
    codepilot's change; five bad actions; Keep and Discard; the mode set and listed, 403 without the header; a file
    read and saved with history, 409 when changed, Undo; three files that aren't memories never read; 24 hostile
    names and scopes, never a 500; an unknown session, bad JSON; the notes endpoint gone and a notes file still
    imported); tests/test_server.py (the full flow lists memories); tests/e2e/test_memory_ui.py (the line with its
    scope and actions, in place of its step, after a reload too; Forget then Undo restores the file exactly; Move both
    ways; no Move for a fact; Show and Edit, saved with history, no @; an update and its Undo; codepilot's forget and
    Undo; a refused secret has no line and its step says why; lines after a reload as they are now; the read chip,
    in place of its step; the mode switch saved and pressed; Ask first's Keep and Discard; Off keeps nothing; the view
    by scope and kind with counts and the stale mark; a row opens to the whole memory, Forget with Undo; search
    survives a redraw; Add memory, its kind's fields, the name from the description, a refusal said; `/remember`
    fills it in; a global memory from a second folder, a project one not; waiting ones kept from the view; a bad file
    with its reason; left out said; rows by keyboard and the audit; the view within a 200 and a 320px sidebar; a long
    Memory view that takes focus shows a ring);
    tests/e2e/test_memory_view_ui.py, test_commands_ui.py, test_copy_ui.py, test_ui.py (the notes box and path
    tests moved to memories)_
- [x] 4. Learning at the moments that teach (`feature/memory-moments`)
  - Test first (unit, Playwright): each moment's sentence, once per turn; none without one; `/reflect` and the button;
    compaction's candidates parsed into pending and shown with Keep and Discard; handoff the same. The manual check
    of one real session, written into the PR.
  - `codepilot/memory_moments.py` (new), `agent.py` (`_after_result`: one wiring line, in place of a line in each
    tool), `skills_bundled/reflect/SKILL.md` (new: `/reflect`), `prompts.py` (`WORTH_REMEMBERING`, the summary's last
    section), `context.py` (`summarize`: the candidates taken out and proposed, the names already kept),
    `memories.js` (Reflect on this session); `docs/usage.md`, `docs/architecture.md`, `docs/skills-and-modes.md`.
  - _Requirements: 3.2, 3.3, 3.4_
  - _Tests: tests/test_memory_moments.py (a spec task done is a moment, not one in progress or refused; tests passing
    after they failed in the turn, not in an earlier turn; a command working after the same program failed; Verify
    passing after it failed in the session; at most once a turn; none for five other tools; through the agent the
    sentence ends that tool's result and no other, none with memory Off, the system prompt and tool list unchanged;
    `/reflect` a user-only skill with the request, sent with the message and its chip; the summary asks for at most
    three; candidates taken out of the summary into Keep or Discard, never kept, the bad one dropped not replaced;
    waiting even with memory On; none with Off or none given; a broken list dropped; a secret dropped; handoff the
    same; a candidate already kept dropped and the summary told what is kept, nothing said when none);
    tests/e2e/test_memory_moments_ui.py (`/reflect` sends the request with its chip; Reflect on this session sends the
    same; a summary's memories wait in the chat, Keep and Discard; Continue in new session brings them to the new
    session's Memory view)_
- [x] 5. Tidy and Promote (`feature/memory-tidy`)
  - Test first (unit, Playwright): Tidy due at the budget and after 30 saves; a tidy turn's changes all wait; accepted
    one by one; unused for 90 days shown; Promote proposes a steering doc, the memory goes when it is applied, Undo;
    a global memory promotes to the global steering folder.
  - `codepilot/memory_tidy.py` (new), `codepilot/memory_promote.py` (new), `skills_bundled/tidy/SKILL.md` (new:
    `/tidy`), `memory.py` (`propose_forget`), `memory_tools.py` (a tidy turn's changes wait; given in full counts as
    read), `memory_routes.py` (`tidy`, `unused`, `promote`), `agent.py` (`_start_turn`, `_chat_once`: wiring),
    `server.py` (the apply endpoint: wiring), `replace.py` (`is_replacement`), `memories.js`, `app.js` (one line),
    `app.css`; `docs/usage.md`, `docs/steering.md`, `docs/architecture.md`, `docs/configuration.md`,
    `docs/skills-and-modes.md`.
  - _Requirements: 5.2, 5.4, 6.1, 6.2_
  - _Tests: tests/test_memory_tidy.py (not due with few; due at 30 new memories, not 29, an update not counted; due
    when memories are left out; never with Off; the list says when and why; unused after 90 days, not 89, oldest
    first, a read since counts; each unused row marked; a memory given in full counts as read at the session's start,
    one in the index doesn't; nothing removed for being unused; `/tidy` a user-only skill; only `/tidy` starts a tidy
    turn; its request lists every memory with its marks and which are left out; starting one counts again from 0;
    none kept says so; in a tidy turn an update, a forget and a new memory all wait with their events, nothing
    changed on disk, whatever the setting; the next turn keeps at once again; with Off it refuses and proposes
    nothing; the system prompt and tool list unchanged; a waiting forget accepted on its own with Undo, the other
    still waiting; one for a memory that isn't there refused; seen only in its folder; Keep and Discard through the
    endpoint one by one; a reload draws an accepted forget as forgotten); tests/test_memory_promote.py (the doc is
    `auto` with the description, why and how; a project memory proposes `.codepilot/steering/<name>.md` as a new file
    with `source="user"`, nothing written and the memory kept; applied: the doc found as an `auto` workspace doc, the
    memory forgotten and Undo restores it byte for byte, the doc kept; applied twice forgets once; rejected keeps the
    memory and can promote again; an ordinary change forgets nothing; a memory forgotten meanwhile; a doc of that
    name never overwritten; one already waiting names its change; four unknown names and scopes refused; a replace
    preview leaves a waiting promotion alone; codepilot told the user created the doc; a global memory a draft for
    `~/.codepilot/steering/`, nothing written until saved; refused when that doc exists; without a folder);
    tests/e2e/test_memory_tidy_ui.py (Tidy offered when due and says why; a tidy turn's update and forget wait in the
    chat with Keep and Discard, Forget and Leave it, accepted one by one, Undo, and after a reload; unused for 90 days
    marked; Promote opens the doc in Review, applying it writes it and forgets the memory, Undo brings it back; a
    global memory's draft saved to `~/.codepilot/steering/` forgets it, Undo)_
