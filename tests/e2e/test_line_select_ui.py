"""Selecting code is referencing it (spec chat-details, task 1): the lines a mouse selection touches in a file's read
view become the tab's selected lines, as clicking their numbers does, and ⌘L puts the reference in the message box.

The mouse is real: a test asks the page where a character is and drags there. What is asserted is state, text and the
20px line grid, never a font's width."""

import pytest
from test_palette_ui import listed, open_palette
from test_restore_tabs_ui import reload, wait_saved
from uihelpers import open_app, wait_editor

LINES = 40
TIP = "Click to reference this line in chat; Shift-click for a range"
WHAT_L_DOES = "Focus chat, adding selected lines"

# Where character `col` of line `line` is drawn: just inside its left edge, so a press or a release there lands
# before that character.
POINT = """([line, col]) => {
  const code = document.querySelector('#codeWrap code'), text = code.textContent;
  let at = 0; for (let i = 1; i < line; i++) at = text.indexOf('\\n', at) + 1;
  at += col;
  const walk = document.createTreeWalker(code, NodeFilter.SHOW_TEXT); let n, seen = 0;
  while ((n = walk.nextNode())) { if (seen + n.length > at) break; seen += n.length; }
  const r = document.createRange(); r.setStart(n, at - seen); r.setEnd(n, at - seen + 1);
  const b = r.getBoundingClientRect();
  return { x: b.left + 1, y: b.top + b.height / 2 };
}"""
SEL = "() => { const s = state.tabs.find((t) => t.id === state.active)?.sel; return s ? [s.a, s.b] : null; }"
MARKED = "() => [...document.querySelectorAll('#gutter .sel')].map((r) => +r.dataset.ln)"
PAGE_SELECTION = "() => String(getSelection())"


def open_code(page, server, name="long.py", lines=LINES):
    (server.repo / name).write_text("".join(f"value_{i} = {i}\n" for i in range(1, lines + 1)))
    open_app(page)
    page.click(f"#tree [data-file='{name}']")
    page.locator("#editor code", has_text=f"value_{lines}").wait_for()
    page.locator("#gutter[role=listbox]").wait_for()  # (a11y.js has been over it)


def at(page, line, col):
    p = page.evaluate(POINT, [line, col])
    return p["x"], p["y"]


def drag(page, start, end):
    """Press at `start` and release at `end`: each a (line, column) in the code, or an (x, y) point as floats."""
    x0, y0 = at(page, *start)
    x1, y1 = end if isinstance(end[0], float) else at(page, *end)
    page.mouse.move(x0, y0)
    page.mouse.down()
    page.mouse.move(x1, y1, steps=6)
    page.mouse.up()


def wait_lines(page, a, b):
    page.wait_for_function(f"([a, b]) => {{ const s = ({SEL})(); return !!s && s[0] === a && s[1] === b; }}", arg=[a, b])


def wait_no_lines(page):
    page.wait_for_function(f"() => ({SEL})() === null")


def bar(page):
    return page.locator("#editor .ed-count").text_content(), page.locator("#fAdd").inner_text().strip()


def press_l(page):
    page.keyboard.press("ControlOrMeta+l")
    page.wait_for_function("() => document.activeElement === document.querySelector('#input')")


# -- 1.1: a selection is a range of lines ----------------------------------------------------------------------------


def test_dragging_over_code_selects_its_lines_and_keeps_the_pages_selection(page, server, session):
    open_code(page, server)
    assert bar(page) == ("40 lines", "Add to chat")
    page.evaluate("() => { document.querySelector('#codeWrap').mark = 'same element'; }")
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    assert bar(page) == ("L 5–10", "Add lines")
    assert page.evaluate(MARKED) == [5, 6, 7, 8, 9, 10]
    assert page.evaluate("""() => { const hl = document.querySelector('#codeWrap .line-hl');
      return [hl.style.top, hl.style.height, document.querySelectorAll('#codeWrap .line-hl').length]; }""") == [
        "86px", "120px", 1]  # the 20px lines 5–10, under the code's 6px of padding
    # Shown in place: a redraw would have dropped the selection, and ⌘C with it.
    assert page.evaluate(PAGE_SELECTION) == "lue_5 = 5\nvalue_6 = 6\nvalue_7 = 7\nvalue_8 = 8\nvalue_9 = 9\nvalue_"
    assert page.evaluate("() => document.querySelector('#codeWrap').mark") == "same element"


