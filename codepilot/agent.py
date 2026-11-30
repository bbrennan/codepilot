"""The agent loop: model <-> tools, with approval pauses, an explore sub-agent, and rolling-summary memory.

Every public method is a generator of UI events (dicts with a "type" key), so the web server and
the terminal REPL render the same stream.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import traceback
import uuid
from collections.abc import Callable, Generator, Iterator
from pathlib import Path
from typing import Any

from . import (approval_policy, checkpoints, checks, folders, gitstate, images, memory_moments, memory_tidy,
               memory_tools, mentions, models, modes, plans, prompts, replace, repomap, router, skills, spec_profiles,
               spec_reminder, spec_runs, specs, spend, steering, task_tests, unanswered, verification, webtools)
from .bedrock import BedrockError, make_client
from .config import Config
from .context import CLEARED_PREFIX, ContextManager, is_overflow
from .store import QUEUED_PREFIX, Session, Store
from .tools import (SKIP_DIRS, Tool, ToolContext, ToolError, build_tools, detect_test_cmd, execute, proposal_view,
                    trace_roots)

log = logging.getLogger(__name__)
UI_OUTPUT_LIMIT = 6000
TAINT_SOURCES_KEPT = 20
WARN_PERCENT = round(spend.WARN_AT * 100)
EXPLORE_MAX_STEPS = 12



def make_llm(cfg: Config) -> Any:
    if cfg.provider == "ollama":
        from .ollama import Ollama

        return Ollama(cfg)
    if cfg.provider == "anthropic":
        from .anthropic_api import AnthropicAPI

        return AnthropicAPI(cfg)
    if cfg.provider == "openai":
        from .openai_api import OpenAIAPI

        return OpenAIAPI(cfg)
    from .bedrock import BedrockRouter

    return BedrockRouter(cfg)


def is_user_turn(message: dict) -> bool:
    return message["role"] == "user" and any("text" in b for b in message["content"])


def arg_summary(tool_input: dict) -> str:
    for key in ("path", "pattern", "query", "command", "args", "task", "name", "log_group", "note"):
        if tool_input.get(key):
            return str(tool_input[key])[:160]
    return json.dumps(tool_input)[:160]


class Agent:
    def __init__(self, cfg: Config, store: Store, llm: Any | None = None,
                 logs_client_factory: Callable[[], Any] | None = None):
        self.cfg = cfg
        self.store = store
        self.llm = llm or make_llm(cfg)
        self.tools: dict[str, Tool] = {t.name: t for t in build_tools(cfg)}
        self._logs_client = None
        self._logs_factory = logs_client_factory or self._default_logs_client
        self._cancelled: set[str] = set()
        self._queues: dict[str, list[dict]] = {}  # messages typed while a turn runs, read at the next step
        self._queue_lock = threading.Lock()
        self.spend = spend.Spend(cfg, store)
        self.ctxm = ContextManager(cfg, store, self.llm, self._model_call, self.spend.capped,
                                   fast_model=lambda: self.tier_model("fast"))

    def cancel(self, session_id: str) -> list[str]:
        """Ask a running turn to stop at the next safe point. Returns queued messages, so the UI can put them
        back in the message box instead of losing them."""
        self._cancelled.add(session_id)
        return [q["text"] for q in self.take_queue(session_id)]

    # -- queued messages: typed while a turn runs ------------------------------------------------

    def enqueue(self, session_id: str, text: str, when: str = "now") -> dict:
        """when="now" steers the running turn (read at its next step); "after" runs as its own turn once the
        current one finishes."""
        item = {"id": uuid.uuid4().hex[:10], "text": text, "when": "after" if when == "after" else "now"}
        with self._queue_lock:
            self._queues.setdefault(session_id, []).append(item)
        return item

    def dequeue(self, session_id: str, qid: str) -> bool:
        with self._queue_lock:
            items = self._queues.get(session_id, [])
            kept = [q for q in items if q["id"] != qid]
            self._queues[session_id] = kept
            return len(kept) != len(items)

    def requeue(self, session_id: str, qid: str, when: str) -> bool:
        """Switch a waiting message between steering now and running after."""
        with self._queue_lock:
            for q in self._queues.get(session_id, []):
                if q["id"] == qid:
                    q["when"] = "after" if when == "after" else "now"
                    return True
        return False

    def take_queue(self, session_id: str, when: str | None = None) -> list[dict]:
        with self._queue_lock:
            items = self._queues.pop(session_id, [])
            if when is None:
                return items
            taken = [q for q in items if q["when"] == when]
            if len(taken) != len(items):
                self._queues[session_id] = [q for q in items if q["when"] != when]
            return taken

    def queued(self, session_id: str) -> list[dict]:
        with self._queue_lock:
            return list(self._queues.get(session_id, []))

    def _next_queued_turn(self, session_id: str) -> list[dict]:
        """The messages for the next queued turn: one "run after" message, or the steering messages that
        arrived too late for the turn they were meant for (together)."""
        with self._queue_lock:
            items = self._queues.get(session_id, [])
            if not items:
                return []
            n = 1
            if items[0]["when"] == "now":
                while n < len(items) and items[n]["when"] == "now":
                    n += 1
            self._queues[session_id] = items[n:]
            return items[:n]

    def _deliver_queue(self, session_id: str) -> Iterator[dict]:
        """Mid-turn: add steering messages to the conversation before the next model call."""
        items = self.take_queue(session_id, "now")
        if not items:
            return
        last = self.store.last_message(session_id)
        blocks = [{"text": QUEUED_PREFIX + q["text"]} for q in items]
        if last and last[1]["role"] == "user":
            self.store.replace_content(last[0], last[1]["content"] + blocks)
        else:
            self.store.add_message(session_id, "user", blocks)
        for q in items:  # part of a running turn, so no mid: it can't be edited or retried on its own
            yield {"type": "user", "text": q["text"], "queued_id": q["id"]}

    # -- rewind: edit an earlier message, or retry the last one ---------------------------------

    def rewind(self, session_id: str, mid: int, text: str, tier: str | None = None,
               restore: list[int] | None = None, keep: list[int] | None = None) -> Iterator[dict]:
        """Remove a user message and everything after it, then send `text` in its place. `restore`: applied
        changes the user chose to undo along with it (ids from the checkpoint preview); `keep`: ones the preview
        listed as left, reported but never undone."""
        if self.store.is_archived(mid):
            yield {"type": "error", "message": "That message was summarised when the conversation was compacted, "
                                               "so it can't be edited. Send a new message instead."}
            return
        target = next((msg for m, msg in self.store.messages(session_id) if m == mid), None)
        if not target or target["role"] != "user" or not target["content"] or "text" not in target["content"][0]:
            yield {"type": "error", "message": "Only a message that started a turn can be edited or retried."}
            return
        if restore or keep:
            done = yield from self._restore(session_id, restore or [], keep or [])
            if not done:
                return
        since = self.store.message_created(mid)
        self.store.delete_messages_from(session_id, mid)
        spec_runs.forget_from(self.store, session_id, mid)
        if since is not None:
            discarded = self.store.discard_pending_since(session_id, since)
            if discarded:
                yield {"type": "proposals_changed", "ids": discarded}
        yield plans.current(self.store, session_id)  # the plan as it was at that message
        state = dict(self.store.get_session(session_id).context_state or {})
        state["steering_loaded"] = []
        self.store.update_session(session_id, pending=None, context_state=state)
        yield from self.chat(session_id, text, tier)

    def _restore(self, session_id: str, ids: list[int], keep: list[int]) -> Generator[dict, None, bool]:
        """Undo these applied changes; False if that stopped partway (the caller then leaves the chat alone)."""
        sess = self.store.get_session(session_id)
        root = Path(sess.repo).expanduser().resolve()
        try:
            reverted, left = checkpoints.restore(root, self.store, session_id, ids, keep=keep,
                                                 folders=folders.added(sess))
        except checkpoints.RestoreError as exc:
            for p in exc.reverted:
                yield {"type": "proposal", "proposal": proposal_view(p, "")}
            yield {"type": "error", "message": checkpoints.failure(exc)}
            return False
        for p in reverted:
            yield {"type": "proposal", "proposal": proposal_view(p, "")}
        yield {"type": "notice", "message": checkpoints.summary(reverted, left)}
        return True

    # -- verification receipts: pending changes tested on a copy before review -------------------------

    def verify(self, session_id: str) -> Iterator[dict]:
        """Verify the pending changes now (the Verify button)."""
        self._cancelled.discard(session_id)
        yield from self._verify(session_id, self._ctx(self.store.get_session(session_id)))
        yield {"type": "done"}

    def _verify_if_due(self, session_id: str, ctx: ToolContext) -> Iterator[dict]:
        """At the end of a turn that left changes pending: verify them, if tests may run without asking and they
        weren't verified as they are now."""
        sess = self.store.get_session(session_id)
        if not self.cfg.verify or not sess.auto_approve or session_id in self._cancelled:
            return
        current = verification.current_fingerprint(self.store, session_id)
        latest = self.store.latest_receipt(session_id)
        if current and not (latest and latest["fingerprint"] == current):
            yield from self._verify(session_id, ctx)

    def _verify(self, session_id: str, ctx: ToolContext) -> Iterator[dict]:
        pending = verification.pending_of(self.store, session_id)
        if not pending:
            yield {"type": "notice", "message": "No changes are pending, so there's nothing to verify."}
            return
        yield {"type": "verifying", "ids": [p.id for p in pending]}
        receipt = verification.verify_session(self.store, self.cfg, session_id, ctx.root, ctx.cancelled)
        if receipt:
            yield {"type": "verification", "receipt": receipt}

    def _default_logs_client(self) -> Any:
        if self._logs_client is None:
            self._logs_client = make_client(self.cfg, "logs")
        return self._logs_client

    # -- public API -----------------------------------------------------------------------------

    def chat(self, session_id: str, text: str, tier: str | None = None, pasted: list[dict] | None = None
             ) -> Iterator[dict]:
        """`pasted`: image blocks the user pasted or dropped into the message box."""
        yield from self._chat_once(session_id, text, tier, pasted)
        yield from self._drain_queue_turns(session_id)

    def drain(self, session_id: str) -> Iterator[dict]:
        """Run whatever is still queued (the server calls this if a message arrives as a stream is ending)."""
        yield from self._drain_queue_turns(session_id)

    def _drain_queue_turns(self, session_id: str) -> Iterator[dict]:
        """Queued messages run as the next turns, one after another, in the same stream."""
        while self.queued(session_id) and session_id not in self._cancelled \
                and not self.store.get_session(session_id).pending:
            items = self._next_queued_turn(session_id)
            if not items:
                break
            text = "\n\n".join(q["text"] for q in items)
            yield {"type": "user", "text": text, "queued_ids": [q["id"] for q in items]}
            yield from self._chat_once(session_id, text)

    def _chat_once(self, session_id: str, text: str, tier: str | None = None, pasted: list[dict] | None = None
                   ) -> Iterator[dict]:
        sess = self.store.get_session(session_id)
        self._cancelled.discard(session_id)
        if sess.pending:
            # Like Claude Code: writing instead of approving declines the waiting call(s), and your message goes
            # to the model with that decision, with everything it carries (images, @files, a skill, steering).
            yield {"type": "notice", "message": "Declined the waiting command; your message goes to codepilot instead."}
            root = self._ctx(sess).root
            extra = yield from self._attachments(session_id, root, text, pasted)
            yield from self._resume(session_id, approve=False, feedback=text, attachments=extra)
            return
        if tier and tier != sess.tier:
            self.store.update_session(session_id, tier=tier)
        stripped = text.strip()
        if stripped == "/compact" or stripped.startswith("/compact "):
            yield from self.compact(session_id, stripped[len("/compact"):].strip())
            return
        if not sess.title:
            self.store.update_session(session_id, title=text.strip().splitlines()[0][:80])
        root = self._ctx(sess).root
        content = [{"text": text}, *(yield from self._attachments(session_id, root, text, pasted, steering=False))]
        if tidy := memory_tidy.start(self.cfg.home, root, folders.added(sess), text):  # /tidy: every memory (5.2)
            content.append({"text": tidy})
        started = self._spec_for_message(session_id, root, text)
        if started:
            yield started
        guide = self._message_steering(session_id, root, text)
        if guide:
            content.append({"text": guide[0]})
            yield {"type": "steering", "names": guide[1]}
        turn_context = self._turn_context(self.store.get_session(session_id), root, text)
        if turn_context:
            content.append({"text": turn_context})
        route = self._start_turn(session_id, text)
        if route:
            yield route
        yield from unanswered.announce(self.store, session_id)  # calls a crash left without a result
        last = self.store.last_message(session_id)
        if last and last[1]["role"] == "user":
            # A stop or error left the conversation ending on our side; Bedrock needs alternating roles.
            self.store.replace_content(last[0], last[1]["content"] + content)
            mid = last[0]
        else:
            mid = self.store.add_message(session_id, "user", content)
        yield {"type": "turn", "mid": mid}
        yield from self._loop(session_id)

    def _attachments(self, session_id: str, root: Path | None, text: str, pasted: list[dict] | None,
                     steering: bool = True) -> Generator[dict, None, list[dict]]:
        """What a message carries besides its text: an invoked /skill, @file contents, images (pasted, linked or
        named) and, unless the caller adds it later, steering it asks for. Yields the chat's events for them."""
        blocks = []
        slash = skills.slash_command(text, root, self.cfg.home)
        if slash:
            skill, rest = slash
            intro = f"The user invoked the /{skill.name} skill{': ' + rest if rest else ''}."
            blocks.append({"text": f'<skill name="{skill.name}">\n{intro} Follow these instructions:\n\n'
                                   f"{skill.body}\n</skill>"})
            yield {"type": "skill", "name": skill.name}
        block, labels = mentions.attachment_block(root, text, folders.added(self.store.get_session(session_id)))
        if block:
            blocks.append({"text": block})
            yield {"type": "attached", "paths": labels}
        linked, problems = images.from_message(text, root, folders.added(self.store.get_session(session_id)))
        shown = [(b, "pasted") for b in (pasted or [])] + linked
        for problem in problems:
            yield {"type": "notice", "message": f"Couldn't attach image {problem}"}
        if shown:
            blocks += [b for b, _ in shown][:images.MAX_PER_MESSAGE]
            yield {"type": "attached_images", "images": [{"url": images.save(self.cfg.home, b), "source": src}
                                                         for b, src in shown[:images.MAX_PER_MESSAGE]]}
        guide = self._message_steering(session_id, root, text) if steering else None
        if guide:
            blocks.append({"text": guide[0]})
            yield {"type": "steering", "names": guide[1]}
        return blocks

    # -- specs ----------------------------------------------------------------------------------

    def _spec_for_message(self, session_id: str, root: Path | None, text: str) -> dict | None:
        """In Spec mode with no active spec, the message describes a new one: create it."""
        sess = self.store.get_session(session_id)
        state = dict(sess.context_state or {})
        if sess.mode != "spec" or root is None or (state.get("spec") and specs.get(root, state["spec"])):
            return None
        kind = "bugfix" if re.search(r"\b(bug|broken|fails?|failing|error|crash|regression|wrong)\b", text, re.I) \
            else "feature"
        profile, description = spec_profiles.requested(text)
        base_name, n = specs.slug(description), 1
        name = base_name
        while specs.get(root, name):
            n += 1
            name = f"{base_name}-{n}"
        spec = specs.create(root, name, kind, profile)
        state["spec"] = spec.name
        self.store.update_session(session_id, context_state=state)
        return {"type": "spec", "name": spec.name, "created": True, "kind": kind}

    def _spec_blocks(self, sess: Session, root: Path | None, tu: dict) -> str | None:
        """Before the task list is approved, a spec session plans; it doesn't edit code."""
        if sess.mode != "spec" or tu["name"] not in ("propose_edit", "edit_notebook") or root is None:
            return None
        name = (self.store.get_session(sess.id).context_state or {}).get("spec")
        spec = specs.get(root, name) if name else None
        if spec and spec.phase != "implement":
            return (f"Spec '{spec.name}' is in the {spec.phase} phase: code changes wait until the user approves "
                    "the task list. Write the spec with write_spec.")
        return None

    # -- steering: always-on docs live in the system prompt; these load the rest when they apply --------

    def _steering_loaded(self, session_id: str) -> set[str]:
        return set((self.store.get_session(session_id).context_state or {}).get("steering_loaded", []))

    def _mark_steering(self, session_id: str, docs: list) -> None:
        state = dict(self.store.get_session(session_id).context_state or {})
        state["steering_loaded"] = sorted(set(state.get("steering_loaded", [])) | {d.label for d in docs})
        self.store.update_session(session_id, context_state=state)

    def _message_steering(self, session_id: str, root: Path | None, text: str) -> tuple[str, list[str]] | None:
        """Docs the user asked for with #name, and fileMatch docs for files they @-referenced."""
        asked = steering.requested(text, root, self.cfg.home)
        added = folders.added(self.store.get_session(session_id))
        paths = [m["path"] for m in mentions.find_mentions(root, text, added) if m["path"].is_file()]
        skip = self._steering_loaded(session_id) | {d.label for d in asked}
        found = steering.for_paths(paths, root, added, self.cfg.home, skip) if paths and root else []
        matched = [d for d, _ in found]
        if not asked and not matched:
            return None
        self._mark_steering(session_id, asked + matched)
        parts = [steering.render(d, root, "requested by the user") for d in asked]
        parts += [steering.render(d, owner, "applies to " + ", ".join(d.patterns)) for d, owner in found]
        return "\n\n".join(parts), [d.name for d in asked + matched]

    def _file_steering(self, ctx: ToolContext, tu: dict) -> list:
        """fileMatch docs for a file the model just read or edited (each loads once per session), as (doc, the folder
        it belongs to) pairs: its file references resolve there."""
        if tu["name"] not in ("read_file", "propose_edit", "read_notebook", "edit_notebook") or ctx.root is None:
            return []
        try:
            path = ctx.resolve(str(tu["input"].get("path", "")), must_exist=False)
        except ToolError:
            return []
        found = steering.for_paths([path], ctx.root, ctx.folders, self.cfg.home, self._steering_loaded(ctx.session_id))
        if found:
            self._mark_steering(ctx.session_id, [d for d, _ in found])
        return found

    def _turn_context(self, sess: Session, root: Path | None, text: str = "") -> str:
        """Per-turn facts that change (mode, git state, applied proposals), sent in the user message.

        Keeping them out of the system prompt keeps every earlier request a byte-identical prefix of the next
        one: prompt caching stays warm, and newer Claude models keep their earlier reasoning valid.
        """
        state = dict(sess.context_state or {})
        lines = []
        mode = modes.get(sess.mode, root, self.cfg.home)
        if state.get("mode") != mode.name:
            lines.append(f"Mode is now {mode.label}.\n" + modes.system_text(mode, root, self.cfg.home))
            state["mode"] = mode.name
        else:
            lines.append(f"Mode: {mode.label} (unchanged).")
        git = gitstate.summary(root)
        if git and git != state.get("git"):
            lines.append("Git:\n" + git)
            state["git"] = git
        auto = bool(state.get("auto_apply")) and not self.cfg.auto_apply_edits
        if auto != bool(state.get("auto_apply_told")):
            lines.append("Auto-apply is now ON for this session: propose_edit writes the change immediately (the user "
                         "can undo it), so verify each change with tests right after making it." if auto else
                         "Auto-apply is now OFF: proposed edits wait for the user to apply them.")
            state["auto_apply_told"] = auto
        spec_name = state.get("spec") if mode.name == "spec" else None
        spec = specs.get(root, spec_name) if spec_name and root else None
        if spec:
            lines.append(specs.turn_text(root, spec))
        dismissed = plans.dismissal_note(state)
        if dismissed:
            lines.append(dismissed)
        if memories := memory_tools.turn_note(self.cfg.home, root, state):  # changed since the prompt was frozen
            lines.append(memories)
        if nudge := memory_moments.nudge(text, self.cfg.home):  # a lasting correction? save it now, not at /reflect
            lines.append(nudge)
        receipt = self.store.latest_receipt(sess.id)
        if receipt and not receipt["told"]:
            if receipt["fingerprint"] == verification.current_fingerprint(self.store, sess.id):
                lines.append(verification.describe(receipt, "Verification of your pending changes"))
            self.store.mark_receipt_told(receipt["id"])  # a stale one is never worth telling
        outcomes = self.store.take_unreported_outcomes(sess.id)
        for p in outcomes:
            if p.source == "user":  # the user's own replacement (replace.py): only an applied one, in their words
                if mine := replace.outcome_note(p):
                    lines.append(mine)
                continue
            note = {"outdated": f"Proposal #{p.id} ({p.path}) is outdated: the file changed, so it can no longer be "
                                "applied. Propose it again against the current file if it's still needed.",
                    "superseded": f"Proposal #{p.id} ({p.path}) was replaced by your newer proposal for the same "
                                  "lines."}.get(p.status, f"Proposal #{p.id} ({p.path}) was {p.status} by the user.")
            if p.status == "applied" and p.check_text:
                note += f" Automatic checks on the file found:\n{p.check_text}"
            lines.append(note)
        self.store.update_session(sess.id, context_state=state)
        return "<turn_context>\n" + "\n\n".join(lines) + "\n</turn_context>" if lines else ""

    def tier_model(self, tier: str) -> str:
        """The tier's configured model, or the best enabled fallback if discovery found it unavailable."""
        return models.resolve_tiers(self.cfg, models.cached(self.cfg))["main" if tier == "auto" else tier]["model"]

    def auto_model(self, tier: str) -> str:
        """Auto uses the newest model of each class this account can use: Haiku (fast), Sonnet (main, the
        default), Opus (hard). Without discovery results, for non-Claude providers, or with
        CODEPILOT_LATEST_MODELS=0, it uses the tier's model."""
        if not self.cfg.latest_models:
            return self.tier_model(tier)
        return (models.best_in_family(models.cached(self.cfg), models.AUTO_FAMILIES[tier], like=self.cfg.models[tier])
                or self.tier_model(tier))

    def _model_for(self, sess: Session) -> str:
        """The model for this session's current turn: a pinned model, Auto's pick, or the mode's/session's tier."""
        if sess.model:
            return sess.model
        root = Path(sess.repo).expanduser().resolve() if sess.repo else None
        mode = modes.get(sess.mode, root, self.cfg.home)
        if sess.tier == "auto":
            route = (sess.context_state or {}).get("route") or {}
            return self.auto_model(route.get("tier") or mode.tier or "main")
        return self.tier_model(mode.tier or sess.tier)

    # -- Auto routing and turn bookkeeping ------------------------------------------------------

    def _start_turn(self, session_id: str, text: str) -> dict | None:
        """Reset per-turn counters; with Auto, choose this turn's tier. Returns the route event, if any."""
        sess = self.store.get_session(session_id)
        state = dict(sess.context_state or {})
        state["turn"] = {"failures": 0, "advised": False, "hit_limit": False,  # a tidy turn's changes all wait (5.2)
                         "tidy": memory_tidy.is_tidy(text, self._ctx(sess).root, self.cfg.home)}
        event = None
        if sess.tier == "auto" and not sess.model:
            root = Path(sess.repo).expanduser().resolve() if sess.repo else None
            mode = modes.get(sess.mode, root, self.cfg.home)
            pick = router.choose(mode.name, text, state.get("last_turn"))
            if mode.tier and pick.reason == "routine work":  # a custom mode's own tier beats the default rule
                pick = router.Route(mode.tier, f"{mode.label} mode prefers {mode.tier}")
            model = self.auto_model(pick.tier)
            state["route"] = {"tier": pick.tier, "reason": pick.reason, "model": model}
            event = {"type": "route", "tier": pick.tier, "model": model, "reason": pick.reason}
        model = self._model_for(Session(**{**sess.__dict__, "context_state": state}))
        if state.get("last_model") and state["last_model"] != model:
            # Another model can't validate this one's signed reasoning; drop it once at the switch.
            self.store.update_session(session_id, context_state=state)
            self._strip_reasoning(session_id)
            state = dict(self.store.get_session(session_id).context_state or {})
        state["last_model"] = model
        self.store.update_session(session_id, context_state=state)
        return event

    def _end_turn(self, session_id: str) -> None:
        state = dict(self.store.get_session(session_id).context_state or {})
        state["last_turn"] = state.pop("turn", {})
        self.store.update_session(session_id, context_state=state)

    def _turn_flag(self, session_id: str, **changes) -> dict:
        state = dict(self.store.get_session(session_id).context_state or {})
        turn = {**{"failures": 0, "advised": False, "hit_limit": False}, **state.get("turn", {})}
        for k, v in changes.items():
            turn[k] = turn.get(k, 0) + v if k in ("failures", "steps") else v
        state["turn"] = turn
        self.store.update_session(session_id, context_state=state)
        return turn

    def _after_result(self, session_id: str, tu: dict, output: str, is_error: bool) -> Generator[dict, None, str]:
        """Count failing runs; on the second one in a turn under Auto, consult the hard model once."""
        output = memory_moments.apply(self.store, session_id, tu, output, is_error, self.cfg.home)  # a moment (3.2)
        if not router.failed_run(tu["name"], output, is_error):
            return output
        turn = self._turn_flag(session_id, failures=1)
        sess = self.store.get_session(session_id)
        if sess.tier != "auto" or sess.model or turn["failures"] < 2 or turn["advised"] or self.spend.capped():
            return output
        advisor = self.auto_model("hard")
        if advisor == self._model_for(sess):
            return output
        self._turn_flag(session_id, advised=True)
        yield {"type": "notice", "message": f"Auto: runs keep failing, so asking {advisor} for a second opinion…"}
        transcript = render_transcript(self.store.live_messages(session_id)[-24:], limit=60_000)
        prompt = (f"{transcript}\n\nThe latest {tu['name']} result:\n{output[-6000:]}\n\n"
                  "Give your advice now.")
        used: list[dict] = []
        started = time.monotonic()
        try:
            advice = self.llm.complete(advisor, prompts.ADVISOR, prompt, max_tokens=1500, on_usage=used.append)
        except BedrockError as exc:
            yield {"type": "notice", "message": f"Second opinion unavailable: {exc}"}
            return output
        for usage in used:
            yield self._model_call(session_id, advisor, usage, started)
        yield {"type": "advisor", "model": advisor, "text": advice}
        return (f"{output}\n\n<advisor model=\"{advisor}\">\n{advice}\n</advisor>\n"
                "Consider this advice before your next step.")

    def context_usage(self, session_id: str) -> dict:
        """Estimated prompt tokens against the model's budget (window minus reply reserve)."""
        sess = self.store.get_session(session_id)
        system = (sess.context_state or {}).get("system") or []
        return self.ctxm.usage_view(session_id, self._model_for(sess), system,
                                    [t.spec() for t in self.tools.values()])

    def compact(self, session_id: str, focus: str = "") -> Iterator[dict]:
        """Manual compaction (/compact [focus] or the Compact button)."""
        if (yield from self._over_budget()):  # a summary is a model call too
            yield self.context_usage(session_id)
            yield {"type": "done"}
            return
        changed = yield from self.ctxm.compact_now(session_id, focus)
        if changed:
            self._strip_reasoning(session_id)
            yield {"type": "notice", "message": "Compacted. Earlier conversation is summarised in Memory; the "
                                                "assistant keeps the summary and working state."}
        yield self.context_usage(session_id)
        yield {"type": "done"}

    def handoff(self, session_id: str) -> str:
        """Start a fresh session on the same folder, seeded with this one's summary (like Cline's new_task)."""
        for _ in self.ctxm.compact_now(session_id):
            pass
        old = self.store.get_session(session_id)
        new = self.store.create_session(old.repo, old.tier, auto_approve=old.auto_approve)
        self.store.update_session(new.id, summary=old.summary, mode=old.mode,
                                  title=f"{(old.title or 'Session')[:60]} (continued)")
        return new.id

    def resume(self, session_id: str, approve: bool, remember: bool = False) -> Iterator[dict]:
        """Approve or deny what's waiting (a new action, so an earlier Stop no longer applies)."""
        self._cancelled.discard(session_id)
        yield from self._resume(session_id, approve, remember)

    def _resume(self, session_id: str, approve: bool, remember: bool = False, feedback: str = "",
                attachments: list[dict] | None = None) -> Iterator[dict]:
        """`feedback`: a message written instead of approving, and `attachments`, what it carries. A Stop pressed
        while that message was being prepared still stops the turn."""
        sess = self.store.get_session(session_id)
        pending = sess.pending
        if not pending:
            yield {"type": "error", "message": "Nothing is waiting for approval."}
            return
        ctx = self._ctx(sess)
        if approve and remember:
            self.allow(session_id, [r for r in (allow_rule(tu) for tu in pending["awaiting"]
                                                if self.advice(session_id, tu, ctx.root).offer_rule) if r])
        results = list(pending["results"])
        for tu in pending["awaiting"]:
            if approve:
                yield {"type": "tool_running", "id": tu["toolUseId"], "name": tu["name"]}
                try:
                    output, is_error, took = yield from self._exec(ctx, tu)
                except Exception as exc:
                    output, is_error, took = _internal_error(tu, exc), True, 0.0
            else:
                output, is_error, took = ("The user declined this tool call" + (" and wrote the message below instead."
                                                                             if feedback else "."), True, 0.0)
            yield from self._drain(ctx)
            yield self._result_event(tu, output, is_error, took)
            output = yield from self._after_result(session_id, tu, output, is_error)
            results.append(_tool_result(tu["toolUseId"], output, is_error))
        self.store.update_session(session_id, pending=None)
        ordered = _order_results(pending["order"], results)
        yield from self._remind(session_id, ctx.root, ordered)
        self.store.add_message(session_id, "user", ordered + ([{"text": feedback}, *(attachments or [])]
                                                              if feedback else []))
        yield from self._loop(session_id)
        yield from self._drain_queue_turns(session_id)

    # -- "always allow" rules for this session ---------------------------------------------------

    def allowed(self, session_id: str, tu: dict) -> bool:
        rules = (self.store.get_session(session_id).context_state or {}).get("allow", [])
        return any(rule_matches(r, tu) for r in rules)

    def allow(self, session_id: str, rules: list[dict]) -> None:
        state = dict(self.store.get_session(session_id).context_state or {})
        current = state.get("allow", [])
        state["allow"] = current + [r for r in rules if r not in current]
        self.store.update_session(session_id, context_state=state)

    def advice(self, session_id: str, tu: dict, root: Path | None, in_explore: bool = False) -> approval_policy.Advice:
        state = self.store.get_session(session_id).context_state or {}
        view = approval_policy.View(state.get("taint", []), root, in_explore, self.cfg.deps_check)
        return approval_policy.advise(tu, view)

    def approval_view(self, session_id: str, awaiting: list[dict], root: Path | None) -> list[dict]:
        view = []
        for tu in awaiting:
            advice = self.advice(session_id, tu, root)
            view.append({"id": tu["toolUseId"], "name": tu["name"], "input": tu["input"],
                         "command": self.describe(tu, root), "warnings": advice.warnings,
                         "allow": allow_rule(tu) if advice.offer_rule else None})
        return view

    def describe(self, tu: dict, root: Path | None) -> str:
        """Human-readable form of an approval-gated call."""
        inp = tu["input"]
        if tu["name"] == "run_command":
            return inp.get("command", "")
        if tu["name"] == "open_workspace":
            return f"open workspace {inp.get('path', '')}"
        if tu["name"] == "run_tests":
            cmd = detect_test_cmd(root, self.cfg) or "(no test command detected)"
            return f"{cmd} {inp.get('args', '')}".strip()
        if tu["name"] == "github":
            return f"gh {str(inp.get('args', '')).removeprefix('gh ')}"
        if tu["name"] == "update_task":  # marking a spec task done runs its tests
            return task_tests.describe(inp, detect_test_cmd(root, self.cfg), root)
        if tu["name"] == "web_fetch":
            return f"fetch {inp.get('url', '')}"
        if tu["name"] == "view_image":
            return f"view image {inp.get('source', '')}"
        if tu["name"] == "run_checks":
            names = ", ".join(c.name for c in checks.detect(root)) if root else ""
            return f"run checks ({inp.get('kind', 'all')}): {names or 'none detected'}"
        if tu["name"] == "library_docs":
            return f"library docs {inp.get('library', '')}: {inp.get('question', '')}"
        if tu["name"] == "web_search":
            return f"web search: {inp.get('query', '')}"
        if tu["name"] == "verify_changes":
            cmd = detect_test_cmd(root, self.cfg) or "no test command"
            return f"verify pending changes on a copy: {cmd} + analysers"
        return f"{tu['name']} {json.dumps(inp)}"

    # -- internals ------------------------------------------------------------------------------

    def _ctx(self, sess: Session) -> ToolContext:
        root = Path(sess.repo).expanduser().resolve() if sess.repo else None
        return ToolContext(root=root, cfg=self.cfg, store=self.store, session_id=sess.id,
                           folders=folders.added(sess) if root else [], logs_client_factory=self._logs_factory,
                           auto_apply=bool((sess.context_state or {}).get("auto_apply")),
                           cancelled=lambda: sess.id in self._cancelled)

    def _system(self, sess: Session, ctx: ToolContext) -> list[dict]:
        root = ctx.root
        top: list[str] = []
        if root is not None:
            try:
                top = sorted(p.name + ("/" if p.is_dir() else "") for p in root.iterdir() if p.name not in SKIP_DIRS)
            except OSError:
                pass
        return prompts.build_system(
            root, detect_test_cmd(root, self.cfg), self.cfg.eval_cmd, trace_roots(ctx) if root else [],
            self.cfg.log_groups,
            memory_tools.given(self.cfg.home, root, ctx.folders, self.store.notes_path(str(root)) if root else None),
            sess.summary, top,
            skills.discover(root, self.cfg.home),
            "\n\n".join(filter(None, [steering.always_text(root, self.cfg.home),
                                      steering.added_text(ctx.folders, self.cfg.home)])),
            steering_auto=steering.auto_listing(root, self.cfg.home),
            repo_map=repomap.build(root) if root else "",
            checks=[c.name for c in checks.detect(root)] if root else [], auto_apply=self.cfg.auto_apply_edits,
            folders=ctx.folders)

    def _session_system(self, sess: Session, ctx: ToolContext) -> list[dict]:
        """The system prompt, frozen per session. It is rebuilt only at a boundary (new workspace, or memory
        compaction), and then reasoning blocks from the old prefix are dropped once so they can't fail
        Claude's conversation check."""
        state = dict(sess.context_state or {})
        # Editing a steering doc changes the key, so new instructions apply from the next request. A digest, not hash():
        # Python salts str hashes per process, so a restart would rebuild every session's prompt and drop its reasoning.
        summary = hashlib.sha1((sess.summary or "").encode()).hexdigest()[:16]
        prints = "".join(steering.fingerprint(f, self.cfg.home) for f in [ctx.root, *ctx.folders])
        key = f"{ctx.root}|{','.join(map(str, ctx.folders))}|{summary}|{prints}"
        if state.get("system") and state.get("key") == key:
            return state["system"]
        system = self._system(sess, ctx)
        if state.get("system"):
            self._strip_reasoning(sess.id)
        state = dict(self.store.get_session(sess.id).context_state or {})
        state.update({"system": system, "key": key, "steering_loaded": []})  # re-load file docs when they apply
        state.update(memory_tools.frozen(self.cfg.home, ctx.root))  # what it was given, for _turn_context
        self.store.update_session(sess.id, context_state=state)
        return system

    def _strip_reasoning(self, session_id: str) -> None:
        for mid, msg in self.store.messages(session_id):
            kept = [b for b in msg["content"] if "reasoningContent" not in b]
            if len(kept) != len(msg["content"]):
                self.store.replace_content(mid, kept or [{"text": "(reasoning omitted)"}])

    @staticmethod
    def _drain(ctx: ToolContext) -> Iterator[dict]:
        events, ctx.events = ctx.events, []
        yield from events

    def _loop(self, session_id: str) -> Iterator[dict]:
        for event in self._loop_steps(session_id):
            if event["type"] == "done":
                self._end_turn(session_id)
            yield event

    def _loop_steps(self, session_id: str) -> Iterator[dict]:
        sess = self.store.get_session(session_id)
        ctx = self._ctx(sess)
        if ctx.root is not None and not ctx.root.is_dir():
            yield {"type": "error", "message": f"Workspace path does not exist: {ctx.root}"}
            return
        mode = modes.get(sess.mode, ctx.root, self.cfg.home)
        model = self._model_for(sess)
        system = self._session_system(sess, ctx)
        specs = [t.spec() for t in self.tools.values()]
        recovered = False
        step = 0
        while step < self.cfg.max_steps:
            step += 1
            yield from self._deliver_queue(session_id)
            changed = yield from self.ctxm.ensure_room(session_id, model, system, specs)
            if changed:
                self._strip_reasoning(session_id)
                system = self._session_system(self.store.get_session(session_id), ctx)
            if (yield from self._over_budget()):  # after ensure_room: a summary may be what reached it
                yield self.context_usage(session_id)
                yield {"type": "done"}
                return
            final = None
            partial = ""
            started = time.monotonic()
            sent = unanswered.repair(self.store.live_messages(session_id))
            try:
                for event in self.llm.stream(model, system, sent, specs):
                    if session_id in self._cancelled:
                        break
                    if event["type"] == "message":
                        final = event
                    else:
                        if event["type"] == "text":
                            partial += event["text"]
                        yield event
            except BedrockError as exc:
                if is_overflow(exc) and not recovered and not partial:
                    recovered = True
                    step -= 1
                    yield {"type": "notice", "message": "The conversation no longer fits the model's context "
                                                        "window. Compacting and retrying…"}
                    if (yield from self.ctxm.recover(session_id, model)):
                        self._strip_reasoning(session_id)
                        system = self._session_system(self.store.get_session(session_id), ctx)
                        continue
                hint = (" Use /compact, or Memory → Continue in new session." if is_overflow(exc) else "")
                yield {"type": "error", "message": str(exc) + hint}
                yield self.context_usage(session_id)
                yield {"type": "done"}
                return
            if session_id in self._cancelled:
                self.store.add_message(session_id, "assistant", [{"text": (partial + "\n\n_(stopped)_").strip()}])
                yield from self._stopped(session_id)
                return
            content = final["content"] if final else []
            if not content:
                content = [{"text": "(no response)"}]
            tool_uses = [b["toolUse"] for b in content if "toolUse" in b]
            invalid = {tu["toolUseId"]: tu.pop("_invalid_input") for tu in tool_uses if "_invalid_input" in tu}
            self.store.add_message(session_id, "assistant", content)
            usage = (final or {}).get("usage") or {}
            if usage:
                self.spend.record(session_id, model, usage)
                self.ctxm.record(session_id, system, specs, sent, usage)
            yield self._usage_event(model, usage, started)
            stop = (final or {}).get("stop_reason")
            if not tool_uses:
                if stop == "max_tokens":
                    yield {"type": "notice", "message": "Reply hit the max token limit (CODEPILOT_MAX_TOKENS)."}
                yield from self._verify_if_due(session_id, ctx)
                yield self.context_usage(session_id)
                yield {"type": "done"}
                return

            root_before = ctx.root
            results, awaiting = [], []
            for tu in tool_uses:
                yield {"type": "tool_call", "id": tu["toolUseId"], "name": tu["name"], "input": tu["input"]}
                tool = self.tools.get(tu["name"])
                try:  # the call is stored already: whatever happens, it must get a result
                    if session_id in self._cancelled:
                        output, is_error, took = "Cancelled: the user stopped this turn.", True, 0.0
                    elif self._spec_blocks(sess, ctx.root, tu):
                        output, is_error, took = self._spec_blocks(sess, ctx.root, tu), True, 0.0
                    elif tu["name"] in mode.blocked:
                        output, is_error, took = (f"{tu['name']} is disabled in {mode.label} mode. Work within the "
                                                  "mode; the user can switch modes if they want this."), True, 0.0
                    elif tu["toolUseId"] in invalid:
                        output, is_error, took = ("Tool input was not valid JSON (possibly truncated by the token "
                                                  "limit). Retry with smaller input."), True, 0.0
                    elif tool is None:
                        output, is_error, took = f"Unknown tool {tu['name']!r}.", True, 0.0
                    elif self._must_ask(session_id, sess, tool, tu, ctx):
                        awaiting.append(tu)
                        continue
                    else:
                        output, is_error, took = yield from self._exec(ctx, tu)
                except Exception as exc:
                    output, is_error, took = _internal_error(tu, exc), True, 0.0
                yield from self._drain(ctx)
                yield self._result_event(tu, output, is_error, took)
                output = yield from self._after_result(session_id, tu, output, is_error)
                results.append(_tool_result(tu["toolUseId"], output, is_error))
            if awaiting:
                self.store.update_session(session_id, pending={
                    "results": results, "awaiting": awaiting, "order": [tu["toolUseId"] for tu in tool_uses]})
                yield {"type": "approval_needed", "tools": self.approval_view(session_id, awaiting, ctx.root)}
                return
            yield from self._remind(session_id, ctx.root, results)
            self.store.add_message(session_id, "user", results)
            if session_id in self._cancelled:
                self.store.add_message(session_id, "assistant", [{"text": "_(stopped)_"}])
                yield from self._stopped(session_id)
                return
            if ctx.root != root_before:
                system = self._session_system(self.store.get_session(session_id), ctx)
        self._turn_flag(session_id, hit_limit=True)
        yield {"type": "notice", "message": f"Stopped after {self.cfg.max_steps} steps (CODEPILOT_MAX_STEPS). "
                                            "Say 'continue' to keep going."}
        yield self.context_usage(session_id)
        yield {"type": "done"}

    def _taint(self, session_id: str) -> list[dict]:
        return (self.store.get_session(session_id).context_state or {}).get("taint", [])

    def _note_taint(self, session_id: str, tu: dict, is_error: bool) -> Generator[dict, None, bool]:
        """Remember that this session read content from outside. It stays in the conversation, so this lasts until
        the user clears it or starts a new session. True if this call brought in a new source."""
        source = approval_policy.taint_source(tu, is_error)
        state = dict(self.store.get_session(session_id).context_state or {})
        taint = list(state.get("taint", []))
        if source is None or source["detail"] in {s["detail"] for s in taint}:
            return False
        if len(taint) >= TAINT_SOURCES_KEPT:
            return False
        state["taint"] = [*taint, {**source, "at": time.time()}]
        self.store.update_session(session_id, context_state=state)
        yield {"type": "taint", "sources": state["taint"]}
        return True

    def _told_about_taint(self, session_id: str, output: str) -> str:
        """The first tool result that follows external content tells the model to treat it as data, so it knows
        before it can act on it, not at the user's next message."""
        state = dict(self.store.get_session(session_id).context_state or {})
        if not state.get("taint") or state.get("taint_told"):
            return output
        state["taint_told"] = True
        self.store.update_session(session_id, context_state=state)
        return _with_note(output, approval_policy.taint_note(state["taint"]))

    def _must_ask(self, session_id: str, sess: Session, tool: Tool, tu: dict, ctx: ToolContext) -> bool:
        advice = self.advice(session_id, tu, ctx.root)
        if not advice.force_ask and not tool.requires_approval(tu["input"], sess.auto_approve, ctx.root):
            return False
        return not _reopens(tu, ctx.root) and not (advice.offer_rule and self.allowed(session_id, tu))

    def _remind(self, session_id: str, root: Path | None, results: list[dict]) -> Iterator[dict]:
        """On a long implementation turn, put the task in progress back in front of the model.

        Steps are counted on the turn, not the loop: approvals restart the loop, and a task that keeps pausing for
        them is as likely to drift as one that doesn't.
        """
        due = spec_reminder.due(self._turn_flag(session_id, steps=1)["steps"])
        sess = self.store.get_session(session_id)
        name = (sess.context_state or {}).get("spec")
        if not due or sess.mode != "spec" or not name or root is None:
            return
        spec = specs.get(root, name)
        reminder = spec_reminder.text(spec) if spec and spec.phase == "implement" else None
        if reminder:
            results[-1]["toolResult"]["content"].append({"text": reminder})
            yield {"type": "spec_reminder", "task": spec_reminder.current(spec).id}

    def _usage_event(self, model: str, usage: dict, started: float) -> dict:
        return {"type": "usage", "model": model, "usage": usage, "seconds": round(time.monotonic() - started, 1),
                "cost": self.spend.call(model, usage), "priced": self.spend.priced()}

    def _model_call(self, session_id: str, model: str, usage: dict, started: float) -> dict:
        self.spend.record(session_id, model, usage)
        return self._usage_event(model, usage, started)

    def _budget_status(self) -> Generator[dict, None, str]:
        """Before a model call: ok or stop, warning once near the daily budget. A warning is only given once."""
        status = self.spend.check()
        if status == "warn":
            unpriced = self.spend.unpriced_today()
            yield {"type": "notice", "message": f"Today's cost has passed {WARN_PERCENT}% of the daily budget "
                                                f"(${self.cfg.daily_budget:g}, CODEPILOT_DAILY_BUDGET)."
                                                + (f" Not counted, for lack of a price: {', '.join(unpriced)}."
                                                   if unpriced else "")}
        return status

    def _over_budget(self) -> Generator[dict, None, bool]:
        """As _budget_status, and report it if the budget is reached."""
        if (yield from self._budget_status()) != "stop":
            return False
        yield {"type": "budget", "spent": round(self.spend.spent_today(), 4), "limit": self.cfg.daily_budget,
               "unpriced": self.spend.unpriced_today()}
        return True

    def _stopped(self, session_id: str) -> Iterator[dict]:
        self._cancelled.discard(session_id)
        yield {"type": "notice", "message": "Stopped."}
        yield self.context_usage(session_id)
        yield {"type": "done"}

    def _exec(self, ctx: ToolContext, tu: dict) -> Generator[dict, None, tuple[str, bool, float]]:
        started = time.monotonic()
        if tu["name"] == "explore":
            output, is_error = yield from self._explore(ctx, tu)
        else:
            ctx.tool_use_id = tu["toolUseId"]
            output, is_error = execute(self.tools[tu["name"]], ctx, tu["input"])
            yield from self._note_taint(ctx.session_id, tu, is_error)
            found = [] if is_error else self._file_steering(ctx, tu)
            docs = [d for d, _ in found]
            if docs:
                why = "applies to " + ", ".join(sorted({p for d in docs for p in d.patterns}))
                output += "\n\n" + "\n\n".join(steering.render(d, owner, why) for d, owner in found) + \
                    "\nFollow the steering above when working on these files."
                yield {"type": "steering", "names": [d.name for d in docs], "file": str(tu["input"].get("path", ""))}
        return self._told_about_taint(ctx.session_id, output), is_error, time.monotonic() - started

    # -- explore sub-agent ----------------------------------------------------------------------

    def _explore(self, ctx: ToolContext, tu: dict) -> Generator[dict, None, tuple[str, bool]]:
        """A read-only nested loop on the fast model. Only its final report enters the main conversation."""
        task = str(tu["input"].get("task", "")).strip()
        if not task:
            return "explore needs a task", True
        if ctx.root is None:
            return "No workspace is open; call open_workspace first.", True
        tools = {n: t for n, t in self.tools.items() if t.read_only and not t.needs_approval and t.fn is not None
                 and n not in ("load_skill",)}
        specs = [t.spec() for t in tools.values()]
        model = self.tier_model("fast")
        system = [{"text": prompts.EXPLORE}, {"text": f"Workspace: {ctx.root}", "dynamic": True}]
        messages: list[dict] = [{"role": "user", "content": [{"text": task}]}]
        for step in range(EXPLORE_MAX_STEPS):
            if ctx.session_id in self._cancelled:
                return "Cancelled: the user stopped this turn.", True
            if (yield from self._budget_status()) == "stop":  # the turn reports it, once, at its next check
                return "Stopped: the daily budget has been reached.", True
            if step == EXPLORE_MAX_STEPS - 1:
                messages[-1]["content"].append({"text": "Step limit reached: write your final report now."})
            _shrink_local(messages, self.ctxm.budget(model) // 2, self.ctxm.ratio(ctx.session_id))
            final = None
            started = time.monotonic()
            try:
                for event in self.llm.stream(model, system, messages, specs):
                    if event["type"] == "message":
                        final = event
            except BedrockError as exc:
                return f"explore failed: {exc}", True
            content = (final or {}).get("content") or [{"text": "(no response)"}]
            if final and final.get("usage"):
                yield self._model_call(ctx.session_id, model, final["usage"], started)
            calls = [b["toolUse"] for b in content if "toolUse" in b]
            for c in calls:
                c.pop("_invalid_input", None)
            messages.append({"role": "assistant", "content": content})
            if not calls:
                return "".join(b["text"] for b in content if "text" in b).strip() or "(empty report)", False
            results = []
            for c in calls:
                yield {"type": "sub_tool", "parent": tu["toolUseId"], "name": c["name"],
                       "detail": arg_summary(c["input"])}
                tool = tools.get(c["name"])
                refused = self.advice(ctx.session_id, c, ctx.root, in_explore=True).refuse
                if refused:
                    out, err = refused, True
                elif tool and tool.requires_approval(c["input"], False, ctx.root):
                    out, err = "This call needs the user's approval, so explore can't make it.", True
                elif tool:
                    out, err = execute(tool, ctx, c["input"])
                    if (yield from self._note_taint(ctx.session_id, c, err)):  # the sub-agent reads it here
                        out = _with_note(out, approval_policy.taint_note(self._taint(ctx.session_id)))
                else:
                    out, err = f"Tool {c['name']!r} is not available here.", True
                results.append(_tool_result(c["toolUseId"], out, err))
            messages.append({"role": "user", "content": results})
        return "explore stopped without a report", True

    def _result_event(self, tu: dict, output: str, is_error: bool, took: float) -> dict:
        shown = output if len(output) <= UI_OUTPUT_LIMIT else output[:UI_OUTPUT_LIMIT] + "\n[... truncated in UI]"
        event = {"type": "tool_result", "id": tu["toolUseId"], "name": tu["name"], "output": str(shown),
                 "is_error": is_error, "seconds": round(took, 2)}
        if getattr(output, "images", None):
            event["images"] = [images.save(self.cfg.home, b) for b in output.images]
        return event

def _shrink_local(messages: list[dict], max_tokens: int, ratio: float, keep_last: int = 2) -> None:
    """Explore sub-agent: clear older tool outputs in its private history if it outgrows half the budget."""
    if len(json.dumps(messages, default=str)) * ratio <= max_tokens:
        return
    results = [b for m in messages for b in m["content"] if "toolResult" in b]
    for b in results[:-keep_last]:
        tr = b["toolResult"]
        text = "".join(c.get("text", "") for c in tr.get("content", []))
        if len(text) > 400 and not text.startswith(CLEARED_PREFIX):
            tr["content"] = [{"text": f"{CLEARED_PREFIX} {len(text):,} chars. Re-run the tool if needed.]"}]


def _reopens(tu: dict, root: Path | None) -> bool:
    """open_workspace on the folder that's already open needs no approval (models often call it redundantly)."""
    if tu["name"] != "open_workspace" or root is None:
        return False
    try:
        return Path(str(tu["input"].get("path", ""))).expanduser().resolve() == root
    except (OSError, RuntimeError):
        return False


def render_transcript(messages: list[dict], limit: int = 120_000) -> str:
    lines = []
    for m in messages:
        for b in m["content"]:
            if "text" in b:
                lines.append(f"{m['role'].upper()}: {b['text']}")
            elif "toolUse" in b:
                lines.append(f"TOOL CALL {b['toolUse']['name']}: {json.dumps(b['toolUse']['input'])[:400]}")
            elif "toolResult" in b:
                body = " ".join(c.get("text", "") for c in b["toolResult"].get("content", []))
                lines.append(f"TOOL RESULT: {body[:800]}")
            elif "image" in b:
                lines.append(f"{m['role'].upper()}: [image]")
    text = "\n".join(lines)
    return text if len(text) <= limit else text[-limit:]


def _internal_error(tu: dict, exc: Exception) -> str:
    """A bug in a tool or its checks: logged for problem reports, and told to the model so the turn can go on."""
    log.error("%s failed:\n%s", tu["name"], traceback.format_exc())
    return f"Internal error in {tu['name']}: {type(exc).__name__}: {exc}. This is a codepilot bug, not your input."


def _with_note(output: str, note: str) -> str:
    noted = type(output)(f"{output}\n\n{note}")  # a result can be a str subclass carrying images
    if getattr(output, "images", None):
        noted.images = output.images
    return noted


def _tool_result(tool_use_id: str, output: str, is_error: bool) -> dict:
    content = [{"text": str(output) or "(empty)"}] + list(getattr(output, "images", None) or [])
    return {"toolResult": {"toolUseId": tool_use_id, "content": content,
                           "status": "error" if is_error else "success"}}


SHELL_CHAINING = re.compile(r"[;&|`$<>\n\\]")
# Programs whose next word says what runs ("npm test" vs "npm publish"), so a rule keeps that word too.
RUNNERS = {"npm", "npx", "pnpm", "yarn", "bun", "uv", "uvx", "poetry", "pipenv", "make", "go", "cargo", "bundle",
           "dotnet", "mvn", "gradle", "./gradlew", "docker", "terraform", "kubectl", "aws", "deno"}
# Interpreters run whatever they're given, so a rule keeps the script (or `python -m module`), never just the program.
INTERPRETERS = re.compile(r"python[\d.]*|bash|sh|zsh|dash|ruby|perl|node")


def _interpreter_rule_words(words: list[str]) -> int | None:
    """How many words an interpreter's rule keeps: the script (2), or `python -m module` (3). None: no rule at all,
    for inline code, a bare REPL or flags (python -c, node -e, bash -c, perl -pi -e, python3 -u ...)."""
    if len(words) > 2 and Path(words[0]).name.startswith("python") and words[1] == "-m":
        return 3
    return 2 if len(words) > 1 and not words[1].startswith("-") else None


def _too_broad(prefix: str) -> bool:
    """A rule for an interpreter alone, or with a flag: saved before rules kept the script, it would cover anything."""
    words = prefix.split()
    return bool(words) and bool(INTERPRETERS.fullmatch(Path(words[0]).name)) \
        and _interpreter_rule_words(words) != len(words)


def allow_rule(tu: dict) -> dict | None:
    """The "always allow in this session" rule offered for an approval: a command prefix, never a whole shell.
    Commands that chain or redirect (;, &&, |, $(), >) get no rule: a prefix can't make them safe."""
    import shlex

    if tu["name"] == "run_command":
        cmd = str(tu["input"].get("command", "")).strip()
        if not cmd or SHELL_CHAINING.search(cmd):
            return None
        try:
            words = shlex.split(cmd)
        except ValueError:
            return None
        if words[0] in ("sudo", "rm", "git", "chmod", "chown", "dd", "mv", "curl", "wget", "ssh", "scp"):
            return None  # destructive or outward-facing: always ask
        if INTERPRETERS.fullmatch(Path(words[0]).name):
            n = _interpreter_rule_words(words)
            if n is None:
                return None
        else:
            n = 2 if words[0] in RUNNERS and len(words) > 1 else 1
        return {"tool": "run_command", "prefix": " ".join(words[:n])}
    if tu["name"] == "github":
        args = str(tu["input"].get("args", "")).removeprefix("gh ").split()
        return {"tool": "github", "prefix": " ".join(args[:2])} if len(args) >= 2 else None
    if tu["name"] == "web_fetch":
        host = webtools.host_of(str(tu["input"].get("url", "")))
        return {"tool": "web_fetch", "prefix": host} if host else None  # exactly this host, not its subdomains
    return None


def rule_matches(rule: dict, tu: dict) -> bool:
    if rule.get("tool") != tu["name"]:
        return False
    if tu["name"] == "web_fetch":
        return bool(rule.get("prefix")) and webtools.host_of(str(tu["input"].get("url", ""))) == rule["prefix"]
    value = str(tu["input"].get("command" if tu["name"] == "run_command" else "args", "")).strip()
    value = value.removeprefix("gh ") if tu["name"] == "github" else value
    if tu["name"] == "run_command" and (SHELL_CHAINING.search(value) or approval_policy.destructive(value)):
        return False  # including rules saved before a command was known to be destructive
    prefix = rule.get("prefix", "")
    if tu["name"] == "run_command" and _too_broad(prefix):
        return False
    return bool(prefix) and (value == prefix or value.startswith(prefix + " "))


def _order_results(order: list[str], results: list[dict]) -> list[dict]:
    by_id = {r["toolResult"]["toolUseId"]: r for r in results}
    return [by_id[i] for i in order if i in by_id]


def history_events(store: Store, session_id: str) -> list[dict]:
    """Rebuild UI events from stored messages (including archived ones) to redraw a session."""
    home = store.home
    sess = store.get_session(session_id)
    root, state = (Path(sess.repo).expanduser().resolve() if sess.repo else None), sess.context_state or {}
    events: list[dict] = []
    names: dict[str, str] = {}
    plan = plans.Tracker(plans.dismissed_ids(store, session_id))  # the same lifecycle as live
    # You dismiss a plan after a turn has ended, maybe a later one than its last update: show it after the message it
    # followed (sessions from before that was recorded: before your next message), not at the update itself.
    dismissed: list[dict] = []
    dismissed_after, held_until = plans.dismissed_after(store, session_id), None
    applied = plans.applied_ids(store, session_id)
    live = {mid for mid, _ in store.messages(session_id)}
    missing = {tu["toolUseId"] for _, calls in unanswered.find(store.live_messages(session_id)) for tu in calls}
    runs = spec_runs.placed(store, session_id)  # a spec run's card, after the message it followed
    for mid, m in store.messages(session_id, include_archived=True):
        while runs and runs[0][0] < mid:
            events.append(runs.pop(0)[1])
        if dismissed and held_until is not None and mid > held_until:
            events += dismissed
            dismissed = []
        # A message that starts a turn (and isn't compacted) can be edited or retried from the UI.
        starts_turn = m["role"] == "user" and bool(m["content"]) and "text" in m["content"][0] and mid in live
        # Live, a reply's words stream before any of its tool calls is shown (they run once it ends): replay that order.
        blocks = sorted(m["content"], key=lambda b: "toolUse" in b) if m["role"] == "assistant" else m["content"]
        for i, b in enumerate(blocks):
            if "text" in b and m["role"] == "user" and b["text"].startswith("<turn_context>"):
                continue
            if "text" in b and m["role"] == "user" and b["text"].startswith("<skill name="):
                events.append({"type": "skill", "name": b["text"].split('"')[1]})
            elif "text" in b and m["role"] == "user" and b["text"].startswith("<steering "):
                events.append({"type": "steering", "names": re.findall(r'<steering name="([^"]+)"', b["text"])})
            elif "text" in b and m["role"] == "user" and b["text"].startswith(mentions.ATTACH_OPEN):
                events.append({"type": "attached", "paths": mentions.attached_labels(b["text"])})
            elif "text" in b and m["role"] == "user":
                if held_until is None:
                    events += dismissed
                    dismissed = []
                queued = b["text"].startswith(QUEUED_PREFIX)
                event = {"type": "user", "text": b["text"].removeprefix(QUEUED_PREFIX)}
                if starts_turn and i == 0:
                    event["mid"] = mid
                elif queued:
                    event["queued"] = True
                events.append(event)
            elif "text" in b:
                events.append({"type": "assistant", "text": b["text"]})
            elif "toolUse" in b:
                tu = b["toolUse"]
                names[tu["toolUseId"]] = tu["name"]
                events.append({"type": "tool_call", "id": tu["toolUseId"], "name": tu["name"], "input": tu["input"]})
                if tu["toolUseId"] in missing:  # a crash left it without a result: show what the model is told
                    events.append(unanswered.result_event(tu))
                if tu["name"] == "update_plan" and tu["toolUseId"] in applied:
                    events.append(plan.push(tu["input"].get("items"), tu["toolUseId"]))
                    if (event := plan.dismissal()) is not None:
                        dismissed.append(event)
                        held_until = dismissed_after.get(tu["toolUseId"])
            elif "image" in b and m["role"] == "user":
                url = images.save(home, b)
                if events and events[-1]["type"] == "attached_images":
                    events[-1]["images"].append({"url": url, "source": ""})
                else:
                    events.append({"type": "attached_images", "images": [{"url": url, "source": ""}]})
            elif "toolResult" in b:
                tr = b["toolResult"]
                out = " ".join(c.get("text", "") for c in tr.get("content", [])
                               if not c.get("text", "").startswith(spec_reminder.OPEN))
                tu = {"toolUseId": tr["toolUseId"], "name": names.get(tr["toolUseId"], "")}
                shown = out if len(out) <= UI_OUTPUT_LIMIT else out[:UI_OUTPUT_LIMIT] + "\n[... truncated in UI]"
                event = {"type": "tool_result", "id": tu["toolUseId"], "name": tu["name"], "output": shown,
                         "is_error": tr.get("status") == "error", "seconds": 0.0}
                pics = [images.save(home, c) for c in tr.get("content", []) if "image" in c]
                if pics:
                    event["images"] = pics
                events.append(event)
                events += memory_tools.replay(home, root, state, tu["toolUseId"])  # its "Remembered: …" line
                ref = re.match(r"(?:Proposed|Applied) change #(\d+)", out) \
                    if tu["name"] in ("propose_edit", "edit_notebook") else None
                if ref:  # redraw the change where it was proposed, with its current status
                    events.append({"type": "proposal_ref", "id": int(ref.group(1))})
    return events + dismissed + [event for _, event in runs]
