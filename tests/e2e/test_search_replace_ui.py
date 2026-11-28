"""Spec search-replace: the Search view's switches (task 1) and replace as changes to review (task 2)."""

import json

import pytest
from test_keyboard_access_ui import LISTEN, audit, focus_is, tab_to, wait_said
from uihelpers import open_app

SWITCHES = {"case": "#grepCase", "word": "#grepWord", "regex": "#grepRegex"}


def search_view(page):
    page.evaluate("setView('search')")
    page.locator("#grepInput").wait_for()


def search(page, text):
    page.fill("#grepInput", text)


def wait_status(page, text):
    page.wait_for_function("(t) => document.querySelector('#grepStatus').textContent.includes(t)", arg=text)


def shown(page, path=None):
    """Each hit as drawn: (path, line, its text, the marked parts)."""
    return page.evaluate("""(p) => [...document.querySelectorAll('#grepResults .grep-hit')]
      .filter((h) => !p || h.dataset.gpath === p)
      .map((h) => [h.dataset.gpath, +h.dataset.gline, h.querySelector('.ht').textContent,
                   [...h.querySelectorAll('mark')].map((m) => m.textContent)])""", path)


def wait_hits(page, n, path=None):
    page.wait_for_function("""([n, p]) => !document.querySelector('#grepStatus').textContent.startsWith('Searching')
      && [...document.querySelectorAll('#grepResults .grep-hit')].filter((h) => !p || h.dataset.gpath === p).length === n""",
                           arg=[n, path])
    return shown(page, path)


def answered(page, action, path=None):
    """Do something that searches again, and return the hits drawn from that search's answer."""
    with page.expect_response(lambda r: "/grep?" in r.url) as answer:
        action()
    answer.value.finished()
    settled(page)
    return shown(page, path)


def pressed(page, which):
    return page.get_attribute(SWITCHES[which], "aria-pressed")


# -- task 1.2: three switches beside the box -------------------------------------------------------------------------


def test_with_every_switch_off_the_text_is_literal_and_ignores_case(page, server, session):
    (server.repo / "x.txt").write_text("axb\nA.B\na.b\n")
    open_app(page)
    search_view(page)
    assert [pressed(page, w) for w in SWITCHES] == ["false", "false", "false"]
    search(page, "a.b")
    assert wait_hits(page, 2, "x.txt") == [["x.txt", 2, "A.B", ["A.B"]], ["x.txt", 3, "a.b", ["a.b"]]]


def test_each_switch_changes_the_results_and_says_its_state(page, server, session):
    (server.repo / "x.txt").write_text("axb\nA.B\na.b\nadded add\n")
    open_app(page)
    search_view(page)
    search(page, "a.b")
    wait_hits(page, 2, "x.txt")
    page.click(SWITCHES["case"])
    assert pressed(page, "case") == "true"
    assert wait_hits(page, 1, "x.txt") == [["x.txt", 3, "a.b", ["a.b"]]]
    page.click(SWITCHES["case"])
    page.click(SWITCHES["regex"])
    assert pressed(page, "case") == "false" and pressed(page, "regex") == "true"
    assert [h[2] for h in wait_hits(page, 3, "x.txt")] == ["axb", "A.B", "a.b"]
    page.click(SWITCHES["regex"])
    search(page, "add")
    wait_hits(page, 1, "x.txt")
    assert answered(page, lambda: page.click(SWITCHES["word"]), "x.txt") == [["x.txt", 4, "added add", ["add"]]]
    assert pressed(page, "word") == "true"  # (not the start of "added")


def test_the_highlight_is_exactly_what_matched(page, server, session):
    (server.repo / "agent" / "core.py").write_text("def add(a, b):\n    return a - b + ADD(b, a) + add\n")
    open_app(page)
    search_view(page)
    search(page, "add")
    hits = wait_hits(page, 2, "agent/core.py")
    # The line is shown without its indent, and every match on it is marked, in the case it has in the file.
    assert hits[1] == ["agent/core.py", 2, "return a - b + ADD(b, a) + add", ["ADD", "add"]]
    page.click(SWITCHES["regex"])
    search(page, r"a\s*-\s*b")
    assert wait_hits(page, 1, "agent/core.py") == [["agent/core.py", 2, "return a - b + ADD(b, a) + add", ["a - b"]]]


