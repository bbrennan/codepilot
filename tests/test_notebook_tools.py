"""codepilot's notebook tools (notebook_tools.py), through `execute` as the agent runs them. Notebooks are made here."""

import base64

import pytest
from fakes import FakeLLM, tool_use
from nbmake import SAMPLE, code, md, nb_text, png

from codepilot import textfile
from codepilot.agent import Agent
from codepilot.tools import ToolContext, WithImages, build_tools, execute


@pytest.fixture
def ctx(repo, cfg, store):
    sess = store.create_session(str(repo), "main")
    return ToolContext(root=repo.resolve(), cfg=cfg, store=store, session_id=sess.id)


@pytest.fixture
def tools(cfg):
    return {t.name: t for t in build_tools(cfg)}


def run(tools, ctx, name, **args):
    return execute(tools[name], ctx, args)


CHART = png(30, 20)


def charts():
    return [md("# Charts"), code("plot()", count=1, cid="p1", outputs=[
        {"output_type": "display_data", "metadata": {}, "data": {"image/png": CHART, "text/plain": "<Figure>"}},
        {"output_type": "display_data", "metadata": {}, "data": {"image/svg+xml": "<svg xmlns='x'/>"}},
        {"output_type": "stream", "name": "stdout", "text": "drawn\n"}])]


# -- task 2: read_notebook ----------------------------------------------------------------------------------------------


def test_read_notebook_gives_the_cells_never_base64(tools, ctx, repo):
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    out, err = run(tools, ctx, "read_notebook", path="a.ipynb")
    assert not err and out.startswith("Notebook: 5 cells")
    assert "[4] code · id c3 · ran as [9]" in out and '"cell_type"' not in out
    assert SAMPLE[2]["outputs"][0]["data"]["image/png"] not in out


def test_some_cells_by_number_range_or_id(tools, ctx, repo):
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    for cells, first, n in [("2", "[2]", 1), ("2-3", "[2]", 2), ("c3", "[4]", 1), (4, "[4]", 1)]:
        out, err = run(tools, ctx, "read_notebook", path="a.ipynb", cells=cells)
        heads = [ln for ln in out.split("\n") if ln.startswith("[")]
        assert not err and heads[0].startswith(first) and len(heads) == n
    out, err = run(tools, ctx, "read_notebook", path="a.ipynb", cells="9")
    assert err and "There's no cell 9 (the notebook has 5)" in out


def test_full_outputs_come_with_the_images_themselves(tools, ctx, repo):
    (repo / "c.ipynb").write_text(nb_text(charts()))
    out, err = run(tools, ctx, "read_notebook", path="c.ipynb", cells="2", outputs="full")
    assert not err and isinstance(out, WithImages)
    assert len(out.images) == 1 and out.images[0]["image"]["format"] == "png"
    assert base64.b64decode(CHART) in [out.images[0]["image"]["source"]["bytes"]]
    assert "image/svg+xml" in out and "can't be attached" in out  # (an SVG is named, not sent)
    short, _ = run(tools, ctx, "read_notebook", path="c.ipynb")
    assert not isinstance(short, WithImages) and "outputs='full' to look at it" in short


def test_full_outputs_send_no_more_images_than_a_message_holds(tools, ctx, repo):
    from codepilot import images

    many = [code(f"plot({i})", count=i, outputs=[{"output_type": "display_data", "metadata": {},
                                                  "data": {"image/png": CHART}}]) for i in range(1, 13)]
    (repo / "m.ipynb").write_text(nb_text(many))
    out, err = run(tools, ctx, "read_notebook", path="m.ipynb", outputs="full")
    assert not err and len(out.images) == images.MAX_PER_MESSAGE
    assert f"only the first {images.MAX_PER_MESSAGE} images are attached" in out


