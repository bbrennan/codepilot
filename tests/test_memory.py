"""Memories as files (spec workspace-memory, task 1): `memory.Memories` keeps each one as a Markdown file under
~/.codepilot/memory/, global/ or folders/<slug>-<digest>/, with history for exact Undo. Every memory and folder here is
made in the test, with invented content."""

from datetime import datetime, timedelta

import pytest

from codepilot import memory
from codepilot.memory import Memories, Memory, MemoryRefused
from codepilot.store import Store


class Clock:
    """A fixed time the test moves on by hand."""

    def __init__(self, start=datetime(2026, 3, 1, 9, 0, 0)):
        self.now = start

    def __call__(self):
        return self.now

    def days(self, n):
        self.now += timedelta(days=n)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def home(tmp_path):
    return tmp_path / "home"


@pytest.fixture
def proj(tmp_path):
    root = tmp_path / "work" / "Shop App"
    (root / "src").mkdir(parents=True)
    (root / "src" / "cart.py").write_text("x = 1\n")
    return root


@pytest.fixture
def mem(home, proj, clock):
    return Memories(home, proj, clock=clock)


def m(name, kind="fact", scope="project", text="Some text.", description="A description", **kw):
    if kind in ("correction", "lesson"):
        kw.setdefault("why", "Because it went wrong before.")
        kw.setdefault("how", "Check it first.")
    return Memory(name=name, kind=kind, scope=scope, description=description, text=text, **kw)


# -- each kind in each scope ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind,scope", [("you", "everywhere"), ("correction", "everywhere"), ("correction", "project"),
                                        ("lesson", "everywhere"), ("lesson", "project"), ("fact", "project"),
                                        ("pointer", "project")])
def test_each_kind_is_written_and_read_back_in_its_scope(mem, home, proj, kind, scope):
    change = mem.save(m("a-thing", kind, scope, text="The body.\n\nSecond paragraph.", session="3f2a91c0aa11"))
    assert change.action == "saved" and change.scope == scope
    where = home / "memory" / ("global" if scope == "everywhere" else f"folders/{Store(home).folder_key(str(proj))}")
    assert (where / "a-thing.md").is_file()
    got = Memories(home, proj).get("a-thing")
    assert (got.name, got.kind, got.scope, got.description) == ("a-thing", kind, scope, "A description")
    assert got.text == "The body.\n\nSecond paragraph."
    assert (got.created, got.updated, got.session) == ("2026-03-01", "2026-03-01", "3f2a91c0aa11")
    if kind in ("correction", "lesson"):
        assert (got.why, got.how) == ("Because it went wrong before.", "Check it first.")


def test_the_file_is_readable_markdown_with_front_matter(mem):
    mem.save(m("diagnose-first", "correction", "everywhere", text="Find the cause first.",
               description="For a bug, confirm the cause before code", session="abc"))
    text = (mem.dir("everywhere") / "diagnose-first.md").read_text()
    assert text == ("---\nname: diagnose-first\nkind: correction\n"
                    "description: For a bug, confirm the cause before code\ncreated: 2026-03-01\nupdated: 2026-03-01\n"
                    "used: 2026-03-01\nsession: abc\n---\nFind the cause first.\n\n"
                    "**Why:** Because it went wrong before.\n\n**How to apply:** Check it first.\n")


def test_the_project_folder_uses_the_notes_files_slug_and_digest(mem, home, proj):
    notes = Store(home).notes_path(str(proj))
    assert mem.dir("project").name == notes.stem
    assert mem.dir("project").parent == home / "memory" / "folders"


@pytest.mark.parametrize("kind,scope,why", [("you", "project", "always everywhere"),
                                            ("fact", "everywhere", "always this project"),
                                            ("pointer", "everywhere", "always this project")])
def test_a_scope_refuses_the_kinds_that_belong_in_the_other(mem, kind, scope, why):
    with pytest.raises(MemoryRefused, match=why):
        mem.save(m("x", kind, scope))
    assert mem.list() == []


