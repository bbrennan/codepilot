"""Every memory in the chat and in the Memory view (spec workspace-memory, task 3): the line each one gets in the chat,
with its scope and Show, Edit, Move, Forget and Undo; Ask first's Keep and Discard; the chip for a memory read; the
Memory view's list, search, Add memory, stale marks and mode switch; keyboard; the sidebar at 200px. Memories and
folders are made in each test, with invented content; the scripted model calls the tools (conftest.MEMORY_CALLS)."""

import pytest
from test_keyboard_access_ui import audit
from uihelpers import editor_text, open_app, set_editor_text, wait_editor

from codepilot import memory
from codepilot.memory import Memories, Memory


def send(page, text):
    page.fill("#input", text)
    page.press("#input", "Enter")


def wait_idle(page):
    page.wait_for_function("() => document.querySelector('#stopBtn').hidden")


def mems(server, root=None):
    return Memories(server.cfg.home, root or server.repo)


def line(page, name):
    return page.locator(f"#transcript .mem-line[data-name='{name}']").last


def act(page, name, what):
    line(page, name).locator(f"[data-mem-act={what}]").click()


def memory_view(page):
    page.evaluate("setView('memory')")
    sec = page.locator("#memoryView details.mem-sec[data-sec=memories]")
    if not sec.evaluate("d => d.open"):
        sec.locator("summary").click()
    page.locator("#memList .mem-mode").wait_for()
    return sec


def row(page, name, scope=None):
    where = f"[data-scope='{scope}']" if scope else ""
    return page.locator(f"#memList .mem-row[data-name='{name}']{where}")


# -- the chat line (4.1) ----------------------------------------------------------------------------------------------

def test_a_saved_memory_says_so_in_the_chat_with_its_scope_and_actions(page, server, session):
    open_app(page)
    send(page, "remember lesson")
    wait_idle(page)
    el = line(page, "tmp-path-per-test")
    assert el.locator(".mem-what").inner_text() == "Remembered (lesson, everywhere): pytest's tmp_path is per test"
    assert el.locator("[data-mem-act]").all_inner_texts() == ["Show", "Edit", "Move to this project", "Forget"]
    assert mems(server).get("tmp-path-per-test").scope == "everywhere"
    # Said once: the line takes the place of the step's own row, as a change's card does.
    assert page.locator("#transcript details.tool").count() == 0
    page.reload()
    line(page, "tmp-path-per-test").wait_for()
    assert page.locator("#transcript details.tool").count() == 0


def test_forget_then_undo_from_the_line_puts_the_file_back_exactly(page, server, session):
    open_app(page)
    send(page, "remember fact")
    wait_idle(page)
    path = mems(server).get("db-port").path
    before = path.read_bytes()
    act(page, "db-port", "forget")
    line(page, "db-port").locator(".mem-what", has_text="Forgot (project fact, this project): db-port").wait_for()
    assert not path.exists()
    assert line(page, "db-port").locator("[data-mem-act]").all_inner_texts() == ["Undo"]
    act(page, "db-port", "undo")
    line(page, "db-port").locator(".mem-what", has_text="Remembered (project fact, this project)").wait_for()
    assert path.read_bytes() == before


def test_move_from_the_line_changes_its_scope_both_ways(page, server, session):
    open_app(page)
    send(page, "remember lesson")
    wait_idle(page)
    act(page, "tmp-path-per-test", "move")
    line(page, "tmp-path-per-test").locator(".mem-what", has_text="(lesson, this project)").wait_for()
    assert mems(server).get("tmp-path-per-test").scope == "project"
    assert line(page, "tmp-path-per-test").locator("[data-mem-act=move]").inner_text() == "Move to everywhere"
    act(page, "tmp-path-per-test", "move")
    line(page, "tmp-path-per-test").locator(".mem-what", has_text="(lesson, everywhere)").wait_for()
    assert mems(server).get("tmp-path-per-test").scope == "everywhere"


