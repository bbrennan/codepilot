"""Browser tests: the real UI against a real server, with a scripted model instead of a provider.

Run with `make e2e` (first time: `make e2e-setup` to download Playwright's Chromium). Each test gets a fresh
server, database and browser context, and fails if the page logs a JavaScript error.
Set CODEPILOT_E2E_HEADED=1 to watch, or CODEPILOT_E2E_SLOWMO=250 to slow it down.
"""

from __future__ import annotations

import copy
import json
import os
import re
import socket
import threading
import time
from dataclasses import replace

import pytest

playwright_api = pytest.importorskip("playwright.sync_api", reason="pip install playwright (make e2e-setup)")

from codepilot import models  # noqa: E402
from codepilot.agent import Agent  # noqa: E402
from codepilot.server import create_app  # noqa: E402



def pytest_collection_modifyitems(items):
    for item in items:
        if "/e2e/" in str(item.fspath):
            item.add_marker(pytest.mark.e2e)


SPEC_DOCS = {
    "requirements": "# Requirements\n\n## 1. Export\n\nAs a user, I want CSV export, so that I can use Excel.\n\n"
                    "1.1 WHEN the user clicks Export THEN the system SHALL download a CSV file.\n",
    "design": "# Design\n\n## Overview\n\nA write_csv function in agent/csv.py (requirement 1.1).\n",
    "tasks": "# Tasks\n\n- [ ] 1. Add write_csv\n  - agent/csv.py\n  - _Requirements: 1.1_\n"
             "- [ ] 2. Add a test\n  - _Requirements: 1.1_\n",
}


PLANS = {
    "start": [{"text": "Write tests", "status": "todo"}, {"text": "Implement export", "status": "todo"}],
    "progress": [{"text": "Write tests", "status": "done"}, {"text": "Implement export", "status": "doing"}],
    "finish": [{"text": "Write tests", "status": "done"}, {"text": "Implement export", "status": "done"}],
    "other": [{"text": "Profile the query", "status": "doing"}, {"text": "Add an index", "status": "todo"}],
}


def _read(path):
    return {"name": "read_file", "input": {"path": path}}


# "plan and work": one turn that reads, makes a plan, works through step 1 and pauses in step 2. One reply per entry;
# the last reply is slow, so step 2 is visibly in progress while the turn runs.
PLAN_WORK = [
    _read("agent/core.py"),  # before there is a plan: stays in the chat
    {"name": "update_plan", "input": {"items": PLANS["start"]}},
    _read("tests/test_core.py"),  # a plan, but no step in progress yet: "Before the plan"
    {"name": "update_plan", "input": {"items": [{"text": "Write tests", "status": "doing"},
                                                {"text": "Implement export", "status": "todo"}]}},
    {"name": "search_code", "input": {"pattern": "def add"}},
    {"name": "update_plan", "input": {"items": PLANS["progress"]}},
    _read("Makefile"),
]


# Memory tools (spec workspace-memory), by what the user typed: one call, then "Done." when its result comes back.
LESSON = {"kind": "lesson", "name": "tmp-path-per-test", "scope": "everywhere",
          "description": "pytest's tmp_path is per test", "text": "Each test gets its own tmp_path.",
          "why": "A shared folder leaked state between tests.", "how": "Build fixtures from tmp_path."}
FACT = {"kind": "fact", "name": "db-port", "scope": "project", "description": "The database port",
        "text": "Postgres listens on 5433 here."}
MEMORY_CALLS = {
    "remember lesson": ("remember", LESSON),
    "remember fact": ("remember", FACT),
    "remember secret": ("remember", {**FACT, "name": "ops-mail", "text": "Mail ops@example.com when it fails."}),
    "update fact": ("remember", {**FACT, "text": "Postgres listens on 5434 now.", "updates": "db-port"}),
    "forget fact": ("forget", {"name": "db-port", "reason": "the user said it's wrong"}),
    "read memory": ("read_memory", {"name": "db-port"}),
}
# A tidy turn (/tidy): it merges test-port into db-port, one call a reply; each waits for the user to accept it.
TIDY_CALLS = [
    {"name": "remember", "input": {**FACT, "text": "Postgres listens on 5433; the tests use 5434.", "updates": "db-port"}},
    {"name": "forget", "input": {"name": "test-port", "reason": "merged into db-port"}},
]


