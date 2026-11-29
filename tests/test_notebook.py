"""The notebook format (notebook.py): read by spans, shown, and never rewritten. Every notebook is made here."""

import base64
import json
import re

import pytest
from nbmake import PNG, SAMPLE, code, md, nb_text

from codepilot import notebook
from codepilot.notebook import NotebookError

STYLES = {
    "jupyter": {},
    "indent 2": {"indent": 2},
    "crlf": {"crlf": True},
    "no final newline": {"final_newline": False},
    "keys unsorted": {"sort_keys": False},
}


@pytest.mark.parametrize("style", STYLES)
def test_scan_finds_each_cell_and_its_values_in_the_text(style):
    text = nb_text(SAMPLE, **STYLES[style])
    nb = notebook.scan(text)
    assert [c.kind for c in nb.cells] == ["markdown", "code", "code", "code", "code"]
    assert [c.id for c in nb.cells] == ["m1", "c1", "c2", "c3", "c4"]
    for c, raw in zip(nb.cells, SAMPLE, strict=True):
        a, b = c.span
        assert json.loads(text[a:b]) == raw  # the span is exactly the cell's object
        for key in ("source", "outputs", "execution_count"):
            if key in raw:
                a, b = c.keys[key]
                assert json.loads(text[a:b]) == raw[key]
    assert nb.cells[0].source == "# Sales\nTotals by région — £\n"  # a list of lines, joined
    assert nb.cells[2].source == "plot(df)"  # one string
    assert (nb.kernel, nb.language, nb.nbformat, nb.nbformat_minor) == ("Python 3", "python", 4, 5)


def test_a_notebook_with_a_byte_order_mark_and_no_cells():
    nb = notebook.scan("﻿" + nb_text([]))
    assert nb.cells == []


@pytest.mark.parametrize("text, why", [
    ("{\n \"cells\": [\n", "It isn't JSON (line 3"),
    ("", "It isn't JSON (line 1"),
    ("[1, 2]", "not a notebook: a notebook is one object"),
    ('{"cells": 3, "nbformat": 4}', "not a notebook: it has no list of cells"),
    ('{"nbformat": 4}', "not a notebook: it has no list of cells"),
    ('{"cells": [], "nbformat": 3, "nbformat_minor": 0}', "an old notebook format (3)"),
    ('{"worksheets": [], "nbformat": 3}', "not a notebook: it has no list of cells"),
    ('{"cells": [1], "nbformat": 4}', "Cell 1 isn't a cell"),
    ("<<<<<<< HEAD\n{}\n=======\n{}\n>>>>>>> other\n", "merge conflict markers"),
])
def test_files_that_arent_notebooks_say_why(text, why):
    with pytest.raises(NotebookError, match=re.escape(why)):
        notebook.scan(text)


def test_is_notebook_by_name():
    assert notebook.is_notebook("a/b.ipynb") and notebook.is_notebook("B.IPYNB")
    assert not notebook.is_notebook("a.py") and not notebook.is_notebook("ipynb")


def test_view_shows_each_kind_of_output():
    v = notebook.view(notebook.scan(nb_text(SAMPLE)))
    assert (v["kernel"], v["language"], v["nbformat"]) == ("Python 3", "python", "4.5")
    m, c1, c2, c3, c4 = v["cells"]
    assert m == {"n": 1, "id": "m1", "type": "markdown", "source": "# Sales\nTotals by région — £\n"}
    assert (c1["n"], c1["count"], c1["source"]) == (2, 7, "df = load('sales.csv')\ndf.describe()")
    stream, table = c1["outputs"]
    assert stream["kind"] == "text" and stream["text"] == "loaded 12 rows\n" and stream["stream"] == "stdout"
    assert table["kind"] == "html" and table["text"] == "<table><tr><td>1</td></tr></table>"
    assert c2["outputs"] == [{"kind": "image", "mime": "image/png", "size": 48, "n": 0}]  # never the bytes
    err = c3["outputs"][0]
    assert (err["kind"], err["ename"], err["evalue"], err["text"]) == ("error", "KeyError", "'region'",
                                                                      "KeyError Traceback\nline 1")  # no colour codes
    widget = c4["outputs"][0]
    assert widget["kind"] == "other" and widget["mime"] == "application/vnd.jupyter.widget-view+json"
    assert widget["text"] == "IntSlider(value=3)" and c4["count"] is None
    assert PNG not in json.dumps(v)


