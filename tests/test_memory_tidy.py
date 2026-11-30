"""Tidy (spec workspace-memory, task 5: 5.2, 5.4): offered at the budget and after 30 saves, every change in a tidy
turn waits for the user, each accepted one by one, and the memories unused for 90 days are shown. Memories and folders
are invented in each test; the model is the scripted FakeLLM."""

from datetime import datetime

import pytest
from fakes import FakeLLM
from starlette.testclient import TestClient

from codepilot import memory, memory_tidy, memory_tools, skills
from codepilot.agent import Agent
from codepilot.memory import Memories, Memory
from codepilot.server import create_app

H = {"X-Codepilot": "1"}
TODAY = datetime(2026, 11, 29, 12, 0)


def mem(name, kind="fact", scope="project", **kw):
    if kind in ("correction", "lesson"):
        kw.setdefault("why", "It went wrong before.")
        kw.setdefault("how", "Check first.")
    return Memory(name=name, kind=kind, scope=scope, description=kw.pop("description", f"About {name}"),
                  text=kw.pop("text", "Some text."), **kw)


def call(tid, tool, **inp):
    return {"toolUse": {"toolUseId": tid, "name": tool, "input": inp}}


def on(day):
    return lambda: datetime.fromisoformat(day)


def files(cfg):
    base = cfg.home / "memory"
    return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*.md")
            if ".history" not in p.parts}


@pytest.fixture
def client(cfg, store):
    return TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))


@pytest.fixture
def sid(store, repo):
    return store.create_session(str(repo), "main").id


def listing(client, sid):
    got = client.get(f"/api/sessions/{sid}/memory")
    assert got.status_code == 200, got.text
    return got.json()


# -- when Tidy is offered (5.2, 2.4) -----------------------------------------------------------------------------------

def test_tidy_is_not_due_with_few_memories(cfg, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("db-port"))
    got = memory_tidy.due(cfg.home, m)
    assert got["due"] is False and got["left_out"] == 0 and got["since_tidy"] == 1


def test_tidy_is_due_after_thirty_new_memories_and_not_twenty_nine(cfg, repo):
    m = Memories(cfg.home, repo)
    for i in range(29):
        m.save(mem(f"fact-{i}"))
    assert memory_tidy.due(cfg.home, m)["due"] is False
    m.save(mem("db-port"), updates="")
    m.save(mem("db-port", text="Changed."))  # an update isn't a new memory
    assert memory.settings(cfg.home)["since_tidy"] == 30
    assert memory_tidy.due(cfg.home, m)["due"] is True


def test_tidy_is_due_when_memories_are_left_out_of_what_a_session_is_given(cfg, repo):
    m = Memories(cfg.home, repo)
    for i in range(6):  # corrections are given in full: six of nearly 2,000 characters pass 3,000 tokens
        m.save(mem(f"rule-{i}", "correction", "everywhere", text="Check the cause first. " * 75))
    memory.set_settings(cfg.home, since_tidy=0)
    got = memory_tidy.due(cfg.home, m)
    assert got["left_out"] > 0 and got["due"] is True


def test_tidy_is_never_due_with_memory_off(cfg, repo):
    m = Memories(cfg.home, repo)
    memory.set_settings(cfg.home, since_tidy=40, mode="off")
    assert memory_tidy.due(cfg.home, m)["due"] is False


def test_the_list_says_when_tidy_is_due_and_why(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("db-port"))
    assert listing(client, sid)["tidy"]["due"] is False
    memory.set_settings(cfg.home, since_tidy=30)
    tidy = listing(client, sid)["tidy"]
    assert tidy["due"] is True and tidy["since_tidy"] == 30 and tidy["left_out"] == 0


# -- unused for 90 days (5.4) ------------------------------------------------------------------------------------------

def test_memories_not_read_for_ninety_days_are_unused_oldest_first(cfg, repo):
    Memories(cfg.home, repo, clock=on("2026-08-01")).save(mem("old-one"))  # read 120 days before
    Memories(cfg.home, repo, clock=on("2026-08-30")).save(mem("just-over"))  # 91 days
    Memories(cfg.home, repo, clock=on("2026-09-01")).save(mem("just-under"))  # 89 days
    Memories(cfg.home, repo, clock=on("2026-07-01")).save(mem("read-lately"))
    Memories(cfg.home, repo, clock=on("2026-11-20")).mark_used("read-lately")
    now = Memories(cfg.home, repo, clock=lambda: TODAY)
    assert [m.name for m in memory_tidy.unused(now)] == ["old-one", "just-over"]


def test_the_list_marks_each_unused_memory(client, sid, cfg, repo):
    Memories(cfg.home, repo, clock=on("2025-01-01")).save(mem("old-one"))
    Memories(cfg.home, repo).save(mem("fresh-one"))
    rows = {r["name"]: r["unused"] for r in listing(client, sid)["memories"]}
    assert rows == {"old-one": True, "fresh-one": False}
    assert listing(client, sid)["tidy"]["unused"] == ["project/old-one"]


