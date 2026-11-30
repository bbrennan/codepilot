"""The Memory view's endpoints (spec workspace-memory): the list (with when Tidy is due), what you do to a memory
(Promote too), its file in the editor, and the setting. server.py routes here; memory.py knows memories. The page names a memory by scope and name, and a change
by its id, never by a path. Blocking file work: the server runs these in a worker thread."""

from __future__ import annotations

from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import folders, memory, memory_promote, memory_tidy
from .memory import Memories, Memory, MemoryRefused
from .store import Store

# What the Add form may set; the rest (dates, the session, the file) is codepilot's.
FIELDS = ("name", "kind", "scope", "description", "text", "why", "how", "overrides")


def _err(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _memories(home: Path, store: Store, sid: str) -> Memories:
    """The session's view: global memories, and its main folder's (a session with added folders has one project)."""
    sess = store.get_session(sid)  # KeyError: the server answers 404
    root = Path(sess.repo).expanduser().resolve() if sess.repo else None
    return Memories(home, root, folders.added(sess) if root else [])


def _text(data: dict, key: str) -> str:
    value = data.get(key, "")
    if not isinstance(value, str):
        raise MemoryRefused(f"{key} must be text")
    return value


def listing(home: Path, store: Store, sid: str) -> dict:
    mems = _memories(home, store, sid)
    if mems.root is not None:
        mems.import_notes(store.notes_path(str(mems.root)))  # a folder opened here first: its notes come in now (1.6)
    left_out = mems.given().left_out
    tidy = memory_tidy.due(home, mems, left_out)
    unused = set(tidy["unused"])
    shown = []
    for m in mems.list():
        row = {k: v for k, v in m.public().items() if k != "path"}
        row["stale"] = memory.stale(m, mems.folders) if not m.error else []
        row["unused"] = f"{m.scope}/{m.name}" in unused  # not read for 90 days: Tidy shows it, nothing removes it (5.4)
        shown.append(row)
    return {"mode": memory.settings(home)["mode"], "memories": shown, "pending": mems.pending(),
            "left_out": left_out, "tidy": tidy,
            "project": {"name": mems.root.name, "path": str(mems.root)} if mems.root else None}


def act(home: Path, store: Store, sid: str, data: dict) -> dict:
    """add, move, forget, undo, keep, discard or promote: the change it made (for Undo), and the new list. Promote
    answers with the steering doc as a change to review (a project memory) or as a draft (a global one) instead."""
    mems = _memories(home, store, sid)
    action = data.get("action")
    change = None
    if action == "promote":
        made = memory_promote.promote(mems, store, sid, _text(data, "name"), _text(data, "scope"))
        return {**made, "change": None, "list": listing(home, store, sid)}
    if action == "add":
        fields = data.get("memory")
        if not isinstance(fields, dict):
            raise MemoryRefused("add needs the memory's fields")
        given = {k: _text(fields, k) for k in FIELDS if k in fields}
        change = mems.save(Memory(**{"description": "", "text": "", "name": "", "kind": "", "scope": "", **given,
                                     "session": sid}))
    elif action == "move":
        change = mems.move(_text(data, "name"), _text(data, "to"), _text(data, "scope") or None)
    elif action == "forget":
        change = mems.forget(_text(data, "name"), _text(data, "scope") or None)
    elif action == "undo":
        change = mems.undo_id(_text(data, "change"))
    elif action == "keep":
        change = mems.keep(_text(data, "pending"))
    elif action == "discard":
        mems.discard(_text(data, "pending"))
    else:
        raise MemoryRefused("action must be add, move, forget, undo, keep, discard or promote")
    return {"change": {"id": change.id, "action": change.action, "name": change.name, "scope": change.scope}
            if change else None, "list": listing(home, store, sid)}


def read_file(home: Path, store: Store, sid: str, request: Request) -> Response:
    """A memory's file as it is, for Show and Edit (the file is outside the workspace, as a global steering doc is)."""
    mems = _memories(home, store, sid)
    name, scope = request.query_params.get("name", ""), request.query_params.get("scope", "")
    try:
        path = mems.dir(scope) / f"{name}.md"
    except MemoryRefused as exc:
        return _err(str(exc))
    if not memory.NAME.match(name) or not path.is_file():
        return _err(f"There is no memory named {name!r}.", 404)
    return JSONResponse({"name": name, "scope": scope, "label": path.name, "path": str(path),
                         "content": path.read_text(errors="replace"), "mtime": str(path.stat().st_mtime_ns)})


def write_file(home: Path, store: Store, sid: str, data: dict) -> Response:
    mems = _memories(home, store, sid)
    try:
        change = mems.write_file(_text(data, "name"), _text(data, "scope"), _text(data, "content"),
                                 base_mtime=_text(data, "base_mtime") or None, force=bool(data.get("force")))
    except memory.Conflict as exc:
        return _err(f"{exc}.", 409)
    path = mems.dir(data["scope"]) / f"{data['name']}.md"
    return JSONResponse({"mtime": str(path.stat().st_mtime_ns), "change": change.id})


def set_mode(home: Path, data: dict) -> dict:
    return memory.set_settings(home, mode=data.get("mode"))
