"""Deleting a session can be found: besides the trash button that shows when you hover a row in the Sessions view, it's
on each row of the session switcher, in a session row's right-click menu, and a ⌘P command for the session you're in.
Each asks first, as the trash button does."""

from uihelpers import open_app

QUESTION = "Delete this session and its history?"


def other_session(server):
    s = server.store.create_session(str(server.repo), "main")
    server.store.update_session(s.id, title="An old session to delete")
    return s


def start(page, session):
    open_app(page)
    page.evaluate("(sid) => openSession(sid)", session.id)  # (the newest would open: here, the one made for the test)
    page.wait_for_function("(sid) => state.sid === sid", arg=session.id)


def answering(page, yes=True):
    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.accept() if yes else d.dismiss()))
    return asked


def gone(page, sid):
    page.wait_for_function("(sid) => !(state.sessionList || []).some((s) => s.id === sid)", arg=sid)


def test_each_row_of_the_switcher_deletes_its_session(page, server, session):
    old = other_session(server)
    start(page, session)
    page.click("#chatTitleBtn")
    row = page.locator(f"#sessPopList .sess-opt[data-id='{old.id}']")
    row.hover()
    asked = answering(page)
    row.locator("[data-sess-del]").click()
    gone(page, old.id)
    assert asked == [QUESTION]
    assert page.locator(f"#sessPopList .sess-opt[data-id='{old.id}']").count() == 0  # (the switcher is redrawn)
    assert page.evaluate("state.sid") == session.id and not server.store.has_session(old.id)  # you stay where you were


def test_a_session_rows_right_click_menu_deletes_it(page, server, session):
    old = other_session(server)
    start(page, session)
    page.evaluate("setView('sessions')")
    page.click(f".session[data-id='{old.id}']", button="right")
    asked = answering(page)
    page.locator("#ctxMenu .mi span", has_text="Delete session").click()
    gone(page, old.id)
    assert asked == [QUESTION] and page.evaluate("state.sid") == session.id


def test_a_command_deletes_the_session_youre_in(page, server, session):
    other_session(server)
    start(page, session)
    page.keyboard.press("ControlOrMeta+Shift+p")
    page.keyboard.type("delete this session")
    asked = answering(page)
    page.keyboard.press("Enter")
    gone(page, session.id)
    assert asked == [QUESTION] and page.evaluate("state.sid") is None and not server.store.has_session(session.id)


def test_saying_no_deletes_nothing(page, server, session):
    old = other_session(server)
    start(page, session)
    page.click("#chatTitleBtn")
    page.locator(f"#sessPopList .sess-opt[data-id='{old.id}']").hover()
    asked = answering(page, yes=False)
    page.locator(f"#sessPopList .sess-opt[data-id='{old.id}'] [data-sess-del]").click()
    page.wait_for_function("() => true")
    assert asked == [QUESTION] and server.store.has_session(old.id)
    assert page.evaluate("state.sid") == session.id  # (nor opened it)