def test_a_correction_or_lesson_needs_why_and_how(mem):
    with pytest.raises(MemoryRefused, match="why"):
        mem.save(Memory(name="x", kind="lesson", scope="project", description="d", text="t", how="h"))
    with pytest.raises(MemoryRefused, match="how to apply"):
        mem.save(Memory(name="x", kind="correction", scope="project", description="d", text="t", why="w"))


def test_unknown_kind_or_scope_and_empty_fields_are_refused(mem):
    with pytest.raises(MemoryRefused, match="kind"):
        mem.save(m("x", "rumour"))
    with pytest.raises(MemoryRefused, match="scope"):
        mem.save(m("x", scope="elsewhere"))
    with pytest.raises(MemoryRefused, match="description"):
        mem.save(m("x", description=" "))
    with pytest.raises(MemoryRefused, match="description"):
        mem.save(m("x", description="two\nlines"))
    with pytest.raises(MemoryRefused, match="text"):
        mem.save(m("x", text=""))


def test_without_a_folder_only_global_memories_exist(home, clock):
    mem = Memories(home, None, clock=clock)
    mem.save(m("likes-short-replies", "you", "everywhere"))
    with pytest.raises(MemoryRefused, match="no folder"):
        mem.save(m("runs-with-uv"))
    assert [x.name for x in mem.list()] == ["likes-short-replies"]


# -- names ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["Has-Caps", "two words", "-lead", "trail-", "a--b", "dots.no", "", "x" * 61,
                                 "../escape", "naïve"])
def test_a_name_is_lower_case_words_joined_by_dashes_at_most_60(mem, bad):
    with pytest.raises(MemoryRefused, match="name"):
        mem.save(m(bad))


def test_a_name_of_60_characters_and_digits_is_fine(mem):
    name = "a" * 30 + "-2026-" + "b" * 24
    assert len(name) == 60
    mem.save(m(name))
    assert mem.get(name).name == name


def test_name_from_text_makes_a_valid_unused_name(mem):
    assert memory.name_from("Run tests with `make test`, not pytest!") == "run-tests-with-make-test-not"
    assert memory.name_from("¿¡!!") == "memory"
    mem.save(m("uses-uv"))
    assert mem.free_name("uses-uv", "project") == "uses-uv-2"


# -- update instead of duplicate; history and exact undo --------------------------------------------------------------

def test_saving_over_a_name_updates_it_keeps_created_and_history(mem, clock):
    mem.save(m("uses-uv", text="Run with uv."))
    clock.days(3)
    change = mem.save(m("uses-uv", text="Run with uv run."))
    assert change.action == "updated"
    got = mem.get("uses-uv")
    assert (got.text, got.created, got.updated) == ("Run with uv run.", "2026-03-01", "2026-03-04")
    history = list((mem.dir("project") / ".history").iterdir())
    assert len(history) == 1 and "Run with uv." in history[0].read_text()


def test_updates_renames_the_memory_it_names(mem, clock):
    mem.save(m("old-name", text="v1"))
    change = mem.save(m("new-name", text="v2"), updates="old-name")
    assert change.action == "updated" and change.name == "new-name" and change.previous == "old-name"
    assert mem.get("old-name") is None and mem.get("new-name").text == "v2"
    assert mem.get("new-name").created == "2026-03-01"


def test_updates_of_a_memory_that_does_not_exist_is_refused(mem):
    with pytest.raises(MemoryRefused, match="no memory named 'ghost'"):
        mem.save(m("x"), updates="ghost")


def test_updates_refuses_a_new_name_already_taken(mem):
    mem.save(m("one"))
    mem.save(m("two"))
    with pytest.raises(MemoryRefused, match="already"):
        mem.save(m("two", text="new"), updates="one")
    assert mem.get("one").text == "Some text."


def test_undo_of_an_update_restores_the_file_byte_for_byte(mem, clock):
    mem.save(m("uses-uv", text="Run with uv."))
    path = mem.dir("project") / "uses-uv.md"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n") + b"  trailing \xe2\x80\x94 kept\r\n")  # edited by hand
    before = path.read_bytes()
    clock.days(1)
    change = mem.save(m("uses-uv", text="Something else."))
    mem.undo(change)
    assert path.read_bytes() == before


