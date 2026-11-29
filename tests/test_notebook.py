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
