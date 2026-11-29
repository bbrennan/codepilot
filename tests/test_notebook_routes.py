"""The notebook tab's endpoints (notebook_routes.py through server.py): the notebook, one image at a time."""

import base64
import json

import pytest
from fakes import FakeLLM
from starlette.testclient import TestClient
from nbmake import PNG, code, md, nb_text

from codepilot import notebook
from codepilot.agent import Agent
from codepilot.server import MAX_VIEW_BYTES, create_app

H = {"X-Codepilot": "1"}
SVG = '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(2)</script></svg>'


@pytest.fixture
def nbs(cfg, store, repo):
    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    sid = client.post("/api/sessions", json={"repo": str(repo)}, headers=H).json()["id"]
    cells = [md("# Title"), code("plot()", count=3, outputs=[
        {"output_type": "display_data", "metadata": {}, "data": {"image/png": PNG, "text/plain": "<Figure>"}},
        {"output_type": "display_data", "metadata": {}, "data": {"image/svg+xml": SVG}},
        {"output_type": "stream", "name": "stdout", "text": "hi\n"}]),
        md("![a](attachment:a.png)", attachments={"a.png": {"image/png": PNG}})]
    (repo / "a.ipynb").write_text(nb_text(cells, minor=4))
    return client, sid, repo


def get(client, sid, what, **q):
    return client.get(f"/api/sessions/{sid}/notebook{what}", params=q, headers=H)


def test_the_notebook_as_the_page_draws_it(nbs):
    client, sid, repo = nbs
    r = get(client, sid, "", path="a.ipynb")
    assert r.status_code == 200
    d = r.json()
    assert d["path"] == "a.ipynb" and d["mtime"] == str((repo / "a.ipynb").stat().st_mtime_ns)
    assert (d["kernel"], d["language"], d["nbformat"]) == ("Python 3", "python", "4.4")
    assert [c["type"] for c in d["cells"]] == ["markdown", "code", "markdown"]
    assert [o["kind"] for o in d["cells"][1]["outputs"]] == ["image", "image", "text"]
    assert PNG not in r.text and "<svg" not in r.text  # images come by their own request
    assert d["size"] == (repo / "a.ipynb").stat().st_size


def test_each_image_by_its_own_request_served_so_it_cannot_run_script(nbs):
    client, sid, _ = nbs
    png = get(client, sid, "/output", path="a.ipynb", cell="2", n="0")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    assert png.content == base64.b64decode(PNG)
    svg = get(client, sid, "/output", path="a.ipynb", cell="2", n="1")
    assert svg.headers["content-type"].startswith("image/svg+xml") and svg.content == SVG.encode()
    for r in (png, svg):
        assert r.headers["content-security-policy"] == "default-src 'none'; style-src 'unsafe-inline'; sandbox"
        assert r.headers["x-content-type-options"] == "nosniff"
    att = get(client, sid, "/output", path="a.ipynb", cell="3", att="a.png")
    assert att.status_code == 200 and att.content == base64.b64decode(PNG)


@pytest.mark.parametrize("q", [{"cell": "2", "n": "2"}, {"cell": "1", "n": "0"}, {"cell": "9", "n": "0"},
                               {"cell": "2", "n": "x"}, {"cell": "3", "att": "nope.png"}, {"cell": "2"}])
def test_only_images_are_served(nbs, q):
    client, sid, _ = nbs
    r = get(client, sid, "/output", path="a.ipynb", **q)
    assert r.status_code == 404 and "image" not in r.headers["content-type"]


@pytest.mark.parametrize("path", ["../outside.ipynb", "/etc/passwd", "agent/core.py", "missing.ipynb"])
def test_only_a_notebook_in_the_folder(nbs, path):
    client, sid, repo = nbs
    (repo.parent / "outside.ipynb").write_text(nb_text([]))
    assert get(client, sid, "", path=path).status_code == 404
    assert get(client, sid, "/output", path=path, cell="1", n="0").status_code == 404


def test_a_notebook_over_two_megabytes_opens(nbs):
    client, sid, repo = nbs
    big = "x" * 1000 + "\n"
    (repo / "big.ipynb").write_text(nb_text([code("print()", outputs=[
        {"output_type": "stream", "name": "stdout", "text": [big] * 3000}])]))
    assert (repo / "big.ipynb").stat().st_size > MAX_VIEW_BYTES
    d = get(client, sid, "", path="big.ipynb").json()
    assert "error" not in d and d["cells"][0]["outputs"][0]["cut"]


def test_over_fifty_megabytes_says_so(nbs, monkeypatch):
    client, sid, repo = nbs
    monkeypatch.setattr(notebook, "MAX_BYTES", 1000)
    d = get(client, sid, "", path="a.ipynb").json()
    assert "cells" not in d and "notebooks open here up to" in d["error"]


@pytest.mark.parametrize("text, why", [("{ not json", "It isn't JSON (line 1"),
                                       ("<<<<<<< HEAD\n{}\n=======\n{}\n>>>>>>> b\n", "merge conflict markers"),
                                       (json.dumps({"cells": [], "nbformat": 3}), "old notebook format")])
