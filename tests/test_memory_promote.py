"""Promote (spec workspace-memory, task 5: 6.1, 6.2): a project memory proposes a steering doc as a change to review,
and goes when it is applied, with Undo; a global memory becomes a draft for ~/.codepilot/steering/. Memories, docs and
folders are invented in each test."""

import pytest
from fakes import FakeLLM
from starlette.testclient import TestClient

from codepilot import memory_promote, replace, steering
from codepilot.agent import Agent
from codepilot.memory import Memories, Memory
from codepilot.server import create_app

H = {"X-Codepilot": "1"}


def mem(name, kind="lesson", scope="project", **kw):
    if kind in ("correction", "lesson"):
        kw.setdefault("why", "A shared folder leaked state between tests.")
        kw.setdefault("how", "Build fixtures from tmp_path.")
    return Memory(name=name, kind=kind, scope=scope, description=kw.pop("description", "Each test gets its own tmp_path"),
                  text=kw.pop("text", "Never share a folder between tests."), **kw)


@pytest.fixture
def agent(cfg, store):
    return Agent(cfg, store, llm=FakeLLM([[{"text": "Hi."}]] * 4))


@pytest.fixture
def client(cfg, store, agent):
    return TestClient(create_app(cfg, store, agent))


@pytest.fixture
def sid(store, repo):
    return store.create_session(str(repo), "main").id


def promote(client, sid, name, scope="project"):
    return client.post(f"/api/sessions/{sid}/memory", json={"action": "promote", "name": name, "scope": scope},
                       headers=H)


def test_the_doc_is_an_auto_steering_doc_with_the_memorys_description():
    got = memory_promote.doc(mem("tmp-path"))
    assert got.startswith("---\ninclusion: auto\ndescription: Each test gets its own tmp_path\n---\n\n")
    assert "# Each test gets its own tmp_path\n\nNever share a folder between tests." in got
    assert "**Why:** A shared folder leaked" in got and "**How to apply:** Build fixtures" in got


def test_a_project_memory_proposes_a_new_steering_doc_made_by_the_user(client, sid, cfg, store, repo):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    got = promote(client, sid, "tmp-path")
    assert got.status_code == 200, got.text
    p = got.json()["proposal"]
    assert p["path"] == ".codepilot/steering/tmp-path.md" and p["status"] == "pending" and p["source"] == "user"
    assert "+inclusion: auto" in p["diff"]
    prop = store.get_proposal(p["id"])
    assert prop.old_text == "" and prop.source == "user" and prop.new_text.startswith("---\ninclusion: auto")
    assert not (repo / ".codepilot/steering/tmp-path.md").exists()  # reviewed first, like any change
    assert Memories(cfg.home, repo).get("tmp-path") is not None  # still kept until it is applied
    assert [m["name"] for m in got.json()["list"]["memories"]] == ["tmp-path"]


def test_applying_it_writes_the_doc_forgets_the_memory_and_undo_brings_it_back(client, sid, cfg, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("tmp-path"))
    before = (m.dir("project") / "tmp-path.md").read_bytes()
    pid = promote(client, sid, "tmp-path").json()["proposal"]["id"]
    got = client.post(f"/api/proposals/{pid}/apply", headers=H)
    assert got.status_code == 200, got.text
    assert got.json()["memory"]["name"] == "tmp-path" and got.json()["memory"]["scope"] == "project"
    doc = steering.discover(repo, cfg.home)
    found = next(d for d in doc if d.name == "tmp-path")
    assert found.inclusion == "auto" and found.description == "Each test gets its own tmp_path"
    assert found.label == ".codepilot/steering/tmp-path.md"
    assert Memories(cfg.home, repo).get("tmp-path") is None
    undo = client.post(f"/api/sessions/{sid}/memory", json={"action": "undo", "change": got.json()["memory"]["change"]},
                       headers=H)
    assert undo.status_code == 200, undo.text
    assert (m.dir("project") / "tmp-path.md").read_bytes() == before  # exactly as it was
    assert (repo / ".codepilot/steering/tmp-path.md").exists()  # the doc stays: Revert in Changes takes it out


def test_applying_it_twice_forgets_once(client, sid, cfg, store, repo):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    pid = promote(client, sid, "tmp-path").json()["proposal"]["id"]
    client.post(f"/api/proposals/{pid}/apply", headers=H)
    assert memory_promote.applied(cfg.home, store, store.get_proposal(pid)) is None


