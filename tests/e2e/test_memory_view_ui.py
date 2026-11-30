"""A Memory view you can scan (spec chat-details, task 3): each section of Memory & context folds and the view remembers
which are open; at first the things you act on are open and the long lists are folded, each with a count; paths wrap
inside the sidebar. Asserted on state, focus and rectangles, never a font's width.

Already met before this task, and covered where it was built: the notes path is shown with `~`
(test_copy_ui.py::test_the_memory_view_is_compact_and_nothing_is_cut_off) and wraps inside the sidebar
(test_copy_ui.py::test_a_long_notes_path_wraps_inside_the_sidebar)."""

import json
import time

import pytest
from uihelpers import open_app

SECTIONS = ["memory", "summary", "notes", "allow", "usage", "checks", "modes", "skills", "steering"]
OPEN_AT_FIRST = ["memory", "summary", "notes", "allow", "usage"]
KEY = "cp-memory-open"
RULES = [{"tool": "run_command", "prefix": "ls"}, {"tool": "run_command", "prefix": "python -m platform"}]
OPENED = "() => [...document.querySelectorAll('#memoryView details.mem-sec')].filter((d) => d.open).map((d) => d.dataset.sec)"
STORED = f"() => localStorage.getItem('{KEY}')"


def open_memory(page):
    page.click("[data-view=memory]")
    page.locator("#memoryView details.mem-sec[data-sec=steering]").wait_for(state="attached")


def summary(page, key):
    return page.locator(f"#memoryView details.mem-sec[data-sec={key}] > summary")


def count(page, key):
    c = summary(page, key).locator(".mem-count")
    return c.text_content() if c.count() else None


def reload(page):
    page.reload()
    page.wait_for_function("() => document.querySelector('#sbProvider')?.textContent.length > 0")
    page.locator("#memoryView details.mem-sec[data-sec=steering]").wait_for(state="attached")


def toggle(page, key):
    summary(page, key).click()


def opened(page):
    return page.evaluate(OPENED)


def steering_docs(server):
    folder = server.repo / ".codepilot/steering"
    folder.mkdir(parents=True)
    (folder / "style.md").write_text("Use tabs.\n")  # always on, by default
    (folder / "api.md").write_text('---\ninclusion: fileMatch\nfileMatchPattern: "api/**"\n---\nREST only.\n')


# -- 3.1 and 3.2: folding sections, what's open at first, the counts -------------------------------------------------


def test_at_first_what_you_act_on_is_open_and_the_lists_are_folded_with_counts(page, server, session):
    server.agent.allow(session.id, RULES)
    steering_docs(server)
    open_app(page)
    open_memory(page)
    view = page.locator("#memoryView")
    assert view.locator(":scope > *").first.evaluate("(el) => el.matches('details.explain') && !el.open"), \
        "How memory works is still first, and folded"
    assert page.evaluate("() => [...document.querySelectorAll('#memoryView details.mem-sec')].map((d) => d.dataset.sec)") \
        == SECTIONS
    assert opened(page) == OPEN_AT_FIRST
    assert page.evaluate(STORED) is None, "drawing the first-use state stores nothing: only what you do is saved"
    info = page.evaluate("() => api(`/api/sessions/${state.sid}/workspace`)")
    assert count(page, "checks") == str(len(info["checks"]))
    assert count(page, "modes") == str(len(info["modes"])) and len(info["modes"]) > 1
    assert count(page, "skills") == str(len(info["skills"])) and len(info["skills"]) > 1
    assert count(page, "allow") == "2"
    assert count(page, "memory").endswith("%")
    assert [count(page, k) for k in ("summary", "notes", "usage")] == [None, None, None]
    # Steering counts the always-on docs, as the Steering view lists them (it also finds the user's own ~/.kiro ones).
    page.evaluate("setView('steering')")
    page.locator("#steeringView .row.steer").first.wait_for()
    always = page.locator("#steeringView .row.steer .incl.always").count()
    assert always >= 1 and page.locator("#steeringView .row.steer .incl.fileMatch").count() == 1
    open_memory(page)
    assert count(page, "steering") == str(always)