def test_a_fact_cant_be_moved_so_its_line_offers_no_move(page, server, session):
    open_app(page)
    send(page, "remember fact")
    wait_idle(page)
    assert line(page, "db-port").locator("[data-mem-act]").all_inner_texts() == ["Show", "Edit", "Forget"]


def test_show_opens_the_memory_and_edit_saves_it_with_history(page, server, session):
    open_app(page)
    send(page, "remember fact")
    wait_idle(page)
    act(page, "db-port", "show")
    page.locator("#docBody", has_text="Postgres listens on 5433 here.").wait_for()
    assert page.locator("#editorTabs .tab.on").inner_text().strip().startswith("db-port.md")
    assert page.locator("#fAdd").count() == 0  # outside the workspace: @ can't reach it
    act(page, "db-port", "edit")
    wait_editor(page)
    set_editor_text(page, editor_text(page).replace("5433", "5434"))
    page.keyboard.press("ControlOrMeta+s")
    page.locator(".toast", has_text="Saved").wait_for()
    assert mems(server).get("db-port").text == "Postgres listens on 5434 here."
    assert any((mems(server).dir("project") / ".history").iterdir())


def test_an_update_says_which_memory_and_undo_restores_it(page, server, session):
    mems(server).save(Memory(name="db-port", kind="fact", scope="project", description="The database port",
                             text="Postgres listens on 5433 here."))
    open_app(page)
    send(page, "update fact")
    wait_idle(page)
    assert line(page, "db-port").locator(".mem-what").inner_text() == \
        "Updated (project fact, this project): The database port"
    assert "Undo" in line(page, "db-port").locator("[data-mem-act]").all_inner_texts()
    act(page, "db-port", "undo")
    line(page, "db-port").locator(".mem-what", has_text="Undone").wait_for()
    assert mems(server).get("db-port").text == "Postgres listens on 5433 here."
    assert line(page, "db-port").locator("[data-mem-act]").count() == 0


def test_a_forget_by_codepilot_offers_undo(page, server, session):
    mems(server).save(Memory(name="db-port", kind="fact", scope="project", description="The database port",
                             text="Postgres listens on 5433 here."))
    open_app(page)
    send(page, "forget fact")
    wait_idle(page)
    assert line(page, "db-port").locator(".mem-what").inner_text() == "Forgot (project fact, this project): db-port"
    act(page, "db-port", "undo")
    line(page, "db-port").locator(".mem-what", has_text="Undone").wait_for()
    assert mems(server).get("db-port") is not None


def test_a_refused_secret_shows_no_memory_line(page, server, session):
    open_app(page)
    send(page, "remember secret")
    wait_idle(page)
    assert page.locator("#transcript .mem-line").count() == 0
    assert mems(server).list() == []
    step = page.locator("#transcript details.tool")  # a refusal has no line: its step stays, with why
    assert step.count() == 1 and "email" in step.text_content()


def test_lines_come_back_after_a_reload_as_they_are_now(page, server, session):
    open_app(page)
    send(page, "remember lesson")
    wait_idle(page)
    send(page, "remember fact")
    wait_idle(page)
    act(page, "db-port", "forget")
    line(page, "db-port").locator(".mem-what", has_text="Forgot").wait_for()
    page.reload()
    page.locator("#transcript .mem-line").first.wait_for()
    assert line(page, "tmp-path-per-test").locator(".mem-what").inner_text().startswith("Remembered (lesson")
    assert "no longer kept" in line(page, "db-port").inner_text()  # forgotten since: nothing left to act on
    assert line(page, "db-port").locator("[data-mem-act]").count() == 0


def test_a_memory_read_shows_as_a_chip(page, server, session):
    mems(server).save(Memory(name="db-port", kind="fact", scope="project", description="The database port",
                             text="Postgres listens on 5433 here."))
    open_app(page)
    send(page, "read memory")
    wait_idle(page)
    chip = page.locator("#transcript .mem-chip")
    assert chip.inner_text().strip() == "memory: db-port"
    assert page.locator("#transcript details.tool").count() == 0  # the chip is the step
    page.reload()
    page.locator("#transcript .mem-chip", has_text="memory: db-port").wait_for()


