"""You change cells (spec notebooks, task 5): edit one cell in the code editor, save it, and add, delete (with Undo),
move and clear cells, under the same rules as codepilot's changes. Every notebook is made here (tests/nbmake.py)."""

import re

from test_notebook_ui import cell, many, open_nb, sample, write
from uihelpers import editor_text, open_app, wait_editor

from codepilot import notebook, textfile

SAVED = re.compile(r"^Saved")  # (has_text is a substring: "Unsaved changes" would match "Saved")


def cells_on_disk(server):
    return [(c.id, c.source) for c in notebook.scan(textfile.read(server.repo / "sales.ipynb")).cells]


def start_edit(page, n):
    cell(page, n).hover()
    cell(page, n).locator("[data-nb-edit]").click()
    wait_editor(page)


def test_edit_a_cell_save_it_and_leave(page, server, session):
    write(server, sample())
    before = (server.repo / "sales.ipynb").read_text()
    open_app(page)
    open_nb(page)
    asked = []
    page.on("request", lambda r: asked.append(r.url.split("/api/")[-1]) if r.method == "POST" else None)
    start_edit(page, 2)
    assert page.locator("#nbCells .nb-cell[data-cell='2'] #codeEdit, #nbCells .nb-cell[data-cell='2'] .nb-edit").count()
    assert editor_text(page) == "import pandas as pd\ndf = pd.read_csv('sales.csv')"
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type("\nprint(df)")
    assert "Unsaved" in cell(page, 2).locator(".nb-edit-state").inner_text()
    page.keyboard.press("ControlOrMeta+s")
    cell(page, 2).locator(".nb-edit-state", has_text=SAVED).wait_for()
    assert [u for u in asked if u.endswith("notebook/edit")] == [u for u in asked if "/fs" in u or "edit" in u]
    assert len([u for u in asked if u.endswith("notebook/edit")]) == 1  # one save, and no other handler's
    after = (server.repo / "sales.ipynb").read_text()
    nb = notebook.scan(before)
    a, b = nb.cells[1].span
    assert after.startswith(before[:a]) and after.endswith(before[b:])  # every other byte as it was
    assert ("c1", "import pandas as pd\ndf = pd.read_csv('sales.csv')\nprint(df)") in cells_on_disk(server)
    assert cell(page, 2).locator(".nb-count").inner_text() == "[ ]"  # its outputs went, as codepilot's would
    page.keyboard.press("Escape")
    cell(page, 2).locator(".nb-src", has_text="print(df)").wait_for()
    assert page.locator("#nbCells .cm-editor").count() == 0
    assert page.evaluate("document.activeElement.dataset.cell") == "2"  # back on the cell