def test_a_selection_that_ends_at_the_start_of_a_line_leaves_that_line_out(page, server, session):
    open_code(page, server)
    drag(page, (5, 2), (11, 0))
    wait_lines(page, 5, 10)
    assert page.evaluate(PAGE_SELECTION).endswith("value_10 = 10\n")
    assert bar(page) == ("L 5–10", "Add lines")


def test_a_double_click_selects_its_line_and_a_triple_click_that_line_only(page, server, session):
    open_code(page, server)
    x, y = at(page, 7, 2)
    page.mouse.dblclick(x, y)
    wait_lines(page, 7, 7)
    assert bar(page) == ("L 7", "Add lines")
    assert page.evaluate(PAGE_SELECTION) == "value_7"
    x, y = at(page, 9, 2)
    page.mouse.click(x, y, click_count=3)
    wait_lines(page, 9, 9)  # the line and its line break are selected: column 0 of line 10 isn't line 10
    assert page.evaluate(PAGE_SELECTION).strip("\n") == "value_9 = 9"
    assert page.evaluate(MARKED) == [9]


def test_a_drag_upwards_selects_the_same_lines(page, server, session):
    open_code(page, server)
    drag(page, (10, 6), (5, 2))
    wait_lines(page, 5, 10)
    assert bar(page) == ("L 5–10", "Add lines")


def test_a_drag_that_ends_over_the_toolbar_takes_the_code_from_its_first_line(page, server, session):
    open_code(page, server)
    crumbs = page.locator("#editor .crumbs").bounding_box()
    drag(page, (5, 4), (crumbs["x"] + 4.0, crumbs["y"] + crumbs["height"] / 2))
    wait_lines(page, 1, 5)
    assert page.evaluate(MARKED) == [1, 2, 3, 4, 5]


def test_a_drag_that_ends_over_the_line_numbers_takes_the_lines_the_page_selected(page, server, session):
    open_code(page, server)
    number = page.locator("#gutter [data-ln='8']").bounding_box()
    drag(page, (5, 4), (number["x"] + number["width"] / 2, number["y"] + number["height"] / 2))
    # A line number can't be selected, so the browser decides where the selection ends; the lines are the ones it
    # shows selected, and the line the drag started on is one of them.
    page.wait_for_function(f"() => !!({SEL})()")
    a, b = page.evaluate(SEL)
    text = page.evaluate(PAGE_SELECTION)
    assert a <= 5 <= b and (a == 5) == text.startswith("e_5 = 5")
    assert b - a + 1 == len(text.rstrip("\n").split("\n")), (a, b, text)
    assert page.evaluate(MARKED) == list(range(a, b + 1))


def test_a_drag_that_ends_below_the_last_line_goes_to_the_last_line(page, server, session):
    open_code(page, server, lines=12)
    scroll = page.locator("#edScroll").bounding_box()
    last = page.locator("#gutter [data-ln='12']").bounding_box()
    assert scroll["y"] + scroll["height"] - 40 > last["y"] + last["height"], "there is room under the code"
    x, _ = at(page, 9, 3)
    drag(page, (9, 3), (x + 30.0, scroll["y"] + scroll["height"] - 40))
    wait_lines(page, 9, 12)
    assert bar(page) == ("L 9–12", "Add lines")


def test_a_drag_that_ends_outside_the_window_uses_what_is_inside_the_code(page, server, session):
    open_code(page, server)
    x, _ = at(page, 5, 4)
    drag(page, (5, 4), (x, -40.0))
    wait_lines(page, 1, 5)


def test_a_drag_that_starts_outside_the_code_selects_no_lines(page, server, session):
    open_code(page, server)
    crumbs = page.locator("#editor .crumbs").bounding_box()
    x, y = at(page, 6, 4)
    page.mouse.move(crumbs["x"] + 4, crumbs["y"] + crumbs["height"] / 2)
    page.mouse.down()
    page.mouse.move(x, y, steps=6)
    page.mouse.up()
    page.wait_for_timeout(200)  # (anything that would select has had its chance)
    assert page.evaluate(SEL) is None and bar(page) == ("40 lines", "Add to chat")


def test_markdown_in_preview_and_edit_mode_have_no_lines_to_select(page, server, session):
    (server.repo / "NOTES.md").write_text("".join(f"note {i}\n\n" for i in range(1, 9)))
    open_app(page)
    page.evaluate("openFile('NOTES.md', null, 'preview')")
    body = page.locator("#docBody p", has_text="note 3")
    body.dblclick()
    page.wait_for_timeout(200)
    assert page.evaluate(SEL) is None
    page.evaluate("openFile('Makefile')")
    page.locator("#fEdit").click()
    wait_editor(page)
    editor = page.locator("#codeEdit").bounding_box()
    page.mouse.dblclick(editor["x"] + 80, editor["y"] + 10)
    page.wait_for_timeout(200)
    assert page.evaluate(SEL) is None  # Edit mode: the editor's selection is for editing


