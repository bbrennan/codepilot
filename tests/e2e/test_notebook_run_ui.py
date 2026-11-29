"""Run the whole notebook (spec notebooks, task 6): Run all types your Jupyter's command into a terminal you can watch,
and the notebook shows what the run wrote. A fake `jupyter` on the test's PATH stands in: it runs nothing, and writes
each code cell a run number and an output (an error where the cell divides by zero), as nbconvert does."""

import json
import os
import sys

import pytest
from test_notebook_edit_ui import start_edit
from test_notebook_ui import cell, open_nb, sample, write
from uihelpers import open_app

FAKE = """#!{python}
import json, sys
open({log!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")
path = sys.argv[-1]
nb = json.load(open(path))
n = 0
for c in nb["cells"]:
    if c["cell_type"] != "code":
        continue
    n += 1
    c["execution_count"] = n
    src = "".join(c["source"]) if isinstance(c["source"], list) else c["source"]
    c["outputs"] = ([{{"output_type": "error", "ename": "ZeroDivisionError", "evalue": "division by zero",
                      "traceback": ["ZeroDivisionError: division by zero"]}}] if "1 / 0" in src else
                    [{{"output_type": "stream", "name": "stdout", "text": "ran %d\\n" % n}}])
json.dump(nb, open(path, "w"), indent=1)
"""


@pytest.fixture
def jupyter(tmp_path, monkeypatch):
    """A fake `jupyter` first on the PATH codepilot and its terminals see. Returns the file its arguments go to."""
    bin_dir, log = tmp_path / "fakebin", tmp_path / "jupyter-args.log"
    bin_dir.mkdir()
    (bin_dir / "jupyter").write_text(FAKE.format(python=sys.executable, log=str(log)))
    (bin_dir / "jupyter").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin")
    return log


def failing():
    cells = sample()
    cells[4]["source"] = "1 / 0"  # (cell 5)
    for c in cells:
        if c["cell_type"] == "code":
            c["outputs"], c["execution_count"] = [], None
    return cells


def summary(page):
    return page.locator(".toast", has_text="cells ran").inner_text()


def test_run_all_types_the_command_into_a_terminal_and_shows_what_ran(page, server, session, jupyter):
    write(server, failing(), name="my sales.ipynb")  # (a space: the path is quoted for the shell)
    open_app(page)
    open_nb(page, "my sales.ipynb")
    page.click("#nbRunAll")
    page.locator(".toast", has_text="cells ran").wait_for(timeout=20_000)  # (the disk check sees what it wrote)
    assert summary(page).startswith("5 cells ran, 1 failed")
    assert json.loads(jupyter.read_text().strip()) == ["nbconvert", "--to", "notebook", "--execute", "--inplace",
                                                       "--allow-errors", "my sales.ipynb"]
    assert page.evaluate("terms.list.map((t) => t.name)") == ["Run my sales.ipynb"]
    assert cell(page, 2).locator(".nb-count").inner_text() == "[1]"
    assert cell(page, 5).locator(".nb-error").inner_text().startswith("ZeroDivisionError")
    shown = page.evaluate("""() => { const s = document.querySelector('#edScroll').getBoundingClientRect();
      const c = document.querySelector('#nbCells .nb-cell[data-cell="5"]').getBoundingClientRect();
      return c.top >= s.top - 1 && c.top < s.bottom; }""")
    assert shown  # the first failed cell in view


def test_without_the_program_run_all_says_what_to_install(page, server, session, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/usr/bin{os.pathsep}/bin")  # (no jupyter on it)
    write(server, failing())
    open_app(page)
    open_nb(page)
    page.click("#nbRunAll")
    said = page.locator("#dialog")
    said.wait_for()
    assert "jupyter" in said.inner_text() and "pip install nbconvert ipykernel" in said.inner_text()
    assert "CODEPILOT_NOTEBOOK_RUN_CMD" in said.inner_text()
    page.click("#dialogOk")
    assert page.evaluate("terms.list.length") == 0


def test_unsaved_cell_edits_are_saved_first_or_nothing_runs(page, server, session, jupyter):
    write(server, failing())
    open_app(page)
    open_nb(page)
    start_edit(page, 3)
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(".head()")
    page.click("#nbRunAll")
    page.locator("#dialog", has_text="Save your changes to cell 3").wait_for()
    page.click("#dialogCancel")
    assert page.evaluate("terms.list.length") == 0 and not jupyter.exists()
    page.click("#nbRunAll")
    page.locator("#dialog", has_text="Save your changes to cell 3").wait_for()
    page.click("#dialogOk")
    page.locator(".toast", has_text="cells ran").wait_for(timeout=20_000)
    ran = json.loads((server.repo / "sales.ipynb").read_text())["cells"][2]
    assert "".join(ran["source"]) == "df.groupby('region').sum().head()" and ran["execution_count"] == 2


def test_an_error_offers_ask_codepilot(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    cell(page, 5).locator("[data-nb-ask]").click()
    assert page.input_value("#input") == "@sales.ipynb:5 fails with KeyError: 'regio'. Why, and how do I fix it?"
    assert page.evaluate("document.activeElement.id") == "input"
