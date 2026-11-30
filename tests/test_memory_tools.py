"""What codepilot is given, and its three memory tools (spec workspace-memory, task 2). Memories and folders are made in
each test, with invented content; the model is the scripted FakeLLM."""

import pytest

from fakes import FakeLLM, tool_use

from codepilot import context, memory, modes, prompts
from codepilot.agent import Agent
from codepilot.memory import Memories, Memory
from codepilot.tools import ToolContext, build_tools, execute


@pytest.fixture
def tools(cfg):
    return {t.name: t for t in build_tools(cfg)}


@pytest.fixture
def ctx(cfg, store, repo):
    sess = store.create_session(str(repo), "main")
    return ToolContext(root=repo.resolve(), cfg=cfg, store=store, session_id=sess.id)


def mems(cfg, repo):
    return Memories(cfg.home, repo)


LESSON = {"kind": "lesson", "name": "tmp-path-per-test", "description": "pytest's tmp_path is per test",
          "text": "Each test gets its own tmp_path.", "scope": "everywhere", "why": "A shared folder leaked state.",
          "how": "Make fixtures from tmp_path, never a module-level folder."}


def run(tools, ctx, tool, **inp):
    out, err = execute(tools[tool], ctx, inp)
    return out, err, ctx.events


def call(tid, tool, inp):
    """A scripted tool call (fakes.tool_use takes its input as keywords, and these tools have a `name`)."""
    return {"toolUse": {"toolUseId": tid, "name": tool, "input": dict(inp)}}


# -- remember ---------------------------------------------------------------------------------------------------------

def test_remember_saves_the_memory_and_says_what_and_where(tools, ctx, cfg, repo):
    out, err, events = run(tools, ctx, "remember", **LESSON)
    assert not err and out.startswith("Remembered (lesson, everywhere): tmp-path-per-test")
    got = mems(cfg, repo).get("tmp-path-per-test")
    assert (got.kind, got.scope, got.why, got.session) == ("lesson", "everywhere", LESSON["why"], ctx.session_id)
    assert [(e["type"], e["action"], e["status"]) for e in events] == [("memory", "saved", "done")]
    assert events[0]["memory"]["name"] == "tmp-path-per-test" and events[0]["memory"]["scope"] == "everywhere"
    assert events[0]["change"]["action"] == "saved" and events[0]["change"]["id"]  # Undo names it; the steps stay here


def test_remember_with_updates_changes_that_memory_and_says_which(tools, ctx, cfg, repo):
    run(tools, ctx, "remember", **LESSON)
    renamed = {**LESSON, "name": "tmp-path-is-per-test", "text": "tmp_path is new for every test."}
    out, err, events = run(tools, ctx, "remember", **renamed, updates="tmp-path-per-test")
    assert not err and "Updated tmp-path-per-test" in out and "now tmp-path-is-per-test" in out
    assert events[-1]["action"] == "updated"
    assert mems(cfg, repo).get("tmp-path-per-test") is None
    assert mems(cfg, repo).get("tmp-path-is-per-test").text == "tmp_path is new for every test."


def test_remember_refuses_a_secret_saying_what_matched(tools, ctx, cfg, repo):
    out, err, events = run(tools, ctx, "remember", **{**LESSON, "text": "Mail ops@example.com when it fails"})
    assert err and "email address" in out and "ops@example.com" not in out
    assert events == [] and mems(cfg, repo).list() == []


def test_remember_refuses_the_wrong_scope_for_its_kind(tools, ctx):
    out, err, _ = run(tools, ctx, "remember", kind="fact", name="db-port", description="The database port",
                      text="Postgres on 5433.", scope="everywhere")
    assert err and "always this project" in out


def test_remember_without_a_folder_keeps_global_memories_only(tools, cfg, store):
    sess = store.create_session("", "main")
    ctx = ToolContext(root=None, cfg=cfg, store=store, session_id=sess.id)
    out, err = execute(tools["remember"], ctx, {"kind": "you", "name": "short-replies", "description": "Likes short",
                                                "text": "Short replies.", "scope": "everywhere"})
    assert not err
    out, err = execute(tools["remember"], ctx, {"kind": "fact", "name": "x", "description": "d", "text": "t",
                                                "scope": "project"})
    assert err and "no folder" in out