# -- Ask first, and the mode switch (4.2) -----------------------------------------------------------------------------

def test_the_mode_switch_is_saved_and_says_which_is_on(page, server, session):
    open_app(page)
    memory_view(page)
    modes = page.locator("#memList .mem-mode button")
    assert modes.all_inner_texts() == ["On", "Ask first", "Off"]
    assert modes.evaluate_all("bs => bs.map((b) => b.getAttribute('aria-pressed'))") == ["true", "false", "false"]
    page.locator("#memList .mem-mode button[data-mode=ask]").click()
    page.wait_for_function("() => document.querySelector('#memList .mem-mode [data-mode=ask]')"
                           ".getAttribute('aria-pressed') === 'true'")
    assert memory.settings(server.cfg.home)["mode"] == "ask"
    page.reload()
    memory_view(page)
    assert page.locator("#memList .mem-mode [aria-pressed=true]").inner_text() == "Ask first"


def test_ask_first_waits_with_keep_and_discard(page, server, session):
    memory.set_settings(server.cfg.home, mode="ask")
    open_app(page)
    send(page, "remember lesson")
    wait_idle(page)
    el = line(page, "tmp-path-per-test")
    assert el.locator(".mem-what").inner_text() == \
        "Wants to remember (lesson, everywhere): pytest's tmp_path is per test"
    assert el.locator("[data-mem-act]").all_inner_texts() == ["Keep", "Discard"]
    assert mems(server).get("tmp-path-per-test") is None
    act(page, "tmp-path-per-test", "keep")
    el.locator(".mem-what", has_text="Remembered (lesson, everywhere)").wait_for()
    assert mems(server).get("tmp-path-per-test") is not None
    send(page, "remember fact")
    wait_idle(page)
    act(page, "db-port", "discard")
    line(page, "db-port").locator(".mem-what", has_text="Not kept").wait_for()
    assert mems(server).get("db-port") is None and mems(server).pending() == []


def test_off_keeps_nothing(page, server, session):
    memory.set_settings(server.cfg.home, mode="off")
    open_app(page)
    send(page, "remember fact")
    wait_idle(page)
    assert page.locator("#transcript .mem-line").count() == 0 and mems(server).list() == []


# -- the Memory view (4.3) --------------------------------------------------------------------------------------------

def seed(server):
    m = mems(server)
    m.save(Memory(name="tdd-first", kind="correction", scope="everywhere", description="Write the failing test first",
                  text="Test first.", why="Bugs slipped through.", how="Red, then green."))
    m.save(Memory(name="short-replies", kind="you", scope="everywhere", description="Likes short replies",
                  text="Keep replies short."))
    m.save(Memory(name="db-port", kind="fact", scope="project", description="The database port",
                  text="Postgres listens on 5433 here."))
    m.save(Memory(name="totals-live", kind="fact", scope="project", description="Where totals are computed",
                  text="Totals are in `agent/totals.py`."))


def test_the_view_lists_everywhere_then_this_project_by_kind_with_counts(page, server, session):
    seed(server)
    open_app(page)
    memory_view(page)
    groups = page.locator("#memList .mem-group")
    assert groups.evaluate_all("gs => gs.map((g) => g.dataset.scope)") == ["everywhere", "project"]
    heads = [" ".join(t.split()) for t in page.locator("#memList .mem-group-head").all_text_contents()]
    assert heads == ["Everywhere 2", f"This project ({server.repo.name}) 2"]
    kinds = page.locator("#memList .mem-group[data-scope=everywhere] .mem-kind-name").all_inner_texts()
    assert kinds == ["About you", "Corrections"]
    assert "may be out of date" in row(page, "totals-live").inner_text()
    assert "may be out of date" not in row(page, "db-port").inner_text()