def test_a_memory_given_in_full_at_the_start_of_a_session_counts_as_read(cfg, repo):
    Memories(cfg.home, repo, clock=on("2025-01-01")).save(mem("tdd-first", "correction", "everywhere"))
    Memories(cfg.home, repo, clock=on("2025-01-01")).save(mem("db-port"))
    memory_tools.given(cfg.home, repo, [], None)
    today = datetime.now().date().isoformat()
    got = {m.name: m.used for m in Memories(cfg.home, repo).list()}
    assert got == {"tdd-first": today, "db-port": "2025-01-01"}  # the index only names db-port: not read


def test_nothing_is_removed_for_being_unused(cfg, repo):
    Memories(cfg.home, repo, clock=on("2024-01-01")).save(mem("old-one"))
    before = files(cfg)
    memory_tidy.due(cfg.home, Memories(cfg.home, repo))
    memory_tidy.start(cfg.home, repo, [], "/tidy")
    assert files(cfg) == before


# -- the tidy turn (5.2) -----------------------------------------------------------------------------------------------

def test_tidy_is_a_skill_only_you_can_invoke(cfg, repo):
    found = skills.slash_command("/tidy", repo, cfg.home)
    assert found and found[0].name == "tidy" and found[0].user_only
    for words in ("updates", "forget", "one by one", "Nothing to tidy"):
        assert words in found[0].body


@pytest.mark.parametrize("text,tidy", [("/tidy", True), ("/tidy the lessons", True), ("tidy", False),
                                       ("/tidying", False), ("please /tidy", False)])
def test_only_a_tidy_message_is_a_tidy_turn(cfg, repo, text, tidy):
    assert memory_tidy.is_tidy(text, repo, cfg.home) is tidy


def test_the_tidy_request_lists_every_memory_with_its_marks(cfg, repo):
    Memories(cfg.home, repo, clock=on("2025-01-01")).save(mem("old-one", text="See `agent/gone.py`."))
    Memories(cfg.home, repo).save(mem("tdd-first", "correction", "everywhere", description="Test first"))
    got = memory_tidy.start(cfg.home, repo, [], "/tidy")
    assert "### tdd-first (correction, everywhere;" in got and "Test first" in got and "**Why:**" in got
    assert "### old-one (project fact, this project; saved 2025-01-01" in got
    assert "unused for 90 days" in got and "may be out of date: agent/gone.py not found" in got
    assert "waits for the user to accept it, one by one" in got


def test_the_tidy_request_says_which_are_left_out(cfg, repo):
    m = Memories(cfg.home, repo)
    for i in range(6):
        m.save(mem(f"rule-{i}", "correction", "everywhere", text="Check the cause first. " * 75))
    got = memory_tidy.start(cfg.home, repo, [], "/tidy")
    assert "left out of what a session is given" in got


def test_starting_a_tidy_starts_the_count_again(cfg, repo):
    memory.set_settings(cfg.home, since_tidy=31)
    assert memory_tidy.start(cfg.home, repo, [], "hello") == ""
    assert memory.settings(cfg.home)["since_tidy"] == 31
    memory_tidy.start(cfg.home, repo, [], "/tidy")
    assert memory.settings(cfg.home)["since_tidy"] == 0
    assert memory.settings(cfg.home)["tidied"] == datetime.now().date().isoformat()


def test_with_no_memories_the_request_says_there_is_nothing_to_tidy(cfg, repo):
    assert "nothing to tidy" in memory_tidy.start(cfg.home, repo, [], "/tidy")


TIDY_TURN = [
    [call("t1", "remember", kind="fact", name="db-port", scope="project", description="The database port",
              text="Postgres listens on 5433; the tests use 5434.", updates="db-port")],
    [call("t2", "forget", name="test-port", reason="merged into db-port")],
    [call("t3", "remember", kind="lesson", name="new-lesson", scope="everywhere", description="A new one",
              text="Something new.", why="Because.", how="Like this.")],
    [{"text": "Proposed three changes."}],
]


def test_every_change_in_a_tidy_turn_waits_whatever_the_setting(cfg, store, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("db-port", text="Postgres listens on 5433."))
    m.save(mem("test-port", text="The tests use 5434."))
    before = files(cfg)
    sess = store.create_session(str(repo), "main")
    llm = FakeLLM(TIDY_TURN)
    events = list(Agent(cfg, store, llm=llm).chat(sess.id, "/tidy"))
    assert files(cfg) == before  # nothing changed
    waiting = Memories(cfg.home, repo).pending()
    assert [(p.get("action", "save"), p["memory"]["name"], p["updates"]) for p in waiting] == [
        ("save", "db-port", "db-port"), ("forget", "test-port", ""), ("save", "new-lesson", "")]
    assert waiting[1]["reason"] == "merged into db-port"
    shown = [e for e in events if e.get("type") == "memory"]
    assert [(e["action"], e["status"], e.get("forget", False)) for e in shown] == [
        ("pending", "waiting", False), ("pending", "waiting", True), ("pending", "waiting", False)]
    sent = " ".join(b.get("text", "") for b in llm.calls[0]["messages"][-1]["content"])
    assert '<skill name="tidy">' in sent and "### test-port (project fact" in sent
    results = [b["toolResult"]["content"][0]["text"] for b in llm.calls[2]["messages"][-1]["content"]
               if "toolResult" in b]
    assert "Waiting for the user" in results[0]


