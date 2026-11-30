"""Promote (spec workspace-memory, 6.1, 6.2): a memory that has proved itself becomes a steering doc.

A project memory is proposed as a new file in the workspace's `.codepilot/steering/`, the way any change you make is
(`store.add_proposal`, `source="user"`, as replace.py's are): you review it in Review and apply or reject it. It is an
`auto` doc, listed for codepilot by the memory's description and loaded when relevant. When it is applied the memory
is forgotten (`applied`, from the apply endpoint), with Undo. Which proposal promotes which memory is recorded in
`~/.codepilot/memory/.promotions/<proposal id>.json`.

A global memory's doc goes to `~/.codepilot/steering/`, outside any workspace, so it can't be a change applied there:
it opens as an unsaved draft in the editor, which you save through `/api/steering/global` as the Steering view does,
and the page then forgets the memory, with Undo (memories.js).
"""

from __future__ import annotations

import json
from pathlib import Path

from . import steering
from .memory import Memories, Memory, MemoryRefused, write_atomic
from .store import Store
from .tools import proposal_view, unified_diff

PROMOTIONS = ".promotions"
STEERING = ".codepilot/steering"


def doc(mem: Memory) -> str:
    """The steering doc a memory becomes: `auto`, so codepilot loads it when the description matches the task."""
    title = mem.description.strip().rstrip(".")
    body = mem.body().strip()
    return f"---\ninclusion: auto\ndescription: {mem.description.strip()}\n---\n\n# {title}\n\n{body}\n"


def _usable(mems: Memories, name: str, scope: str) -> Memory:
    mem = mems.get(name, scope or None)
    if mem is None or mem.scope != (scope or mem.scope):
        raise MemoryRefused(f"there is no memory named {name!r}")
    if mem.error:
        raise MemoryRefused(f"{name} can't be used ({mem.error}), so it can't be promoted")
    if not steering.NAME.match(mem.name):
        raise MemoryRefused(f"{name} can't name a steering doc")
    return mem


def _waiting(mems: Memories, store: Store, sid: str, mem: Memory) -> int | None:
    for path in sorted((mems.base / PROMOTIONS).glob("*.json")) if (mems.base / PROMOTIONS).is_dir() else []:
        try:
            rec = json.loads(path.read_text())
            prop = store.get_proposal(int(rec["proposal"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if rec.get("name") == mem.name and rec.get("scope") == mem.scope and prop.status == "pending" \
                and prop.session_id == sid:
            return prop.id
    return None


def promote(mems: Memories, store: Store, sid: str, name: str, scope: str) -> dict:
    """A project memory: its steering doc as a change waiting for review ({"proposal": …}). A global one: the doc to
    open as a draft for `~/.codepilot/steering/` ({"draft": …}). Nothing is written to a steering folder here."""
    mem = _usable(mems, name, scope)
    content = doc(mem)
    if mem.scope == "everywhere":
        target = mems.home / "steering" / f"{mem.name}.md"
        if target.exists():
            raise MemoryRefused(f"a global steering doc named {mem.name}.md already exists")
        return {"draft": {"name": mem.name, "content": content, "path": str(target),
                          "label": f"~/.codepilot/steering/{mem.name}.md"}}
    rel = f"{STEERING}/{mem.name}.md"
    if (mems.root / rel).exists():
        raise MemoryRefused(f"a steering doc named {rel} already exists")
    if (pid := _waiting(mems, store, sid, mem)) is not None:
        raise MemoryRefused(f"{mem.name} is already waiting in Review as change #{pid}")
    prop = store.add_proposal(sid, rel, "", content, f"Promote the memory {mem.name} to a steering doc (the memory is "
                                                     "forgotten once this is applied)", source="user")
    write_atomic(mems.base / PROMOTIONS / f"{prop.id}.json",
           json.dumps({"proposal": prop.id, "name": mem.name, "scope": mem.scope, "session": sid}).encode())
    return {"proposal": proposal_view(prop, unified_diff(rel, "", content))}


def applied(home: Path, store: Store, prop) -> dict | None:
    """After a change is applied: if it promotes a memory, forget it (6.1), and say which with the change for Undo."""
    path = Path(home) / "memory" / PROMOTIONS / f"{prop.id}.json"
    try:
        rec = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if rec.get("change") or rec.get("gone"):
        return None
    sess = store.get_session(prop.session_id)
    mems = Memories(home, Path(sess.repo).expanduser().resolve() if sess.repo else None)
    try:
        change = mems.forget(str(rec.get("name", "")), str(rec.get("scope", "")) or None)
    except MemoryRefused:  # forgotten or renamed since: the doc stands, and there is nothing to undo
        write_atomic(path, json.dumps({**rec, "gone": True}).encode())
        return None
    write_atomic(path, json.dumps({**rec, "change": change.id}).encode())
    return {"change": change.id, "name": change.name, "scope": change.scope, "path": prop.path}