def test_a_row_opens_to_the_whole_memory_with_its_actions(page, server, session):
    seed(server)
    open_app(page)
    memory_view(page)
    row(page, "tdd-first").click()
    detail = page.locator("#memList .mem-detail")
    detail.wait_for()
    for part in ("Test first.", "Bugs slipped through.", "Red, then green."):
        assert part in detail.inner_text()
    assert detail.locator("[data-mem-act]").all_inner_texts() == ["Edit", "Move to this project", "Promote", "Forget"]
    assert row(page, "tdd-first").get_attribute("aria-expanded") == "true"
    detail.locator("[data-mem-act=forget]").click()
    page.locator(".toast", has_text="Forgot tdd-first").wait_for()
    assert row(page, "tdd-first").count() == 0
    page.locator(".toast .toast-act", has_text="Undo").click()
    row(page, "tdd-first").wait_for()


def test_search_narrows_the_list_and_survives_a_redraw(page, server, session):
    seed(server)
    open_app(page)
    memory_view(page)
    page.fill("#memSearch", "postgres")
    page.wait_for_function("() => document.querySelectorAll('#memList .mem-row').length === 1")
    assert row(page, "db-port").count() == 1
    page.evaluate("renderMemory()")
    assert page.input_value("#memSearch") == "postgres" and page.locator("#memList .mem-row").count() == 1


def test_add_memory_saves_yours_and_says_why_one_is_refused(page, server, session):
    page.expected_errors = ["400 (Bad Request)"]  # (the refused one)
    open_app(page)
    memory_view(page)
    page.click("#memAddBtn")
    form = page.locator("#memAddForm")
    form.locator("[name=kind]").select_option("lesson")
    assert form.locator("[name=why]").is_visible() and form.locator("[name=how]").is_visible()
    form.locator("[name=kind]").select_option("fact")
    assert not form.locator("[name=why]").is_visible()
    assert form.locator("[name=scope]").input_value() == "project"
    form.locator("[name=description]").fill("Run the e2e tests with make e2e")
    assert form.locator("[name=name]").input_value() == "run-the-e2e-tests-with-make"  # from the description
    form.locator("[name=text]").fill("Mail ops@example.com first")
    page.click("#memAddSave")
    page.locator("#memAddError", has_text="email").wait_for()
    form.locator("[name=text]").fill("They need make e2e-setup once.")
    page.click("#memAddSave")
    row(page, "run-the-e2e-tests-with-make", "project").wait_for()
    assert mems(server).get("run-the-e2e-tests-with-make").text == "They need make e2e-setup once."


def test_slash_remember_opens_add_memory_filled_in(page, server, session):
    open_app(page)
    send(page, "/remember tests need make db-up first")
    page.locator("#memAddForm").wait_for()
    assert page.locator("#memAddForm [name=text]").input_value() == "tests need make db-up first"
    assert page.locator("#memAddForm [name=description]").input_value() == "tests need make db-up first"


def test_a_global_memory_is_seen_from_a_second_folder_and_a_project_one_is_not(page, server, session, tmp_path):
    seed(server)
    other = tmp_path / "other-repo"
    (other / "src").mkdir(parents=True)
    (other / "src" / "main.py").write_text("print(1)\n")
    there = server.store.create_session(str(other), "main")
    open_app(page)
    page.evaluate(f"openSession('{there.id}')")
    page.wait_for_function(f"() => state.sid === '{there.id}'")
    memory_view(page)
    row(page, "tdd-first", "everywhere").wait_for()
    assert page.locator("#memList .mem-group[data-scope=project] .mem-row").count() == 0
    assert row(page, "db-port").count() == 0