def test_the_turn_after_a_tidy_keeps_memories_at_once_again(cfg, store, repo):
    sess = store.create_session(str(repo), "main")
    agent = Agent(cfg, store, llm=FakeLLM([[{"text": "Nothing to tidy."}],
                                           [call("t1", "remember", kind="fact", name="db-port", scope="project",
                                                     description="The port", text="5433")],
                                           [{"text": "Kept."}]]))
    list(agent.chat(sess.id, "/tidy"))
    list(agent.chat(sess.id, "remember the port"))
    assert [x.name for x in Memories(cfg.home, repo).list()] == ["db-port"]


def test_a_tidy_turn_with_memory_off_refuses_and_proposes_nothing(cfg, store, repo):
    Memories(cfg.home, repo).save(mem("db-port"))
    memory.set_settings(cfg.home, mode="off")
    sess = store.create_session(str(repo), "main")
    llm = FakeLLM([[call("t1", "forget", name="db-port", reason="old")], [{"text": "Off."}]])
    list(Agent(cfg, store, llm=llm).chat(sess.id, "/tidy"))
    assert Memories(cfg.home, repo).pending() == [] and Memories(cfg.home, repo).get("db-port")


def test_a_tidy_turn_leaves_the_system_prompt_and_tools_as_they_were(cfg, store, repo):
    Memories(cfg.home, repo).save(mem("db-port"))
    Memories(cfg.home, repo).save(mem("test-port"))
    sess = store.create_session(str(repo), "main")
    llm = FakeLLM([[{"text": "Hi."}], *TIDY_TURN])
    agent = Agent(cfg, store, llm=llm)
    list(agent.chat(sess.id, "hello"))
    list(agent.chat(sess.id, "/tidy"))
    assert all(c["system"] == llm.calls[0]["system"] and c["tools"] == llm.calls[0]["tools"] for c in llm.calls)


# -- accepted one by one -----------------------------------------------------------------------------------------------

def test_a_waiting_forget_is_accepted_on_its_own_with_undo(cfg, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("db-port"))
    m.save(mem("test-port"))
    before = (m.dir("project") / "test-port.md").read_bytes()
    gone = m.propose_forget("test-port", reason="merged", session="s1")
    other = m.propose_forget("db-port", reason="old", session="s1")
    change = m.keep(gone["id"])
    assert change.action == "forgotten" and m.get("test-port") is None and m.get("db-port")
    assert [p["id"] for p in m.pending()] == [other["id"]]  # the other still waits
    m.undo_id(change.id)
    assert (m.dir("project") / "test-port.md").read_bytes() == before
    m.discard(other["id"])
    assert m.get("db-port") and m.pending() == []


def test_forgetting_a_memory_that_isnt_there_is_refused_when_proposed(cfg, repo):
    with pytest.raises(memory.MemoryRefused, match="no memory named"):
        Memories(cfg.home, repo).propose_forget("nope", reason="x")


def test_a_waiting_forget_is_seen_only_in_its_folder(cfg, repo, tmp_path):
    Memories(cfg.home, repo).save(mem("db-port"))
    Memories(cfg.home, repo).propose_forget("db-port", reason="old")
    other = tmp_path / "other"
    other.mkdir()
    assert Memories(cfg.home, other).pending() == []


def test_keep_and_discard_through_the_endpoint_one_by_one(client, sid, cfg, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("db-port"))
    m.save(mem("test-port"))
    a = m.propose_forget("db-port", reason="old")
    b = m.propose(mem("db-port", text="Merged."), updates="db-port")
    got = client.post(f"/api/sessions/{sid}/memory", json={"action": "keep", "pending": a["id"]}, headers=H)
    assert got.status_code == 200, got.text
    assert got.json()["change"]["action"] == "forgotten"
    assert [p["id"] for p in got.json()["list"]["pending"]] == [b["id"]]
    shown = got.json()["list"]["pending"][0]
    assert shown["updates"] == "db-port" and shown.get("action", "save") == "save"


def test_a_reload_draws_a_waiting_forget_as_it_is_now(cfg, store, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("db-port"))
    m.save(mem("test-port"))
    sess = store.create_session(str(repo), "main")
    list(Agent(cfg, store, llm=FakeLLM(TIDY_TURN)).chat(sess.id, "/tidy"))
    waiting = Memories(cfg.home, repo).pending()
    Memories(cfg.home, repo).keep(waiting[1]["id"])
    state = store.get_session(sess.id).context_state
    drawn = memory_tools.replay(cfg.home, repo, state, "t2")
    assert drawn[0]["status"] == "kept" and drawn[0]["forget"] is True
    assert drawn[0]["change"]["action"] == "forgotten"