def test_rejecting_it_keeps_the_memory(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    pid = promote(client, sid, "tmp-path").json()["proposal"]["id"]
    assert client.post(f"/api/proposals/{pid}/reject", headers=H).status_code == 200
    assert Memories(cfg.home, repo).get("tmp-path") is not None
    assert promote(client, sid, "tmp-path").status_code == 200  # and it can be promoted again


def test_an_ordinary_change_applied_forgets_nothing(client, sid, cfg, store, repo):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    prop = store.add_proposal(sid, "notes.md", "", "hello\n", "a note")
    got = client.post(f"/api/proposals/{prop.id}/apply", headers=H)
    assert got.status_code == 200 and got.json().get("memory") is None
    assert Memories(cfg.home, repo).get("tmp-path") is not None


def test_a_memory_changed_after_promoting_goes_as_it_is_when_applied(client, sid, cfg, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("tmp-path"))
    pid = promote(client, sid, "tmp-path").json()["proposal"]["id"]
    m.forget("tmp-path")
    got = client.post(f"/api/proposals/{pid}/apply", headers=H)
    assert got.status_code == 200 and got.json()["memory"] is None  # already gone: the doc stands


def test_a_doc_of_that_name_is_never_overwritten(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    (repo / ".codepilot/steering").mkdir(parents=True)
    (repo / ".codepilot/steering/tmp-path.md").write_text("mine\n")
    got = promote(client, sid, "tmp-path")
    assert got.status_code == 400 and "already exists" in got.json()["error"]


def test_promoting_one_already_waiting_names_its_change(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    pid = promote(client, sid, "tmp-path").json()["proposal"]["id"]
    got = promote(client, sid, "tmp-path")
    assert got.status_code == 400 and f"#{pid}" in got.json()["error"]


@pytest.mark.parametrize("name,scope", [("nope", "project"), ("tmp-path", "everywhere"), ("../x", "project"),
                                        ("tmp-path", "elsewhere")])
def test_an_unknown_memory_is_refused(client, sid, cfg, repo, name, scope):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    got = promote(client, sid, name, scope)
    assert got.status_code == 400


def test_a_replace_preview_leaves_a_waiting_promotion_alone(client, sid, cfg, store, repo):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    pid = promote(client, sid, "tmp-path").json()["proposal"]["id"]
    got = client.post(f"/api/sessions/{sid}/replace", json={"q": "a - b", "with": "a + b"}, headers=H)
    assert got.status_code == 200, got.text
    assert got.json()["files"] == 1 and got.json()["superseded"] == []
    assert store.get_proposal(pid).status == "pending"
    assert not replace.is_replacement(store.get_proposal(pid))


def test_codepilot_is_told_the_user_created_the_doc(client, sid, cfg, store, repo, agent):
    Memories(cfg.home, repo).save(mem("tmp-path"))
    pid = promote(client, sid, "tmp-path").json()["proposal"]["id"]
    client.post(f"/api/proposals/{pid}/apply", headers=H)
    list(agent.chat(sid, "hello"))
    sent = " ".join(b.get("text", "") for b in agent.llm.calls[-1]["messages"][-1]["content"])
    assert f"The user created .codepilot/steering/tmp-path.md themselves (change #{pid}: Promote the memory" in sent


def test_a_global_memory_becomes_a_draft_for_the_global_steering_folder(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("tdd-first", "correction", "everywhere", description="Write the test first"))
    got = promote(client, sid, "tdd-first", "everywhere")
    assert got.status_code == 200, got.text
    draft = got.json()["draft"]
    assert draft["name"] == "tdd-first" and draft["label"] == "~/.codepilot/steering/tdd-first.md"
    assert draft["content"].startswith("---\ninclusion: auto\ndescription: Write the test first\n")
    assert got.json().get("proposal") is None
    assert not (cfg.home / "steering").exists()  # nothing written until you save it
    saved = client.put("/api/steering/global", json={"name": "tdd-first", "content": draft["content"]}, headers=H)
    assert saved.status_code == 200
    doc = next(d for d in steering.discover(repo, cfg.home) if d.name == "tdd-first")
    assert doc.scope == "global" and doc.inclusion == "auto"


def test_a_global_draft_is_refused_when_that_doc_exists(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("tdd-first", "correction", "everywhere"))
    (cfg.home / "steering").mkdir(parents=True)
    (cfg.home / "steering" / "tdd-first.md").write_text("mine\n")
    got = promote(client, sid, "tdd-first", "everywhere")
    assert got.status_code == 400 and "already exists" in got.json()["error"]


def test_a_global_memory_promotes_without_a_folder(client, cfg, store):
    Memories(cfg.home, None).save(mem("tdd-first", "correction", "everywhere"))
    bare = store.create_session("", "main").id
    assert promote(client, bare, "tdd-first", "everywhere").json()["draft"]["name"] == "tdd-first"
