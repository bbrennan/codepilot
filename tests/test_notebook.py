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


# -- task 4: splice, check, new ----------------------------------------------------------------------------------------


def applied(text, piece):
    old, new = piece
    assert text.count(old) == 1, "the piece is found once"
    return text.replace(old, new, 1)


def untouched_around(before, after, old, new):
    """Every byte outside the piece is as it was: the text before it and after it, compared as text."""
    a = before.index(old)
    assert after[:a] == before[:a]
    assert after[a + len(new):] == before[a + len(old):]


@pytest.mark.parametrize("style", STYLES)
def test_replace_rewrites_only_that_cells_source_and_clears_a_code_cells_outputs(style):
    text = nb_text(SAMPLE, **STYLES[style])
    old, new = notebook.splice(text, {"action": "replace", "cell": "c1", "source": "df = load('other.csv')\nprint(df)"})
    after = applied(text, (old, new))
    untouched_around(text, after, old, new)
    nb = notebook.scan(after)
    c = nb.cells[1]
    assert c.source == "df = load('other.csv')\nprint(df)"
    assert c.value["outputs"] == [] and c.value["execution_count"] is None
    assert c.value["metadata"] == SAMPLE[1]["metadata"] and c.id == "c1"
    assert [x.value for i, x in enumerate(nb.cells) if i != 1] == [x for i, x in enumerate(SAMPLE) if i != 1]
    assert ("\r\n" in new) == ("\r\n" in text) and ("\n" not in new.replace("\r\n", "")) == ("\r\n" in text)
    notebook.check(after)


def test_a_source_is_written_as_it_was_a_list_or_one_string_and_non_ascii_as_itself():
    text = nb_text(SAMPLE)
    _, new = notebook.splice(text, {"action": "replace", "cell": "c2", "source": "plot(é)\nshow()"})
    assert '"source": "plot(é)\\nshow()"' in new  # (it was one string)
    _, new = notebook.splice(text, {"action": "replace", "cell": "m1", "source": "# Ventes\nTotal — €\n"})
    assert '"source": [\n    "# Ventes\\n",\n    "Total — €\\n"\n   ]' in new  # (a list, at the cell's indent)
    assert '"outputs"' not in new  # a Markdown cell has none to clear


def test_replace_of_markdown_keeps_everything_but_its_source():
    text = nb_text(SAMPLE)
    old, new = notebook.splice(text, {"action": "replace", "cell": "1", "source": "# Sales"})
    assert json.loads(new) == {**SAMPLE[0], "source": ["# Sales"]}


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("where", ["top", "c1", "c4"])
def test_insert_cells_at_the_top_after_a_cell_and_at_the_end(style, where):
    text = nb_text(SAMPLE, **STYLES[style])
    edit = {"action": "insert", "after": "" if where == "top" else where,
            "cells": [{"cell_type": "markdown", "source": "## New"}, {"cell_type": "code", "source": "x = 1\ny = 2"}]}
    old, new = notebook.splice(text, edit)
    after = applied(text, (old, new))
    untouched_around(text, after, old, new)
    nb = notebook.scan(after)
    at = {"top": 0, "c1": 2, "c4": 5}[where]
    added = nb.cells[at:at + 2]
    assert [(c.kind, c.source) for c in added] == [("markdown", "## New"), ("code", "x = 1\ny = 2")]
    assert added[1].value["outputs"] == [] and added[1].value["execution_count"] is None
    assert all(len(c.id) == 8 for c in added) and len({c.id for c in nb.cells}) == 7  # format 4.5: new ids
    assert [c.value for c in nb.cells if c not in added] == SAMPLE
    assert ("\r\n" in new) == ("\r\n" in text)
    notebook.check(after)


def test_insert_into_an_empty_notebook_and_one_without_ids():
    text = nb_text([], minor=4)
    old, new = notebook.splice(text, {"action": "insert", "after": "", "cells": [{"cell_type": "code", "source": "a"}]})
    nb = notebook.scan(applied(text, (old, new)))
    assert [c.source for c in nb.cells] == ["a"] and nb.cells[0].id is None  # format 4.4: no ids
    assert "id" not in nb.cells[0].value


@pytest.mark.parametrize("which", ["m1", "c2", "c4"])
@pytest.mark.parametrize("style", ["jupyter", "crlf", "no final newline"])
def test_delete_the_first_a_middle_and_the_last_cell(which, style):
    text = nb_text(SAMPLE, **STYLES[style])
    old, new = notebook.splice(text, {"action": "delete", "cell": which})
    after = applied(text, (old, new))
    nb = notebook.scan(after)
    assert [c.id for c in nb.cells] == [c["id"] for c in SAMPLE if c["id"] != which]
    assert json.loads(after) == {**json.loads(text), "cells": [c for c in SAMPLE if c["id"] != which]}
    if which == "c2":  # in the middle, the rest of the file is as it was around the piece
        untouched_around(text, after, old, new)


