"""Tidy (spec workspace-memory, 5.2, 5.4): codepilot proposes merges, rewrites and removals, and you accept each.

`/tidy` (a bundled, user-only skill; the Memory view's Tidy button sends it) starts a tidy turn. Its message carries
every memory as the Memory view lists it, with when each was last read, the ones unused for 90 days, the ones that
name a path no longer there, and how many are left out of what a session is given (`start`). In that turn every
`remember` and `forget` waits in `.pending/` whatever the setting (`waits`), so nothing changes until you accept it,
one by one. Tidy is offered (`due`) when memories are left out (2.4) or 30 have been saved since the last tidy.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from . import memory, skills
from .memory import KINDS, SCOPES, Memories, Memory

SKILL = "tidy"
SINCE_TIDY = 30  # new memories since the last tidy before it is offered (5.2)
UNUSED_DAYS = 90  # not read for this long: shown, never removed on its own (5.4)


def last_read(mem: Memory) -> str:
    """When it was last read, or else last changed: a memory never read since it was saved counts from then."""
    return mem.used or mem.updated or mem.created


def unused(mems: Memories, days: int = UNUSED_DAYS) -> list[Memory]:
    """The usable memories not read for `days` (5.4), oldest first."""
    cut = (mems.clock().date() - timedelta(days=days)).isoformat()
    old = [m for m in mems.list() if not m.error and last_read(m) and last_read(m) < cut]
    return sorted(old, key=lambda m: (last_read(m), m.name))


def due(home: Path, mems: Memories, left_out: int | None = None) -> dict:
    """Whether to offer Tidy, and why: memories left out of what a session is given, or 30 saved since the last."""
    left = mems.given().left_out if left_out is None else left_out
    since = memory.settings(home)["since_tidy"]
    return {"due": memory.settings(home)["mode"] != "off" and (left > 0 or since >= SINCE_TIDY),
            "left_out": left, "since_tidy": since, "unused": [f"{m.scope}/{m.name}" for m in unused(mems)],
            "tidied": memory.settings(home)["tidied"]}


def is_tidy(text: str, root: Path | None, home: Path) -> bool:
    found = skills.slash_command(text or "", root, home)
    return bool(found) and found[0].name == SKILL


def waits(state: dict) -> bool:
    """Whether this turn is a tidy turn (agent._start_turn records it), so each change waits for the user."""
    return bool((state.get("turn") or {}).get("tidy"))


def _row(m: Memory, gone: list[str], left: set[str], old: set[str]) -> str:
    marks = []
    if f"{m.scope}/{m.name}" in old:
        marks.append(f"unused for {UNUSED_DAYS} days")
    if gone:
        marks.append("may be out of date: " + ", ".join(gone) + " not found")
    if m.name in left:
        marks.append("left out of what a session is given")
    read = f", last read {m.used}" if m.used else ", never read"
    head = f"### {m.name} ({KINDS[m.kind]}, {SCOPES[m.scope]}; saved {m.created}, changed {m.updated}{read})"
    return head + (f" [{'; '.join(marks)}]" if marks else "") + f"\n{m.description}\n\n{m.body()}"


def start(home: Path, root: Path | None, folders: Sequence[Path], text: str) -> str:
    """For a /tidy message: every memory, for the turn's message, and the count since the last tidy starts again.
    "" for any other message, or with memory Off (the tools refuse then)."""
    if not is_tidy(text, root, home) or memory.settings(home)["mode"] == "off":
        return ""
    mems = Memories(home, root, folders)
    usable = [m for m in mems.list() if not m.error]
    given = mems.given()
    shown = set(given.full) | set(given.index) | set(given.overridden)
    left = {m.name for m in usable if m.name not in shown}
    old = {f"{m.scope}/{m.name}" for m in unused(mems)}
    memory.set_settings(home, tidied=mems.clock().date().isoformat(), since_tidy=0)
    if not usable:
        return "<memories>\nNo memories are kept yet: there is nothing to tidy.\n</memories>"
    rows = [_row(m, memory.stale(m, mems.folders), left, old) for m in usable]
    head = (f"Every memory kept ({len(usable)}; {given.left_out} left out of what a session is given, "
            f"{len(old)} unused for {UNUSED_DAYS} days). In this turn each remember and forget waits for the user to "
            "accept it, one by one: nothing changes until they do.")
    return "<memories>\n" + head + "\n\n" + "\n\n".join(rows) + "\n</memories>"
