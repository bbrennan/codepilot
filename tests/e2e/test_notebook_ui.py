"""A notebook opens as a notebook (spec notebooks, task 1): cells, outputs, the JSON view, the place, the keyboard.
Every notebook is made here with invented data (tests/nbmake.py)."""

import json

import pytest
from nbmake import code, md, nb_text, png
from test_keyboard_access_ui import audit
from uihelpers import open_app

CHART = png(60, 40)
TABLE = ('<style scoped>.dataframe td { color: red }</style><table class="dataframe"><thead><tr><th>region</th>'
         '<th>total</th></tr></thead><tbody><tr><td>North</td><td>12</td></tr></tbody></table>')


def sample():
    return [
        md(["# Sales by region\n", "Some *notes* and a [link](https://example.invalid/doc).\n"], cid="m1"),
        code(["import pandas as pd\n", "df = pd.read_csv('sales.csv')"], count=1, cid="c1", outputs=[
            {"output_type": "stream", "name": "stdout", "text": ["loaded 12 rows\n"]}]),
        code("df.groupby('region').sum()", count=2, cid="c2", outputs=[
            {"output_type": "execute_result", "execution_count": 2, "metadata": {},
             "data": {"text/html": [TABLE], "text/plain": ["  region  total\n", "0  North     12"]}}]),
        code("df.plot()", count=3, cid="c3", outputs=[
            {"output_type": "display_data", "metadata": {}, "data": {"image/png": CHART, "text/plain": ["<Figure>"]}}]),
        code("df['regio']", count=4, cid="c4", outputs=[
            {"output_type": "error", "ename": "KeyError", "evalue": "'regio'",
             "traceback": ["\x1b[0;31m---------\x1b[0m", "\x1b[0;31mKeyError\x1b[0m: 'regio'"]}]),
        code("slider", count=None, cid="c5", outputs=[
            {"output_type": "display_data", "metadata": {},
             "data": {"application/vnd.jupyter.widget-view+json": {"model_id": "m"},
                      "text/plain": ["IntSlider(value=3)"]}}]),
    ]


def write(server, cells, name="sales.ipynb", **style):
    (server.repo / name).write_text(nb_text(cells, **style))


def open_nb(page, name="sales.ipynb"):
    page.evaluate("(p) => openFile(p)", name)
    page.locator("#nbCells .nb-cell").first.wait_for()


def cell(page, n):
    return page.locator(f"#nbCells .nb-cell[data-cell='{n}']")


def test_a_notebook_opens_as_its_cells_with_their_outputs(page, server, session):
    write(server, sample())
    open_app(page)
    page.click("#tree [data-file='sales.ipynb']")
    page.locator("#nbCells .nb-cell").first.wait_for()
    assert page.locator("#nbCells .nb-cell").count() == 6
    assert page.locator("#editor .ed-count").inner_text() == "6 cells · Python 3"
    assert page.locator("#editor [data-view-mode='notebook']").get_attribute("class") == "on"
    # Markdown drawn, its link opening elsewhere; each cell numbered; code highlighted; run numbers
    assert cell(page, 1).locator("h1").inner_text() == "Sales by region"
    assert cell(page, 1).locator("em").inner_text() == "notes"
    assert cell(page, 1).locator("a").get_attribute("target") == "_blank"
    assert [cell(page, n).locator(".nb-n").inner_text() for n in range(1, 7)] == ["1", "2", "3", "4", "5", "6"]
    assert cell(page, 2).locator(".nb-src .hljs-keyword").first.inner_text() == "import"
    assert cell(page, 2).locator(".nb-count").inner_text() == "[1]"
    assert cell(page, 6).locator(".nb-count").inner_text() == "[ ]"
    assert cell(page, 1).locator(".nb-count").count() == 0  # (Markdown doesn't run)
    # printed text; a table, drawn; a chart no wider than its cell; an error without colour codes; a widget as text
    assert cell(page, 2).locator(".nb-out pre").inner_text() == "loaded 12 rows\n"
    assert cell(page, 3).locator(".nb-html td").first.inner_text() == "North"
    assert cell(page, 3).locator(".nb-html style").count() == 0
    img = cell(page, 4).locator(".nb-out img")
    page.wait_for_function("(img) => img.complete && img.naturalWidth === 60", arg=img.element_handle())
    box, body = img.bounding_box(), cell(page, 4).locator(".nb-body").bounding_box()
    assert box["x"] >= body["x"] and box["x"] + box["width"] <= body["x"] + body["width"] + 0.5
    err = cell(page, 5).locator(".nb-error").inner_text()
    assert err.startswith("KeyError: 'regio'") and "\x1b" not in err and "[0;31m" not in err
    widget = cell(page, 6).locator(".nb-out")
    assert "IntSlider(value=3)" in widget.inner_text()
    assert "application/vnd.jupyter.widget-view+json: not shown here" in widget.inner_text()