# -- how dragged lines clear ---------------------------------------------------------------------------------------


def test_a_click_in_the_code_clears_lines_that_came_from_a_drag(page, server, session):
    open_code(page, server)
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    page.mouse.click(*at(page, 20, 3))
    wait_no_lines(page)
    assert bar(page) == ("40 lines", "Add to chat")
    assert page.evaluate(MARKED) == [] and page.locator("#codeWrap .line-hl").count() == 0
    # A click on the selected text itself: the browser lets go of the selection only after the mouse is up.
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    page.mouse.click(*at(page, 7, 4))
    wait_no_lines(page)
    assert page.evaluate(PAGE_SELECTION) == ""


def test_escape_clears_dragged_lines_and_the_selection_but_not_from_the_message_box(page, server, session):
    open_code(page, server)
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    page.focus("#input")
    page.keyboard.press("Escape")  # Escape here is the message box's (it closes the @ list)
    page.wait_for_timeout(200)
    assert page.evaluate(SEL) == [5, 10]
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    page.keyboard.press("Escape")
    wait_no_lines(page)
    assert page.evaluate(PAGE_SELECTION) == "" and bar(page) == ("40 lines", "Add to chat")


def test_lines_chosen_from_the_line_numbers_stay_through_a_click_and_escape(page, server, session):
    open_code(page, server)
    page.click("#gutter [data-ln='3']")
    page.click("#gutter [data-ln='6']", modifiers=["Shift"])
    wait_lines(page, 3, 6)
    page.mouse.click(*at(page, 20, 3))
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert page.evaluate(SEL) == [3, 6] and bar(page) == ("L 3–6", "Add lines")
    # A range you dragged and then extended from the numbers is one from the numbers.
    drag(page, (10, 2), (11, 4))
    wait_lines(page, 10, 11)
    page.click("#gutter [data-ln='14']", modifiers=["Shift"])
    wait_lines(page, 10, 14)
    page.mouse.click(*at(page, 20, 3))
    page.wait_for_timeout(200)
    assert page.evaluate(SEL) == [10, 14]


def test_dragged_lines_come_back_after_a_reload_and_a_click_still_clears_them(page, server, session):
    open_code(page, server)
    page.mouse.dblclick(*at(page, 7, 2))  # a stray double-click
    wait_lines(page, 7, 7)
    wait_saved(page)
    reload(page)
    page.locator("#editor code", has_text="value_40").wait_for()
    assert page.evaluate(MARKED) == [7] and bar(page) == ("L 7", "Add lines")
    page.mouse.click(*at(page, 20, 3))
    wait_no_lines(page)
    assert page.evaluate(MARKED) == []


# -- 1.3 and the listbox (keyboard-access) ------------------------------------------------------------------------


def test_the_line_numbers_say_what_a_click_does_and_keep_their_name(page, server, session):
    open_code(page, server)
    assert page.get_attribute("#gutter", "title") == TIP
    named = page.get_by_role("listbox", name="Line numbers", exact=True)  # the tooltip describes; it doesn't rename
    assert named.count() == 1 and named.get_attribute("id") == "gutter"


def test_the_line_numbers_stay_a_listbox_that_knows_what_is_selected(page, server, session):
    open_code(page, server)
    page.focus("#gutter")
    for _ in range(5):
        page.keyboard.press("ArrowDown")  # the list is on line 6
    assert page.get_attribute("#ln-6", "aria-selected") == "false"
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    page.wait_for_function("() => document.querySelector('#ln-6')?.getAttribute('aria-selected') === 'true'")
    assert page.get_attribute("#gutter", "aria-activedescendant") == "ln-6"  # still the same list, on the same line
    page.focus("#gutter")
    for _ in range(6):
        page.keyboard.press("ArrowDown")
    page.keyboard.press("Shift+Enter")  # Shift extends what the drag selected, as it does what a click selected
    wait_lines(page, 5, 12)
    page.wait_for_function("() => document.querySelector('#ln-12')?.getAttribute('aria-selected') === 'true'")
    page.keyboard.press(" ")
    wait_lines(page, 12, 12)
    drag(page, (2, 1), (3, 4))
    wait_lines(page, 2, 3)
    page.wait_for_function("() => document.querySelector('#ln-12')?.getAttribute('aria-selected') === 'false'")
    assert page.get_attribute("#gutter", "role") == "listbox" and page.get_attribute("#gutter", "title") == TIP