def test_delete_the_only_cell():
    text = nb_text([code("x", cid="only")])
    after = applied(text, notebook.splice(text, {"action": "delete", "cell": "only"}))
    assert notebook.scan(after).cells == [] and json.loads(after)["metadata"] == json.loads(text)["metadata"]


def test_a_cell_whose_json_isnt_unique_is_spliced_with_its_neighbour():
    twin = code("same()", count=None)
    text = nb_text([md("# A"), twin, twin, md("# B")], minor=4)  # (no ids: cells 2 and 3 are the same text)
    old, new = notebook.splice(text, {"action": "replace", "cell": "3", "source": "other()"})
    assert text.count(old) == 1
    nb = notebook.scan(applied(text, (old, new)))
    assert [c.source for c in nb.cells] == ["# A", "same()", "other()", "# B"]


def test_cells_by_number_where_there_are_no_ids_and_bad_edits_are_refused():
    text = nb_text(SAMPLE)
    with pytest.raises(NotebookError, match="no cell 9"):
        notebook.splice(text, {"action": "replace", "cell": "9", "source": "x"})
    with pytest.raises(NotebookError, match="cell_type"):
        notebook.splice(text, {"action": "insert", "after": "", "cells": [{"cell_type": "chart", "source": "x"}]})
    with pytest.raises(NotebookError, match="no cells to insert"):
        notebook.splice(text, {"action": "insert", "after": "", "cells": []})
    with pytest.raises(NotebookError, match="action"):
        notebook.splice(text, {"action": "explode", "cell": "1"})


def test_check_names_what_is_wrong_and_where():
    def broken(i, **change):
        cells = json.loads(json.dumps(SAMPLE))
        cells[i].update(change)
        return nb_text(cells)

    notebook.check(nb_text(SAMPLE))
    for text, why in [(broken(1, id="m1"), "Cell 2's id m1 is also cell 1's"),
                      (broken(2, cell_type="chart"), "Cell 3 has no known type"),
                      (nb_text([{k: v for k, v in SAMPLE[1].items() if k != "source"}]), "Cell 1 has no source"),
                      (nb_text([{k: v for k, v in SAMPLE[1].items() if k != "outputs"}]), "Cell 1 is code but has no outputs"),
                      ("{ nope", "It isn't JSON")]:
        with pytest.raises(NotebookError, match=re.escape(why)):
            notebook.check(text)


def test_a_new_notebook_is_what_jupyter_writes():
    text = notebook.new([{"cell_type": "markdown", "source": "# Hi"}, {"cell_type": "code", "source": "1 + 1"}])
    nb = notebook.scan(text)
    doc = json.loads(text)
    assert (doc["nbformat"], doc["nbformat_minor"]) == (4, 5) and text.endswith("}\n")
    assert doc["metadata"]["kernelspec"] == {"display_name": "Python 3", "language": "python", "name": "python3"}
    assert [c.kind for c in nb.cells] == ["markdown", "code"] and all(len(c.id) == 8 for c in nb.cells)
    assert text.startswith('{\n "cells": [\n  {\n   "cell_type": "markdown",')  # indent 1, keys sorted
    notebook.check(text)


def test_a_notebook_on_one_line_stays_on_one_line():
    text = json.dumps(json.loads(nb_text(SAMPLE)), separators=(",", ":"), ensure_ascii=False)
    for edit in ({"action": "replace", "cell": "c2", "source": "x\ny"},
                 {"action": "insert", "after": "c2", "cells": [{"cell_type": "markdown", "source": "z"}]},
                 {"action": "delete", "cell": "c2"}):
        after = applied(text, notebook.splice(text, edit))
        assert "\n" not in after
        notebook.check(after)
    after = applied(text, notebook.splice(text, {"action": "insert", "after": "c2",
                                                 "cells": [{"cell_type": "markdown", "source": "z"}]}))
    assert '{"cell_type":"markdown","id":' in after  # (the file's own separators: no spaces)