def test_view_cuts_a_long_output_and_says_so():
    long = "x" * (notebook.MAX_OUTPUT_CHARS + 10)
    v = notebook.view(notebook.scan(nb_text([code("p", outputs=[{"output_type": "stream", "name": "stdout",
                                                                 "text": long}])])))
    out = v["cells"][0]["outputs"][0]
    assert len(out["text"]) == notebook.MAX_OUTPUT_CHARS and out["cut"] and out["chars"] == len(long)


def test_markdown_only_and_svg_and_attachments():
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    cells = [
        code("a", outputs=[{"output_type": "display_data", "metadata": {},
                            "data": {"text/markdown": "**b**", "text/plain": "b"}}]),
        code("s", outputs=[{"output_type": "display_data", "metadata": {}, "data": {"image/svg+xml": [svg]}}]),
        md("![p](attachment:p.png)", attachments={"p.png": {"image/png": PNG}}),
    ]
    nb = notebook.scan(nb_text(cells, minor=4))
    v = notebook.view(nb)
    assert v["cells"][0]["outputs"][0] == {"kind": "other", "mime": "text/markdown", "text": "b", "cut": False,
                                           "chars": 1}
    assert v["cells"][1]["outputs"][0]["mime"] == "image/svg+xml"
    assert v["cells"][2]["attachments"] == ["p.png"]
    assert notebook.image(nb, 2, 0) == ("image/svg+xml", svg.encode())
    assert notebook.image(nb, 3, attachment="p.png")[1].startswith(b"\x89PNG")
    with pytest.raises(NotebookError):
        notebook.image(nb, 1, 0)  # Markdown text, not an image
    with pytest.raises(NotebookError):
        notebook.image(nb, 9, 0)


def test_an_image_saved_in_lines_has_its_size_and_its_bytes():
    raw = bytes(range(256)) * 40
    b64 = base64.b64encode(raw).decode()
    in_lines = [b64[i:i + 76] + "\n" for i in range(0, len(b64), 76)]
    nb = notebook.scan(nb_text([code("p", outputs=[{"output_type": "display_data", "metadata": {},
                                                    "data": {"image/jpeg": in_lines}}])]))
    assert notebook.view(nb)["cells"][0]["outputs"][0]["size"] == len(raw)
    assert notebook.image(nb, 1, 0) == ("image/jpeg", raw)


def test_cells_are_found_by_number_or_id():
    nb = notebook.scan(nb_text(SAMPLE))
    assert notebook.cell_at(nb, "c3").number == 4 and notebook.cell_at(nb, 2).id == "c1"
    with pytest.raises(NotebookError, match="no cell 6"):
        notebook.cell_at(nb, 6)


# -- what codepilot reads (task 1.4; the tool comes in task 2) ---------------------------------------------------------


def test_the_reading_is_each_cell_with_its_outputs_in_short():
    text = notebook.reading(notebook.scan(nb_text(SAMPLE)))
    assert text.startswith("Notebook: 5 cells, kernel Python 3 (python), format 4.5\n")
    assert "[1] markdown · id m1\n   1  # Sales\n   2  Totals by région — £\n\n" in text  # (no empty last line)
    assert "[2] code · id c1 · ran as [7]\n   1  df = load('sales.csv')\n   2  df.describe()\n" in text
    assert "→ stdout:\n   loaded 12 rows" in text
    assert "→ text/html as text:\n      a  b\n   0  1  2" in text  # a table read as its plain text
    assert "→ image/png, 48 bytes (outputs='full' to look at it)" in text
    assert "→ error KeyError: 'region'\n   KeyError Traceback\n   line 1" in text and "\x1b" not in text
    assert "[5] code · id c4 · not run" in text and "→ application/vnd.jupyter.widget-view+json as text:" in text
    assert PNG not in text