def test_undo_of_a_rename_puts_the_old_name_back_exactly(mem):
    mem.save(m("old-name", text="v1"))
    before = (mem.dir("project") / "old-name.md").read_bytes()
    change = mem.save(m("new-name", text="v2"), updates="old-name")
    mem.undo(change)
    assert (mem.dir("project") / "old-name.md").read_bytes() == before
    assert not (mem.dir("project") / "new-name.md").exists()


def test_undo_of_a_new_memory_removes_it_and_keeps_a_copy(mem):
    change = mem.save(m("brand-new"))
    mem.undo(change)
    assert mem.get("brand-new") is None
    assert any(p.name.startswith("brand-new.") for p in (mem.dir("project") / ".history").iterdir())


def test_forget_and_undo(mem):
    mem.save(m("lesson-one", "lesson", "everywhere", text="t1"))
    before = (mem.dir("everywhere") / "lesson-one.md").read_bytes()
    change = mem.forget("lesson-one")
    assert change.action == "forgotten" and change.scope == "everywhere"
    assert mem.get("lesson-one") is None
    mem.undo(change)
    assert (mem.dir("everywhere") / "lesson-one.md").read_bytes() == before


def test_forget_of_an_unknown_name_is_refused(mem):
    with pytest.raises(MemoryRefused, match="no memory named"):
        mem.forget("nothing")


def test_a_change_round_trips_through_json_for_a_later_undo(mem):
    mem.save(m("uses-uv", text="v1"))
    change = mem.save(m("uses-uv", text="v2"))
    again = memory.Change.from_dict(change.to_dict())
    Memories(mem.home, mem.root).undo(again)
    assert mem.get("uses-uv").text == "v1"


def test_undo_of_a_change_whose_history_is_gone_is_refused(mem):
    mem.save(m("uses-uv", text="v1"))
    change = mem.save(m("uses-uv", text="v2"))
    for p in (mem.dir("project") / ".history").iterdir():
        p.unlink()
    with pytest.raises(MemoryRefused, match="can't be undone"):
        mem.undo(change)


def test_two_changes_in_the_same_instant_keep_separate_history(mem):
    mem.save(m("same", text="v1"))
    first = mem.save(m("same", text="v2"))
    second = mem.save(m("same", text="v3"))
    assert first.history != second.history
    mem.undo(second)
    assert mem.get("same").text == "v2"


def test_a_write_leaves_no_temporary_file(mem):
    mem.save(m("one"))
    mem.save(m("one", text="again"))
    assert sorted(p.name for p in mem.dir("project").iterdir()) == [".history", "one.md"]


# -- move -------------------------------------------------------------------------------------------------------------

def test_move_changes_scope_with_history_and_undo(mem):
    mem.save(m("tdd-first", "correction", "project", text="Write the failing test first."))
    before = (mem.dir("project") / "tdd-first.md").read_bytes()
    change = mem.move("tdd-first", "everywhere")
    assert (change.action, change.scope, change.from_scope) == ("moved", "everywhere", "project")
    assert mem.get("tdd-first").scope == "everywhere"
    assert not (mem.dir("project") / "tdd-first.md").exists()
    assert any(p.name.startswith("tdd-first.") for p in (mem.dir("project") / ".history").iterdir())
    mem.undo(change)
    assert (mem.dir("project") / "tdd-first.md").read_bytes() == before
    assert not (mem.dir("everywhere") / "tdd-first.md").exists()


def test_move_refuses_a_kind_the_other_scope_refuses_and_a_name_taken_there(mem):
    mem.save(m("runs-with-uv"))
    with pytest.raises(MemoryRefused, match="always this project"):
        mem.move("runs-with-uv", "everywhere")
    mem.save(m("tdd", "correction", "everywhere"))
    mem.save(m("tdd", "correction", "project"))
    with pytest.raises(MemoryRefused, match="already"):
        mem.move("tdd", "everywhere", scope="project")