def test_the_tool_description_gives_the_scope_rule_and_the_kinds(tools):
    spec = tools["remember"].spec()
    text = spec["description"] + str(spec["inputSchema"])
    for words in ("everywhere", "project", "updates", "correction", "lesson", "pointer", "secret"):
        assert words in text
    assert set(spec["inputSchema"]["json"]["required"]) == {"kind", "name", "description", "text", "scope"}


# -- read_memory and forget -------------------------------------------------------------------------------------------

def test_read_memory_gives_the_whole_memory_and_marks_it_used(tools, ctx, cfg, repo, monkeypatch):
    run(tools, ctx, "remember", **LESSON)
    path = mems(cfg, repo).get("tmp-path-per-test").path
    path.write_text(path.read_text().replace("used: ", "used: 2000-01-01#"))
    ctx.events.clear()
    out, err, events = run(tools, ctx, "read_memory", name="tmp-path-per-test")
    assert not err
    for part in ("tmp-path-per-test (lesson, everywhere", LESSON["text"], LESSON["why"], LESSON["how"]):
        assert part in out
    assert "2000-01-01" not in path.read_text()
    assert [(e["type"], e["action"]) for e in events] == [("memory", "read")] and "change" not in events[0]


def test_read_memory_of_an_unknown_name_says_so(tools, ctx):
    out, err, _ = run(tools, ctx, "read_memory", name="nothing-here")
    assert err and "no memory named 'nothing-here'" in out


def test_read_memory_reads_an_overridden_global_one_by_scope(tools, ctx, cfg, repo):
    m = mems(cfg, repo)
    m.save(Memory(name="test-cmd", kind="correction", scope="everywhere", description="d", text="pytest -q",
                  why="w", how="h"))
    m.save(Memory(name="test-cmd", kind="correction", scope="project", description="d", text="make test",
                  why="w", how="h"))
    assert "make test" in run(tools, ctx, "read_memory", name="test-cmd")[0]
    assert "pytest -q" in run(tools, ctx, "read_memory", name="test-cmd", scope="everywhere")[0]


def test_forget_removes_it_with_a_change_that_undoes_exactly(tools, ctx, cfg, repo):
    run(tools, ctx, "remember", **LESSON)
    before = mems(cfg, repo).get("tmp-path-per-test").path.read_bytes()
    out, err, events = run(tools, ctx, "forget", name="tmp-path-per-test", reason="the user said it's wrong")
    assert not err and "Forgot tmp-path-per-test" in out
    assert mems(cfg, repo).get("tmp-path-per-test") is None
    event = events[-1]
    assert (event["action"], event["reason"]) == ("forgotten", "the user said it's wrong")
    mems(cfg, repo).undo_id(event["change"]["id"])
    assert mems(cfg, repo).get("tmp-path-per-test").path.read_bytes() == before


def test_forget_of_an_unknown_name_says_so(tools, ctx):
    out, err, _ = run(tools, ctx, "forget", name="nothing", reason="x")
    assert err and "no memory named" in out


# -- Off --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tool,inp", [("remember", LESSON), ("forget", {"name": "x", "reason": "r"}),
                                      ("read_memory", {"name": "x"})])
def test_with_memory_off_each_tool_refuses_and_nothing_is_saved(tools, ctx, cfg, repo, tool, inp):
    memory.set_settings(cfg.home, mode="off")
    out, err, events = run(tools, ctx, tool, **inp)
    assert err and "Memory is off" in out and events == []
    assert mems(cfg, repo).list() == []


def test_with_memory_off_the_tool_list_is_the_same_and_nothing_is_given(cfg, store, repo):
    mems(cfg, repo).save(Memory(name="short-replies", kind="you", scope="everywhere", description="Likes short",
                                text="Short replies, please."))
    on = FakeLLM([[{"text": "ok"}]])
    list(Agent(cfg, store, llm=on).chat(store.create_session(str(repo), "main").id, "hi"))
    memory.set_settings(cfg.home, mode="off")
    off = FakeLLM([[{"text": "ok"}]])
    list(Agent(cfg, store, llm=off).chat(store.create_session(str(repo), "main").id, "hi"))
    assert off.calls[0]["tools"] == on.calls[0]["tools"]
    assert "Short replies, please." in str(on.calls[0]["system"])
    assert "Short replies, please." not in str(off.calls[0]["system"])