def test_no_two_kinds_of_edit_of_one_cell_have_the_same_piece():
    # A waiting change is replaced by a newer one with the same old text (tools.propose_edit): an insert after a cell
    # and an edit or a delete of that cell, or of its neighbour, must not look like versions of one change.
    text = nb_text(SAMPLE)
    for cid in ("m1", "c2", "c4"):
        pieces = {
            "replace": notebook.splice(text, {"action": "replace", "cell": cid, "source": "z"})[0],
            "delete": notebook.splice(text, {"action": "delete", "cell": cid})[0],
            "insert after": notebook.splice(text, {"action": "insert", "after": cid,
                                                   "cells": [{"cell_type": "code", "source": "n"}]})[0],
        }
        nxt = {"m1": "c1", "c2": "c3", "c4": None}[cid]
        if nxt:
            pieces["replace next"] = notebook.splice(text, {"action": "replace", "cell": nxt, "source": "z"})[0]
            pieces["delete next"] = notebook.splice(text, {"action": "delete", "cell": nxt})[0]
        pieces["insert at top"] = notebook.splice(text, {"action": "insert", "after": "",
                                                         "cells": [{"cell_type": "code", "source": "n"}]})[0]
        assert len(set(pieces.values())) == len(pieces), cid


# -- task 5: move, clear, and a deleted cell put back --------------------------------------------------------------------


@pytest.mark.parametrize("style", STYLES)
def test_move_a_cell_up_or_down_swaps_it_with_its_neighbour_and_nothing_else(style):
    text = nb_text(SAMPLE, **STYLES[style])
    for cid, way, order in [("c2", "up", ["m1", "c2", "c1", "c3", "c4"]), ("c2", "down", ["m1", "c1", "c3", "c2", "c4"]),
                            ("m1", "down", ["c1", "m1", "c2", "c3", "c4"]), ("c4", "up", ["m1", "c1", "c2", "c4", "c3"])]:
        old, new = notebook.splice(text, {"action": "move", "cell": cid, "direction": way})
        after = applied(text, (old, new))
        untouched_around(text, after, old, new)
        nb = notebook.scan(after)
        assert [c.id for c in nb.cells] == order
        assert sorted(c.value["id"] for c in nb.cells) == sorted(c["id"] for c in SAMPLE)
        assert {c.id: c.value for c in nb.cells} == {c["id"]: c for c in SAMPLE}  # each cell as it was
    for cid, way in [("m1", "up"), ("c4", "down")]:
        with pytest.raises(NotebookError, match="already the (first|last)"):
            notebook.splice(text, {"action": "move", "cell": cid, "direction": way})


def test_clear_one_cells_outputs_or_all_of_them():
    text = nb_text(SAMPLE)
    old, new = notebook.splice(text, {"action": "clear", "cell": "c1"})
    after = applied(text, (old, new))
    untouched_around(text, after, old, new)
    nb = notebook.scan(after)
    assert nb.cells[1].value["outputs"] == [] and nb.cells[1].value["execution_count"] is None
    assert nb.cells[1].source == SAMPLE[1]["source"][0] + SAMPLE[1]["source"][1]  # (the source stays)
    assert nb.cells[2].value["outputs"] == SAMPLE[2]["outputs"]
    old, new = notebook.splice(text, {"action": "clear", "cell": ""})  # all of them
    nb = notebook.scan(applied(text, (old, new)))
    assert all(c.value.get("outputs", []) == [] and c.value.get("execution_count") is None for c in nb.cells)
    assert [c.source for c in nb.cells] == [notebook.joined(c["source"]) for c in SAMPLE]
    with pytest.raises(NotebookError, match="no outputs"):
        notebook.splice(nb_text([md("# x")]), {"action": "clear", "cell": ""})


@pytest.mark.parametrize("which", ["m1", "c2", "c4"])
@pytest.mark.parametrize("style", ["jupyter", "crlf", "no final newline", "indent 2"])
def test_a_deleted_cell_is_put_back_byte_for_byte(which, style):
    text = nb_text(SAMPLE, **STYLES[style])
    nb = notebook.scan(text)
    c = notebook.cell_at(nb, which)
    raw, before = text[c.span[0]:c.span[1]], ("" if c.index == 0 else nb.cells[c.index - 1].id)
    gone = applied(text, notebook.splice(text, {"action": "delete", "cell": which}))
    back = applied(gone, notebook.splice(gone, {"action": "restore", "after": before, "raw": raw}))
    assert back == text


def test_the_only_cell_deleted_and_put_back_is_the_file_it_was():
    text = nb_text([code("x", count=1, cid="only")])
    raw = text[notebook.scan(text).cells[0].span[0]:notebook.scan(text).cells[0].span[1]]
    gone = applied(text, notebook.splice(text, {"action": "delete", "cell": "only"}))
    assert applied(gone, notebook.splice(gone, {"action": "restore", "after": "", "raw": raw})) == text