def test_cells_are_asked_for_by_number_range_or_id():
    nb = notebook.scan(nb_text(SAMPLE))
    heads = lambda t: [ln for ln in t.split("\n") if ln.startswith("[")]  # noqa: E731
    assert heads(notebook.reading(nb, "2")) == ["[2] code · id c1 · ran as [7]"]
    assert [h[:3] for h in heads(notebook.reading(nb, "2-4"))] == ["[2]", "[3]", "[4]"]
    assert [h[:3] for h in heads(notebook.reading(nb, "4-"))] == ["[4]", "[5]"]
    assert heads(notebook.reading(nb, "c3")) == ["[4] code · id c3 · ran as [9]"]
    assert "cell 4 below" in notebook.reading(nb, "c3") and "cells 2–4 below" in notebook.reading(nb, "2-4")
    for bad in ("9", "6-8", "nope", "3-1"):
        with pytest.raises(NotebookError, match="(no cell|no cells)"):
            notebook.reading(nb, bad)


def test_long_outputs_are_cut_in_short_and_whole_in_full():
    long = code("p", count=1, outputs=[{"output_type": "stream", "name": "stdout", "text": [f"{i}\n" for i in range(50)]},
                                       {"output_type": "error", "ename": "E", "evalue": "v", "traceback": list("abcdef")}])
    nb = notebook.scan(nb_text([long]))
    short, full = notebook.reading(nb), notebook.reading(nb, outputs="full")
    assert "→ stdout (50 lines, first 5):\n   0\n   1\n   2\n   3\n   4\n→ error" in short
    assert "→ error E: v  (last 3 of 6 frames)\n   d\n   e\n   f" in short
    assert "   49" in full and "→ error E: v\n   a\n" in full


def test_what_doesnt_fit_is_listed_one_line_each():
    cells = [code([f"step_{i} = compute({i})\n", "x" * 300], count=i, cid=f"s{i}") for i in range(1, 41)]
    text = notebook.reading(notebook.scan(nb_text(cells)), limit=3000)
    assert len(text) < 3000 + 41 * 120
    shown = [ln for ln in text.split("\n") if ln.startswith("[") and "·" in ln and "ran as" in ln]
    listed = text.split("Not shown (")[1]
    assert listed.startswith(f"{40 - len(shown)} cells; ask for them with cells, e.g. '{len(shown) + 1}-40'):")
    assert f"[{len(shown) + 1}] code · id s{len(shown) + 1}: step_{len(shown) + 1} = compute({len(shown) + 1})" in listed
    assert "[40] code · id s40: step_40 = compute(40)" in listed


# -- task 3: diffs by cell -------------------------------------------------------------------------------------------


def text_of(cells, **style):
    return nb_text(cells, **style)


def lines_of(d):
    return d.rstrip("\n").split("\n")


BASE = [md("# Title", cid="m1"), code(["a = 1\n", "b = 2\n", "c = 3"], count=1, cid="c1", outputs=[
    {"output_type": "stream", "name": "stdout", "text": "x\n"}, {"output_type": "stream", "name": "stdout", "text": "y\n"},
    {"output_type": "stream", "name": "stdout", "text": "z\n"}]), code("print(b)", count=2, cid="c2"), md("End", cid="m2")]


def changed(cells, i, **kv):
    out = json.loads(json.dumps(cells))
    out[i].update(kv)
    return out


def test_a_changed_cell_is_one_hunk_under_its_number_and_type_and_outputs_are_one_line():
    after = changed(BASE, 1, source=["a = 1\n", "b = 20\n", "c = 3"], outputs=[], execution_count=None)
    d = notebook.diff("n.ipynb", text_of(BASE), text_of(after))
    assert lines_of(d) == ["--- a/n.ipynb", "+++ b/n.ipynb", "@@ -1,3 +1,3 @@ cell 2 · code", " a = 1", "-b = 2",
                           "+b = 20", " c = 3", "\\ outputs: 3, cleared"]