def test_enter_on_a_cell_edits_it_and_done_asks_before_throwing_away(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    cell(page, 3).focus()
    page.keyboard.press("Enter")
    wait_editor(page)
    page.keyboard.type("x = 1\n")
    cell(page, 3).locator("[data-nb-done]").click()
    page.locator("#dialog").wait_for()
    page.click("#dialogCancel")
    assert page.locator("#nbCells .cm-editor").count() == 1  # kept
    page.keyboard.press("Escape")
    page.locator("#dialog").wait_for()
    page.click("#dialogOk")  # Discard
    page.wait_for_function("() => !document.querySelector('#nbCells .cm-editor')")
    assert ("c2", "df.groupby('region').sum()") in cells_on_disk(server)


def test_one_cell_is_edited_at_a_time(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    start_edit(page, 2)
    start_edit(page, 4)  # (nothing typed: no question)
    assert page.locator("#nbCells .cm-editor").count() == 1
    assert cell(page, 4).locator(".cm-editor").count() == 1


def test_cmd_l_while_editing_references_the_cell(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    start_edit(page, 4)
    page.keyboard.press("ControlOrMeta+l")
    assert page.input_value("#input") == "@sales.ipynb:4 "


def test_add_delete_with_undo_move_and_clear(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    before = (server.repo / "sales.ipynb").read_bytes()

    def menu(n, label):
        cell(page, n).hover()
        cell(page, n).locator("[data-nb-menu]").click()
        page.locator("#ctxMenu .mi span", has_text=label).click()

    menu(2, "Add Markdown below")
    cell(page, 3).locator(".cm-editor").wait_for()  # (a new cell opens to be written)
    assert [k for _, k in [(c.id, c.kind) for c in notebook.scan((server.repo / "sales.ipynb").read_text()).cells]][2] \
        == "markdown"
    page.keyboard.press("Escape")
    menu(3, "Delete")
    page.locator(".toast", has_text="Deleted cell 3").wait_for()
    assert (server.repo / "sales.ipynb").read_bytes() == before
    menu(2, "Delete")
    page.locator(".toast", has_text="Deleted cell 2").locator(".toast-act", has_text="Undo").click()
    cell(page, 2).locator(".nb-src", has_text="import pandas").wait_for()
    assert (server.repo / "sales.ipynb").read_bytes() == before  # Undo: byte for byte
    menu(4, "Move up")
    cell(page, 3).locator(".nb-src", has_text="df.plot()").wait_for()
    assert [c for c, _ in cells_on_disk(server)] == ["m1", "c1", "c3", "c2", "c4", "c5"]
    menu(3, "Move down")
    cell(page, 4).locator(".nb-src", has_text="df.plot()").wait_for()
    menu(2, "Clear outputs")
    page.wait_for_function("() => !document.querySelector('#nbCells .nb-cell[data-cell=\"2\"] .nb-out')")
    page.click("#nbClearAll")
    page.wait_for_function("() => !document.querySelector('#nbCells .nb-out')")
    assert all(not c.value.get("outputs") for c in notebook.scan((server.repo / "sales.ipynb").read_text()).cells)


def test_saving_a_cell_after_the_file_changed_on_disk_asks_first(page, server, session):
    page.expected_errors = ["409 (Conflict)"]  # (the save that asks first)
    write(server, sample())
    open_app(page)
    open_nb(page)
    start_edit(page, 3)
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type(".head()")
    cells = sample()
    cells[0]["source"] = "# Changed by Jupyter"
    write(server, cells)
    cell(page, 3).locator(".nb-edit-state", has_text="changed on disk").wait_for()  # (the disk check: no redraw)
    assert page.locator("#nbCells .cm-editor").count() == 1 and "head()" in editor_text(page)
    page.keyboard.press("ControlOrMeta+s")
    page.locator("#dialog", has_text="changed on disk").wait_for()
    page.click("#dialogOk")
    cell(page, 3).locator(".nb-edit-state", has_text=SAVED).wait_for()
    assert ("c2", "df.groupby('region').sum().head()") in cells_on_disk(server)
    assert cells_on_disk(server)[0][1] == "# Changed by Jupyter"  # theirs kept, yours added: only your cell changed


def test_an_unsaved_cell_survives_a_tab_switch_and_a_reload(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    start_edit(page, 3)
    page.keyboard.press("ControlOrMeta+End")
    page.keyboard.type("  # draft")
    page.evaluate("openFile('agent/core.py')")
    page.locator("#editor code", has_text="a - b").wait_for()
    assert page.locator("#editorTabs [data-tab='file:sales.ipynb'].dirty").count() == 1
    page.locator("#editorTabs [data-tab='file:sales.ipynb']").click()
    wait_editor(page)
    assert editor_text(page).endswith("# draft")
    page.evaluate("saveTabs()")
    page.reload()
    page.locator("#nbCells .nb-cell").first.wait_for()
    wait_editor(page)
    assert editor_text(page).endswith("# draft") and cell(page, 3).locator(".cm-editor").count() == 1
    assert ("c2", "df.groupby('region').sum()") in cells_on_disk(server)  # nothing saved meanwhile


def test_your_save_keeps_codepilots_change_to_another_cell_and_outdates_one_to_this_cell(page, server, session):
    write(server, sample())
    text = textfile.read(server.repo / "sales.ipynb")
    for cid in ("c1", "c2"):
        old, new = notebook.splice(text, {"action": "replace", "cell": cid, "source": f"codepilot_{cid}()"})
        server.store.add_proposal(session.id, "sales.ipynb", old, new, "codepilot's")
    open_app(page)
    open_nb(page)
    start_edit(page, 3)
    page.keyboard.type("# mine\n")
    page.keyboard.press("ControlOrMeta+s")
    page.locator(".toast", has_text="out of date").wait_for()
    statuses = page.evaluate("[...state.proposals.values()].map((p) => [p.id, p.status])")
    assert sorted(statuses) == [[1, "pending"], [2, "outdated"]]


def test_a_long_notebook_keeps_its_place_through_a_save(page, server, session):
    write(server, many())
    open_app(page)
    open_nb(page)
    page.evaluate("""() => document.querySelector('#nbCells .nb-cell[data-cell="15"]').scrollIntoView()""")
    start_edit(page, 15)
    top = page.evaluate("document.querySelector('#nbCells .nb-cell[data-cell=\"15\"]').getBoundingClientRect().top")
    page.keyboard.type("# edited\n")
    page.keyboard.press("ControlOrMeta+s")
    cell(page, 15).locator(".nb-edit-state", has_text=SAVED).wait_for()
    now = page.evaluate("document.querySelector('#nbCells .nb-cell[data-cell=\"15\"]').getBoundingClientRect().top")
    assert abs(now - top) < 2


def test_a_disk_check_that_read_the_file_before_your_save_doesnt_say_it_changed(page, server, session):
    # The disk check asks for the file's mtime, your save lands, then its answer arrives with the older mtime: held back
    # here with page.route, so the order is certain.
    write(server, sample())
    open_app(page)
    open_nb(page)
    start_edit(page, 3)
    page.keyboard.type("# mine\n")
    held = []  # (the answer is fetched at once, with the mtime before your save, and delivered after it)
    page.route("**/stat", lambda route: held.append((route, route.fetch())))
    with page.expect_request("**/stat"):
        page.evaluate("() => { checkDisk(); }")  # (not awaited: its answer is held back)
    while not held:  # the handler runs as Playwright next takes events: its answer is fetched before the save
        page.evaluate("1")
    before = str((server.repo / "sales.ipynb").stat().st_mtime_ns)
    assert held[0][1].json()["files"]["sales.ipynb"] == before
    page.keyboard.press("ControlOrMeta+s")
    cell(page, 3).locator(".nb-edit-state", has_text=SAVED).wait_for()
    route, answer = held[0]
    route.fulfill(response=answer)  # (the answer from before the save, delivered after it)
    page.unroute("**/stat")
    page.wait_for_function("() => !disk.busy")
    assert "changed on disk" not in cell(page, 3).locator(".nb-edit-state").inner_text()
