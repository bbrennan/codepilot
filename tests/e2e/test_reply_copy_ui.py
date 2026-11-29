"""Replies you can take away (spec chat-details, task 2): each reply has Copy, which copies its Markdown as codepilot
wrote it, the same live and after a reload; a code block says its language beside its own Copy, which copies only the
code. Both buttons are named. Asserted on text, focus and rectangles, never a font's width."""

import pytest
from uihelpers import open_app

HELLO = "**Hello** from the scripted model.\n\n```python\nprint('hi')\n```\n\nSee `agent/core.py:2`."
CLIPBOARD = "() => navigator.clipboard.readText()"
REPLY_COPY = ".msg.assistant > .reply-actions [aria-label='Copy reply']"


def send(page, text):
    page.fill("#input", text)
    page.press("#input", "Enter")


def wait_idle(page):
    page.wait_for_function("() => document.querySelector('#stopBtn').hidden", timeout=20_000)


def clear_clipboard(page):
    page.evaluate("() => navigator.clipboard.writeText('')")


def reload(page):
    page.reload()
    page.wait_for_function("() => document.querySelector('#sbProvider')?.textContent.length > 0")


def scripted_reply(server, text):
    """The model's next reply, as written: a turn whose stored reply is `text` (the scripted model only knows its own
    lines, so the reply is stored the way a turn stores one, and the page reads it back as history)."""
    session = server.store.list_sessions()[0]
    server.store.add_message(session.id, "user", [{"text": "show me"}])
    server.store.add_message(session.id, "assistant", [{"text": text}])


def boxes(page, sel):
    return page.evaluate("""(sel) => [...document.querySelectorAll(sel)].map((el) => {
      const r = el.getBoundingClientRect(); return { x: r.left, y: r.top, r: r.right, b: r.bottom }; })""", sel)


def overlaps(a, b):
    return a["x"] < b["r"] and b["x"] < a["r"] and a["y"] < b["b"] and b["y"] < a["b"]


# -- 2.1: Copy a reply ---------------------------------------------------------------------------------------------


def test_copy_by_mouse_gives_the_replys_markdown_live_and_after_a_reload(page, server, session):
    open_app(page)
    send(page, "hello")
    wait_idle(page)
    reply = page.locator(".msg.assistant").last
    reply.hover()
    button = reply.locator(".reply-actions button")
    button.wait_for(state="visible")
    clear_clipboard(page)
    button.click()
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    assert page.evaluate(CLIPBOARD) == HELLO
    page.locator(".toast", has_text="Copied reply").wait_for()
    reload(page)
    reply = page.locator(".msg.assistant").last
    reply.hover()
    clear_clipboard(page)
    reply.locator(".reply-actions button").click()
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    assert page.evaluate(CLIPBOARD) == HELLO


def test_the_button_is_hidden_until_hover_or_focus_and_tab_reaches_a_reply_with_nothing_else_to_focus(
        page, server, session):
    scripted_reply(server, "Plain words, with no link and no code.")
    open_app(page)
    reply = page.locator(".msg.assistant", has_text="Plain words")
    reply.wait_for()
    button = reply.locator(".reply-actions button")
    page.mouse.move(2, 2)
    assert page.evaluate("(b) => getComputedStyle(b.closest('.reply-actions')).opacity", button.element_handle()) == "0"
    page.focus("#input")
    for _ in range(40):
        page.keyboard.press("Shift+Tab")
        if page.evaluate("() => document.activeElement.getAttribute('aria-label')") == "Copy reply":
            break
    else:
        raise AssertionError("Shift+Tab never reached the reply's Copy")
    assert page.evaluate("() => getComputedStyle(document.activeElement.closest('.reply-actions')).opacity") == "1"
    clear_clipboard(page)
    page.keyboard.press("Enter")
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    assert page.evaluate(CLIPBOARD) == "Plain words, with no link and no code."


def test_a_reply_has_no_copy_while_it_streams_and_one_when_it_ends(page, server, session):
    open_app(page)
    send(page, "very slow")
    page.locator(".msg.assistant").last.wait_for()
    page.wait_for_function("() => document.querySelector('.msg.assistant')?.textContent.length > 10")
    assert page.locator(".msg.assistant .reply-actions").count() == 0
    wait_idle(page)
    assert page.locator(".msg.assistant .reply-actions").count() == 1