# -- modes and explore ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", [m.name for m in modes.BUILTIN])
def test_every_built_in_mode_keeps_all_three_memory_tools(mode, repo, cfg, tools):
    """They never touch the code, and a correction can come in any mode (3.1), so no mode switches them off."""
    blocked = modes.get(mode, repo, cfg.home).blocked
    assert {"remember", "forget", "read_memory"} <= set(tools)
    assert not blocked & {"remember", "forget", "read_memory"}


def test_a_custom_mode_that_blocks_remember_blocks_forget_too_but_not_reading(repo, cfg):
    (repo / ".codepilot" / "modes").mkdir(parents=True)
    (repo / ".codepilot" / "modes" / "quiet.md").write_text("---\nname: quiet\nblocked: remember\n---\nQuiet.\n")
    blocked = modes.get("quiet", repo, cfg.home).blocked
    assert {"remember", "forget"} <= blocked and "read_memory" not in blocked


def test_explore_gets_read_memory_only(cfg, store, repo):
    mems(cfg, repo).save(Memory(name="db-port", kind="fact", scope="project", description="The database port",
                                text="Postgres listens on 5433."))
    llm = FakeLLM([[tool_use("e1", "explore", task="what port does the db use?")],
                   [call("s1", "read_memory", {"name": "db-port"})], [{"text": "5433"}], [{"text": "It's 5433."}]])
    sess = store.create_session(str(repo), "main")
    events = list(Agent(cfg, store, llm=llm).chat(sess.id, "db port?"))
    sub_tools = {t["name"] for t in llm.calls[1]["tools"]}
    assert "read_memory" in sub_tools and not sub_tools & {"remember", "forget"}
    assert "Postgres listens on 5433." in str(llm.calls[2]["messages"][-1])
    assert any(e["type"] == "memory" and e["action"] == "read" for e in events)


def test_read_memory_is_never_cleared_to_free_context():
    assert {"read_memory", "remember"} <= context.NEVER_CLEAR


# -- the system prompt: the rule block, and the memories where the notes were -----------------------------------------

def test_the_static_prompt_has_the_memory_rules():
    text = prompts.STATIC
    for rule in ("remember", "read_memory", "at once", "updates", "contradicts", "ask the user which is right",
                 "this task only", "git history", "steering doc", "secrets"):
        assert rule in text, rule
    assert "Use remember for durable facts about the workspace" not in text


def test_the_memories_block_is_where_the_notes_were_after_steering_before_the_summary(cfg, store, repo):
    mems(cfg, repo).save(Memory(name="short-replies", kind="you", scope="everywhere", description="Likes short",
                                text="Short replies, please."))
    sess = store.create_session(str(repo), "main")
    store.update_session(sess.id, summary="earlier work")
    llm = FakeLLM([[{"text": "ok"}]])
    list(Agent(cfg, store, llm=llm).chat(sess.id, "hi"))
    system = llm.calls[0]["system"]
    at = next(i for i, b in enumerate(system) if "Short replies, please." in b["text"])
    assert system[at].get("dynamic") and system[at]["text"].startswith("Memories kept from earlier sessions")
    assert "Summary of the earlier part" in system[at + 1]["text"]
    assert not any("Notes saved from earlier sessions" in b["text"] for b in system)


def test_the_folders_notes_are_imported_when_its_first_prompt_is_built(cfg, store, repo):
    notes = store.notes_path(str(repo))
    notes.write_text("- Tests need make db-up first\n")
    llm = FakeLLM([[{"text": "ok"}]])
    list(Agent(cfg, store, llm=llm).chat(store.create_session(str(repo), "main").id, "hi"))
    assert "tests-need-make-db-up-first (project fact, this project" in str(llm.calls[0]["system"])
    assert not notes.exists() and notes.with_suffix(".imported.md").exists()