@pytest.mark.parametrize("before", [60, 2000])  # a line wider than the sidebar, and one cut by the server
def test_a_match_far_along_a_line_is_in_view(page, server, session, before):
    (server.repo / "data.py").write_text("x = [" + "1, " * (before // 3) + "needle]\n")
    open_app(page)
    search_view(page)
    search(page, "needle")
    [hit] = wait_hits(page, 1, "data.py")
    assert hit[3] == ["needle"] and hit[2].startswith("…")
    seen = page.evaluate("""() => { const h = document.querySelector('.grep-hit[data-gpath="data.py"]').getBoundingClientRect(),
      m = document.querySelector('.grep-hit[data-gpath="data.py"] mark').getBoundingClientRect();
      return m.left >= h.left && m.right <= h.right; }""")
    assert seen


def test_a_bad_expression_is_said_under_the_box_and_nothing_is_searched(page, server, session):
    open_app(page)
    search_view(page)
    page.evaluate(LISTEN)
    page.click(SWITCHES["regex"])
    calls = []
    page.on("request", lambda r: calls.append(r.url) if "/grep?" in r.url else None)
    page.expected_errors.append("400 (Bad Request)")
    search(page, "add((")
    wait_status(page, "Not a valid regular expression")
    assert "missing )" in page.text_content("#grepStatus")
    assert page.evaluate("() => document.querySelector('#grepStatus').classList.contains('err')")
    assert page.get_attribute("#grepInput", "aria-invalid") == "true"
    assert page.locator("#grepResults .grep-hit").count() == 0
    wait_said(page, "srPolite", page.text_content("#grepStatus"))  # announced
    page.click(SWITCHES["regex"])  # the same text, literally: fine
    wait_status(page, "No results")
    assert page.get_attribute("#grepInput", "aria-invalid") is None


def test_an_expression_that_only_matches_empty_text_says_why_it_finds_nothing(page, server, session):
    open_app(page)
    search_view(page)
    page.click(SWITCHES["regex"])
    search(page, "^")
    wait_status(page, "matches empty text")


def test_the_switches_are_remembered_after_a_reload(page, server, session):
    (server.repo / "x.txt").write_text("Add\nadd\n")
    open_app(page)
    search_view(page)
    page.click(SWITCHES["case"])
    page.click(SWITCHES["word"])
    page.reload()
    open_app(page, wait_tree=False)  # (the Search view is still the one open)
    search_view(page)
    assert [pressed(page, w) for w in SWITCHES] == ["true", "true", "false"]
    search(page, "add")
    assert wait_hits(page, 1, "x.txt") == [["x.txt", 2, "add", ["add"]]]


def test_the_switches_are_buttons_you_reach_by_keyboard(page, server, session):
    open_app(page)
    search_view(page)
    assert focus_is(page, "#grepInput")
    tab_to(page, SWITCHES["case"])
    assert page.get_attribute(SWITCHES["case"], "aria-label") == "Match case"
    page.keyboard.press("Space")
    assert pressed(page, "case") == "true"
    page.keyboard.press("Tab")
    assert focus_is(page, SWITCHES["word"]) and page.get_attribute(SWITCHES["word"], "aria-label") == "Whole word"
    page.keyboard.press("Tab")
    assert focus_is(page, SWITCHES["regex"])
    assert page.get_attribute(SWITCHES["regex"], "aria-label") == "Regular expression"
    search(page, "return")
    page.locator(".grep-hit").first.wait_for()
    audit(page, "Search with its switches and hits")


def settled(page):
    """The page has handled what it has received (an answer's body is read a task or two after it arrives)."""
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")


def release(page, route):
    with page.expect_response(lambda r: r.request == route.request) as answer:
        route.continue_()
    answer.value.finished()
    settled(page)


def test_a_late_answer_never_replaces_a_newer_one(page, server, session):
    (server.repo / "x.txt").write_text("first\nsecond\n")
    open_app(page)
    search_view(page)
    held = []
    page.route("**/grep?*", lambda route: held.append(route) if "q=first" in route.request.url else route.continue_())
    with page.expect_request(lambda r: "q=first" in r.url):
        search(page, "first")
    search(page, "second")
    assert wait_hits(page, 1, "x.txt") == [["x.txt", 2, "second", ["second"]]]
    release(page, held[0])
    assert shown(page, "x.txt") == [["x.txt", 2, "second", ["second"]]]
    assert page.text_content("#grepStatus").startswith("1 result")


def test_a_late_answer_isnt_drawn_after_a_session_switch(page, server, session, tmp_path):
    other_repo = tmp_path / "elsewhere"
    other_repo.mkdir()
    (other_repo / "y.txt").write_text("nothing here\n")
    other = server.store.create_session(str(other_repo), "main")
    server.store.update_session(session.id, title="here")  # the newest: it opens first
    (server.repo / "x.txt").write_text("needle\n")
    open_app(page)
    assert page.evaluate("() => state.sid") == session.id
    search_view(page)
    held = []
    page.route("**/grep?*", lambda route: held.append(route) if not held else route.continue_())
    with page.expect_request(lambda r: "/grep?" in r.url):
        search(page, "needle")
    page.evaluate("(sid) => openSession(sid)", other.id)
    page.wait_for_function("(sid) => state.sid === sid && state.workspace", arg=other.id)
    wait_status(page, "No results")  # the box's text, searched again in this session
    release(page, held[0])
    assert shown(page) == [] and page.text_content("#grepStatus") == "No results"


def test_the_status_says_when_the_list_stops(page, server, session):
    (server.repo / "many.txt").write_text("needle\n" * 320)
    open_app(page)
    search_view(page)
    search(page, "needle")
    wait_status(page, "the list stops at 300")
    assert page.locator("#grepResults .grep-hit").count() == 300


# The box, its switches (and, once there, the chevron, the Replace field and its button) inside the view, on one line.
FITS = """() => { const view = document.querySelector('[data-view=search] .view-body').getBoundingClientRect();
  const inView = (r) => r.left >= view.left - 0.5 && r.right <= view.right + 0.5;
  const box = document.querySelector('#grepInput').getBoundingClientRect();
  const parts = [...document.querySelectorAll('#grepInput, .grep-opts button, #replaceToggle, #replaceInput, #replaceBtn')]
    .filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect());
  const sw = [...document.querySelectorAll('.grep-opts button')].map((e) => e.getBoundingClientRect());
  return { switches: sw.length, allIn: parts.every(inView), switchesInBox: sw.every((s) => s.left >= box.left && s.right <= box.right
             && s.top >= box.top && s.bottom <= box.bottom),
           textRoom: Math.round(Math.min(...sw.map((s) => s.left)) - box.left),
           side: Math.round(document.querySelector('.sidebar').getBoundingClientRect().width) }; }"""


@pytest.mark.parametrize("side", [180, 200])
def test_the_box_and_its_switches_fit_a_narrow_sidebar(page, server, session, side):
    page.set_viewport_size({"width": 1024, "height": 700})
    page.add_init_script(f"localStorage.setItem('cp--sidebar-w', '{side}px')")
    open_app(page)
    search_view(page)
    got = page.evaluate(FITS)
    assert got["switches"] == 3 and got["allIn"] and got["switchesInBox"] and 180 <= got["side"] <= side, got
    assert got["textRoom"] >= 60, got  # room to see what you typed


def test_switch_state_is_kept_as_one_record(page, server, session):
    open_app(page)
    search_view(page)
    page.click(SWITCHES["regex"])
    saved = json.loads(page.evaluate("() => localStorage.getItem('cp-search')"))
    assert saved["regex"] is True and saved["case"] is False and saved["word"] is False
