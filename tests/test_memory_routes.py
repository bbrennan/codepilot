"""The Memory view's endpoints (spec workspace-memory, task 3): the list, what you do to a memory, its file in the
editor, and the setting. Memories and folders are made in each test, with invented content."""

import pytest
from fakes import FakeLLM
from starlette.testclient import TestClient

from codepilot import memory
from codepilot.agent import Agent
from codepilot.memory import Memories, Memory
from codepilot.server import create_app

H = {"X-Codepilot": "1"}


@pytest.fixture
def client(cfg, store):
    return TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))


@pytest.fixture
def sid(store, repo):
    return store.create_session(str(repo), "main").id


def mem(name, kind="fact", scope="project", **kw):
    if kind in ("correction", "lesson"):
        kw.setdefault("why", "It went wrong before.")
        kw.setdefault("how", "Check first.")
    return Memory(name=name, kind=kind, scope=scope, description=kw.pop("description", f"About {name}"),
                  text=kw.pop("text", "Some text."), **kw)


def listing(client, sid):
    got = client.get(f"/api/sessions/{sid}/memory")
    assert got.status_code == 200, got.text
    return got.json()


def act(client, sid, **body):
    return client.post(f"/api/sessions/{sid}/memory", json=body, headers=H)


# -- the list (4.3) ---------------------------------------------------------------------------------------------------

def test_the_list_has_global_then_this_projects_with_marks(client, sid, cfg, repo):
    m = Memories(cfg.home, repo)
    m.save(mem("tdd-first", "correction", "everywhere"))
    m.save(mem("cart-lives", text="Cart is in `agent/core.py`."))
    m.save(mem("old-module", text="Totals are in `agent/totals.py`."))
    d = listing(client, sid)
    assert d["mode"] == "on" and d["project"] == {"name": repo.name, "path": str(repo.resolve())}
    assert [(x["name"], x["scope"]) for x in d["memories"]] == [("tdd-first", "everywhere"), ("cart-lives", "project"),
                                                                ("old-module", "project")]
    stale = {x["name"]: x["stale"] for x in d["memories"]}
    assert stale == {"tdd-first": [], "cart-lives": [], "old-module": ["agent/totals.py"]}
    full = d["memories"][0]
    for key in ("kind", "description", "text", "why", "how", "created", "updated", "used", "error"):
        assert key in full
    assert "path" not in full  # the page names a memory by scope and name, never by a path


def test_a_global_memory_is_seen_from_another_folder_and_a_project_one_is_not(client, cfg, store, repo, tmp_path):
    Memories(cfg.home, repo).save(mem("tdd-first", "correction", "everywhere"))
    Memories(cfg.home, repo).save(mem("cart-lives"))
    other = tmp_path / "other"
    other.mkdir()
    there = store.create_session(str(other), "main").id
    assert [x["name"] for x in listing(client, there)["memories"]] == ["tdd-first"]


def test_without_a_folder_the_list_has_global_memories_only(client, cfg, store, repo):
    Memories(cfg.home, repo).save(mem("tdd-first", "correction", "everywhere"))
    Memories(cfg.home, repo).save(mem("cart-lives"))
    nowhere = store.create_session("", "main").id
    d = listing(client, nowhere)
    assert [x["name"] for x in d["memories"]] == ["tdd-first"] and d["project"] is None


def test_a_bad_file_is_listed_with_its_reason(client, sid, cfg, repo):
    d = Memories(cfg.home, repo).dir("project")
    d.mkdir(parents=True)
    (d / "broken.md").write_text("no front matter\n")
    got = listing(client, sid)["memories"]
    assert got[0]["name"] == "broken" and "front matter" in got[0]["error"]


def test_the_list_says_how_many_were_left_out_of_what_codepilot_is_given(client, sid, cfg, repo):
    m = Memories(cfg.home, repo)
    for i in range(120):
        m.save(mem(f"fact-{i:03d}", description="d" * 150))
    d = listing(client, sid)
    assert d["left_out"] > 0 and d["left_out"] == m.given().left_out