# Spec tasks by title: the work its turn does, before it marks the task done.
TASK_WORK = {
    "read first": [_read("agent/core.py"), {"name": "run_tests", "input": {}}],
    "plan first": [{"name": "update_plan", "input": {"items": [{"text": "Look around", "status": "doing"}]}},
                   _read("Makefile")],
    "two tests": [_read("agent/core.py")],  # then named as one JSON string, as some models send them
    "change first": [{"name": "propose_edit", "input": {"path": "agent/core.py", "old_text": "a - b",
                                                        "new_text": "a + b", "reason": "add should add"}}],
}


def _task_work(turn_text):
    typed = turn_text.split("<turn_context>")[0]  # not the spec's task list, which comes with every message
    task = re.search(r"implement task ([\d.]+)", typed)
    work = next((w for title, w in TASK_WORK.items() if title in typed), None) if task else None
    tests = '["tests/test_core.py", "tests/test_core.py::test_add"]' if "two tests" in typed else ["tests/test_core.py"]
    return work and work + [{"name": "update_task", "input": {"task": task.group(1), "status": "done", "tests": tests}}]


def _replies_this_turn(messages):
    """How many replies the model has made since the user last wrote."""
    start = max(i for i, m in enumerate(messages) if m["role"] == "user" and any("text" in b for b in m["content"])
                and not any("toolResult" in b for b in m["content"]))
    return sum(m["role"] == "assistant" for m in messages[start:])