def test_a_fold_is_remembered_after_a_reload(page, server, session):
    open_app(page)
    open_memory(page)
    toggle(page, "notes")
    toggle(page, "modes")
    page.wait_for_function(f"() => ({STORED})()?.includes('modes')")
    assert json.loads(page.evaluate(STORED)) == ["memory", "summary", "allow", "usage", "modes"]
    reload(page)
    assert opened(page) == ["memory", "summary", "allow", "usage", "modes"]


def test_folding_works_by_keyboard(page, server, session):
    open_app(page)
    open_memory(page)
    summary(page, "skills").focus()
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('[data-sec=skills]').open")
    page.keyboard.press(" ")
    page.wait_for_function("() => !document.querySelector('[data-sec=skills]').open")
    assert page.evaluate("() => document.activeElement.parentElement.dataset.sec") == "skills"


@pytest.mark.parametrize("stored", ['"notes"', '{"notes": true}', "not json", '["notes", "gone"]', "[1, 2]", "null"])
def test_a_stored_value_that_isnt_a_list_of_sections_falls_back_to_the_first_use_state(page, server, session, stored):
    page.add_init_script(f"localStorage.setItem('{KEY}', {json.dumps(stored)})")
    open_app(page)
    open_memory(page)
    assert opened(page) == OPEN_AT_FIRST


def test_an_empty_list_folds_every_section(page, server, session):
    page.add_init_script(f"localStorage.setItem('{KEY}', '[]')")
    open_app(page)
    open_memory(page)
    assert opened(page) == []


# -- a redraw keeps what you did ---------------------------------------------------------------------------------


def taint(page):
    """A real event through the real renderer: reading outside content redraws Memory (policy.js)."""
    page.evaluate("() => render({ type: 'taint', sources: [{ kind: 'web', detail: 'docs for fastapi' }] })")


def usage(page):
    page.evaluate("() => render({ type: 'usage', usage: { inputTokens: 10, outputTokens: 5 }, seconds: 1, model: 'm' })")


def test_a_redraw_keeps_the_folds_the_scroll_and_the_focused_heading(page, server, session):
    server.agent.allow(session.id, RULES)
    page.set_viewport_size({"width": 1024, "height": 700})
    open_app(page)
    open_memory(page)
    for key in ("modes", "skills", "checks", "steering"):
        toggle(page, key)
    toggle(page, "notes")
    want = ["memory", "summary", "allow", "usage", "checks", "modes", "skills", "steering"]
    stored = json.dumps(want, separators=(",", ":"))
    page.wait_for_function(f"(s) => ({STORED})() === s", arg=stored)  # (each toggle event comes a task after its click)
    view = page.locator("#memoryView")
    assert view.evaluate("(v) => v.scrollHeight > v.clientHeight + 200"), "long enough to scroll"
    view.evaluate("(v) => { v.scrollTop = 160; }")
    # What you're looking at stays put on screen. (Not scrollTop: what is above it can grow, a note in a heading.)
    where = "(k) => document.querySelector(`[data-sec=${k}] > summary`).getBoundingClientRect().top"
    first = page.evaluate("""() => { const top = document.querySelector('#memoryView').getBoundingClientRect().top;
      return [...document.querySelectorAll('#memoryView details.mem-sec > summary')]
        .find((h) => h.getBoundingClientRect().bottom > top).parentElement.dataset.sec; }""")
    seen = page.evaluate(where, first)

    # An allow rule removed: the view is drawn again, and the first heading in view stays where it was.
    page.locator("#allowList [data-unallow='0']").click()
    page.wait_for_function("() => document.querySelectorAll('#allowList [data-unallow]').length === 1")
    assert opened(page) == want and abs(page.evaluate(where, first) - seen) <= 1
    assert count(page, "allow") == "1"

    # Focus on a heading, then a redraw and a usage event.
    summary(page, "skills").focus()
    seen = page.evaluate(where, "skills")
    taint(page)
    page.locator("#memoryView .group-head", has_text="paused while").wait_for()
    usage(page)
    page.wait_for_timeout(300)  # (the usage event's refresh has answered)
    assert opened(page) == want
    assert abs(page.evaluate(where, "skills") - seen) <= 1
    assert page.evaluate("() => document.activeElement.matches('[data-sec=skills] > summary')")
    assert page.evaluate(STORED) == stored, "a redraw's own toggle events are not what you did"


