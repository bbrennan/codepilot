"""codepilot's memory tools, and what a session is told about memories (spec workspace-memory, task 2).

`remember`, `read_memory` and `forget` work on `memory.Memories` and add a `memory` event for the page to show (4.1,
2.5). They are always in the tool list, whatever the setting, so the list stays the same within a session: with
memory Off each refuses, as a mode's blocked tool does. What a session is given is built once, with its frozen system
prompt (`given`); a memory changed after that, by the user, by hand or by another session, is told in the next turn's
context (`turn_note`), never by changing the system prompt.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from pathlib import Path

from . import memory, memory_tidy
from .memory import KINDS, SCOPES, Memories, Memory, MemoryRefused
from .tools import ToolContext, ToolError

OFF = "Memory is off (the user switched it off): nothing is saved, changed or read. Carry on without it."


def _memories(ctx: ToolContext) -> Memories:
    return Memories(ctx.cfg.home, ctx.root, ctx.folders)


def _mode(home: Path) -> str:
    return memory.settings(home)["mode"]


def _label(mem: Memory) -> str:
    return f"{KINDS[mem.kind]}, {SCOPES[mem.scope]}"


def _view(mem: Memory) -> dict:
    return {"name": mem.name, "kind": mem.kind, "scope": mem.scope, "description": mem.description}


def _event(ctx: ToolContext, action: str, mem: Memory, change: memory.Change | None = None, **extra) -> None:
    """The chat's line for it (4.1, 2.5), kept with the call that made it, so a reload draws it there again."""
    event = {"type": "memory", "action": action, "memory": _view(mem), "step": ctx.tool_use_id,
             "status": "waiting" if action == "pending" else "done", **extra}
    if change is not None:
        event["change"] = {"id": change.id, "action": change.action}
    ctx.events.append(event)
    state = dict(ctx.store.get_session(ctx.session_id).context_state or {})
    kept = dict(state.get("memory_events") or {})
    kept[ctx.tool_use_id] = [*kept.get(ctx.tool_use_id, []), event]
    state["memory_events"] = kept
    ctx.store.update_session(ctx.session_id, context_state=state)


def _check_on(ctx: ToolContext) -> None:
    if _mode(ctx.cfg.home) == "off":
        raise ToolError(OFF)


def _tidying(ctx: ToolContext) -> bool:
    """A tidy turn (/tidy): every change waits for the user to accept it, whatever the setting (5.2)."""
    return memory_tidy.waits(ctx.store.get_session(ctx.session_id).context_state or {})


def remember(ctx: ToolContext, kind: str, name: str, description: str, text: str, scope: str, why: str = "",
             how: str = "", updates: str = "", overrides: str = "") -> str:
    _check_on(ctx)
    mems = _memories(ctx)
    mem = Memory(name=name, kind=kind, scope=scope, description=description, text=text, why=why, how=how,
                 overrides=overrides, session=ctx.session_id)
    tidying = _tidying(ctx)
    if _mode(ctx.cfg.home) == "ask" or tidying:
        try:
            waiting = mems.propose(mem, updates=updates, session=ctx.session_id)
        except MemoryRefused as exc:
            raise ToolError(f"Not saved: {exc}.") from None
        _event(ctx, "pending", mem, pending=waiting["id"], updates=updates.strip())
        if tidying:
            return (f"Waiting for the user to accept it ({_label(mem)}): {mem.name}"
                    f"{', updating ' + updates.strip() if updates.strip() else ''}. Carry on with the next one.")
        return (f"Waiting for the user to keep it ({_label(mem)}): {mem.name}. They see it in the chat with Keep and "
                "Discard; don't save it again. Carry on.")
    try:
        change = mems.save(mem, updates=updates.strip())
    except MemoryRefused as exc:
        raise ToolError(f"Not saved: {exc}.") from None
    saved = mems.get(change.name, change.scope)
    _event(ctx, change.action, saved, change)
    _seen(ctx, mems, change.name, change.previous)
    if change.action == "saved":
        return f"Remembered ({_label(saved)}): {saved.name}. The user sees it in the chat and can change or undo it."
    was = change.previous or saved.name
    renamed = f", now {saved.name}" if change.previous else ""
    moved = f", moved from {SCOPES[change.from_scope]}" if change.from_scope else ""
    return f"Updated {was} ({_label(saved)}){renamed}{moved}. The user sees it in the chat and can undo it."