# -- reading files as they are (4.6), and bad files ------------------------------------------------------------------

def test_a_file_edited_outside_is_read_as_it_is(mem):
    mem.save(m("uses-uv", text="v1"))
    path = mem.dir("project") / "uses-uv.md"
    path.write_text(path.read_text().replace("v1", "edited by hand").replace("A description", "Hand description"))
    got = Memories(mem.home, mem.root).get("uses-uv")
    assert (got.text, got.description) == ("edited by hand", "Hand description")


def test_a_bad_file_is_listed_with_its_reason_and_never_given(mem, home):
    d = mem.dir("project")
    d.mkdir(parents=True)
    (d / "no-front.md").write_text("just text\n")
    (d / "wrong-kind.md").write_text("---\nkind: rumour\ndescription: d\n---\nbody\n")
    (d / "Bad Name.md").write_text("---\nkind: fact\ndescription: d\n---\nbody\n")
    (d / "not-utf8.md").write_bytes(b"---\nkind: fact\ndescription: d\n---\n\xff\xfe\n")
    (d / "has-secret.md").write_text("---\nkind: fact\ndescription: d\n---\nmail ann@example.com\n")
    (d / "you-here.md").write_text("---\nkind: you\ndescription: d\n---\nbody\n")
    mem.save(m("good-one"))
    listed = {x.name: x for x in mem.list()}
    assert listed["good-one"].error == ""
    reasons = {n: listed[n].error for n in listed if n != "good-one"}
    assert "front matter" in reasons["no-front"]
    assert "kind" in reasons["wrong-kind"]
    assert "name" in reasons["Bad Name"]
    assert "UTF-8" in reasons["not-utf8"]
    assert "email" in reasons["has-secret"]
    assert "always everywhere" in reasons["you-here"]
    given = mem.given()
    assert "good-one" in given.text and not any(n in given.text for n in reasons)
    assert mem.get("no-front") is None


def test_the_name_is_the_file_name_whatever_the_front_matter_says(mem):
    d = mem.dir("everywhere")
    d.mkdir(parents=True)
    (d / "real-name.md").write_text("---\nname: other\nkind: you\ndescription: d\n---\nbody\n")
    assert mem.get("real-name").name == "real-name" and mem.get("other") is None


def test_files_that_are_not_memories_are_ignored(mem):
    mem.save(m("one"))
    d = mem.dir("project")
    (d / "notes.txt").write_text("x")
    (d / ".hidden.md").write_text("x")
    assert [x.name for x in mem.list()] == ["one"]


# -- secrets (1.7) ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,what", [("Write to bo@example.com about it", "email"),
                                       ("Key AKIAABCDEFGHIJKLMNOP for staging", "AWS access key"),
                                       ("Use token=abc123secret", "token"),
                                       ("password: hunter2", "password"),
                                       ("Clone https://bob:pw@git.example.com/x", "password in a URL"),
                                       ("gh token ghp_abcdefghijklmnopqrstuvwxyz", "GitHub token")])
def test_a_secret_or_email_is_refused_saying_what_matched(mem, text, what):
    with pytest.raises(MemoryRefused, match=what) as err:
        mem.save(m("has-secret", text=text))
    assert "secret" in str(err.value) and mem.list() == []


@pytest.mark.parametrize("field", ["description", "why", "how", "text"])
def test_every_field_is_checked_for_secrets(mem, field):
    fields = {"description": "d", "text": "t", "why": "w", "how": "h", field: "ask ann@example.com"}
    with pytest.raises(MemoryRefused, match="email"):
        mem.save(Memory(name="x", kind="lesson", scope="project", **fields))


def test_the_refusal_never_repeats_the_whole_secret(mem):
    with pytest.raises(MemoryRefused) as err:
        mem.save(m("x", text="Key AKIAABCDEFGHIJKLMNOP"))
    assert "AKIAABCDEFGHIJKLMNOP" not in str(err.value)


