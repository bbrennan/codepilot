"""Learning at the moments that teach (spec workspace-memory, task 4), as you see it: /reflect and the Memory view's
Reflect on this session; the memories a summary suggests, waiting in the chat with Keep and Discard; the same after
Continue in new session. The scripted model's summary suggests two memories when the conversation asks for memories
"worth keeping" (conftest.ScriptedLLM.complete). The sentence a moment adds to a tool's result is the model's to read,
and is tested in tests/test_memory_moments.py."""

from uihelpers import open_app

from codepilot.memory import Memories


def send(page, text):
    page.fill("#input", text)
    page.press("#input", "Enter")
    if page.input_value("#input").strip() == text:  # a command that takes text: Enter picked it from the menu
        page.press("#input", "Enter")


def wait_idle(page):
    page.wait_for_function("() => document.querySelector('#stopBtn').hidden")


def mems(server):
    return Memories(server.cfg.home, server.repo)


def sent_last(server):
    return " ".join(b.get("text", "") for b in server.llm.calls[-1]["messages"][-1]["content"])


def test_slash_reflect_sends_the_reflect_request(page, server, session):
    open_app(page)
    send(page, "/reflect")
    wait_idle(page)
    page.locator("#transcript .skill-chip", has_text="skill: reflect").wait_for()
    assert '<skill name="reflect">' in sent_last(server) and "at most five" in sent_last(server)


def test_reflect_on_this_session_in_the_memory_view_sends_the_same(page, server, session):
    open_app(page)
    page.evaluate("setView('memory')")
    page.locator("#memReflect").click()
    wait_idle(page)
    page.locator("#transcript .msg.user", has_text="/reflect").wait_for()
    assert '<skill name="reflect">' in sent_last(server)


def test_a_summarys_memories_wait_in_the_chat_for_keep_or_discard(page, server, session):
    open_app(page)
    send(page, "what is worth keeping from this?")
    wait_idle(page)
    send(page, "/compact")
    wait_idle(page)
    lines = page.locator("#transcript .mem-line")
    lines.first.wait_for()
    assert [t.split("\n")[0] for t in lines.locator(".mem-what").all_inner_texts()] == [
        "Wants to remember (lesson, everywhere): pytest's tmp_path is per test",
        "Wants to remember (project fact, this project): The database port"]
    assert mems(server).list() == []  # nothing kept on its own, even with memory On
    assert "Worth remembering" not in server.store.get_session(session.id).summary
    page.locator("#transcript .mem-line[data-name='tmp-path-per-test'] [data-mem-act=keep]").click()
    page.locator("#transcript .mem-line[data-name='tmp-path-per-test'] .mem-what", has_text="Remembered").wait_for()
    page.locator("#transcript .mem-line[data-name='db-port'] [data-mem-act=discard]").click()
    page.locator("#transcript .mem-line[data-name='db-port'] .mem-what", has_text="Not kept").wait_for()
    assert [m.name for m in mems(server).list()] == ["tmp-path-per-test"] and mems(server).pending() == []


def test_continue_in_new_session_brings_them_to_the_new_one(page, server, session):
    open_app(page)
    send(page, "what is worth keeping from this?")
    wait_idle(page)
    page.evaluate("setView('memory')")
    page.once("dialog", lambda d: d.accept())  # "Start a fresh session on this folder…?"
    page.locator("#handoffBtn").click()
    page.wait_for_function(f"() => state.sid && state.sid !== '{session.id}'")
    page.evaluate("setView('memory')")
    waiting = page.locator("#memList .mem-pending")
    waiting.first.wait_for()
    assert waiting.count() == 2
    assert mems(server).list() == []