def test_a_long_notebook_lists_what_didnt_fit(tools, ctx, repo):
    cells = [code([f"step_{i}()\n", "y" * 900], count=i) for i in range(1, 61)]
    (repo / "long.ipynb").write_text(nb_text(cells))
    out, err = run(tools, ctx, "read_notebook", path="long.ipynb")
    assert not err and len(out) <= 20_000 + 61 * 100 and "Not shown (" in out and "[60] code: step_60()" in out


@pytest.mark.parametrize("name, why", [("bad.ipynb", "It isn't JSON"), ("a.py", "isn't a notebook"),
                                       ("missing.ipynb", "does not exist"), ("../x.ipynb", "outside")])
def test_read_notebook_refusals(tools, ctx, repo, name, why):
    (repo / "bad.ipynb").write_text("{ nope")
    (repo / "a.py").write_text("x = 1\n")
    out, err = run(tools, ctx, "read_notebook", path=name)
    assert err and why in out


def test_read_file_refuses_a_notebook_and_names_the_tool(tools, ctx, repo):
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    out, err = run(tools, ctx, "read_file", path="a.ipynb")
    assert err and "a.ipynb is a notebook: read it with read_notebook" in out and "cell_type" not in out
    out, err = run(tools, ctx, "read_file", path="agent/core.py")
    assert not err and "return a - b" in out


def test_the_explore_sub_agent_can_read_a_notebook(cfg, store, repo):
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    llm = FakeLLM([[tool_use("t1", "explore", task="what does a.ipynb do")],
                   [tool_use("s1", "read_notebook", path="a.ipynb", cells="2")], [{"text": "It loads sales."}],
                   [{"text": "Done."}]])
    agent = Agent(cfg, store, llm=llm)
    sid = store.create_session(str(repo), "main").id
    list(agent.chat(sid, "look"))
    sub = llm.calls[1]
    names = {t["name"] for t in sub["tools"]}
    assert "read_notebook" in names and "edit_notebook" not in names
    result = sub_result(llm.calls[2])
    assert "[2] code · id c1" in result


def sub_result(call):
    for m in call["messages"]:
        for b in m["content"]:
            if "toolResult" in b:
                return "".join(c.get("text", "") for c in b["toolResult"]["content"])
    return ""


def test_the_tool_list_and_system_prompt_are_the_same_before_and_after_a_turn(cfg, store, repo):
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    llm = FakeLLM([[tool_use("t1", "read_notebook", path="a.ipynb")], [{"text": "Read it."}],
                   [{"text": "Again."}]])
    agent = Agent(cfg, store, llm=llm)
    sid = store.create_session(str(repo), "main").id
    list(agent.chat(sid, "read the notebook"))
    list(agent.chat(sid, "and again"))
    assert "read_notebook" in {t["name"] for t in llm.calls[0]["tools"]}
    assert llm.calls[0]["tools"] == llm.calls[1]["tools"] == llm.calls[2]["tools"]
    assert llm.calls[0]["system"] == llm.calls[2]["system"]


def test_a_file_match_steering_doc_loads_when_a_notebook_is_read(cfg, store, repo):
    (repo / ".codepilot/steering").mkdir(parents=True)
    (repo / ".codepilot/steering/nb.md").write_text(
        '---\ninclusion: fileMatch\nfileMatchPattern: "**/*.ipynb"\n---\nNotebooks: keep outputs small.')
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    llm = FakeLLM([[tool_use("t1", "read_notebook", path="a.ipynb")], [{"text": "done"}]])
    agent = Agent(cfg, store, llm=llm)
    sid = store.create_session(str(repo), "main").id
    events = list(agent.chat(sid, "look"))
    assert any(e["type"] == "steering" and e["names"] == ["nb"] for e in events)
    assert "keep outputs small" in sub_result(llm.calls[1])


def test_a_summary_names_the_notebooks_read(cfg, store, repo):
    sid = store.create_session(str(repo), "main").id
    old = [{"role": "assistant", "content": [{"toolUse": {"toolUseId": "t", "name": "read_notebook",
                                                          "input": {"path": "a.ipynb"}}}]}]
    state = Agent(cfg, store, llm=FakeLLM([])).ctxm.working_state(sid, old)
    assert "Files examined or changed earlier: a.ipynb" in state


