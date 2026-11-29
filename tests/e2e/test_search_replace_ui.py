"""Spec search-replace: the Search view's switches (task 1) and replace as changes to review (task 2)."""

import json

import pytest
from test_keyboard_access_ui import LISTEN, audit, focus_is, tab_to, wait_said
from uihelpers import open_app, type_in_editor, wait_editor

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
  return { parts: parts.length, switches: sw.length, allIn: parts.every(inView), switchesInBox: sw.every((s) => s.left >= box.left && s.right <= box.right
             && s.top >= box.top && s.bottom <= box.bottom),
           textRoom: Math.round(Math.min(...sw.map((s) => s.left)) - box.left),
           side: Math.round(document.querySelector('.sidebar').getBoundingClientRect().width) }; }"""


@pytest.mark.parametrize("side", [180, 200])
def test_the_box_its_switches_and_replace_fit_a_narrow_sidebar(page, server, session, side):
    page.set_viewport_size({"width": 1024, "height": 700})
    page.add_init_script(f"localStorage.setItem('cp--sidebar-w', '{side}px')")
    open_app(page)
    search_view(page)
    open_replace(page)
    got = page.evaluate(FITS)
    assert got["parts"] == 7, got  # the box, three switches, the chevron, the Replace field and its button
    assert got["switches"] == 3 and got["allIn"] and got["switchesInBox"] and 180 <= got["side"] <= side, got
    assert got["textRoom"] >= 60, got  # room to see what you typed


def test_switch_state_is_kept_as_one_record(page, server, session):
    open_app(page)
    search_view(page)
    page.click(SWITCHES["regex"])
    saved = json.loads(page.evaluate("() => localStorage.getItem('cp-search')"))
    assert saved["regex"] is True and saved["case"] is False and saved["word"] is False


# -- task 2.3: replace, as changes to review -------------------------------------------------------------------------

CORE = "def add(a, b):\n    return a - b\n"
TEST = "from agent.core import add\n\ndef test_add():\n    assert add(1, 2) == 3\n"


def open_replace(page):
    if page.get_attribute("#replaceToggle", "aria-expanded") != "true":
        page.click("#replaceToggle")
    page.locator("#replaceInput").wait_for()


def preview(page, text, with_):
    """Type the search and the replacement, wait for the results, and press Preview replace: its answer."""
    search(page, text)
    page.wait_for_function("() => document.querySelector('#grepResults .grep-hit')")
    open_replace(page)
    page.fill("#replaceInput", with_)
    with page.expect_response(lambda r: r.url.endswith("/replace")) as answer:
        page.click("#replaceBtn")
    settled(page)
    return answer.value.json()


def toasts(page):
    return page.evaluate("() => [...document.querySelectorAll('.toast')].map((t) => t.firstChild.textContent)")


def pick(page, name):
    """Select a change in the Review list by its file name."""
    page.evaluate("""(n) => [...document.querySelectorAll('.rv-item')]
      .find((r) => r.querySelector('.rv-name span').textContent === n).click()""", name)
    page.wait_for_function("(n) => document.querySelector('.rv-main .crumbs b').textContent.endsWith(n)", arg=name)


def review_rows(page):
    return page.evaluate("""() => [...document.querySelectorAll('.rv-item')].map((r) =>
      [r.querySelector('.rv-name span').textContent, r.querySelector('.status').textContent])""")


def test_preview_replace_opens_review_with_one_change_per_file_and_writes_nothing(page, server, session):
    open_app(page)
    search_view(page)
    d = preview(page, "add", "plus")
    page.wait_for_function("() => state.active === 'review'")
    assert review_rows(page) == [["core.py", "pending"], ["test_core.py", "pending"]]
    assert page.text_content(".rv-main .rv-reason") == 'Replace "add" with "plus"'
    assert "4 changes in 2 files to review" in toasts(page) and (d["files"], d["matches"]) == (2, 4)
    assert (server.repo / "agent/core.py").read_text() == CORE and (server.repo / "tests/test_core.py").read_text() == TEST
    assert page.text_content("#reviewBar .rb-changes b") == "2 changes"
    # Yours, not codepilot's: not a row in the chat, nor in Progress; the Changes view lists them.
    assert page.locator("#transcript .card.prop, #progressList .card.prop").count() == 0
    page.evaluate("setView('changes')")
    assert page.text_content("#proposalsHead") == "Waiting for review"
    assert page.locator("#proposalList .row").count() == 2


def test_apply_all_writes_and_undo_restores(page, server, session):
    open_app(page)
    search_view(page)
    preview(page, "add", "plus")
    page.click("#rbApplyAll")
    page.wait_for_function("() => [...state.proposals.values()].every((p) => p.status === 'applied')")
    assert (server.repo / "agent/core.py").read_text() == CORE.replace("add", "plus")
    assert (server.repo / "tests/test_core.py").read_text() == TEST.replace("add", "plus")
    pick(page, "core.py")
    page.click(".rv-main [data-revert]")
    page.wait_for_function("() => [...state.proposals.values()].some((p) => p.status === 'reverted')")
    assert (server.repo / "agent/core.py").read_text() == CORE


def test_a_second_preview_supersedes_the_first(page, server, session):
    open_app(page)
    search_view(page)
    first = preview(page, "add", "plus")
    preview(page, "add", "sum")
    status = page.evaluate("() => Object.fromEntries([...state.proposals.values()].map((p) => [p.id, p.status]))")
    assert [status[str(p["id"])] for p in first["proposals"]] == ["superseded", "superseded"]
    assert sorted(status.values()) == ["pending", "pending", "superseded", "superseded"]
    assert page.text_content("#reviewBar .rb-changes b") == "2 changes"


def test_files_that_cant_be_changed_are_named_with_why(page, server, session):
    (server.repo / "latin.txt").write_bytes("add caf\xe9\n".encode("latin-1"))
    open_app(page)
    page.evaluate("openFile('agent/core.py')")
    page.locator("#fEdit").click()
    wait_editor(page)
    type_in_editor(page, "# unsaved\n")
    page.wait_for_function("() => state.tabs.find((t) => t.id === 'file:agent/core.py')?.dirty")
    search_view(page)
    d = preview(page, "add", "plus")
    assert [p["path"] for p in d["proposals"]] == ["tests/test_core.py"]
    rows = page.evaluate("""() => [...document.querySelectorAll('#replaceSkipped .rs-row')]
      .map((r) => [r.querySelector('.name').textContent, r.querySelector('.why').textContent])""")
    assert rows == [["agent/core.py", "has unsaved edits in the editor"], ["latin.txt", "not UTF-8 text (byte 7 is 0xe9)"]]
    assert "2 files not changed" in page.text_content("#replaceSkipped")


def test_preview_uses_the_text_and_switches_as_they_are_when_pressed(page, server, session):
    open_app(page)
    search_view(page)
    open_replace(page)
    page.fill("#replaceInput", "Z")
    search(page, "ad")
    page.wait_for_function("() => document.querySelector('#grepResults .grep-hit')")
    page.click(SWITCHES["word"])  # pressed straight away: no search has answered for these yet
    page.fill("#grepInput", "add")
    with page.expect_request(lambda r: r.url.endswith("/replace")) as sent:
        page.click("#replaceBtn")
    body = json.loads(sent.value.post_data)
    assert (body["q"], body["with"], body["word"], body["case"], body["regex"]) == ("add", "Z", True, False, False)


def test_preview_replace_is_disabled_without_text_or_results(page, server, session):
    open_app(page)
    search_view(page)
    open_replace(page)
    assert page.is_disabled("#replaceBtn")
    search(page, "nothing matches this")
    wait_status(page, "No results")
    assert page.is_disabled("#replaceBtn")
    search(page, "add")
    page.wait_for_function("() => !document.querySelector('#replaceBtn').disabled")


def test_when_the_list_stops_the_status_and_toast_say_replace_covers_every_file(page, server, session):
    (server.repo / "many.txt").write_text("needle\n" * 320)
    open_app(page)
    search_view(page)
    open_replace(page)
    search(page, "needle")
    wait_status(page, "the list stops at 300; Preview replace covers every match")
    preview(page, "needle", "pin")
    assert any(t.startswith("320 changes in 1 file to review") and "more than the list shows" in t for t in toasts(page))


def test_with_auto_apply_ticked_a_preview_still_writes_nothing(page, server, session):
    open_app(page)
    page.check("#autoApply")
    page.wait_for_function("() => state.session")
    search_view(page)
    d = preview(page, "add", "plus")
    assert {p["status"] for p in d["proposals"]} == {"pending"}
    assert (server.repo / "agent/core.py").read_text() == CORE


def test_your_replacement_neither_holds_up_nor_starts_continuing_after_review(page, server, session):
    from test_keyboard_access_ui import send, wait_idle
    open_app(page)
    send(page, "fix it")  # codepilot's change to agent/core.py, waiting
    wait_idle(page)
    search_view(page)
    preview(page, "test_add", "test_sum")  # yours, to tests/test_core.py
    calls = len(server.llm.calls)
    page.locator("#transcript .card.prop [data-apply]").click()  # only codepilot's
    page.locator(".wait-row.approved", has_text="Continuing after your review").wait_for()  # yours didn't hold it up
    wait_idle(page)
    assert len(server.llm.calls) == calls + 1
    page.click("#rbApplyAll")  # now yours: nothing of codepilot's was waiting, so it doesn't carry on
    page.wait_for_function("() => [...state.proposals.values()].every((p) => p.status === 'applied')")
    settled(page)
    assert page.locator(".wait-row.approved").count() == 1 and len(server.llm.calls) == calls + 1


def test_apply_all_applies_codepilots_change_first_and_offers_to_preview_yours_again(page, server, session):
    from test_keyboard_access_ui import send, wait_idle
    open_app(page)
    search_view(page)
    preview(page, "add", "plus")  # yours, first: agent/core.py and tests/test_core.py
    send(page, "fix it")  # then codepilot's: a - b becomes a + b in agent/core.py
    wait_idle(page)
    page.click("#rbApplyAll")
    page.locator(".toast", has_text="went out of date").wait_for()
    assert (server.repo / "agent/core.py").read_text() == "def add(a, b):\n    return a + b\n"  # codepilot's, first
    assert (server.repo / "tests/test_core.py").read_text() == TEST.replace("add", "plus")
    note = page.locator(".toast", has_text="went out of date").first
    assert note.text_content().startswith("Your replacement went out of date in agent/core.py: codepilot's change "
                                          "to it was applied first")
    assert "out of date" in page.text_content("#replaceNote") and page.locator("#replaceAgain").is_visible()
    with page.expect_response(lambda r: r.url.endswith("/replace")) as answer:
        note.locator(".toast-act", has_text="Preview again").click()
    [again] = answer.value.json()["proposals"]
    assert again["path"] == "agent/core.py" and "+def plus(a, b):" in again["diff"] and "a + b" in again["diff"]
    assert (server.repo / "agent/core.py").read_text() == "def add(a, b):\n    return a + b\n"  # still a preview


def test_a_change_made_since_the_preview_says_so_with_preview_again(page, server, session):
    open_app(page)
    search_view(page)
    preview(page, "add", "plus")
    (server.repo / "agent/core.py").write_text(CORE + "# edited elsewhere\n")
    page.expected_errors.append("409 (Conflict)")
    pick(page, "core.py")
    page.click(".rv-main [data-apply]")
    toast = page.locator(".toast.err", has_text="changed since your preview")
    toast.wait_for()
    assert toast.locator(".toast-act").text_content() == "Preview again"
    page.wait_for_function("() => [...state.proposals.values()].some((p) => p.status === 'outdated')")
    page.locator("#replaceAgain").wait_for()


def test_a_waiting_preview_doesnt_pause_a_spec_run(page, server, session):
    from test_spec_run_card_ui import RAN, cards, open_spec, spec
    from test_cost_ui import wait_idle
    server.store.add_proposal(session.id, "Makefile", "eval-bedrock", "eval", 'Replace "eval-bedrock" with "eval"',
                              source="user")
    spec(server, "Read first", "Left undone")
    open_spec(page, server, session)
    page.click("#spAll")
    page.locator("#progressList .spec-card:not(.live)").wait_for()
    wait_idle(page)
    assert cards(page)[0]["items"] == RAN  # task 1 done, not "waiting for your review"


def test_a_replacement_in_an_added_folder_lands_there_and_undo_restores_it(page, server, session, tmp_path):
    api = tmp_path / "api"
    api.mkdir()
    (api / "app.py").write_text("PORT = 8000\n")
    server.store.update_session(session.id, folders=[str(api)])
    open_app(page)
    search_view(page)
    page.click(SWITCHES["case"])
    d = preview(page, "PORT", "HTTP_PORT")
    assert [p["path"] for p in d["proposals"]] == [str(api.resolve() / "app.py")]
    page.click("#rbApplyAll")
    page.wait_for_function("() => [...state.proposals.values()].every((p) => p.status === 'applied')")
    assert (api / "app.py").read_text() == "HTTP_PORT = 8000\n"
    page.click(".rv-main [data-revert]")
    page.wait_for_function("() => [...state.proposals.values()].every((p) => p.status === 'reverted')")
    assert (api / "app.py").read_text() == "PORT = 8000\n"


def test_the_replace_panel_by_keyboard_and_remembered(page, server, session):
    open_app(page)
    search_view(page)
    tab_to(page, "#replaceToggle", key="Shift+Tab")
    assert page.get_attribute("#replaceToggle", "aria-label") == "Replace"
    page.keyboard.press("Enter")
    assert page.get_attribute("#replaceToggle", "aria-expanded") == "true"
    page.wait_for_function("() => document.activeElement?.id === 'replaceInput'")
    page.keyboard.type("plus")
    search(page, "add")
    page.wait_for_function("() => !document.querySelector('#replaceBtn').disabled")
    page.focus("#replaceInput")
    with page.expect_response(lambda r: r.url.endswith("/replace")):
        page.keyboard.press("Enter")  # Enter in the field previews
    page.evaluate("setView('search')")
    audit(page, "Search with Replace open and a preview made")
    page.reload()
    open_app(page, wait_tree=False)
    assert page.get_attribute("#replaceToggle", "aria-expanded") == "true"