def test_outputs_and_run_numbers_never_show_their_content():
    after = changed(BASE, 1, outputs=[{"output_type": "stream", "name": "stdout", "text": "new\n"}], execution_count=5)
    d = notebook.diff("n.ipynb", text_of(BASE), text_of(after))
    assert lines_of(d)[2:] == ["@@ -0,0 +0,0 @@ cell 2 · code", "\\ outputs changed, run [1] → [5]"]
    assert "new" not in d and '"output_type"' not in d


@pytest.mark.parametrize("ids", [True, False])
def test_added_deleted_and_moved_cells_are_shown_as_that(ids):
    def strip(cells):
        out = json.loads(json.dumps(cells))
        for c in out:
            c.pop("id", None)
        return out

    base = BASE if ids else strip(BASE)
    added = base[:2] + [md(["New\n", "words"], cid="n1" if ids else None)] + base[2:]
    d = notebook.diff("n.ipynb", text_of(base, minor=5 if ids else 4), text_of(added, minor=5 if ids else 4))
    assert lines_of(d)[2:] == ["@@ -0,0 +1,2 @@ cell 3 · markdown · added", "+New", "+words"]
    gone = base[:1] + base[2:]
    d = notebook.diff("n.ipynb", text_of(base), text_of(gone))
    assert lines_of(d)[2:] == ["@@ -1,3 +0,0 @@ cell 2 · code · deleted", "-a = 1", "-b = 2", "-c = 3"]
    moved = [base[0], base[2], base[1], base[3]]
    d = notebook.diff("n.ipynb", text_of(base), text_of(moved))
    assert lines_of(d)[2:] in (["@@ -0,0 +0,0 @@ cell 2 · code · moved from 3"],
                               ["@@ -0,0 +0,0 @@ cell 3 · code · moved from 2"])


def test_nothing_changed_is_no_diff_and_formatting_alone_is_said_once():
    assert notebook.diff("n.ipynb", text_of(BASE), text_of(BASE)) == ""
    d = notebook.diff("n.ipynb", text_of(BASE), text_of(BASE, indent=2))
    assert lines_of(d)[2:] == ["@@ -0,0 +0,0 @@ notebook", "\\ only the file's formatting changed"]


def test_a_new_notebook_and_a_deleted_one_are_all_added_or_all_deleted():
    d = notebook.diff("n.ipynb", "", text_of(BASE[:2]))
    assert lines_of(d)[2:5] == ["@@ -0,0 +1,1 @@ cell 1 · markdown · added", "+# Title",
                                "@@ -0,0 +1,3 @@ cell 2 · code · added"]
    d = notebook.diff("n.ipynb", text_of(BASE[:1]), "")
    assert lines_of(d)[2:] == ["@@ -1,1 +0,0 @@ cell 1 · markdown · deleted", "-# Title"]


def test_the_notebooks_own_metadata_is_one_line():
    after = text_of(BASE).replace('"name": "python3"', '"name": "python3.12"')
    d = notebook.diff("n.ipynb", text_of(BASE), after)
    assert lines_of(d)[2:] == ["@@ -0,0 +0,0 @@ notebook", "\\ metadata changed"]


def test_fragments_a_proposal_keeps_are_diffed_by_cell_too():
    text = text_of(BASE)
    nb = notebook.scan(text)
    a, b = nb.cells[1].span
    old = text[a:b]
    new = old.replace('"b = 2\\n"', '"b = 20\\n"')
    d = notebook.diff("n.ipynb", old, new)
    assert lines_of(d)[2:5] == ["@@ -1,3 +1,3 @@ cell c1 · code", " a = 1", "-b = 2"]
    two = old + ",\n" + json.dumps(md("Inserted", cid="z9"))
    d = notebook.diff("n.ipynb", old, two)
    assert lines_of(d)[2:] == ["@@ -0,0 +1,1 @@ cell z9 · markdown · added", "+Inserted"]


def test_what_isnt_a_notebook_or_a_cell_is_diffed_as_text():
    d = notebook.diff("n.ipynb", '{"cells": [', '{"cells": [1')
    assert d == "--- a/n.ipynb\n+++ b/n.ipynb\n@@ -1 +1 @@\n-{\"cells\": [\n+{\"cells\": [1\n"