# -- task 3: every proposal diff of a notebook is by cell ----------------------------------------------------------------


def test_each_way_a_proposals_diff_is_made_shows_a_notebook_by_cell(cfg, store, repo):
    from starlette.testclient import TestClient

    from codepilot import notebook
    from codepilot.server import create_app

    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    h = {"X-Codepilot": "1"}
    sid = client.post("/api/sessions", json={"repo": str(repo)}, headers=h).json()["id"]
    text = (repo / "a.ipynb").read_text()
    c = notebook.scan(text).cells[3]
    old = text[c.span[0]:c.span[1]]
    p = store.add_proposal(sid, "a.ipynb", old, old.replace("df['region']", "df['area']"), "rename")

    def diff_of(pid):
        return next(x for x in client.get(f"/api/sessions/{sid}", headers=h).json()["proposals"] if x["id"] == pid)["diff"]

    assert "@@ -1 +1 @@ cell 4 · code\n-df['region']\n+df['area']" in diff_of(p.id)  # waiting: against the file
    assert client.post(f"/api/proposals/{p.id}/apply", headers=h).status_code == 200
    assert "@@ -1 +1 @@ cell 4 · code\n-df['region']\n+df['area']" in diff_of(p.id)  # applied: before and after
    q = store.add_proposal(sid, "a.ipynb", old, old.replace("df['region']", "df['x']"), "again")
    assert "@@ -1 +1 @@ cell c3 · code\n-df['region']\n+df['x']" in diff_of(q.id)  # out of date: its own fragments


# -- task 4: a cell edit is an ordinary proposal --------------------------------------------------------------------------
# The proof the design rests on: propose, apply, undo, out of date, auto-apply, Verify and undoing a turn work on a
# notebook through the code that does them for any file, unchanged.


@pytest.fixture
def served(cfg, store, repo):
    from starlette.testclient import TestClient

    from codepilot.server import create_app

    (repo / "a.ipynb").write_text(nb_text(SAMPLE, crlf=True))  # (CRLF: the bytes are kept, whatever they are)
    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    h = {"X-Codepilot": "1"}
    sid = client.post("/api/sessions", json={"repo": str(repo)}, headers=h).json()["id"]
    ctx = ToolContext(root=repo.resolve(), cfg=cfg, store=store, session_id=sid)
    return client, h, sid, ctx, repo


def edit(tools, ctx, **args):
    return run(tools, ctx, "edit_notebook", path="a.ipynb", **args)


def cells_of(repo):
    from codepilot import notebook

    return [(c.id, c.source) for c in notebook.scan(textfile.read(repo / "a.ipynb")).cells]


def test_an_edit_is_proposed_applied_and_undone_as_any_change(tools, served):
    client, h, sid, ctx, repo = served
    before = (repo / "a.ipynb").read_bytes()
    out, err = edit(tools, ctx, action="replace", cell="c1", source="df = load('b.csv')", reason="the other file")
    assert not err and out.startswith("Proposed change #1 to a.ipynb (pending")
    assert (repo / "a.ipynb").read_bytes() == before  # nothing written yet
    p = ctx.store.get_proposal(1)
    assert p.status == "pending" and p.path == "a.ipynb" and before.decode().count(p.old_text) == 1
    assert client.post(f"/api/proposals/{p.id}/apply", headers=h).status_code == 200
    assert ("c1", "df = load('b.csv')") in cells_of(repo)
    assert client.post(f"/api/proposals/{p.id}/revert", headers=h).status_code == 200
    assert (repo / "a.ipynb").read_bytes() == before  # undone to the byte