def test_a_file_that_isnt_a_notebook_says_why(nbs, text, why):
    client, sid, repo = nbs
    (repo / "bad.ipynb").write_text(text)
    d = get(client, sid, "", path="bad.ipynb").json()
    assert why in d["error"] and "cells" not in d


def test_not_utf8_says_why(nbs):
    client, sid, repo = nbs
    (repo / "latin.ipynb").write_bytes('{"cells": [], "x": "café"}'.encode("latin-1"))
    assert "isn't UTF-8" in get(client, sid, "", path="latin.ipynb").json()["error"]


# -- task 3.2: the Changes view ---------------------------------------------------------------------------------------


@pytest.fixture
def changes(cfg, store, repo, git_isolated):
    from gitrepos import make_git_repo

    (repo / "a.ipynb").write_text(nb_text([md("# A", cid="m"), code("x = 1", count=1, cid="c")]))
    (repo / "z.ipynb").write_text(nb_text([code("y = 1", count=1, cid="y")]))
    make_git_repo(repo)
    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    sid = client.post("/api/sessions", json={"repo": str(repo)}, headers=H).json()["id"]
    return client, sid, repo


def git_diff(client, sid):
    return client.get(f"/api/sessions/{sid}/git", headers=H).json()["diff"]


def test_a_changed_notebooks_diff_is_by_cell_beside_other_files(changes):
    client, sid, repo = changes
    (repo / "a.ipynb").write_text(nb_text([md("# A", cid="m"), code("x = 2", count=None, cid="c")]))
    (repo / "agent" / "core.py").write_text("def add(a, b):\n    return a + b\n")
    d = git_diff(client, sid)
    assert "diff --git a/agent/core.py b/agent/core.py" in d and "+    return a + b" in d
    nb = d[d.index("diff --git a/a.ipynb b/a.ipynb"):]
    assert nb.split("\n")[1:6] == ["--- a/a.ipynb", "+++ b/a.ipynb", "@@ -1 +1 @@ cell 2 · code", "-x = 1", "+x = 2"]
    assert "\\ run [1] → [ ]" in nb and '"cell_type"' not in d and "z.ipynb" not in d


def test_a_deleted_and_a_staged_new_notebook(changes):
    import subprocess

    client, sid, repo = changes
    (repo / "z.ipynb").unlink()
    (repo / "new.ipynb").write_text(nb_text([md("# New", cid="n")]))
    subprocess.run(["git", "-C", str(repo), "add", "new.ipynb"], check=True)
    d = git_diff(client, sid)
    assert "diff --git a/z.ipynb b/z.ipynb\ndeleted file mode 100644\n--- a/z.ipynb\n+++ b/z.ipynb\n" \
           "@@ -1,1 +0,0 @@ cell 1 · code · deleted\n-y = 1" in d
    assert "diff --git a/new.ipynb b/new.ipynb\nnew file mode 100644\n--- a/new.ipynb\n+++ b/new.ipynb\n" \
           "@@ -0,0 +1,1 @@ cell 1 · markdown · added\n+# New" in d


def test_a_big_notebook_change_takes_none_of_the_other_files_room(changes):
    client, sid, repo = changes
    big = [{"output_type": "stream", "name": "stdout", "text": ["w" * 999 + "\n"] * 3200}]
    (repo / "a.ipynb").write_text(nb_text([md("# A", cid="m"), code("x = 1", count=2, cid="c", outputs=big)]))
    assert (repo / "a.ipynb").stat().st_size > 3_000_000
    (repo / "zz.py").write_text("late = 1\n")  # after the notebook in git's order
    import subprocess
    subprocess.run(["git", "-C", str(repo), "add", "zz.py"], check=True)
    d = git_diff(client, sid)
    assert "diff --git a/zz.py b/zz.py" in d and "+late = 1" in d
    assert "\\ outputs changed, run [1] → [2]" in d and len(d) < 10_000


def test_a_notebook_git_cant_read_as_one_is_its_text_diff(changes):
    client, sid, repo = changes
    (repo / "a.ipynb").write_text("<<<<<<< HEAD\n{}\n=======\n{}\n>>>>>>> b\n")
    d = git_diff(client, sid)
    assert "diff --git a/a.ipynb b/a.ipynb" in d and "+<<<<<<< HEAD" in d


# -- task 5: your own changes -------------------------------------------------------------------------------------------


@pytest.fixture
def mine(cfg, store, repo):
    from nbmake import SAMPLE

    client = TestClient(create_app(cfg, store, Agent(cfg, store, llm=FakeLLM([]))))
    sid = client.post("/api/sessions", json={"repo": str(repo)}, headers=H).json()["id"]
    (repo / "a.ipynb").write_text(nb_text(SAMPLE, crlf=True))
    return client, sid, repo


def edit(client, sid, repo, **body):
    mtime = str((repo / "a.ipynb").stat().st_mtime_ns)
    return client.post(f"/api/sessions/{sid}/notebook/edit", json={"path": "a.ipynb", "base_mtime": mtime, **body},
                       headers=H)