def test_a_stopped_reply_copies_with_its_marker_the_same_after_a_reload(page, server, session):
    open_app(page)
    send(page, "very slow")
    page.wait_for_function("() => document.querySelector('.msg.assistant')?.textContent.length > 10")
    page.click("#stopBtn")
    wait_idle(page)
    reply = page.locator(".msg.assistant").last
    reply.locator("em", has_text="(stopped)").wait_for()
    reply.hover()
    clear_clipboard(page)
    reply.locator(".reply-actions button").click()
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    live = page.evaluate(CLIPBOARD)
    assert live.startswith("Thinking slowly.") and live.endswith("\n\n_(stopped)_")
    reload(page)
    reply = page.locator(".msg.assistant").last
    reply.hover()
    clear_clipboard(page)
    reply.locator(".reply-actions button").click()
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    assert page.evaluate(CLIPBOARD) == live


def test_each_reply_of_a_turn_with_steps_has_its_own_copy(page, server, session):
    open_app(page)
    send(page, "read, explain, read")
    wait_idle(page)
    replies = page.locator(".msg.assistant")
    assert replies.count() == 2  # "Now the tests." between the steps, and "Done." after them
    for i, want in enumerate(["Now the tests.", "Done."]):
        replies.nth(i).hover()
        clear_clipboard(page)
        replies.nth(i).locator(".reply-actions button").click()
        page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
        assert page.evaluate(CLIPBOARD) == want


# -- 2.2 and 2.3: a code block's language and its Copy -------------------------------------------------------------


@pytest.mark.parametrize("fence, label", [("python", "python"), ("py", "py"), ("", ""), ("<b>x</b>", "<b>x</b>"),
                                          ("sh  extra", "sh")])
def test_a_code_block_shows_its_language_as_written(page, server, session, fence, label):
    scripted_reply(server, f"Here:\n\n```{fence}\nprint('hi')\n```\n")
    open_app(page)
    pre = page.locator(".msg.assistant pre").last
    pre.wait_for()
    assert pre.get_attribute("data-lang") == label
    shown = page.evaluate("(p) => getComputedStyle(p, '::before').content", pre.element_handle())
    assert shown == (f'"{label}"' if label else "none")
    assert page.locator(".msg.assistant pre b").count() == 0  # escaped: an attribute's text, never markup


def test_the_code_buttons_copy_only_the_code_and_both_buttons_are_named(page, server, session):
    open_app(page)
    send(page, "hello")
    wait_idle(page)
    reply = page.locator(".msg.assistant").last
    code_copy = reply.get_by_role("button", name="Copy code", exact=True)
    assert code_copy.count() == 1 and reply.get_by_role("button", name="Copy reply", exact=True).count() == 1
    reply.locator("pre").hover()
    clear_clipboard(page)
    code_copy.click()
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    assert page.evaluate(CLIPBOARD) == "print('hi')\n"
    page.locator(".toast", has_text="Copied code").wait_for()


def test_a_code_blocks_copy_says_so_when_the_clipboard_refuses_and_still_copies(page, server, session):
    open_app(page)
    send(page, "hello")
    wait_idle(page)
    page.evaluate("""() => { navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));
      window.copied = null; const exec = document.execCommand.bind(document);
      document.execCommand = (c, ...a) => { if (c === 'copy') window.copied = getSelection().toString()
        || document.activeElement.value; return exec(c, ...a); }; }""")
    reply = page.locator(".msg.assistant").last
    reply.locator("pre").hover()
    reply.get_by_role("button", name="Copy code", exact=True).click()
    page.wait_for_function("() => window.copied !== null")
    assert page.evaluate("() => window.copied") == "print('hi')\n"  # through copyText's fallback


def test_the_second_opinion_card_draws_code_as_a_reply_does(page, server, session):
    open_app(page)
    page.evaluate("""() => render({ type: 'advisor', model: 'anthropic.claude-opus-5-5',
      text: 'Try this:\\n\\n```py\\nx = 1\\n```' })""")
    pre = page.locator(".card.advisor pre")
    pre.wait_for()
    assert pre.get_attribute("data-lang") == "py"
    assert page.evaluate("(p) => getComputedStyle(p).borderTopStyle", pre.element_handle()) == "solid"
    page.mouse.move(2, 2)
    button = pre.get_by_role("button", name="Copy code", exact=True)
    assert page.evaluate("(b) => getComputedStyle(b).opacity", button.element_handle()) == "0"  # on hover, as in a reply
    pre.hover()
    clear_clipboard(page)
    button.click()
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    assert page.evaluate(CLIPBOARD) == "x = 1\n"