def test_rejected_and_a_second_edit_of_one_cell_replaces_the_first(tools, served):
    client, h, sid, ctx, repo = served
    edit(tools, ctx, action="replace", cell="c2", source="plot(df, 1)")
    edit(tools, ctx, action="replace", cell="c2", source="plot(df, 2)")
    first, second = ctx.store.get_proposal(1), ctx.store.get_proposal(2)
    assert (first.status, second.status) == ("superseded", "pending")
    assert client.post(f"/api/proposals/{second.id}/reject", headers=h).status_code == 200
    assert ctx.store.get_proposal(2).status == "rejected"


@pytest.mark.parametrize("order", [(1, 2), (2, 1)])
def test_two_cells_edits_apply_in_either_order(tools, served, order):
    client, h, sid, ctx, repo = served
    edit(tools, ctx, action="replace", cell="c1", source="one()")
    edit(tools, ctx, action="replace", cell="c3", source="three()")
    for pid in order:
        r = client.post(f"/api/proposals/{pid}/apply", headers=h)
        assert r.status_code == 200, r.text
    assert ("c1", "one()") in cells_of(repo) and ("c3", "three()") in cells_of(repo)


def test_an_insert_and_an_edit_of_the_cell_it_follows_are_two_changes(tools, served):
    client, h, sid, ctx, repo = served
    edit(tools, ctx, action="insert", cell="c1", cells=[{"cell_type": "markdown", "source": "## Note"}])
    edit(tools, ctx, action="replace", cell="c1", source="changed()")
    assert [ctx.store.get_proposal(i).status for i in (1, 2)] == ["pending", "pending"]  # neither replaces the other


def test_a_change_goes_out_of_date_when_its_cell_changes_on_disk(tools, served):
    from codepilot import notebook
    from codepilot.tools import retire_stale_proposals

    client, h, sid, ctx, repo = served
    edit(tools, ctx, action="replace", cell="c1", source="mine()")
    edit(tools, ctx, action="replace", cell="c3", source="other()")
    text = textfile.read(repo / "a.ipynb")
    old, new = notebook.splice(text, {"action": "replace", "cell": "c1", "source": "jupyter_saved()"})
    textfile.write(repo / "a.ipynb", text.replace(old, new))  # (someone else changed cell c1)
    assert retire_stale_proposals(ctx.store, sid, ctx.root) == [1]
    assert ctx.store.get_proposal(1).status == "outdated" and ctx.store.get_proposal(2).status == "pending"
    r = client.post("/api/proposals/1/apply", headers=h)
    assert r.status_code >= 400


def test_auto_apply_writes_the_edit_and_says_so(tools, served):
    client, h, sid, ctx, repo = served
    ctx.auto_apply = True
    out, err = edit(tools, ctx, action="insert", cell="", cells=[{"cell_type": "code", "source": "import os"}])
    assert not err and out.startswith("Applied change #1 to a.ipynb (auto-apply is on")
    assert cells_of(repo)[0][1] == "import os" and ctx.store.get_proposal(1).status == "applied"
    assert client.post("/api/proposals/1/revert", headers=h).status_code == 200
    assert cells_of(repo)[0][0] == "m1"


def test_verify_applies_pending_notebook_edits_to_a_copy_and_runs_the_tests(tools, served, cfg, store):
    from dataclasses import replace as dc_replace

    from codepilot import verification

    client, h, sid, ctx, repo = served
    edit(tools, ctx, action="replace", cell="c1", source="VERIFIED = True")
    probe = ("python3 -c \"import json,sys; nb=json.load(open('a.ipynb')); "
             "sys.exit(0 if any('VERIFIED' in ''.join(c['source']) for c in nb['cells']) else 1)\"")
    receipt = verification.verify_session(store, dc_replace(cfg, test_cmd=probe), sid, repo)
    assert receipt["status"] == "pass" and receipt["proposal_ids"] == [1], receipt
    assert ("c1", "VERIFIED = True") not in cells_of(repo)  # (a copy, not the folder)
    edit(tools, ctx, action="replace", cell="c1", source="NOT_IT = True")  # (replaces #1: the probe now fails)
    receipt = verification.verify_session(store, dc_replace(cfg, test_cmd=probe), sid, repo)
    assert receipt["status"] != "pass" and receipt["proposal_ids"] == [2], receipt  # (fails with and without it)