@pytest.mark.parametrize("text", ["Keep the token budget under 3,000 tokens", "max_tokens=4096 is the default",
                                  "The secret scanner runs in CI", "The password reset flow is in auth/", "API keys "
                                  "live in .env, never in the repo", "pytest's tmp_path is per test",
                                  "@types/node and @pytest.mark.e2e"])
def test_ordinary_words_about_secrets_are_not_refused(mem, text):
    mem.save(m("ordinary", text=text, description=text[:60]))
    assert mem.get("ordinary").text == text


def test_a_memory_over_2000_characters_is_refused(mem):
    mem.save(m("long-enough", text="x" * 2000))
    with pytest.raises(MemoryRefused, match="2,000"):
        mem.save(m("too-long", text="x" * 2001))
    with pytest.raises(MemoryRefused, match="2,000"):  # why and how count too
        mem.save(m("too-long", "lesson", text="x" * 1990, why="y" * 10, how="z"))


# -- stale paths (5.1) ------------------------------------------------------------------------------------------------

def test_stale_names_backticked_paths_missing_from_every_folder(mem, proj, tmp_path):
    other = tmp_path / "docs-repo"
    (other / "guide").mkdir(parents=True)
    (other / "guide" / "intro.md").write_text("x")
    text = ("See `src/cart.py:12` and `guide/intro.md`, not `src/gone.py` or `old/dir/`. Run `make test` with "
            "`os.path.join`; read `https://example.com/a/b`; files like `src/*.py`, `<slug>/x.md` and `a b/c.py`.")
    mem.save(m("paths", text=text))
    got = mem.get("paths")
    assert memory.stale(got, [proj, other]) == ["src/gone.py", "old/dir/"]
    assert memory.stale(got, [proj]) == ["guide/intro.md", "src/gone.py", "old/dir/"]


def test_stale_checks_a_home_path_and_a_lone_dotfile(mem, proj, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".config").mkdir()
    (proj / ".env").write_text("")
    mem.save(m("home-paths", text="`~/.config/` and `~/.nowhere/x.toml`, `.env` and `.envrc`"))
    assert memory.stale(mem.get("home-paths"), [proj]) == ["~/.nowhere/x.toml", ".envrc"]


# -- what codepilot is given (2.1, 1.4, 2.4) --------------------------------------------------------------------------

def test_given_puts_you_and_corrections_in_full_global_first_then_an_index(mem, clock):
    mem.save(m("prefers-short", "you", "everywhere", text="Short replies.", description="Likes short replies"))
    mem.save(m("proj-correction", "correction", "project", text="Use make, not pytest.", description="Use make"))
    mem.save(m("glob-correction", "correction", "everywhere", text="Diagnose first.", description="Diagnose"))
    mem.save(m("a-fact", "fact", "project", text="DB on 5433.", description="The database port"))
    mem.save(m("a-lesson", "lesson", "everywhere", text="tmp_path is per test.", description="tmp_path scope"))
    text = mem.given().text
    full, index = text.split("Index", 1)
    assert full.index("prefers-short") < full.index("proj-correction")
    assert full.index("glob-correction") < full.index("proj-correction")
    for body in ("Short replies.", "Use make, not pytest.", "Diagnose first.", "**Why:**"):
        assert body in full
    assert "DB on 5433." not in text and "tmp_path is per test." not in text
    assert "- a-fact (project fact, this project, 2026-03-01): The database port" in index
    assert "- a-lesson (lesson, everywhere, 2026-03-01): tmp_path scope" in index
    assert "read_memory" in text


def test_given_is_empty_without_memories(mem):
    given = mem.given()
    assert (given.text, given.left_out) == ("", 0)


def test_the_index_is_most_recently_used_first(mem, clock):
    for name in ("first-fact", "second-fact", "third-fact"):
        mem.save(m(name))
        clock.days(1)
    mem.mark_used("first-fact")
    index = mem.given().text.split("Index", 1)[1]
    assert index.index("first-fact") < index.index("third-fact") < index.index("second-fact")


