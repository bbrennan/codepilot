"""Tidy and Promote (spec workspace-memory, task 5), as you see them: Tidy offered in the Memory view when it is due,
its proposals waiting in the chat to accept one by one, the memories unused for 90 days marked; Promote proposing a
project memory as a steering doc in Review, forgotten when it is applied, with Undo; a global memory as a draft for
~/.codepilot/steering/. Memories are invented in each test; the scripted model's tidy turn proposes an update and a
removal (conftest.TIDY_CALLS)."""

from datetime import date, datetime, time, timedelta

from uihelpers import open_app, wait_editor

from codepilot import memory
from codepilot.memory import Memories, Memory


def send(page, text):
    page.fill("#input", text)
    page.press("#input", "Enter")
    if page.input_value("#input").strip() == text:  # a command that takes text: Enter picked it from the menu
        page.press("#input", "Enter")


def wait_idle(page):
    page.wait_for_function("() => document.querySelector('#stopBtn').hidden")


def mems(server, clock=None):
    return Memories(server.cfg.home, server.repo, **({"clock": clock} if clock else {}))


def memory_view(page):
    page.evaluate("setView('memory')")
    sec = page.locator("#memoryView details.mem-sec[data-sec=memories]")
    if not sec.evaluate("d => d.open"):
        sec.locator("summary").click()
    page.locator("#memList .mem-mode").wait_for()
    return sec


def row(page, name):
    return page.locator(f"#memList .mem-row[data-name='{name}']")


def line(page, name):
    return page.locator(f"#transcript .mem-line[data-name='{name}']").last


FACT = Memory(name="db-port", kind="fact", scope="project", description="The database port",
              text="Postgres listens on 5433 here.")
TEST_PORT = Memory(name="test-port", kind="fact", scope="project", description="The tests' database port",
                   text="The tests use 5434.")
LESSON = Memory(name="tmp-path-per-test", kind="lesson", scope="everywhere", description="pytest's tmp_path is per test",
                text="Each test gets its own tmp_path.", why="A shared folder leaked state.", how="Use tmp_path.")


def test_tidy_is_offered_when_it_is_due_and_says_why(page, server, session):
    mems(server).save(FACT)
    open_app(page)
    memory_view(page)
    assert page.locator("#memTidy").is_visible() and not page.locator("#memTidyDue").count()
    memory.set_settings(server.cfg.home, since_tidy=30)
    page.evaluate("memSetList(null)")
    page.locator("#memTidyDue", has_text="30 memories saved since the last tidy").wait_for()
    assert "due" in page.locator("#memTidy").get_attribute("class")


def test_a_tidy_turns_changes_wait_and_are_accepted_one_by_one(page, server, session):
    mems(server).save(FACT)
    mems(server).save(TEST_PORT)
    before = {m.name: m.path.read_bytes() for m in mems(server).list()}
    open_app(page)
    memory_view(page)
    page.locator("#memTidy").click()
    wait_idle(page)
    page.locator("#transcript .skill-chip", has_text="skill: tidy").wait_for()
    assert page.locator("#transcript .mem-line .mem-what").all_inner_texts() == [
        "Wants to update db-port (project fact, this project): The database port",
        "Wants to forget (project fact, this project): test-port · merged into db-port"]
    assert {m.name: m.path.read_bytes() for m in mems(server).list()} == before  # nothing changed yet
    assert line(page, "test-port").locator("[data-mem-act]").all_inner_texts() == ["Forget", "Leave it"]
    line(page, "test-port").locator("[data-mem-act=keep]").click()
    line(page, "test-port").locator(".mem-what", has_text="Forgot (project fact, this project): test-port").wait_for()
    assert mems(server).get("test-port") is None
    assert [p["memory"]["name"] for p in mems(server).pending()] == ["db-port"]  # the other still waits
    line(page, "test-port").locator("[data-mem-act=undo]").click()
    line(page, "test-port").locator(".mem-what", has_text="Undone: The tests' database port").wait_for()
    assert mems(server).get("test-port").path.read_bytes() == before["test-port"]
    line(page, "db-port").locator("[data-mem-act=discard]").click()
    line(page, "db-port").locator(".mem-what", has_text="Not kept").wait_for()
    assert mems(server).get("db-port").path.read_bytes() == before["db-port"]
    page.reload()
    line(page, "db-port").locator(".mem-what", has_text="Not kept").wait_for()


def test_the_view_marks_memories_unused_for_ninety_days(page, server, session):
    old = date.today() - timedelta(days=120)
    mems(server, clock=lambda: datetime.combine(old, time())).save(FACT)
    mems(server).save(TEST_PORT)
    open_app(page)
    memory_view(page)
    assert row(page, "db-port").locator(".mem-unused").inner_text() == "unused for 90 days"
    assert row(page, "test-port").locator(".mem-unused").count() == 0
    page.locator("#memTidyDue", has_text="1 unused for 90 days").wait_for()


def test_promote_proposes_a_steering_doc_and_the_memory_goes_when_it_is_applied(page, server, session):
    mems(server).save(FACT)
    before = mems(server).get("db-port").path.read_bytes()
    open_app(page)
    memory_view(page)
    row(page, "db-port").click()
    page.locator("#memList .mem-detail [data-mem-act=promote]").click()
    page.locator(".review .crumbs", has_text=".codepilot/steering/db-port.md").wait_for()
    assert "inclusion: auto" in page.locator(".review .ed-scroll").inner_text()
    assert not (server.repo / ".codepilot/steering/db-port.md").exists()
    page.locator(".review .rv-acts [data-apply]").click()
    page.locator(".toast", has_text="db-port is .codepilot/steering/db-port.md now").wait_for()
    assert (server.repo / ".codepilot/steering/db-port.md").read_text().startswith("---\ninclusion: auto\n")
    assert mems(server).get("db-port") is None
    memory_view(page)
    row(page, "db-port").wait_for(state="detached")
    page.locator(".toast button", has_text="Undo").click()
    row(page, "db-port").wait_for()
    assert mems(server).get("db-port").path.read_bytes() == before


def test_promote_a_global_memory_saves_a_draft_to_the_global_steering_folder(page, server, session):
    mems(server).save(LESSON)
    before = mems(server).get("tmp-path-per-test").path.read_bytes()
    open_app(page)
    memory_view(page)
    row(page, "tmp-path-per-test").click()
    page.locator("#memList .mem-detail [data-mem-act=promote]").click()
    wait_editor(page)
    page.locator("#editorTabs .tab.dirty", has_text="tmp-path-per-test.md").wait_for()
    doc = server.cfg.home / "steering" / "tmp-path-per-test.md"
    assert not doc.exists() and mems(server).get("tmp-path-per-test")  # a draft, until you save it
    page.keyboard.press("Meta+s" if page.evaluate("navigator.platform").startswith("Mac") else "Control+s")
    page.locator(".toast", has_text="tmp-path-per-test is ~/.codepilot/steering/tmp-path-per-test.md now").wait_for()
    assert doc.read_text().startswith("---\ninclusion: auto\ndescription: pytest's tmp_path is per test\n")
    assert mems(server).get("tmp-path-per-test") is None
    page.locator(".toast button", has_text="Undo").click()
    page.wait_for_function("() => !document.querySelector('.toast button')")
    assert mems(server).get("tmp-path-per-test").path.read_bytes() == before