def test_a_fold_made_just_before_a_redraw_is_kept(page, server, session):
    open_app(page)
    open_memory(page)
    # The click folds the section at once; its toggle event comes a task later, after the redraw has replaced it.
    page.evaluate("() => { document.querySelector('[data-sec=summary] > summary').click(); renderMemory(); }")
    page.wait_for_timeout(200)
    assert "summary" not in opened(page)
    assert json.loads(page.evaluate(STORED)) == ["memory", "notes", "allow", "usage"]


def test_an_unsaved_note_survives_a_fold_and_a_redraw(page, server, session):
    open_app(page)
    open_memory(page)
    page.locator("#notesBox").fill("- the db needs make db-up")
    toggle(page, "notes")
    toggle(page, "notes")
    taint(page)
    page.locator("#memoryView .group-head", has_text="Always allowed").wait_for()
    assert page.input_value("#notesBox") == "- the db needs make db-up"


# -- start-up: Memory remembered, and its script late ---------------------------------------------------------------


def held(route):
    time.sleep(1.5)  # (holds the server's answer back: the page's own timing is what's under test)
    route.continue_()


@pytest.mark.parametrize("script", ["memoryview.js", "tabstate.js"])
def test_start_up_waits_for_every_script_even_one_that_arrives_late(page, server, session, script):
    # Memory remembered: setView draws it straight after /api/config answers, and openSession writes the status bar's
    # tokens. A script that arrives after that answer used to be missing ("renderMemory is not defined").
    page.add_init_script("try { localStorage.setItem('cp-view', 'memory') } catch {}")
    late = []
    page.route(f"**/static/{script}?v=*", lambda route: (late.append(route.request.url), held(route)))  # (by version)
    page.goto("/")
    page.locator("#memoryView details.mem-sec[data-sec=notes] #notesBox").wait_for()
    assert late, f"{script} was never held back: the test would pass without testing anything"
    assert page.locator(".banner.error").count() == 0
    assert "tokens" in page.text_content("#sbTokens")


# -- 3.3 and the sidebar's width ---------------------------------------------------------------------------------


def fits(page):
    return page.evaluate("""() => { const side = document.querySelector('.sidebar').getBoundingClientRect(),
        view = document.querySelector('#memoryView'), out = [];
      if (view.scrollWidth > view.clientWidth + 1) out.push('the view scrolls sideways: ' + view.scrollWidth);
      for (const el of view.querySelectorAll('summary, .hint, pre, .mem-count, button, textarea')) {
        const r = el.getBoundingClientRect(); if (!r.width) continue;
        if (r.right > side.right + 0.5) out.push(el.outerHTML.slice(0, 60) + ' runs to ' + r.right);
        if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== 'auto') out.push(el.outerHTML.slice(0, 60) + ' is cut off');
      }
      return out; }""")


@pytest.mark.parametrize("side", [180, 200])
def test_every_section_fits_a_narrow_sidebar_with_long_paths_wrapped(page, server, session, side):
    server.cfg.home.mkdir(parents=True, exist_ok=True)
    (server.cfg.home / "prices.toml").write_text('["some-other-model"]\ninput = 1.0\n')  # "no price for … in <path>"
    folder = server.repo / ".codepilot/steering"
    folder.mkdir(parents=True)
    (folder / "paths.md").write_text("Logs go to /var/log/" + "a-very-long-folder-name/" * 6 + "app.log\n")
    server.agent.allow(session.id, RULES)
    page.add_init_script(f"localStorage.setItem('cp--sidebar-w', '{side}px'); localStorage.setItem('{KEY}', "
                         f"'{json.dumps(SECTIONS)}')")
    open_app(page)
    page.fill("#input", "hello")
    page.press("#input", "Enter")
    page.wait_for_function("() => document.querySelector('#stopBtn').hidden")
    taint(page)  # the "paused while…" note in the allow heading
    open_memory(page)
    page.locator("#usageTable", has_text="no price for").wait_for()
    page.locator("[data-sec=steering] pre", has_text="a-very-long-folder-name").wait_for()
    assert 180 <= page.locator(".sidebar").bounding_box()["width"] <= side + 1
    assert fits(page) == [], fits(page)
    # Folded, the allow heading still says the rules are paused, in full.
    toggle(page, "allow")
    head = summary(page, "allow")
    assert "paused while this session has external content" in head.inner_text().lower()
    assert fits(page) == []