def test_mark_used_changes_only_the_used_line(mem, clock):
    mem.save(m("one", text="body"))
    path = mem.dir("project") / "one.md"
    path.write_text(path.read_text() + "\nhand-added line\n")
    before = path.read_text()
    clock.days(5)
    mem.mark_used("one")
    assert path.read_text() == before.replace("used: 2026-03-01", "used: 2026-03-06")
    assert not (mem.dir("project") / ".history").exists()


def test_a_project_memory_overrides_a_global_one_of_the_same_name(mem):
    mem.save(m("test-command", "correction", "everywhere", text="Run pytest -q."))
    mem.save(m("test-command", "correction", "project", text="Run make test here."))
    text = mem.given().text
    assert "Run make test here." in text and "Run pytest -q." not in text
    assert "test-command (everywhere) is overridden here by this project's test-command" in text
    assert mem.get("test-command").scope == "project"
    assert mem.get("test-command", scope="everywhere").text == "Run pytest -q."


def test_overrides_names_the_global_memory_a_project_one_replaces(mem):
    mem.save(m("ask-before-commit", "correction", "everywhere", text="Ask before every commit."))
    mem.save(m("commit-freely", "correction", "project", text="Commit without asking here.",
               overrides="ask-before-commit"))
    assert mem.get("commit-freely").overrides == "ask-before-commit"
    text = mem.given().text
    assert "Ask before every commit." not in text
    assert "ask-before-commit (everywhere) is overridden here by this project's commit-freely" in text


def test_overrides_must_name_a_global_memory(mem):
    with pytest.raises(MemoryRefused, match="overrides"):
        mem.save(m("x", "correction", "project", overrides="nothing-global"))
    with pytest.raises(MemoryRefused, match="overrides"):
        mem.save(m("y", "correction", "everywhere", overrides="x"))


def test_stale_memories_are_marked_in_the_index(mem, proj):
    mem.save(m("cart-lives", text="Cart is in `src/cart.py`."))
    mem.save(m("old-module", text="Totals are in `src/totals.py`."))
    index = mem.given().text.split("Index", 1)[1]
    assert "old-module (project fact, this project, 2026-03-01): A description (may be out of date)" in index
    assert "cart-lives (project fact, this project, 2026-03-01): A description\n" in index + "\n"


def test_given_cuts_at_the_budget_least_recently_used_first_and_counts_them(mem, clock):
    for i in range(40):
        mem.save(m(f"fact-{i:02d}", text="x", description="d" * 200))
        clock.days(1)
    given = mem.given(budget=1000)
    assert 0 < given.left_out < 40
    assert memory.tokens(given.text) <= 1000
    kept = [n for n in (f"fact-{i:02d}" for i in range(40)) if n in given.text]
    assert kept == [f"fact-{i:02d}" for i in range(40 - len(kept), 40)]  # the newest
    assert f"{given.left_out} older memories were left out" in given.text


def test_the_default_budget_is_3000_tokens_as_the_context_meter_counts(mem, clock):
    for i in range(200):
        mem.save(m(f"fact-{i:03d}", text="x", description="d" * 100))
    given = mem.given()
    assert given.left_out > 0 and memory.tokens(given.text) <= memory.BUDGET_TOKENS == 3000


# -- the notes import (1.6) -------------------------------------------------------------------------------------------

def test_notes_become_project_facts_once_and_the_file_is_kept_renamed(mem, home, proj):
    store = Store(home)
    notes = store.notes_path(str(proj))
    notes.write_text("# Notes\n\n- Tests need `make db-up` first\n* The API lives in src/api\nplain line here\n\n")
    report = mem.import_notes(notes)
    assert report.imported == ["tests-need-make-db-up-first", "the-api-lives-in-src-api", "plain-line-here"]
    got = mem.get("tests-need-make-db-up-first")
    assert (got.kind, got.scope, got.text, got.session) == ("fact", "project", "Tests need `make db-up` first",
                                                            "notes")
    assert not notes.exists() and notes.with_suffix(".imported.md").read_text().startswith("# Notes")
    assert mem.import_notes(notes).imported == []  # nothing left to import
    assert len(mem.list()) == 3