class ScriptedLLM:
    """A deterministic stand-in for the model, driven by what the user typed."""

    def __init__(self):
        self.calls = []

    def stream(self, model, system, messages, tools=None, max_tokens=None):
        self.calls.append({"model": model, "messages": copy.deepcopy(messages), "system": system})  # as sent, not as it grows
        last = messages[-1]["content"]
        user_text = " ".join(b.get("text", "") for b in last if "text" in b).split("<turn_context>")[0].lower()
        n = len(self.calls)
        full = " ".join(b.get("text", "") for b in last if "text" in b)
        phase = re.search(r'<spec name="[^"]+" kind="\w+" phase="(\w+)"', full)
        quick = 'profile="quick"' in full
        task = re.search(r"implement task ([\d.]+)", user_text)
        steps = sum("toolResult" in b for m in messages for b in m["content"])
        turn_text = next((" ".join(b["text"] for b in m["content"] if "text" in b) for m in reversed(messages)
                          if m["role"] == "user" and any("text" in b for b in m["content"])), "").lower()
        if "long task" in " ".join(b.get("text", "") for b in messages[0]["content"]) and steps < 7:
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "read_file", "input": {"path": "agent/core.py"}}}]
        elif "plan and work" in turn_text and (k := _replies_this_turn(messages)) < len(PLAN_WORK):
            time.sleep(1.5 if k == len(PLAN_WORK) - 1 else 0)
            content = [{"toolUse": {"toolUseId": f"t{n}", **copy.deepcopy(PLAN_WORK[k])}}]
        elif '<skill name="tidy">' in turn_text and (k := _replies_this_turn(messages)) < len(TIDY_CALLS):
            content = [{"toolUse": {"toolUseId": f"t{n}", **copy.deepcopy(TIDY_CALLS[k])}}]
        elif (work := _task_work(turn_text)) and (k := _replies_this_turn(messages)) < len(work):
            if "slowly" in turn_text.split("<turn_context>")[0] and k == len(work) - 1:
                time.sleep(1)  # (a while before it marks the task done)
            content = [{"toolUse": {"toolUseId": f"t{n}", **copy.deepcopy(work[k])}}]
        elif phase and phase.group(1) == "implement" and "left undone" in user_text:  # a task it doesn't finish
            time.sleep(1)  # (a while: it's in progress, with no steps yet)
            content = [{"text": "I couldn't finish this one."}]
        elif "plan slowly" in turn_text and any("toolResult" in b for b in last):  # the step takes a while
            time.sleep(1.5)
            content = [{"text": "Stopped partway."}]
        elif "plan slowly" in user_text:  # a plan with step 2 in progress
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "update_plan", "input": {"items": PLANS["progress"]}}}]
        elif any("toolResult" in b for b in last):
            content = [{"text": "Please review it in the Spec tab." if phase else "Done."}]
        elif phase and phase.group(1) == "requirements" and quick:  # a quick spec's whole plan, in one turn
            content = [{"toolUse": {"toolUseId": f"t{n}-{doc}", "name": "write_spec",
                                    "input": {"doc": doc, "content": SPEC_DOCS[doc]}}} for doc in SPEC_DOCS]
        elif phase and phase.group(1) == "implement" and task:
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "update_task",
                                    "input": {"task": task.group(1), "status": "done",
                                              "untested": "a scripted task"}}}]
        elif phase and phase.group(1) != "implement":
            doc = phase.group(1)
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "write_spec",
                                    "input": {"doc": doc, "content": SPEC_DOCS[doc]}}}]
        elif user_text.strip().startswith("plan ") and user_text.split()[1] in PLANS:  # a checklist through its life
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "update_plan",
                                    "input": {"items": PLANS[user_text.split()[1]]}}}]
        elif (said := next((k for k in MEMORY_CALLS if user_text.strip() == k), None)) and \
                not any("toolResult" in b for b in last):
            tool, inp = MEMORY_CALLS[said]
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": tool, "input": copy.deepcopy(inp)}}]
        elif "add a dependency" in user_text:
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "propose_edit", "input": {
                "path": "requirements.txt", "old_text": "", "new_text": "reqeusts\n", "reason": "needs http"}}}]
        elif "install a package" in user_text:
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "run_command", "input": {"command": "uv add reqeusts"}}}]
        elif "read docs" in user_text:  # brings in external content
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "library_docs",
                                    "input": {"library": "fastapi", "question": "how"}}}]
        elif "delete build" in user_text:
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "run_command", "input": {"command": "rm -rf build"}}}]
        elif "slow tool" in user_text:  # a step that takes a while, then a read-only tool: a turn you can steer
            time.sleep(1.5)
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "read_file", "input": {"path": "agent/core.py"}}}]
        elif "long command" in user_text:  # a plan, then a 30-line script waiting for approval
            script = "python - <<'EOF'\n" + "\n".join(f"print('step {i}')" for i in range(30)) + "\nEOF"
            content = [{"toolUse": {"toolUseId": f"p{n}", "name": "update_plan", "input": {"items": [
                {"text": f"Step {i} of the plan", "status": "todo"} for i in range(1, 9)]}}},
                {"toolUse": {"toolUseId": f"t{n}", "name": "run_command", "input": {"command": script}}}]
        elif "run a module" in user_text:  # a command "always allow" can cover: python -m <module>
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "run_command",
                                    "input": {"command": "python -m platform"}}}]
        elif "run python" in user_text:  # inline code: asks every time
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "run_command",
                                    "input": {"command": "python -c \"print('ran-' + str(6*7))\""}}}]
        elif "run ls" in user_text:
            content = [{"toolUse": {"toolUseId": f"t{n}", "name": "run_command", "input": {"command": "ls"}}}]
        elif "read, explain, read" in user_text:  # one reply with words between two calls; live, the words come first
            content = [{"toolUse": {"toolUseId": f"t{n}a", "name": "read_file", "input": {"path": "agent/core.py"}}},
                       {"text": "Now the tests."},
                       {"toolUse": {"toolUseId": f"t{n}b", "name": "read_file", "input": {"path": "tests/test_core.py"}}}]
        elif "fix two" in user_text:
            content = [
                {"toolUse": {"toolUseId": f"t{n}a", "name": "propose_edit", "input": {
                    "path": "agent/core.py", "old_text": "a - b", "new_text": "a + b", "reason": "add should add"}}},
                {"toolUse": {"toolUseId": f"t{n}b", "name": "propose_edit", "input": {
                    "path": "tests/test_core.py", "old_text": "== 3", "new_text": "== 3  # 1 + 2",
                    "reason": "explain"}}}]
        elif "fix" in user_text:
            content = [{"toolUse": {"toolUseId": f"t{len(self.calls)}", "name": "propose_edit", "input": {
                "path": "agent/core.py", "old_text": "a - b", "new_text": "a + b", "reason": "add should add"}}}]
        elif "slow" in user_text:
            content = [{"text": "Thinking slowly. " * 8}]
        else:
            content = [{"text": "**Hello** from the scripted model.\n\n```python\nprint('hi')\n```\n\nSee "
                                "`agent/core.py:2`."}]
        for block in content:
            if "text" in block:
                for word in re.findall(r"\S+\s*", block["text"]):
                    if "slow" in user_text:
                        time.sleep(0.5 if "very slow" in user_text else 0.15)
                    yield {"type": "text", "text": word}
        size = lambda v: len(json.dumps(v, default=lambda b: f"<{len(b)} bytes>"))  # noqa: E731  (images are bytes)
        sent = size(system) + size(messages) + size(tools or [])
        yield {"type": "message", "content": content,
               "stop_reason": "tool_use" if any("toolUse" in b for b in content) else "end_turn",
               "usage": {"inputTokens": sent // 3, "outputTokens": 40}}

    def complete(self, model, system, prompt, max_tokens=4000, on_usage=None):
        if "worth keeping" in prompt.split("Conversation to fold in:", 1)[-1].lower():  # one that suggests memories
            return ("SUMMARY: we fixed the add bug in agent/core.py.\n\n## Worth remembering\n```json\n"
                    + json.dumps([LESSON, FACT]) + "\n```")
        return "SUMMARY: we fixed the add bug in agent/core.py."


class LiveServer:
    def __init__(self, app):
        import uvicorn

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.app = app
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 15
        while not self.server.started:
            if time.time() > deadline:
                raise RuntimeError("server didn't start")
            time.sleep(0.05)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)


def _fake_models(cfg):
    """Seed the model cache: models on the account (an older Sonnet, and Opus 5.5 reachable two ways) and one
    waiting for onboarding."""
    def probe(_cfg, model):
        return (False, "AccessDeniedException: model access is pending onboarding") if "haiku-5-5" in model \
            else (True, "ok")

    models.discover(cfg, refresh=True, probe=probe, lister=lambda _cfg: [
        "anthropic.claude-sonnet-5-5", "anthropic.claude-opus-5-5", "anthropic.claude-haiku-5-5",
        "anthropic.claude-haiku-4-5", "us.anthropic.claude-sonnet-4-5-20250929-v1:0", "global.anthropic.claude-opus-5-5"])


@pytest.fixture
def server(cfg, store, repo):
    cfg = replace(cfg, github=False, models={
        "fast": "anthropic.claude-haiku-5-5", "main": "anthropic.claude-sonnet-5-5",
        "hard": "anthropic.claude-opus-5-5"})
    _fake_models(cfg)
    llm = ScriptedLLM()
    agent = Agent(cfg, store, llm=llm)
    agent.tools["library_docs"].fn = lambda ctx, library, question: f"docs for {library}"  # no network in tests
    app = create_app(cfg, store, agent)
    app.state.terminals.shell = "/bin/sh"
    live = LiveServer(app)
    live.store, live.repo, live.llm, live.cfg, live.agent = store, repo, llm, cfg, agent
    yield live
    live.stop()


@pytest.fixture(scope="session")
def browser():
    with playwright_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(headless=not os.environ.get("CODEPILOT_E2E_HEADED"),
                                  slow_mo=int(os.environ.get("CODEPILOT_E2E_SLOWMO", "0")))
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"Chromium for Playwright isn't installed (make e2e-setup): {str(exc).splitlines()[0]}")
        yield b
        b.close()


@pytest.fixture
def page(browser, server):
    context = browser.new_context(viewport={"width": 1440, "height": 900}, base_url=server.url)
    context.grant_permissions(["clipboard-read", "clipboard-write"], origin=server.url)
    pg = context.new_page()
    pg.set_default_timeout(10_000)
    errors: list[str] = []
    pg.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
    pg.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)
    pg.errors = errors
    pg.expected_errors = []  # substrings of console errors a test causes on purpose, e.g. "409 (Conflict)"
    yield pg
    context.close()
    errors = [e for e in errors if not any(x in e for x in pg.expected_errors)]
    assert not errors, "JavaScript errors in the page:\n" + "\n".join(errors)


@pytest.fixture
def session(server):
    """A session already pointed at the sample repo, so the UI opens straight into it."""
    return server.store.create_session(str(server.repo), "main")

