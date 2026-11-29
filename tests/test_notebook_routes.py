"""The notebook tab's endpoints (notebook_routes.py through server.py): the notebook, one image at a time."""

import base64
import json

import pytest
from fakes import FakeLLM
from starlette.testclient import TestClient
from test_notebook import PNG, code, md, nb_text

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