def test_notes_written_again_after_an_import_are_imported_next_time(mem, home, proj):
    notes = Store(home).notes_path(str(proj))
    notes.write_text("- first fact\n")
    mem.import_notes(notes)
    notes.write_text("- first fact\n- second fact\n")
    assert mem.import_notes(notes).imported == ["second-fact"]  # same line, same text: not twice
    assert notes.with_name(notes.stem + ".imported-2.md").exists()


def test_a_notes_line_with_a_secret_is_skipped_and_kept_in_the_renamed_file(mem, home, proj):
    notes = Store(home).notes_path(str(proj))
    notes.write_text("- mail ops@example.com on failure\n- runs on port 8000\n")
    report = mem.import_notes(notes)
    assert report.imported == ["runs-on-port-8000"]
    assert report.skipped == ["line 1: it looks like an email address"]  # the line itself is never repeated
    assert "ops@example.com" in notes.with_suffix(".imported.md").read_text()


def test_a_long_notes_line_is_kept_whole_with_a_short_description(mem, home, proj):
    notes = Store(home).notes_path(str(proj))
    line = "The deploy " + "word " * 100
    notes.write_text(f"- {line}\n")
    name = mem.import_notes(notes).imported[0]
    got = mem.get(name)
    assert got.text == line.strip() and len(got.description) <= 120 and got.description.endswith("…")


def test_no_notes_file_imports_nothing(mem, home, proj):
    assert mem.import_notes(Store(home).notes_path(str(proj))).imported == []


# -- settings ---------------------------------------------------------------------------------------------------------

def test_settings_default_to_on_without_a_file(home):
    assert memory.settings(home) == {"mode": "on", "tidied": "", "since_tidy": 0}


def test_settings_are_saved_and_a_bad_file_falls_back_to_the_defaults(home):
    memory.set_settings(home, mode="ask")
    assert memory.settings(home)["mode"] == "ask"
    with pytest.raises(MemoryRefused, match="mode"):
        memory.set_settings(home, mode="sometimes")
    (home / "memory" / "settings.json").write_text("{not json")
    assert memory.settings(home)["mode"] == "on"
    (home / "memory" / "settings.json").write_text('{"mode": "loud", "since_tidy": "x"}')
    assert memory.settings(home) == {"mode": "on", "tidied": "", "since_tidy": 0}


def test_each_new_memory_counts_towards_the_next_tidy(mem, home):
    mem.save(m("one"))
    mem.save(m("two"))
    mem.save(m("two", text="again"))  # an update isn't a new memory
    assert memory.settings(home)["since_tidy"] == 2


# -- task 3: changes by id, Ask first's waiting memories, a file saved from the editor -------------------------------

def test_every_change_is_recorded_by_id_and_undone_once(mem):
    change = mem.save(m("uses-uv", text="v1"))
    assert change.id and mem.recorded(change.id)[0].to_dict() == change.to_dict()
    second = mem.save(m("uses-uv", text="v2"))
    mem.undo_id(second.id)
    assert mem.get("uses-uv").text == "v1" and mem.recorded(second.id)[1] is True
    with pytest.raises(MemoryRefused, match="already undone"):
        mem.undo_id(second.id)
    assert mem.get("uses-uv").text == "v1"


@pytest.mark.parametrize("bad", ["", "nope", "../../x", "a" * 80])
def test_an_unknown_or_hostile_change_id_is_refused(mem, bad):
    mem.save(m("one"))
    with pytest.raises(MemoryRefused, match="no such change"):
        mem.undo_id(bad)


def test_forget_move_and_undo_are_recorded_too(mem):
    mem.save(m("tdd", "correction", "project"))
    moved = mem.move("tdd", "everywhere")
    gone = mem.forget("tdd")
    assert moved.id and gone.id and moved.id != gone.id
    back = mem.undo_id(gone.id)
    assert back.id and mem.get("tdd").scope == "everywhere"