def test_undoing_a_turn_puts_the_notebook_back(cfg, store, served):
    client, h, sid, ctx, repo = served
    before = (repo / "a.ipynb").read_bytes()
    llm = FakeLLM([[tool_use("e1", "edit_notebook", path="a.ipynb", action="replace", cell="c1", source="x = 1"),
                    tool_use("e2", "edit_notebook", path="a.ipynb", action="delete", cell="c4")],
                   [{"text": "Done."}]])
    agent = Agent(cfg, store, llm=llm)
    state = {**(store.get_session(sid).context_state or {}), "auto_apply": True}
    store.update_session(sid, context_state=state)
    list(agent.chat(sid, "tidy the notebook"))
    assert [p.status for p in store.list_proposals(sid)] == ["applied", "applied"]
    assert (repo / "a.ipynb").read_bytes() != before
    first_message = store.messages(sid)[0][0]
    changes = client.get(f"/api/sessions/{sid}/checkpoint", params={"mid": first_message}, headers=h).json()["changes"]
    r = client.post(f"/api/sessions/{sid}/restore", json={"ids": [c["id"] for c in changes]}, headers=h)
    assert r.status_code == 200, r.text
    assert (repo / "a.ipynb").read_bytes() == before


def test_wherever_propose_edit_is_off_edit_notebook_is_off_too(tmp_path):
    from codepilot import modes

    for m in modes.BUILTIN:
        assert ("propose_edit" in m.blocked) == ("edit_notebook" in m.blocked), m.name
        assert "read_notebook" not in m.blocked, m.name
    assert {m.name for m in modes.BUILTIN if "edit_notebook" in m.blocked} == {"ask", "plan", "bughunt", "review"}
    home = tmp_path / "home"
    (home / "modes").mkdir(parents=True)
    (home / "modes" / "audit.md").write_text("---\nname: audit\nblocked: propose_edit, run_command\n---\nLook only.")
    assert {"propose_edit", "edit_notebook", "run_command"} <= modes.get("audit", None, home).blocked


def test_in_plan_mode_an_edit_of_a_notebook_is_refused(cfg, store, repo):
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    llm = FakeLLM([[tool_use("e1", "edit_notebook", path="a.ipynb", action="delete", cell="c4")], [{"text": "ok"}]])
    agent = Agent(cfg, store, llm=llm)
    sid = store.create_session(str(repo), "main").id
    store.update_session(sid, mode="plan")
    list(agent.chat(sid, "remove the last cell"))
    assert "edit_notebook is disabled in Plan mode" in sub_result(llm.calls[1]) and not store.list_proposals(sid)


def test_a_spec_that_isnt_approved_yet_doesnt_edit_a_notebook(cfg, store, repo):
    from codepilot import specs

    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    spec = specs.create(repo, "nb-work", "feature", "full")
    llm = FakeLLM([[tool_use("e1", "edit_notebook", path="a.ipynb", action="delete", cell="c4")], [{"text": "ok"}]])
    agent = Agent(cfg, store, llm=llm)
    sid = store.create_session(str(repo), "main").id
    store.update_session(sid, mode="spec", context_state={"spec": spec.name})
    list(agent.chat(sid, "remove the last cell"))
    assert "code changes wait until the user approves the task list" in sub_result(llm.calls[1])
    assert not store.list_proposals(sid)


def test_the_models_propose_edit_refuses_a_notebook_and_names_the_tool(tools, ctx, repo):
    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    out, err = run(tools, ctx, "propose_edit", path="a.ipynb", old_text='"cells"', new_text='"cellz"')
    assert err and "a.ipynb is a notebook: change it with edit_notebook" in out and not ctx.store.list_proposals(
        ctx.session_id)
    out, err = run(tools, ctx, "propose_edit", path="new.py", old_text="", new_text="x = 1\n")
    assert not err and out.startswith("Proposed change #1 to new.py")