def test_an_image_attached_to_a_markdown_cell_is_shown(page, server, session):
    write(server, [md("![logo](attachment:logo.png)", attachments={"logo.png": {"image/png": png(20, 10)}})], minor=4)
    open_app(page)
    open_nb(page)
    img = cell(page, 1).locator("img")
    page.wait_for_function("(img) => img.complete && img.naturalWidth === 20", arg=img.element_handle())


HOSTILE = [
    "<script>window.__ran = 'script'</script>",
    "<img src=x onerror=\"window.__ran = 'onerror'\">",
    "<iframe src=\"data:text/html,<script>parent.__ran='iframe'</script>\"></iframe>",
    "<form action=\"/api/sessions\" method=\"post\"><input name=a value=1><button>go</button></form>",
    "<a id=\"jslink\" href=\"javascript:window.__ran = 'link'\">click me</a>",
    "<svg><script>window.__ran = 'svg'</script><circle r=\"4\" onload=\"window.__ran = 'svg onload'\"/></svg>",
    "<object data=\"data:text/html,x\"></object><embed src=\"data:text/html,x\">",
]


@pytest.mark.parametrize("where", ["an HTML output", "a Markdown cell"])
def test_nothing_in_a_notebook_can_run_script_load_a_frame_or_submit_a_form(page, server, session, where):
    html = "\n".join(HOSTILE) + "\n<p id=\"marker-ok\">still drawn</p>"
    cells = [code("x", count=1, outputs=[{"output_type": "display_data", "metadata": {},
                                          "data": {"text/html": html, "text/plain": "x"}}])] \
        if where == "an HTML output" else [md(html)]
    write(server, cells)
    page.expected_errors = ["404 (Not Found)"]  # (`<img src=x>`: there's no such image)
    open_app(page)
    open_nb(page)
    box = page.locator("#nbCells")
    box.locator("#marker-ok, [id$='marker-ok']").first.wait_for()  # (it was drawn, cleaned)
    for tag in ("script", "iframe", "form", "object", "embed"):
        assert box.locator(tag).count() == 0, tag
    assert box.locator("[onerror], [onload]").count() == 0
    hrefs = box.locator("a").evaluate_all("(links) => links.map((a) => a.getAttribute('href') || '')")
    assert not any(h.lower().startswith("javascript:") for h in hrefs)
    if box.locator("a", has_text="click me").count():
        box.locator("a", has_text="click me").click()
    # Every image has finished (loaded, or failed: `src=x`), so an onerror would have run by now.
    page.wait_for_function("() => [...document.querySelectorAll('#nbCells img')].every((i) => i.complete)")
    assert page.evaluate("window.__ran") is None


def test_without_the_cleaning_script_html_is_shown_as_text(page, server, session):
    write(server, [code("x", count=1, outputs=[{"output_type": "display_data", "metadata": {},
                                                "data": {"text/html": "<b id='bold'>bold</b><img src=x onerror="
                                                                      "\"window.__ran = 1\">", "text/plain": "x"}}])])
    page.route("**/static/vendor/purify.min.js", lambda route: route.abort())
    page.expected_errors = ["net::ERR_FAILED"]  # (the script held back)
    open_app(page)
    open_nb(page)
    assert page.evaluate("typeof window.DOMPurify") == "undefined"
    out = cell(page, 1).locator(".nb-out")
    assert out.locator("#bold, img").count() == 0
    assert "<b id='bold'>bold</b>" in out.inner_text()
    assert page.evaluate("window.__ran") is None


def test_an_image_from_the_web_in_an_html_output_loads_as_it_does_in_markdown_preview(page, server, session):
    asked = []

    def web(route):
        asked.append(route.request.url)
        route.fulfill(status=200, content_type="image/png", body=__import__("base64").b64decode(png(8, 8)))

    page.route("https://images.example.invalid/**", web)
    write(server, [code("x", count=1, outputs=[{"output_type": "display_data", "metadata": {}, "data": {
        "text/html": '<img id="web" src="https://images.example.invalid/out.png">', "text/plain": "x"}}])])
    (server.repo / "doc.md").write_text("![w](https://images.example.invalid/doc.png)\n")
    open_app(page)
    open_nb(page)
    img = cell(page, 1).locator("img")
    page.wait_for_function("(img) => img.complete && img.naturalWidth === 8", arg=img.element_handle())
    assert img.get_attribute("src") == "https://images.example.invalid/out.png"  # as written: nothing rewrites it
    page.evaluate("openFile('doc.md', undefined, 'preview')")
    page.wait_for_function("() => document.querySelector('#docBody img')?.naturalWidth === 8")
    assert asked == ["https://images.example.invalid/out.png", "https://images.example.invalid/doc.png"]