# -- where the reply's Copy sits -----------------------------------------------------------------------------------


def narrowest_chat(page):
    page.evaluate("() => { document.querySelector('.ide').style.setProperty('--chat-w', '300px'); }")


@pytest.mark.parametrize("text", [
    "\n".join(f"Line {i} of a long answer." for i in range(1, 81)),
    "```python\nprint('first, and a fairly long line of code that runs under the label')\n```\n\nThen the words.",
    "```python\nx = 1\n```",
    "Words first.\n\n```python\nprint('last')\n```",
])
def test_the_replys_copy_is_at_its_end_and_overlaps_nothing(page, server, session, text):
    scripted_reply(server, text)
    page.set_viewport_size({"width": 1024, "height": 700})
    open_app(page)
    narrowest_chat(page)
    reply = page.locator(".msg.assistant").last
    reply.wait_for()
    reply.scroll_into_view_if_needed()
    page.evaluate("() => { const t = document.querySelector('#transcript'); t.scrollTop = t.scrollHeight; }")
    reply.locator(":scope > :not(.reply-actions)").last.hover(position={"x": 4, "y": 4})  # where you finish reading
    button = reply.locator(".reply-actions button")
    button.wait_for(state="visible")
    mine = boxes(page, ".msg.assistant:last-of-type .reply-actions")[0]
    msg = boxes(page, ".msg.assistant:last-of-type")[0]
    view = boxes(page, "#transcript")[0]
    assert view["y"] <= mine["y"] and mine["b"] <= view["b"], "in view when you've read to the end"
    assert mine["b"] >= msg["b"] - 30 and mine["r"] <= msg["r"] + 0.5, "at the reply's end, inside its width"
    page.evaluate("""() => document.querySelectorAll('.msg.assistant pre').forEach((p) => p.classList.add('hovered'))""")
    for sel in (".msg.assistant:last-of-type pre .copy", ".msg.assistant:last-of-type pre",
                ".msg.assistant:last-of-type p"):
        for other in boxes(page, sel):
            assert not overlaps(mine, other), f"{sel} is under the reply's Copy: {mine} {other}"
    label = page.evaluate("""() => [...document.querySelectorAll('.msg.assistant:last-of-type pre[data-lang]')].map((p) => {
      const r = p.getBoundingClientRect(), s = getComputedStyle(p, '::before');
      return { x: r.right - parseFloat(s.right) - parseFloat(s.width), y: r.top + parseFloat(s.top),
               r: r.right - parseFloat(s.right), b: r.top + parseFloat(s.top) + parseFloat(s.height) }; })""")
    for lab in label:
        assert not overlaps(mine, lab)
        for code in boxes(page, ".msg.assistant:last-of-type pre[data-lang] code"):
            assert not overlaps(lab, code), "the label is above the code, never over a long first line"
        for cp in boxes(page, ".msg.assistant:last-of-type pre[data-lang] .copy"):
            for code in boxes(page, ".msg.assistant:last-of-type pre[data-lang] code"):
                assert not overlaps(cp, code), "so is the code's Copy, in a block that names its language"
        for cp in boxes(page, ".msg.assistant:last-of-type pre .copy"):
            assert not overlaps(lab, cp), "the language label is beside the code's Copy, not under it"


def test_replies_stay_in_the_chat_during_a_plan_and_copy_works_wherever_one_is_drawn(page, server, session):
    open_app(page)
    send(page, "plan and work")
    wait_idle(page)
    page.locator("#progressList .pi-steps details.tool").first.wait_for(state="attached")  # steps were filed
    assert page.locator("#progressList .msg.assistant").count() == 0  # replies are never filed under a step
    # Copy isn't bound to the chat's container: a reply drawn elsewhere (Progress binds chatClick too) still copies.
    page.evaluate("""() => { const r = [...document.querySelectorAll('#transcript .msg.assistant')].at(-1);
      document.querySelector('#progressList').prepend(r); }""")
    page.evaluate("setView('progress')")
    reply = page.locator("#progressList > .msg.assistant")
    reply.hover()
    clear_clipboard(page)
    reply.locator(".reply-actions button").click()
    page.wait_for_function(f"() => ({CLIPBOARD})().then((t) => t.length > 0)")
    assert page.evaluate(CLIPBOARD) == "Done."