def test_the_notes_are_imported_when_the_list_is_first_asked_for(client, sid, store, repo):
    store.notes_path(str(repo)).write_text("- Tests need make db-up first\n")
    assert [x["name"] for x in listing(client, sid)["memories"]] == ["tests-need-make-db-up-first"]


# -- add, move, forget, undo (1.8, 4.3–4.5) -------------------------------------------------------------------------

def test_add_saves_your_memory_and_answers_its_change(client, sid, cfg, repo):
    got = act(client, sid, action="add", memory={"kind": "fact", "scope": "project", "name": "db-port",
                                                 "description": "The database port", "text": "Postgres on 5433."})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["change"]["action"] == "saved" and body["change"]["id"]
    assert [x["name"] for x in body["list"]["memories"]] == ["db-port"]
    saved = Memories(cfg.home, repo).get("db-port")
    assert saved.text == "Postgres on 5433." and saved.session == sid


@pytest.mark.parametrize("bad,why", [({"kind": "fact", "scope": "everywhere"}, "always this project's"),
                                     ({"text": "mail ops@example.com"}, "email"),
                                     ({"name": "Bad Name"}, "name"),
                                     ({"kind": "lesson"}, "why")])
def test_add_refuses_what_a_memory_may_not_be_saying_why(client, sid, bad, why):
    base = {"kind": "fact", "scope": "project", "name": "db-port", "description": "d", "text": "t"}
    got = act(client, sid, action="add", memory={**base, **bad})
    assert got.status_code == 400 and why in got.json()["error"]


def test_add_ignores_fields_a_memory_doesnt_have(client, sid):
    got = act(client, sid, action="add", memory={"kind": "fact", "scope": "project", "name": "x", "description": "d",
                                                 "text": "t", "path": "/etc/passwd", "error": "", "created": "1999"})
    assert got.status_code == 200 and got.json()["list"]["memories"][0]["created"] != "1999"


def test_move_forget_and_undo_each_once(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("tdd-first", "correction", "project"))
    moved = act(client, sid, action="move", name="tdd-first", scope="project", to="everywhere").json()
    assert moved["list"]["memories"][0]["scope"] == "everywhere"
    gone = act(client, sid, action="forget", name="tdd-first", scope="everywhere").json()
    assert gone["list"]["memories"] == []
    back = act(client, sid, action="undo", change=gone["change"]["id"])
    assert back.status_code == 200 and back.json()["list"]["memories"][0]["name"] == "tdd-first"
    again = act(client, sid, action="undo", change=gone["change"]["id"])
    assert again.status_code == 400 and "already undone" in again.json()["error"]


def test_undo_of_a_change_the_model_made_in_the_chat(client, cfg, store, repo, sid):
    change = Memories(cfg.home, repo).save(mem("db-port"))
    assert act(client, sid, action="undo", change=change.id).status_code == 200
    assert Memories(cfg.home, repo).get("db-port") is None


@pytest.mark.parametrize("body,status", [({"action": "undo", "change": "../../etc"}, 400),
                                         ({"action": "undo"}, 400), ({"action": "explode"}, 400),
                                         ({"action": "forget", "name": "nothing", "scope": "project"}, 400),
                                         ({"action": "move", "name": 3, "to": "x"}, 400)])
def test_bad_actions_are_refused(client, sid, body, status):
    got = act(client, sid, **body)
    assert got.status_code == status and got.json()["error"]


# -- Ask first's Keep and Discard (4.2) -------------------------------------------------------------------------------

def test_keep_and_discard_a_waiting_memory(client, sid, cfg, repo):
    m = Memories(cfg.home, repo)
    one, two = m.propose(mem("db-port")), m.propose(mem("api-port"))
    assert [p["id"] for p in listing(client, sid)["pending"]] == [one["id"], two["id"]]
    kept = act(client, sid, action="keep", pending=one["id"]).json()
    assert kept["change"]["id"] and [x["name"] for x in kept["list"]["memories"]] == ["db-port"]
    assert act(client, sid, action="discard", pending=two["id"]).json()["list"]["pending"] == []
    assert act(client, sid, action="keep", pending=two["id"]).status_code == 400


