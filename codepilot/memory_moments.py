"""Learning at the moments that teach (spec workspace-memory, 3.2), and the memories a summary suggests (3.4).

A moment is a tool result that usually follows learning something: a spec task marked done (the last one ends a spec
run), tests passing after they failed in the same turn, a command working after the same program failed in the same
turn, and Verify passing after it failed in the session. That tool's result ends with one sentence asking codepilot to
consider saving what it learned, at most once a turn and never with memory Off: it costs no model call, and "nothing
worth keeping" is a fine answer. `moment` is the rule, pure; `apply` keeps its state in the session's context state.

A message from the user that reads like a lasting correction ("always", "never", "don't", "stop", "from now on", "in
this repo") gets a nudge in that turn's context (`nudge`), never in the system prompt, which is frozen for the
session: in use, codepilot saved corrections late (often only at /reflect) when nothing reminded it. `correction` is
the rule, pure: no model call, at most once a turn since a turn has one message.

A summary (compaction, or continuing in a new session) ends with a "Worth remembering" section of up to three
memories in the remember tool's fields. `candidates` takes it out of the summary, which never keeps it, and `propose`
leaves each waiting for Keep or Discard, whatever the setting: they were picked without the conversation going on.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

from . import memory, prompts, router, shellparse, verification
from .memory import Memories, Memory, MemoryRefused

SENTENCE = "If this taught something that will matter in later sessions, save it with remember; otherwise carry on."
# After something works that had failed: more concrete, and first in the result, since in use (and in the memory eval)
# the general sentence at the end of a passing result was read past, and "could a later session trip on it" let the
# model call a project's own quirk general knowledge.
FIXED = ("Before you sum up: this worked after it failed earlier in this turn. What you learned about this project on "
         "the way (how its code, a library or a tool here behaves, what caused the failure, what fixed it) is what a "
         "later session would otherwise find out again: save it now with remember as a lesson (the symptom, the cause, "
         "how to avoid it). Skip it only if it is general knowledge any engineer has, and then say so in one line.")
NUDGE = ("The user's message may hold a lasting correction or preference: how you should work beyond this task. If it "
         "does, save it now with remember (a correction, or kind you) before carrying on; if it's for this task only, "
         "don't.")
FACT_NUDGE = ("The user's message states a fact about the project or how they work. If it will matter in a later "
              "session (a host, a port, a setup step, where something lives), save it now with remember as a fact, a "
              "pointer or kind you, even if a file also records it; if it's for this task only, don't.")
# Words that mark an instruction meant to last; a question, or the words inside `code`, never count.
_LASTING = re.compile(r"\b(?:always|never|don'?t|do not|stop|from now on|going forward|in this (?:repo|project|codebase)"
                      r"|here we|i'?d rather|i prefer)\b|^\s*no\b[,.!]", re.IGNORECASE)
# Words that introduce a fact the user is telling you (in use, facts given as context were never kept).
_STATED = re.compile(r"\b(?:for context|fyi|heads up|note that|just so you know|for the record|bear in mind|keep in "
                     r"mind)\b", re.IGNORECASE)
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)
_SENTENCES = re.compile(r"[^.!?\n]+[.!?]*")
SUMMARY_SECTION = prompts.WORTH_REMEMBERING
TOOLS = {"update_task", "run_tests", "run_command", "verify_changes"}
BUILTINS = {"cd", "export", "source", ".", "set", "unset", "true", "false", "echo", "test", "["}  # not "a program"
MAX_CANDIDATES = 3
_PASSED = {verification.STATUS_TEXT[s] for s in ("pass", "preexisting", "partial")}
_FAILED = {verification.STATUS_TEXT[s] for s in ("fail", "inconclusive", "error", "timeout")}
_SECTION = re.compile(r"\n*^#+\s*Worth remembering\s*$.*", re.MULTILINE | re.DOTALL | re.IGNORECASE)
_JSON = re.compile(r"```(?:json)?\s*(\[.*?\])\s*```", re.DOTALL)


def correction(text: str) -> str | None:
    """The nudge if the user's message reads like a lasting correction or preference, the fact nudge if it states a
    fact ("for context", "FYI", "heads up"), else None. A rule on the words, so it costs nothing: the model decides
    whether it holds beyond the task. One a turn: a correction wins."""
    plain = _CODE.sub(" ", text or "")
    said = [s.strip() for s in _SENTENCES.findall(plain) if not s.strip().endswith("?")]
    if any(_LASTING.search(s) for s in said):
        return NUDGE
    return FACT_NUDGE if any(_STATED.search(s) for s in said) else None


def nudge(text: str, home: Path) -> str | None:
    """For the turn context (agent._turn_context): the nudge, never with memory Off."""
    return correction(text) if memory.settings(home)["mode"] != "off" else None


def _programs(command: str) -> set[str]:
    return {c[0] for c in shellparse.simple_commands(command or "") if c and c[0] not in BUILTINS}


def _verified(output: str) -> str | None:
    """pass, fail, or None, from what verify_changes said (verification.describe)."""
    said = re.match(r"^Verified pending changes? [#\d, ]+: (.*?) \(", output or "")
    if not said:
        return None
    return "pass" if said.group(1) in _PASSED else "fail" if said.group(1) in _FAILED else None


def moment(tool: str, inp: dict, output: str, is_error: bool, turn: dict, session: dict) -> str | None:
    """The sentence if this result is a moment, else None. `turn` and `session` keep what the rule must remember
    (a failure earlier in the turn, or in the session for Verify, and whether this turn was reminded already)."""
    fired = False
    if tool == "update_task":
        fired = not is_error and inp.get("status") == "done" and " is now done" in output
    elif tool == "run_tests":
        if router.failed_run(tool, output, is_error):
            turn["tests_failed"] = True
        else:
            fired = bool(turn.get("tests_failed"))
    elif tool == "run_command":
        ran = _programs(str(inp.get("command", "")))
        if router.failed_run(tool, output, is_error):
            turn["failed"] = sorted(set(turn.get("failed", [])) | ran)
        else:
            fired = bool(ran & set(turn.get("failed", [])))
    elif tool == "verify_changes":
        verdict = _verified(output)
        if verdict == "fail":
            session["verify_failed"] = True
        elif verdict == "pass":
            fired, session["verify_failed"] = bool(session.get("verify_failed")), False
    if not fired or turn.get("reminded"):
        return None
    turn["reminded"] = True
    return SENTENCE if tool == "update_task" else FIXED


def apply(store, session_id: str, tu: dict, output: str, is_error: bool, home: Path) -> str:
    """The tool's result, ending with the sentence if it marks a moment (agent._after_result calls this)."""
    if tu["name"] not in TOOLS or memory.settings(home)["mode"] == "off":
        return output
    state = dict(store.get_session(session_id).context_state or {})
    turn = dict(state.get("turn") or {})  # (agent._start_turn starts a new one each turn)
    seen, session = dict(turn.get("moments") or {}), dict(state.get("moments") or {})
    said = moment(tu["name"], tu.get("input") or {}, str(output), is_error, seen, session)
    turn["moments"], state["turn"], state["moments"] = seen, turn, session
    store.update_session(session_id, context_state=state)
    if said == FIXED:  # first, before the output that says it passed: at the end it was read past
        return f"{said}\n\n{output}"
    return f"{output}\n\n{said}" if said else output