def test_a_reopened_session_draws_a_notebook_change_where_it_was_proposed(cfg, store, repo):
    from codepilot.agent import history_events

    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    llm = FakeLLM([[tool_use("e1", "edit_notebook", path="a.ipynb", action="replace", cell="c1", source="x")],
                   [{"text": "ok"}]])
    sid = store.create_session(str(repo), "main").id
    list(Agent(cfg, store, llm=llm).chat(sid, "change c1"))
    events = history_events(store, sid)
    assert {"type": "proposal_ref", "id": 1} in events


def test_a_summary_names_the_notebooks_changed(cfg, store, repo):
    sid = store.create_session(str(repo), "main").id
    old = [{"role": "assistant", "content": [{"toolUse": {"toolUseId": "t", "name": "edit_notebook",
                                                          "input": {"path": "b.ipynb", "action": "delete"}}}]}]
    assert "b.ipynb" in Agent(cfg, store, llm=FakeLLM([])).ctxm.working_state(sid, old)


def test_preview_replace_leaves_a_notebook_out_and_names_it(ctx, repo):
    from codepilot import replace

    (repo / "a.ipynb").write_text(nb_text(SAMPLE))
    (repo / "agent" / "core.py").write_text("def add(a, b):\n    return a - b  # df\n")
    p = replace.plan(ctx, replace.Query("df"), "frame")
    assert [c.path for c in p.changes] == ["agent/core.py"]
    assert {"path": "a.ipynb", "why": "a notebook: change its cells in the notebook"} in p.skipped
    none = replace.plan(ctx, replace.Query("nothing-matches-this"), "x")
    assert not none.skipped  # (named only when it holds a match)


# -- task 6: Run all ----------------------------------------------------------------------------------------------------

DEFAULT_RUN = "jupyter nbconvert --to notebook --execute --inplace --allow-errors"


def test_the_run_command_is_jupyters_unless_set(monkeypatch):
    from codepilot.config import Config

    monkeypatch.delenv("CODEPILOT_NOTEBOOK_RUN_CMD", raising=False)
    assert Config.from_env().notebook_run_cmd == DEFAULT_RUN
    monkeypatch.setenv("CODEPILOT_NOTEBOOK_RUN_CMD", "papermill --log-output")
    assert Config.from_env().notebook_run_cmd == "papermill --log-output"


def test_codepilot_is_told_the_run_command_in_the_tool_it_reads_notebooks_with(cfg):
    from dataclasses import replace

    tool = {t.name: t for t in build_tools(replace(cfg, notebook_run_cmd="nbrun --all"))}["read_notebook"]
    assert tool.description.endswith("To run a whole notebook, use run_command with: nbrun --all <path>")


def test_the_page_is_told_the_command_and_whether_its_program_is_there(cfg, store, repo, tmp_path, monkeypatch):
    import os
    from dataclasses import replace

    from starlette.testclient import TestClient

    from codepilot.server import create_app

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    client = TestClient(create_app(replace(cfg, notebook_run_cmd="fakejupyter nbconvert --execute"), store,
                                   Agent(cfg, store, llm=FakeLLM([]))))
    h = {"X-Codepilot": "1"}
    sid = client.post("/api/sessions", json={"repo": str(repo)}, headers=h).json()["id"]
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin:/bin")
    info = client.get(f"/api/sessions/{sid}/workspace", headers=h).json()["notebook_run"]
    assert info == {"command": "fakejupyter nbconvert --execute", "program": "fakejupyter", "found": False}
    (bin_dir / "fakejupyter").write_text("#!/bin/sh\n")
    (bin_dir / "fakejupyter").chmod(0o755)
    assert client.get(f"/api/sessions/{sid}/workspace", headers=h).json()["notebook_run"]["found"] is True