def cells(repo):
    from codepilot import textfile

    return [(c.id, c.source) for c in notebook.scan(textfile.read(repo / "a.ipynb")).cells]


def test_saving_a_cell_writes_that_cell_only_and_answers_the_notebook(mine):
    client, sid, repo = mine
    before = (repo / "a.ipynb").read_bytes()
    r = edit(client, sid, repo, action="replace", cell="c1", source="df = load('mine.csv')")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["mtime"] == str((repo / "a.ipynb").stat().st_mtime_ns) and d["cells"][1]["source"] == "df = load('mine.csv')"
    assert d["cells"][1]["outputs"] == [] and d["cells"][1]["count"] is None  # (yours clear outputs too)
    after = (repo / "a.ipynb").read_bytes()
    nb = notebook.scan(before.decode())
    a, b = nb.cells[1].span
    assert after.startswith(before[:a]) and after.endswith(before[b:]) and b"\r\n" in after


def test_a_file_changed_on_disk_asks_first_and_force_saves(mine):
    client, sid, repo = mine
    stale = str((repo / "a.ipynb").stat().st_mtime_ns)
    (repo / "a.ipynb").write_text((repo / "a.ipynb").read_text().replace("# Sales", "# Jupyter's"))
    body = {"path": "a.ipynb", "base_mtime": stale, "action": "replace", "cell": "c2", "source": "mine()"}
    r = client.post(f"/api/sessions/{sid}/notebook/edit", json=body, headers=H)
    assert r.status_code == 409 and "changed on disk" in r.json()["error"]
    assert ("c2", "mine()") not in cells(repo)
    r = client.post(f"/api/sessions/{sid}/notebook/edit", json={**body, "force": True}, headers=H)
    assert r.status_code == 200 and ("c2", "mine()") in cells(repo) and cells(repo)[0][1].startswith("# Jupyter's")


def test_add_delete_with_undo_move_and_clear(mine):
    client, sid, repo = mine
    before = (repo / "a.ipynb").read_bytes()
    d = edit(client, sid, repo, action="insert", cell="c1", cells=[{"cell_type": "markdown", "source": "## Below"}]).json()
    assert [c["type"] for c in d["cells"]][1:3] == ["code", "markdown"] and d["cells"][2]["source"] == "## Below"
    d = edit(client, sid, repo, action="delete", cell=d["cells"][2]["id"]).json()
    assert (repo / "a.ipynb").read_bytes() == before  # (the cell added, then deleted)
    d = edit(client, sid, repo, action="delete", cell="c2").json()
    assert "c2" not in [c for c, _ in cells(repo)] and d["undo"]["action"] == "restore"
    d = edit(client, sid, repo, **d["undo"]).json()
    assert (repo / "a.ipynb").read_bytes() == before  # Undo: byte for byte
    edit(client, sid, repo, action="move", cell="c3", direction="up")
    assert [c for c, _ in cells(repo)] == ["m1", "c1", "c3", "c2", "c4"]
    edit(client, sid, repo, action="clear", cell="c1")
    edit(client, sid, repo, action="clear", cell="")
    from codepilot import textfile
    assert all(c.value.get("outputs", []) == [] for c in notebook.scan(textfile.read(repo / "a.ipynb")).cells)


def test_your_save_keeps_a_waiting_change_to_another_cell_and_outdates_one_to_this_cell(mine, store):
    from codepilot import textfile

    client, sid, repo = mine
    text = textfile.read(repo / "a.ipynb")
    for cid in ("c2", "c3"):
        old, new = notebook.splice(text, {"action": "replace", "cell": cid, "source": f"codepilot_{cid}()"})
        store.add_proposal(sid, "a.ipynb", old, new, "codepilot's")
    d = edit(client, sid, repo, action="replace", cell="c3", source="mine()").json()
    assert d["outdated"] == [2]
    assert [p.status for p in store.list_proposals(sid)] == ["pending", "outdated"]
    assert client.post("/api/proposals/1/apply", headers=H).status_code == 200
    assert ("c2", "codepilot_c2()") in cells(repo) and ("c3", "mine()") in cells(repo)


@pytest.mark.parametrize("body, status, why", [
    ({"action": "replace", "cell": "c9", "source": "x"}, 400, "no cell c9"),
    ({"action": "explode", "cell": "c1"}, 400, "Unknown action"),
    ({"action": "move", "cell": "m1", "direction": "up"}, 400, "already the first"),
    ({"action": "replace", "cell": "c1", "source": "x", "path": "agent/core.py"}, 400, "isn't a notebook"),
    ({"action": "replace", "cell": "c1", "source": "x", "path": "../out.ipynb"}, 404, ""),
])
def test_edits_that_cant_be_made_say_why_and_write_nothing(mine, body, status, why):
    client, sid, repo = mine
    before = (repo / "a.ipynb").read_bytes()
    r = edit(client, sid, repo, **body)
    assert r.status_code == status and why in r.json().get("error", "")
    assert (repo / "a.ipynb").read_bytes() == before