# -- what a summary suggests (3.4) ----------------------------------------------------------------------------------

def candidates(summary: str) -> tuple[str, list[dict]]:
    """The summary without its "Worth remembering" section, and the memories that section lists (at most three; a
    list that can't be read is none)."""
    found = _SECTION.search(summary or "")
    if not found:
        return summary, []
    rest = summary[:found.start()].rstrip()
    listed = _JSON.search(found.group(0))
    try:
        items = json.loads(listed.group(1)) if listed else []
    except ValueError:
        items = []
    # It suggests three: one that breaks a rule is dropped, not replaced by a fourth.
    return rest, [i for i in items if isinstance(i, dict)][:MAX_CANDIDATES]


def kept_names(home: Path, root: Path | None, limit: int = 80) -> list[str]:
    """The memories already kept, by name, for the summary's request: it never sees them otherwise, and in use it
    suggested one that was already kept."""
    if memory.settings(home)["mode"] == "off":
        return []
    return sorted({m.name for m in Memories(home, root).list() if not m.error})[:limit]


def propose(home: Path, root: Path | None, session_id: str, items: list[dict]) -> Iterator[dict]:
    """Each candidate waits for Keep or Discard (never kept on its own), as a chat line; one that breaks a rule (a
    secret, the wrong scope) is dropped. Nothing with memory Off."""
    if memory.settings(home)["mode"] == "off":
        return
    mems = Memories(home, root)
    kept = set(kept_names(home, root, limit=10_000))
    fields = set(Memory.__dataclass_fields__) - {"created", "updated", "used", "session", "error", "path"}
    for item in items[:MAX_CANDIDATES]:
        given = {k: str(v) for k, v in item.items() if k in fields and isinstance(v, (str, int, float))}
        if given.get("name", "").strip() in kept:  # already kept: the conversation changes a memory, not a summary
            continue
        try:
            entry = mems.propose(Memory(**{"name": "", "kind": "", "scope": "", "description": "", "text": "",
                                           **given}), session=session_id)
        except (MemoryRefused, TypeError):
            continue
        m = entry["memory"]
        yield {"type": "memory", "action": "pending", "status": "waiting", "pending": entry["id"], "step": "",
               "memory": {k: m[k] for k in ("name", "kind", "scope", "description")}, "from": "summary"}