def test_waiting_memories_are_listed_with_keep_and_discard(page, server, session):
    m = mems(server)
    m.propose(Memory(name="db-port", kind="fact", scope="project", description="The database port", text="5433."))
    open_app(page)
    memory_view(page)
    waiting = page.locator("#memList .mem-pending")
    assert "The database port" in waiting.inner_text()
    waiting.locator("[data-mem-act=keep]").click()
    row(page, "db-port", "project").wait_for()
    assert page.locator("#memList .mem-pending").count() == 0


def test_a_file_that_cant_be_used_is_listed_with_its_reason(page, server, session):
    d = mems(server).dir("project")
    d.mkdir(parents=True)
    (d / "broken.md").write_text("no front matter\n")
    open_app(page)
    memory_view(page)
    assert "front matter" in row(page, "broken").inner_text()


def test_the_view_says_when_memories_are_left_out_of_what_codepilot_is_given(page, server, session):
    m = mems(server)
    for i in range(120):
        m.save(Memory(name=f"fact-{i:03d}", kind="fact", scope="project", description="d" * 150, text="x"))
    open_app(page)
    memory_view(page)
    note = page.locator("#memList .mem-left")
    assert f"{m.given().left_out} older memories" in note.inner_text()


# -- keyboard and the sidebar -----------------------------------------------------------------------------------------

def test_rows_and_buttons_by_keyboard_and_the_audit(page, server, session):
    seed(server)
    open_app(page)
    send(page, "remember fact")
    wait_idle(page)
    memory_view(page)
    audit(page, "the Memory view and a memory's line")
    row(page, "tdd-first").focus()
    page.keyboard.press("Enter")
    page.locator("#memList .mem-detail").wait_for()
    assert row(page, "tdd-first").get_attribute("aria-expanded") == "true"
    assert row(page, "tdd-first").get_attribute("role") == "button"


@pytest.mark.parametrize("width", [200, 320])  # 180 is the least the sidebar may be
def test_the_view_fits_a_narrow_sidebar(page, server, session, width):
    seed(server)
    page.set_viewport_size({"width": 1024, "height": 700})
    page.add_init_script(f"try {{ localStorage.setItem('cp--sidebar-w', '{width}px') }} catch {{}}")
    open_app(page)
    memory_view(page)
    page.click("#memAddBtn")
    row(page, "tdd-first").click()
    side = page.evaluate("() => document.querySelector('.sidebar').getBoundingClientRect().right")
    over = page.evaluate("""(edge) => [...document.querySelectorAll('#memList *')]
        .filter((e) => e.getClientRects().length && e.getBoundingClientRect().right > edge + 0.5)
        .map((e) => e.tagName + '.' + e.className)""", side)
    assert over == [], f"past the sidebar's edge at {width}px: {over[:5]}"


def test_a_long_memory_view_shows_focus_when_the_keyboard_reaches_it(page, server, session):
    """A view taller than the sidebar scrolls, and Chrome then lets the keyboard reach the view itself, to scroll it.
    It needs a ring like anything else (seen: Tab landed on #memoryView with none)."""
    m = mems(server)
    for i in range(30):
        m.save(Memory(name=f"fact-{i:02d}", kind="fact", scope="project", description=f"Fact number {i}", text="x"))
    page.add_init_script("try { localStorage.setItem('cp-view', 'memory') } catch {}")
    open_app(page, wait_tree=False)
    row(page, "fact-29").wait_for()
    assert page.evaluate("(v) => v.scrollHeight > v.clientHeight", page.locator("#memoryView").element_handle())
    # When Chrome makes the scroller a Tab stop depends on what is in it at that moment (it did here while the list
    # loaded), so the view is focused as the keyboard would, after a key press: focus-visible applies.
    page.keyboard.press("Shift")
    page.evaluate("document.querySelector('#memoryView').focus()")
    assert page.evaluate("document.activeElement.id") == "memoryView", "a scrolling view can take focus"
    ring = page.evaluate("""() => { const cs = getComputedStyle(document.activeElement);
      return cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2; }""")
    assert ring, "the scrolling view has focus and shows no ring"