def test_a_tall_output_is_cut_with_show_all(page, server, session):
    write(server, [code("for i in range(80): print(i)", count=1, outputs=[
        {"output_type": "stream", "name": "stdout", "text": [f"{i}\n" for i in range(80)]}]),
        code("print('short')", count=2, outputs=[{"output_type": "stream", "name": "stdout", "text": "short\n"}])])
    open_app(page)
    open_nb(page)
    out = cell(page, 1).locator(".nb-out")
    tall = out.bounding_box()["height"]
    assert tall < 30 * 20 + 80  # about 30 lines, and the button
    assert cell(page, 2).locator(".nb-more").count() == 0
    out.locator(".nb-more", has_text="Show all").click()
    assert out.bounding_box()["height"] > 80 * 20 - 40
    assert out.locator(".nb-more").count() == 0


def test_the_json_switch_shows_the_file_and_comes_back(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    page.click("#editor [data-view-mode='json']")
    page.locator("#editor code", has_text='"nbformat_minor": 5').wait_for()
    assert page.locator("#nbCells").count() == 0 and page.locator("#fEdit").count() == 1  # the file's own Edit
    page.click("#editor [data-view-mode='notebook']")
    page.locator("#nbCells .nb-cell").first.wait_for()


def test_a_file_that_cant_be_read_says_why_and_offers_the_json(page, server, session):
    (server.repo / "conflict.ipynb").write_text('<<<<<<< HEAD\n{"cells": []}\n=======\n{"cells": [1]}\n>>>>>>> b\n')
    open_app(page)
    page.evaluate("openFile('conflict.ipynb')")
    why = page.locator("#editor .nb-why")
    why.wait_for()
    assert "merge conflict markers" in why.inner_text()
    page.click("#nbAsJson")
    page.locator("#editor code", has_text="<<<<<<< HEAD").wait_for()


def test_a_notebook_over_two_megabytes_opens_and_its_json_says_its_too_large(page, server, session):
    write(server, [code("print()", count=1, outputs=[{"output_type": "stream", "name": "stdout",
                                                      "text": ["y" * 999 + "\n"] * 2200}])])
    assert (server.repo / "sales.ipynb").stat().st_size > 2_000_000
    open_app(page)
    open_nb(page)
    page.click("#editor [data-view-mode='json']")
    assert "too large to show as text" in page.locator("#edScroll").inner_text()


def scroll_to_cell(page, n):
    page.evaluate("""(n) => { const s = document.querySelector('#edScroll');
      s.scrollTop = document.querySelector(`#nbCells .nb-cell[data-cell="${n}"]`).offsetTop
        - document.querySelector('#nbCells').offsetTop; }""", n)
    page.wait_for_function("(n) => state.tabs.find((t) => t.id === state.active).topCell === n", arg=n)


TOP_CELL = """() => { const s = document.querySelector('#edScroll').getBoundingClientRect();
  return +[...document.querySelectorAll('#nbCells .nb-cell')].find((c) => c.getBoundingClientRect().bottom > s.top + 1)
    .dataset.cell; }"""


def many(n=30):
    return [code([f"value_{i} = {i}\n", "print(value)\n", "more()"], count=i, cid=f"k{i}", outputs=[
        {"output_type": "stream", "name": "stdout", "text": [f"{i}\n"] * 4}]) for i in range(1, n + 1)]


def test_a_change_on_disk_redraws_with_the_same_cell_at_the_top(page, server, session):
    cells = many()
    write(server, cells)
    open_app(page)
    open_nb(page)
    scroll_to_cell(page, 17)
    cells[0]["source"] = "changed_by_jupyter = 1"
    cells.insert(2, md("# a new heading"))  # (cells move down by one: the top one is followed, by its id)
    write(server, cells)
    page.locator("#nbCells .nb-src", has_text="changed_by_jupyter").wait_for()  # (the disk check, every 2 s)
    assert page.evaluate(TOP_CELL) == 18 and cell(page, 18).locator(".nb-src").inner_text().startswith("value_17")


def test_the_cells_are_one_tab_stop_and_up_and_down_move_between_them(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    page.locator("#editor [data-view-mode='json']").focus()
    page.keyboard.press("Tab")  # Add to chat, Reload, then the cells
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.dataset.cell") == "1"
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.dataset.cell") == "3"
    assert page.evaluate("document.activeElement.getAttribute('aria-current')") == "true"
    assert page.locator("#nbCells [tabindex='0']").count() == 3  # the cell and its two buttons, nothing else
    page.keyboard.press("Tab")  # into the cell's own buttons
    assert page.evaluate("document.activeElement.dataset.nbAdd") == "3"
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("End")
    assert page.evaluate("document.activeElement.dataset.cell") == "6"
    page.keyboard.press("Home")
    assert page.evaluate("document.activeElement.dataset.cell") == "1"
    audit(page, "a notebook open")


def test_after_a_reload_the_tab_comes_back_at_its_cell(page, server, session):
    write(server, many())
    open_app(page)
    open_nb(page)
    scroll_to_cell(page, 12)
    cell(page, 13).locator(".nb-rail").click()
    page.evaluate("saveTabs()")
    page.reload()
    page.locator("#nbCells .nb-cell").first.wait_for()
    page.wait_for_function(f"() => ({TOP_CELL})() === 12")
    assert page.locator("#nbCells .nb-cell.sel").evaluate_all("(cs) => cs.map((c) => c.dataset.cell)") == ["13"]


def test_the_notebook_tab_is_a_file_tab_reload_and_tree_open_it_once(page, server, session):
    write(server, sample())
    open_app(page)
    page.click("#tree [data-file='sales.ipynb']")
    page.locator("#nbCells .nb-cell").first.wait_for()
    page.click("#tree [data-file='sales.ipynb']")  # (already open: shown, not opened twice)
    assert page.evaluate("state.tabs.filter((t) => t.id === 'file:sales.ipynb').length") == 1
    cells = sample()
    cells[0]["source"] = "# Reloaded"
    (server.repo / "sales.ipynb").write_text(json.dumps({"cells": cells, "metadata": {}, "nbformat": 4,
                                                         "nbformat_minor": 5}))
    page.click("#fReload")
    cell(page, 1).locator("h1", has_text="Reloaded").wait_for()


# -- task 1.4: referencing cells ----------------------------------------------------------------------------------------


def message(page):
    return page.input_value("#input")


def test_add_to_chat_on_a_cell_puts_its_number_in_the_message_box(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    cell(page, 4).hover()
    cell(page, 4).locator("[data-nb-add]").click()
    assert message(page) == "@sales.ipynb:4 "
    page.fill("#input", "")
    cell(page, 3).locator(".nb-rail").click()
    cell(page, 5).locator(".nb-rail").click(modifiers=["Shift"])  # several: Shift extends
    assert page.locator("#nbCells .nb-cell.sel").evaluate_all("(cs) => cs.map((c) => c.dataset.cell)") == ["3", "4", "5"]
    page.click("#fAdd")
    assert message(page) == "@sales.ipynb:3-5 "
    page.fill("#input", "")
    cell(page, 4).locator("[data-nb-add]").click()  # (a cell of the picked ones: all of them)
    assert message(page) == "@sales.ipynb:3-5 "


def test_copy_on_a_cell_copies_its_source(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    cell(page, 2).hover()
    cell(page, 2).locator("[data-nb-copy]").click()
    page.locator(".toast", has_text="Copied the cell's source").wait_for()
    assert page.evaluate("navigator.clipboard.readText()") == "import pandas as pd\ndf = pd.read_csv('sales.csv')"


def test_cmd_l_on_a_cell_references_it_as_add_to_chat_does(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    cell(page, 1).focus()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ControlOrMeta+l")
    assert message(page) == "@sales.ipynb:4 "
    assert page.evaluate("document.activeElement.id") == "input"
    page.keyboard.press("ControlOrMeta+l")  # (again: not added twice)
    assert message(page) == "@sales.ipynb:4 "


def test_renaming_an_open_notebook_keeps_its_tab_cells_and_images(page, server, session):
    cells = many()
    cells[3]["outputs"] = sample()[3]["outputs"]  # (a chart in cell 4)
    write(server, cells)
    open_app(page)
    open_nb(page)
    scroll_to_cell(page, 4)
    page.evaluate("() => { renamePath('sales.ipynb'); }")  # (not awaited: it waits for the dialog)
    page.locator("#dialog").wait_for()
    page.fill("#dialogInput", "renamed.ipynb")
    page.press("#dialogInput", "Enter")
    page.locator("#editorTabs [data-tab='file:renamed.ipynb']").wait_for()
    assert page.evaluate("state.tabs.map((t) => t.id)") == ["file:renamed.ipynb"]
    assert page.evaluate(f"({TOP_CELL})()") == 4
    img = cell(page, 4).locator("img")
    assert "path=renamed.ipynb" in img.get_attribute("src")
    page.wait_for_function("(img) => img.complete && img.naturalWidth === 60", arg=img.element_handle())


def test_deleting_an_open_notebook_closes_its_tab(page, server, session):
    write(server, sample())
    open_app(page)
    open_nb(page)
    page.evaluate("() => { deletePath('sales.ipynb', false); }")
    page.locator("#dialogOk").click()
    page.wait_for_function("() => !state.tabs.length")
    assert page.locator("#nbCells").count() == 0


# -- task 2: codepilot reads cells ------------------------------------------------------------------------------------


STEPS = """() => [...document.querySelectorAll('#transcript details.tool')].map((d) =>
  [d.querySelector(':scope > summary .tverb')?.textContent, d.querySelector(':scope > summary .targ')?.textContent]
    .filter(Boolean).join(' ').trim())"""


def test_a_notebook_read_says_which_cells_and_folds_with_other_reads(page, server, session):
    open_app(page)
    page.evaluate("""() => {
      render({ type: 'tool_call', id: 'r1', name: 'read_notebook', input: { path: 'sales.ipynb', cells: '3-5' } });
      render({ type: 'tool_result', id: 'r1', name: 'read_notebook', output: '[3] code', is_error: false });
      render({ type: 'tool_call', id: 'r2', name: 'read_notebook', input: { path: 'sales.ipynb', outputs: 'full' } });
      render({ type: 'tool_result', id: 'r2', name: 'read_notebook', output: '[1] code', is_error: false });
      render({ type: 'tool_call', id: 'r3', name: 'read_file', input: { path: 'agent/core.py' } });
      render({ type: 'tool_result', id: 'r3', name: 'read_file', output: '1 def add', is_error: false }); }""")
    steps = page.evaluate(STEPS)
    assert steps[0] == "Read 2 files"  # (one notebook twice, and a file: the group's words)
    assert "Read sales.ipynb cells 3-5" in steps and "Read sales.ipynb with its outputs" in steps


# -- task 3: diffs by cell --------------------------------------------------------------------------------------------


def a_cell_change(server, session):
    """A change waiting for review that rewrites cell 3's source and clears its output, as edit_notebook makes one."""
    from codepilot import notebook

    write(server, sample())
    text = (server.repo / "sales.ipynb").read_text()
    c = notebook.scan(text).cells[2]
    old = text[c.span[0]:c.span[1]]
    new = json.dumps({**c.value, "source": "df.groupby('region').mean()", "outputs": [], "execution_count": None},
                     indent=1)
    return server.store.add_proposal(session.id, "sales.ipynb", old, new, "mean, not sum")


def test_review_and_the_chat_card_show_a_notebook_change_by_cell(page, server, session):
    p = a_cell_change(server, session)
    open_app(page)
    page.evaluate("openReview()")
    diff = page.locator(".review .diff")
    diff.wait_for()
    assert diff.locator(".hunk").first.inner_text().strip().endswith("cell 3 · code")
    assert [t.strip() for t in diff.locator(".dl.d .code, .dl.a .code").all_inner_texts()] == [
        "df.groupby('region').sum()", "df.groupby('region').mean()"]
    assert diff.locator(".note").inner_text().strip() == "outputs: 1, cleared"
    assert "output_type" not in diff.inner_text() and "North" not in diff.inner_text()
    # the same change's card in the chat
    page.evaluate("""async (id) => { const d = await api(`/api/sessions/${state.sid}`);
      render({ type: 'proposal', proposal: d.proposals.find((x) => x.id === id) }); }""", p.id)
    card = page.locator(f"#transcript .card.prop[data-prop='{p.id}']")
    card.locator("summary").click()
    assert card.locator(".diff .hunk").first.inner_text().strip().endswith("cell 3 · code")
    assert card.locator(".diff .note").inner_text().strip() == "outputs: 1, cleared"


def test_the_working_tree_diff_shows_a_notebook_by_cell_beside_another_file(page, server, session, git_repo):
    import subprocess

    write(server, sample())
    subprocess.run(["git", "-C", str(server.repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(server.repo), "commit", "-qm", "notebook"], check=True)
    cells = sample()
    cells[2]["source"] = "df.groupby('region').mean()"
    write(server, cells)
    (server.repo / "agent" / "core.py").write_text("def add(a, b):\n    return a + b\n")
    open_app(page)
    page.evaluate("openGitDiff()")
    page.locator("#editor .diff .f", has_text="sales.ipynb").wait_for()
    names = page.locator("#editor .diff .f").all_inner_texts()
    assert names == ["agent/core.py", "sales.ipynb"]
    hunk = page.locator("#editor .diff .hunk", has_text="cell 3 · code")
    assert hunk.count() == 1
    assert "output_type" not in page.locator("#editor .diff").inner_text()


# -- task 4: codepilot changes cells ----------------------------------------------------------------------------------


def test_an_edit_step_says_what_it_does_and_gives_its_place_to_the_change(page, server, session):
    p = a_cell_change(server, session)
    open_app(page)
    page.evaluate("""async (id) => {
      render({ type: 'tool_call', id: 'e1', name: 'edit_notebook', input: { path: 'sales.ipynb', action: 'delete', cell: 'c9' } });
      render({ type: 'tool_call', id: 'e2', name: 'edit_notebook', input: { path: 'sales.ipynb', action: 'replace', cell: 'c2' } });
      const d = await api(`/api/sessions/${state.sid}`);
      render({ type: 'proposal', proposal: d.proposals.find((x) => x.id === id) });
      render({ type: 'tool_result', id: 'e2', name: 'edit_notebook', output: `Proposed change #${id} to sales.ipynb (pending)`, is_error: false });
    }""", p.id)
    assert page.evaluate(STEPS) == ["Proposed deleting sales.ipynb cell c9"]  # (the other is now its change's row)
    assert page.locator(f"#transcript .card.prop[data-prop='{p.id}']").count() == 1


def change_of(server, session, cells, cid, source):
    """A change waiting for review to cell cid's source, as edit_notebook proposes one."""
    from codepilot import notebook

    write(server, cells)
    text = (server.repo / "sales.ipynb").read_text()
    old, new = notebook.splice(text, {"action": "replace", "cell": cid, "source": source})
    return server.store.add_proposal(session.id, "sales.ipynb", old, new, "a change")


def test_a_change_applied_in_review_shows_in_the_open_notebook_at_the_same_place(page, server, session):
    p = change_of(server, session, many(), "k20", "value_20 = 'applied'")
    open_app(page)
    open_nb(page)
    scroll_to_cell(page, 17)
    page.evaluate("openReview()")
    page.locator(f".rv-main [data-apply='{p.id}']").click()
    page.locator(".rv-item .status.applied").first.wait_for()
    page.locator("#editorTabs [data-tab='file:sales.ipynb']").click()
    cell(page, 20).locator(".nb-src", has_text="value_20 = 'applied'").wait_for()
    assert page.evaluate(f"({TOP_CELL})()") == 17
    assert cell(page, 20).locator(".nb-count").inner_text() == "[ ]" and cell(page, 20).locator(".nb-out").count() == 0


def test_a_change_applied_from_its_card_shows_in_the_notebook_shown(page, server, session):
    p = change_of(server, session, many(), "k20", "value_20 = 'from the card'")
    open_app(page)
    open_nb(page)
    scroll_to_cell(page, 17)
    page.evaluate("""async (id) => { const d = await api(`/api/sessions/${state.sid}`);
      render({ type: 'proposal', proposal: d.proposals.find((x) => x.id === id) }); }""", p.id)
    page.locator(f"#transcript .card.prop[data-prop='{p.id}'] [data-apply='{p.id}']").click()
    cell(page, 20).locator(".nb-src", has_text="from the card").wait_for()
    assert page.evaluate(f"({TOP_CELL})()") == 17


def test_open_file_on_a_change_opens_the_notebook_at_its_cell(page, server, session):
    change_of(server, session, many(), "k24", "value_24 = 'here'")
    open_app(page)
    page.evaluate("openReview()")
    page.click("#rvOpen")
    page.locator("#nbCells .nb-cell").first.wait_for()
    page.wait_for_function(f"() => ({TOP_CELL})() === 24")
    assert page.locator("#nbCells .nb-cell.sel").evaluate_all("(cs) => cs.map((c) => c.dataset.cell)") == ["24"]