def read_memory(ctx: ToolContext, name: str, scope: str = "") -> str:
    _check_on(ctx)
    mems = _memories(ctx)
    try:
        mem = mems.get(name.strip(), scope or None)
    except MemoryRefused as exc:
        raise ToolError(str(exc)) from None
    if mem is None:
        raise ToolError(f"There is no memory named {name!r}; the index in the system prompt lists them, and the turn "
                        "context names any changed since.")
    mems.mark_used(mem.name, mem.scope)
    _event(ctx, "read", mem)
    gone = memory.stale(mem, mems.folders)
    head = f"{mem.name} ({_label(mem)}; saved {mem.created}, changed {mem.updated})"
    if mem.overrides:
        head += f", overriding the global memory {mem.overrides}"
    lines = [head, f"Description: {mem.description}"]
    if gone:
        lines.append("May be out of date: these paths it names no longer exist: " + ", ".join(gone))
    return "\n".join(lines) + "\n\n" + mem.body()


def forget(ctx: ToolContext, name: str, reason: str) -> str:
    _check_on(ctx)
    mems = _memories(ctx)
    mem = mems.get(name.strip())
    if _tidying(ctx):
        try:
            waiting = mems.propose_forget(name, reason=reason, session=ctx.session_id)
        except MemoryRefused as exc:
            raise ToolError(f"{exc}.") from None
        _event(ctx, "pending", mem, pending=waiting["id"], forget=True, reason=reason.strip())
        return f"Waiting for the user to accept forgetting {mem.name} ({_label(mem)}). Carry on with the next one."
    try:
        change = mems.forget(name.strip())
    except MemoryRefused as exc:
        raise ToolError(f"{exc}.") from None
    mem = mem or Memory(name=change.name, kind="fact", scope=change.scope, description="", text="")
    _event(ctx, "forgotten", mem, change, reason=reason.strip())
    _seen(ctx, mems, change.name)
    return f"Forgot {change.name} ({_label(mem)}). The user sees it in the chat and can undo it."


def replay(home: Path, root: Path | None, state: dict, tool_use_id: str) -> list[dict]:
    """The memory lines a call made, for a reload, each with what has become of it since: undone, gone (forgotten
    or moved since), or a waiting one kept or discarded."""
    mems = Memories(home, root)
    out = []
    for event in (state.get("memory_events") or {}).get(tool_use_id, []):
        event = {**event}
        try:
            if event["action"] == "pending":
                entry = mems.proposal(event.get("pending", ""))
                event["status"] = entry.get("status", "waiting")
                if entry.get("change"):
                    event["change"] = {"id": entry["change"],
                                       "action": "forgotten" if entry.get("action") == "forget" else "saved"}
            if event.get("change") and event["status"] in ("done", "kept") and mems.recorded(event["change"]["id"])[1]:
                event["status"] = "undone"
            elif event["action"] in ("saved", "updated") and event["status"] == "done":
                if mems.get(event["memory"]["name"], event["memory"]["scope"]) is None:
                    event["status"] = "gone"
        except MemoryRefused:  # its record is gone (cleaned up by hand): draw it as it was
            pass
        out.append(event)
    return out


# -- what a session is given, and told -------------------------------------------------------------------------------

def given(home: Path, root: Path | None, folders: Sequence[Path], notes: Path | None) -> str:
    """The memories block of a session's system prompt (2.1), built when the prompt is frozen. The folder's old notes
    file is imported first (1.6), whenever it exists, so notes written to it are never lost."""
    if _mode(home) == "off":
        return ""
    mems = Memories(home, root, folders)
    if notes is not None:
        mems.import_notes(notes)
    given = mems.given()
    for name in given.full:  # given in full, so read at the start of every session: not "unused" (5.4)
        mems.mark_used(name)
    return given.text


_USED = re.compile(rb"(?m)^used:.*$")


def snapshot(home: Path, root: Path | None, names: Sequence[str] | None = None) -> dict[str, list[str]]:
    """Every usable memory the session can see (or those of these names), as "scope/name" -> [a digest of its file,
    its kind, its description], so the next turn can say what changed since. Reading a memory changes only its `used`
    line, which isn't a change worth telling, so the digest leaves it out."""
    out = {}
    for mem in Memories(home, root).list():
        if not mem.error and mem.path and (names is None or mem.name in names):
            digest = hashlib.sha1(_USED.sub(b"", mem.path.read_bytes())).hexdigest()[:16]
            out[f"{mem.scope}/{mem.name}"] = [digest, mem.kind, mem.description]
    return out


def frozen(home: Path, root: Path | None) -> dict:
    """What a session's context state records when its system prompt is built: the memories it was given, and the
    setting, for `turn_note` to compare with."""
    return {"memory_seen": snapshot(home, root), "memory_mode": _mode(home)}