def test_ask_first_keeps_a_proposal_waiting_until_kept(mem):
    waiting = mem.propose(m("db-port", text="Postgres on 5433."), session="s1")
    assert mem.get("db-port") is None
    assert [p["id"] for p in mem.pending()] == [waiting["id"]]
    assert waiting["memory"]["name"] == "db-port" and waiting["status"] == "waiting"
    change = mem.keep(waiting["id"])
    assert change.action == "saved" and mem.get("db-port").text == "Postgres on 5433."
    assert mem.get("db-port").session == "s1"
    assert mem.pending() == [] and mem.proposal(waiting["id"])["status"] == "kept"
    assert mem.proposal(waiting["id"])["change"] == change.id
    with pytest.raises(MemoryRefused, match="already kept"):
        mem.keep(waiting["id"])


def test_discard_drops_a_proposal_and_saves_nothing(mem):
    waiting = mem.propose(m("db-port"))
    mem.discard(waiting["id"])
    assert mem.get("db-port") is None and mem.pending() == []
    assert mem.proposal(waiting["id"])["status"] == "discarded"
    with pytest.raises(MemoryRefused, match="already discarded"):
        mem.keep(waiting["id"])


def test_a_proposal_is_checked_when_made_and_again_when_kept(mem):
    with pytest.raises(MemoryRefused, match="email"):
        mem.propose(m("x", text="mail a@b.co"))
    waiting = mem.propose(m("db-port"))
    mem.save(m("db-port", "fact", "project", text="already here"))
    change = mem.keep(waiting["id"])  # kept over it: an update, with history
    assert change.action == "updated"


def test_a_proposal_that_updates_another_memory(mem):
    mem.save(m("old-name", text="v1"))
    waiting = mem.propose(m("new-name", text="v2"), updates="old-name")
    assert waiting["updates"] == "old-name"
    mem.keep(waiting["id"])
    assert mem.get("old-name") is None and mem.get("new-name").text == "v2"


def test_a_projects_proposals_are_seen_only_in_that_folder(home, proj, tmp_path, clock):
    other = tmp_path / "other"
    other.mkdir()
    Memories(home, proj, clock=clock).propose(m("here-only"))
    Memories(home, proj, clock=clock).propose(m("tdd", "correction", "everywhere"))
    assert [p["memory"]["name"] for p in Memories(home, other).pending()] == ["tdd"]
    assert sorted(p["memory"]["name"] for p in Memories(home, proj).pending()) == ["here-only", "tdd"]


def test_saving_a_memorys_file_from_the_editor_keeps_history(mem):
    mem.save(m("uses-uv", text="v1"))
    path = mem.dir("project") / "uses-uv.md"
    before, mtime = path.read_bytes(), str(path.stat().st_mtime_ns)
    change = mem.write_file("uses-uv", "project", path.read_text().replace("v1", "edited"), base_mtime=mtime)
    assert mem.get("uses-uv").text == "edited"
    mem.undo_id(change.id)
    assert path.read_bytes() == before


def test_saving_a_file_changed_since_it_was_opened_is_refused_unless_forced(mem):
    mem.save(m("uses-uv", text="v1"))
    path = mem.dir("project") / "uses-uv.md"
    with pytest.raises(memory.Conflict):
        mem.write_file("uses-uv", "project", "x", base_mtime="1")
    mem.write_file("uses-uv", "project", path.read_text().replace("v1", "forced"), base_mtime="1", force=True)
    assert mem.get("uses-uv").text == "forced"


def test_a_file_saved_with_a_secret_or_broken_front_matter_is_kept_and_shown_bad(mem):
    mem.save(m("uses-uv", text="v1"))
    mem.write_file("uses-uv", "project", "no front matter any more\n", force=True)
    bad = next(x for x in mem.list() if x.name == "uses-uv")
    assert "front matter" in bad.error and mem.get("uses-uv") is None


def test_saving_a_file_that_doesnt_exist_or_with_a_bad_name_is_refused(mem):
    with pytest.raises(MemoryRefused, match="no memory named"):
        mem.write_file("nothing", "project", "x")
    with pytest.raises(MemoryRefused, match="no memory named"):
        mem.write_file("../escape", "project", "x")