# -- 1.2: ⌘L -----------------------------------------------------------------------------------------------------------


def test_mod_l_puts_the_selected_lines_in_the_message_box_once(page, server, session):
    open_code(page, server)
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    press_l(page)
    assert page.input_value("#input") == "@long.py:5-10 "
    page.mouse.click(*at(page, 20, 3))  # focus leaves the box (and the dragged lines clear)
    wait_no_lines(page)
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    press_l(page)
    assert page.input_value("#input") == "@long.py:5-10 ", "pressed again, the reference isn't added again"
    page.keyboard.press("ControlOrMeta+l")  # and with focus already in the box
    page.wait_for_timeout(200)
    assert page.input_value("#input") == "@long.py:5-10 "


def test_mod_l_adds_to_what_is_typed_and_names_one_line_without_a_range(page, server, session):
    open_code(page, server)
    page.fill("#input", "why is this here?")
    page.click("#gutter [data-ln='7']")  # lines from the numbers are the same lines
    wait_lines(page, 7, 7)
    press_l(page)
    assert page.input_value("#input") == "why is this here? @long.py:7 "
    page.click("#gutter [data-ln='9']", modifiers=["Shift"])
    wait_lines(page, 7, 9)
    press_l(page)  # other lines are another reference
    assert page.input_value("#input") == "why is this here? @long.py:7 @long.py:7-9 "


def test_mod_l_with_no_lines_selected_only_focuses_the_message_box(page, server, session):
    open_code(page, server)
    page.evaluate("() => document.querySelector('.ide').classList.add('no-chat')")
    press_l(page)
    assert page.input_value("#input") == ""
    assert page.evaluate("() => !document.querySelector('.ide').classList.contains('no-chat')")


def test_mod_l_on_the_review_tab_and_in_edit_mode_only_focuses(page, server, session):
    change = server.store.add_proposal(session.id, "Makefile", "echo eval", "echo evaluate", "say more")
    open_code(page, server)
    page.click("#gutter [data-ln='4']")
    wait_lines(page, 4, 4)
    page.evaluate("(id) => openReview(id)", change.id)
    page.locator(".rv-item").first.wait_for()
    assert page.evaluate("() => state.tabs.find((t) => t.id === state.active).sel") == change.id  # an id, not lines
    press_l(page)
    assert page.input_value("#input") == ""
    page.click("#editorTabs [data-tab='file:long.py']")
    page.locator("#fEdit").click()
    wait_editor(page)
    press_l(page)
    assert page.input_value("#input") == "", "in Edit mode the selection is for editing"


def test_the_palettes_command_does_what_mod_l_does(page, server, session):
    open_code(page, server)
    drag(page, (5, 2), (6, 6))
    wait_lines(page, 5, 6)
    open_palette(page, ">focus chat")
    assert listed(page) == [WHAT_L_DOES]
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.activeElement === document.querySelector('#input')")
    assert page.input_value("#input") == "@long.py:5-6 "
    open_palette(page, ">focus chat")
    listed(page)
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('#palette').hidden"
                           " && document.activeElement === document.querySelector('#input')")
    assert page.input_value("#input") == "@long.py:5-6 "


@pytest.mark.parametrize("name, written", [("plain.py", "@plain.py:5-10 "), ("with spaces.py", '@"with spaces.py":5-10 ')])
def test_the_reference_attaches_those_lines_from_add_lines_and_from_mod_l(page, server, session, name, written):
    # Add lines used to write @"with spaces.py:5-10" (and @"plain.py:5-10"): a file of that name doesn't exist, so the
    # lines were never attached.
    open_code(page, server, name=name)
    drag(page, (5, 2), (10, 6))
    wait_lines(page, 5, 10)
    page.click("#fAdd")
    assert page.input_value("#input") == written
    page.fill("#input", "")
    press_l(page)
    assert page.input_value("#input") == written
    press_l(page)
    assert page.input_value("#input") == written
    page.press("#input", "Enter")
    page.locator(".msg.assistant").first.wait_for()
    sent = next(b["text"] for b in server.llm.calls[-1]["messages"][-1]["content"] if "attached_files" in b["text"])
    assert f'<file path="{name}" lines="5-10">' in sent and "value_10 = 10" in sent and "value_11" not in sent


def test_the_welcome_page_says_what_mod_l_does(page, server, session):
    open_app(page)
    page.locator(".welcome .kbd-grid").wait_for()
    assert WHAT_L_DOES in page.locator(".welcome .kbd-grid span").all_text_contents()