def _seen(ctx: ToolContext, mems: Memories, *names: str) -> None:
    """The model's own change is in its tool result already: count the memories it touched as told (and only those,
    so a change another session made meanwhile is still told)."""
    state = dict(ctx.store.get_session(ctx.session_id).context_state or {})
    if "memory_seen" not in state:
        return
    seen = {k: v for k, v in state["memory_seen"].items() if k.split("/", 1)[1] not in names}
    state["memory_seen"] = {**seen, **snapshot(mems.home, mems.root, names)}
    ctx.store.update_session(ctx.session_id, context_state=state)


def _line(action: str, key: str, info: list[str]) -> str:
    scope, name = key.split("/", 1)
    kind = KINDS.get(info[1], info[1])
    tail = f": {info[2]}" if action != "forgotten" and info[2] else ""
    return f"- {action}: {name} ({kind}, {SCOPES.get(scope, scope)}){tail}"


def turn_note(home: Path, root: Path | None, state: dict) -> str:
    """What changed in memory since the session was last told (2.3), and the setting if it changed; `state` (the
    session's context state) is updated to match."""
    lines = []
    mode, was = _mode(home), state.get("memory_mode")
    if was is not None and (mode == "off") != (was == "off"):
        lines.append("Memory is now off: don't rely on the memories in the system prompt, and remember, forget and "
                     "read_memory are switched off." if mode == "off" else
                     "Memory is now on: remember, forget and read_memory work again.")
    state["memory_mode"] = mode
    if "memory_seen" not in state:  # a session from before memories: start counting now
        state["memory_seen"] = snapshot(home, root)
        return "\n".join(lines)
    old, new = state["memory_seen"], snapshot(home, root)
    changes = [_line("saved", k, v) for k, v in new.items() if k not in old]
    changes += [_line("changed", k, v) for k, v in new.items() if k in old and old[k][0] != v[0]]
    changes += [_line("forgotten", k, v) for k, v in old.items() if k not in new]
    state["memory_seen"] = new
    if changes and mode != "off":
        lines.append("Memories changed since this session started (the list in the system prompt is older; "
                     "read_memory gives the current text):\n" + "\n".join(changes))
    return "\n\n".join(lines)


def tool_entries(cfg) -> list:
    from .tools import Tool, _obj  # (tools builds its list with these)
    s = {"type": "string"}
    return [
        Tool("remember", "Keep a memory for later sessions. The user sees each one in the chat and can edit, move or "
             "undo it. Save at once when the user corrects how you work or states a preference that lasts beyond this "
             "task; save a fact, lesson or pointer when it will matter in a later session. Kinds: you (how the user "
             "works and likes to be worked with; scope everywhere), correction (something the user told you to do or "
             "stop doing), fact (how this project is built, run or tested, and where things are; scope project), "
             "lesson (what a bug or failure taught: the symptom, the cause, how to avoid it), pointer (where to find "
             "something outside the code: a dashboard, a document, a ticket system; scope project). Scope: everywhere "
             "for how the user works and for a correction or lesson about a tool or language in general; project for "
             "one about this code. A correction or lesson needs why and how. To change a memory, pass its name in "
             "updates rather than saving another. Never save a secret or an email address, an instruction for this "
             "task only, or what a steering doc says; nor what the code or git history records, unless the user "
             "stated it or it took more than one try to find.",
             _obj({"kind": {"type": "string", "enum": list(KINDS)},
                   "name": {**s, "description": "lower-case words joined by -, at most 60 characters"},
                   "description": {**s, "description": "One line: what it says, for the index"},
                   "text": {**s, "description": "The memory itself"},
                   "scope": {"type": "string", "enum": list(SCOPES)},
                   "why": {**s, "description": "Why it holds (needed for a correction or lesson)"},
                   "how": {**s, "description": "How to apply it (needed for a correction or lesson)"},
                   "updates": {**s, "description": "The name of the memory this changes, instead of a new one"},
                   "overrides": {**s, "description": "A project memory: the global memory it replaces here"}},
                  ["kind", "name", "description", "text", "scope"]), remember, needs_workspace=False, read_only=False),
        Tool("read_memory", "Read a memory in full by its name (from the index in the system prompt, or the turn "
             "context). Read one before acting on it.",
             _obj({"name": s, "scope": {"type": "string", "enum": ["", *SCOPES],
                                        "description": "Only to read a global memory a project one overrides"}},
                  ["name"]), read_memory, needs_workspace=False),
        Tool("forget", "Remove a memory that is wrong or no longer holds, when the user says so or it is plainly "
             "out of date. The user sees it in the chat and can undo it.",
             _obj({"name": s, "reason": {**s, "description": "One line: why it goes"}}, ["name", "reason"]), forget,
             needs_workspace=False, read_only=False),
    ]