# -- the setting (4.2) ------------------------------------------------------------------------------------------------

def test_the_mode_is_set_and_listed(client, sid, cfg):
    got = client.put("/api/memory/settings", json={"mode": "ask"}, headers=H)
    assert got.status_code == 200 and got.json()["mode"] == "ask"
    assert listing(client, sid)["mode"] == "ask" and memory.settings(cfg.home)["mode"] == "ask"
    assert client.put("/api/memory/settings", json={"mode": "loud"}, headers=H).status_code == 400
    assert client.put("/api/memory/settings", json={"mode": "off"}).status_code == 403  # the header every write needs


# -- a memory's file in the editor (Show, Edit) -----------------------------------------------------------------------

def test_a_memorys_file_is_read_and_saved_with_history(client, sid, cfg, repo):
    Memories(cfg.home, repo).save(mem("db-port", text="Postgres on 5433."))
    url = f"/api/sessions/{sid}/memory/file"
    got = client.get(url, params={"scope": "project", "name": "db-port"}).json()
    assert "Postgres on 5433." in got["content"] and got["mtime"] and got["label"] == "db-port.md"
    saved = client.put(url, json={"scope": "project", "name": "db-port", "base_mtime": got["mtime"],
                                  "content": got["content"].replace("5433", "5434")}, headers=H)
    assert saved.status_code == 200 and saved.json()["mtime"] and saved.json()["change"]
    assert Memories(cfg.home, repo).get("db-port").text == "Postgres on 5434."
    stale = client.put(url, json={"scope": "project", "name": "db-port", "base_mtime": got["mtime"], "content": "x"},
                       headers=H)
    assert stale.status_code == 409 and "changed on disk" in stale.json()["error"]
    act(client, sid, action="undo", change=saved.json()["change"])
    assert Memories(cfg.home, repo).get("db-port").text == "Postgres on 5433."


@pytest.mark.parametrize("params", [{"scope": "project", "name": "../../codepilot"}, {"scope": "x", "name": "db-port"},
                                    {"scope": "project", "name": "nothing"}])
def test_a_file_that_isnt_a_memory_is_never_read(client, sid, params):
    got = client.get(f"/api/sessions/{sid}/memory/file", params=params)
    assert got.status_code in (400, 404) and "error" in got.json()


# -- the session ------------------------------------------------------------------------------------------------------

def test_an_unknown_session_is_a_404(client):
    assert client.get("/api/sessions/nope/memory").status_code == 404
    assert act(client, "nope", action="undo", change="x").status_code == 404


def test_a_body_that_isnt_json_is_a_400(client, sid):
    got = client.post(f"/api/sessions/{sid}/memory", content=b"{not json", headers=H)
    assert got.status_code == 400


def test_the_old_notes_endpoint_is_gone_and_a_notes_file_still_comes_in(client, sid, store, repo):
    """The notes box and /remember now make memories; a notes file written by hand is still imported (1.6)."""
    assert client.get(f"/api/sessions/{sid}/notes").status_code in (404, 405)
    assert client.put(f"/api/sessions/{sid}/notes", json={"notes": "x"}, headers=H).status_code in (404, 405)
    store.notes_path(str(repo)).write_text("- written by hand\n")
    assert [x["name"] for x in listing(client, sid)["memories"]] == ["written-by-hand"]


@pytest.mark.parametrize("name", ["a\x00b", "a" * 5000, "é" * 300, " ", "a/b", "."])
@pytest.mark.parametrize("scope", ["project", "everywhere", "", "\x00"])
def test_hostile_names_and_scopes_are_refused_never_a_500(client, sid, name, scope):
    got = client.get(f"/api/sessions/{sid}/memory/file", params={"scope": scope, "name": name})
    assert got.status_code in (400, 404), got.text
    put = client.put(f"/api/sessions/{sid}/memory/file", json={"scope": scope, "name": name, "content": "x"}, headers=H)
    assert put.status_code == 400, put.text
    for action in ("forget", "move"):
        assert act(client, sid, action=action, name=name, scope=scope, to="everywhere").status_code == 400
