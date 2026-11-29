"""codepilot's notebook tools (notebook_tools.py), through `execute` as the agent runs them. Notebooks are made here."""

import base64

import pytest
from fakes import FakeLLM, tool_use
from nbmake import SAMPLE, code, md, nb_text, png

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