def test_an_added_folder_has_no_project_memories_of_its_own(cfg, store, repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    Memories(cfg.home, other).save(Memory(name="other-fact", kind="fact", scope="project", description="d",
                                          text="Only in the other folder."))
    mems(cfg, repo).save(Memory(name="main-fact", kind="fact", scope="project", description="d", text="Main."))
    sess = store.create_session(str(repo), "main")
    store.update_session(sess.id, folders=[str(other)])
    llm = FakeLLM([[{"text": "ok"}]])
    list(Agent(cfg, store, llm=llm).chat(sess.id, "hi"))
    system = str(llm.calls[0]["system"])
    assert "main-fact" in system and "other-fact" not in system


# -- frozen for the session (2.3) ------------------------------------------------------------------------------------

def test_the_system_prompt_and_tool_list_are_byte_identical_around_a_turn_that_saves(cfg, store, repo):
    mems(cfg, repo).save(Memory(name="short-replies", kind="you", scope="everywhere", description="Likes short",
                                text="Short replies, please."))
    llm = FakeLLM([[{"text": "Noted."}, call("r1", "remember", LESSON)], [{"text": "Saved."}],
                   [{"text": "Next."}]])
    agent = Agent(cfg, store, llm=llm)
    sess = store.create_session(str(repo), "main")
    list(agent.chat(sess.id, "remember that tmp_path is per test"))
    list(agent.chat(sess.id, "and now?"))
    assert mems(cfg, repo).get("tmp-path-per-test") is not None
    assert llm.calls[0]["system"] == llm.calls[1]["system"] == llm.calls[2]["system"]
    assert llm.calls[0]["tools"] == llm.calls[1]["tools"] == llm.calls[2]["tools"]
    assert "tmp-path-per-test" not in str(llm.calls[2]["system"])


def test_the_model_is_not_told_again_of_its_own_change(cfg, store, repo):
    llm = FakeLLM([[call("r1", "remember", LESSON)], [{"text": "Saved."}], [{"text": "Next."}]])
    agent = Agent(cfg, store, llm=llm)
    sess = store.create_session(str(repo), "main")
    list(agent.chat(sess.id, "remember it"))
    list(agent.chat(sess.id, "and now?"))
    assert "Memories changed" not in llm.calls[2]["messages"][-1]["content"][-1]["text"]


def test_the_next_turn_context_names_a_change_made_outside_the_conversation(cfg, store, repo):
    m = mems(cfg, repo)
    m.save(Memory(name="old-fact", kind="fact", scope="project", description="Old", text="Old."))
    m.save(Memory(name="kept-fact", kind="fact", scope="project", description="Kept", text="v1"))
    llm = FakeLLM([[{"text": "one"}], [{"text": "two"}], [{"text": "three"}]])
    agent = Agent(cfg, store, llm=llm)
    sess = store.create_session(str(repo), "main")
    list(agent.chat(sess.id, "one"))
    m.forget("old-fact")  # the user, in the Memory view
    m.save(Memory(name="kept-fact", kind="fact", scope="project", description="Kept, changed", text="v2"))
    Memories(cfg.home, None).save(Memory(name="tabs-not-spaces", kind="you", scope="everywhere",
                                         description="Prefers tabs", text="Tabs."))  # another session
    list(agent.chat(sess.id, "two"))
    told = llm.calls[1]["messages"][-1]["content"][-1]["text"]
    assert "Memories changed since this session started" in told
    assert "- forgotten: old-fact (project fact, this project)" in told
    assert "- changed: kept-fact (project fact, this project): Kept, changed" in told
    assert "- saved: tabs-not-spaces (about you, everywhere): Prefers tabs" in told
    assert llm.calls[0]["system"] == llm.calls[1]["system"]
    list(agent.chat(sess.id, "three"))
    assert "Memories changed" not in llm.calls[2]["messages"][-1]["content"][-1]["text"]  # told once


def test_memory_switched_off_or_on_mid_session_is_told_in_the_turn_context(cfg, store, repo):
    llm = FakeLLM([[{"text": "one"}], [{"text": "two"}], [{"text": "three"}]])
    agent = Agent(cfg, store, llm=llm)
    sess = store.create_session(str(repo), "main")
    list(agent.chat(sess.id, "one"))
    memory.set_settings(cfg.home, mode="off")
    list(agent.chat(sess.id, "two"))
    assert "Memory is now off" in llm.calls[1]["messages"][-1]["content"][-1]["text"]
    memory.set_settings(cfg.home, mode="on")
    list(agent.chat(sess.id, "three"))
    assert "Memory is now on" in llm.calls[2]["messages"][-1]["content"][-1]["text"]
    assert llm.calls[0]["system"] == llm.calls[2]["system"]


# -- task 3: Ask first, and each memory line drawn again after a reload with what became of it ------------------------

from codepilot.agent import history_events  # noqa: E402


def test_with_ask_first_remember_waits_for_the_user_and_saves_nothing(tools, ctx, cfg, repo):
    memory.set_settings(cfg.home, mode="ask")
    out, err, events = run(tools, ctx, "remember", **LESSON)
    assert not err and "Waiting for the user" in out
    assert mems(cfg, repo).get("tmp-path-per-test") is None
    assert events[-1]["action"] == "pending" and events[-1]["pending"]
    assert [p["id"] for p in mems(cfg, repo).pending()] == [events[-1]["pending"]]


def test_with_ask_first_a_refusal_is_said_at_once(tools, ctx, cfg):
    memory.set_settings(cfg.home, mode="ask")
    out, err, _ = run(tools, ctx, "remember", **{**LESSON, "text": "mail a@b.co"})
    assert err and "email" in out


def _turn(cfg, store, repo, *calls):
    llm = FakeLLM([[call(f"m{i}", tool, inp)] for i, (tool, inp) in enumerate(calls)] + [[{"text": "Done."}]])
    sess = store.create_session(str(repo), "main")
    list(Agent(cfg, store, llm=llm).chat(sess.id, "go"))
    return sess.id


def _memory_events(store, sid):
    return [e for e in history_events(store, sid) if e["type"] == "memory"]


def test_a_reload_draws_each_memory_line_after_its_step(cfg, store, repo):
    sid = _turn(cfg, store, repo, ("remember", LESSON), ("read_memory", {"name": "tmp-path-per-test"}))
    events = history_events(store, sid)
    kinds = [(e["type"], e.get("action")) for e in events if e["type"] in ("tool_result", "memory")]
    assert kinds == [("tool_result", None), ("memory", "saved"), ("tool_result", None), ("memory", "read")]
    saved = _memory_events(store, sid)[0]
    assert saved["memory"]["name"] == "tmp-path-per-test" and saved["change"]["id"] and saved["status"] == "done"


def test_a_reload_shows_an_undone_change_as_undone(cfg, store, repo):
    sid = _turn(cfg, store, repo, ("remember", LESSON))
    change = _memory_events(store, sid)[0]["change"]["id"]
    mems(cfg, repo).undo_id(change)
    assert _memory_events(store, sid)[0]["status"] == "undone"


def test_a_reload_shows_a_memory_forgotten_since_as_gone(cfg, store, repo):
    sid = _turn(cfg, store, repo, ("remember", LESSON))
    mems(cfg, repo).forget("tmp-path-per-test")
    assert _memory_events(store, sid)[0]["status"] == "gone"


def test_a_reload_shows_what_became_of_a_waiting_memory(cfg, store, repo):
    memory.set_settings(cfg.home, mode="ask")
    sid = _turn(cfg, store, repo, ("remember", LESSON), ("remember", {**LESSON, "name": "second-one"}))
    first, second = _memory_events(store, sid)
    assert first["status"] == second["status"] == "waiting"
    mems(cfg, repo).keep(first["pending"])
    mems(cfg, repo).discard(second["pending"])
    first, second = _memory_events(store, sid)
    assert (first["status"], second["status"]) == ("kept", "discarded")
    assert first["change"]["id"]  # Undo after Keep
