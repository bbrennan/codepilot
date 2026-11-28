"""The Search view's matcher and file list (replace.py): what is found, where, and how it's highlighted."""

import pytest

from codepilot import replace
from codepilot.replace import Query, ReplaceError
from codepilot.tools import ToolContext


@pytest.fixture
def ctx(repo, cfg, store):
    sess = store.create_session(str(repo), "main")
    return ToolContext(root=repo.resolve(), cfg=cfg, store=store, session_id=sess.id)


def found(text, line, **switches):
    """The parts of one line the query matches."""
    m = replace.matcher(Query(text, **switches))
    return [line[s:e] for s, e in replace.spans(m, line)]


# -- the matcher: each switch ----------------------------------------------------------------------------------------


def test_with_every_switch_off_the_text_is_literal_and_ignores_case():
    assert found("a.b", "axb a.b A.B") == ["a.b", "A.B"]
    assert found("foo(", "call foo(1)") == ["foo("]  # not a broken expression: plain text


def test_match_case():
    assert found("Add", "add Add ADD", case=True) == ["Add"]


def test_whole_word():
    assert found("add", "add added re_add (add)", word=True) == ["add", "add"]


def test_whole_word_at_an_edge_that_isnt_a_word_character():
    # \b never matches between "(" and a space, so \b(foo\b would find nothing. The rule is the same at every edge: no
    # letter, digit or underscore right before or after the match.
    assert found("(foo", "x (foo) a(foo", word=True) == ["(foo"]
    assert found("-x-", "a -x- b-x-c", word=True) == ["-x-"]
    assert found("foo", "foo_bar foo2 éfoo foo", word=True) == ["foo"]  # é is a letter


def test_regular_expression():
    assert found(r"a.b", "axb a.b", regex=True) == ["axb", "a.b"]
    assert found(r"(\w+)_id", "user_id = 1", regex=True, case=True) == ["user_id"]
    assert found(r"x|y", "x+y", regex=True, word=True) == ["x", "y"]  # the alternation is grouped before the edges


def test_a_bad_expression_says_why():
    with pytest.raises(ReplaceError, match="missing \\), unterminated subpattern"):
        replace.matcher(Query("add((", regex=True))
    assert replace.matcher(Query("add((")).pattern  # as text it's fine


def test_empty_text_is_refused():
    with pytest.raises(ReplaceError):
        replace.matcher(Query(""))


def test_a_match_is_at_least_one_character():
    # Every line "matches" ^ and a*, at no characters: those aren't results (and a replacement can't land on them).
    assert found("^", "abc", regex=True) == []
    assert found("$", "abc", regex=True) == []
    assert found("a*", "baac a", regex=True) == ["aa", "a"]
    assert replace.matches_empty(replace.matcher(Query("a*", regex=True)))
    assert not replace.matches_empty(replace.matcher(Query("a+", regex=True)))


def test_anchors_and_spaces_are_about_one_line():
    assert found("^def", "def add", regex=True) == ["def"]
    assert found("b$", "a b", regex=True) == ["b"]
    assert found(r"\s+", "a  b", regex=True) == ["  "]


# -- lines: how a file is cut, exactly ------------------------------------------------------------------------------


def test_lines_keep_each_ending_and_the_last_line_without_one():
    text = "a\r\nb\nc\rd\n\ne"
    cut = replace.lines(text)
    assert cut.rows == [("a", "\r\n"), ("b", "\n"), ("c\rd", "\n"), ("", "\n"), ("e", "")]
    assert cut.text() == text
    assert replace.lines("x\n").rows == [("x", "\n")] and replace.lines("x\n").text() == "x\n"
    assert replace.lines("").rows == [] and replace.lines("").text() == ""


def test_a_byte_order_mark_isnt_part_of_the_first_line():
    cut = replace.lines("﻿def a():\n")
    assert cut.rows == [("def a():", "\n")] and cut.bom
    assert cut.text() == "﻿def a():\n"


# -- search: the files, the hits, the spans -------------------------------------------------------------------------


def hits(ctx, text, glob="", **switches):
    return replace.search(ctx, Query(text, **switches), glob)


def test_search_finds_each_line_with_the_spans_of_every_match(ctx):
    (ctx.root / "agent" / "core.py").write_text("def add(a, b):\n    return a - b + add(b, a)\n")
    out = hits(ctx, "add")
    assert out["results"] == [
        {"path": "agent/core.py", "line": 1, "text": "def add(a, b):", "spans": [[4, 7]]},
        {"path": "agent/core.py", "line": 2, "text": "    return a - b + add(b, a)", "spans": [[19, 22]]},
        {"path": "tests/test_core.py", "line": 1, "text": "from agent.core import add", "spans": [[23, 26]]},
        {"path": "tests/test_core.py", "line": 3, "text": "def test_add():", "spans": [[9, 12]]},
        {"path": "tests/test_core.py", "line": 4, "text": "    assert add(1, 2) == 3", "spans": [[11, 14]]},
    ]
    assert out["truncated"] is False


def test_search_is_literal_by_default(ctx):
    (ctx.root / "x.txt").write_text("axb\na.b\n")
    assert [h["line"] for h in hits(ctx, "a.b")["results"]] == [2]
    assert [h["line"] for h in hits(ctx, "a.b", regex=True)["results"]] == [1, 2]


def test_search_looks_in_hidden_folders(ctx):
    # ripgrep skips them by default: .github/ is where CI lives, and a rename has to reach it.
    (ctx.root / ".github" / "workflows").mkdir(parents=True)
    (ctx.root / ".github" / "workflows" / "ci.yml").write_text("run: make add\n")
    assert [h["path"] for h in hits(ctx, "make add")["results"]] == [".github/workflows/ci.yml"]


def test_search_finds_a_match_on_a_very_long_line_and_shows_it(ctx):
    long = "x = [" + ", ".join(str(n) for n in range(400)) + ", needle]"  # ~2,000 columns
    (ctx.root / "data.py").write_text(long + "\n")
    [hit] = hits(ctx, "needle")["results"]
    s, e = hit["spans"][0]
    assert hit["text"][s:e] == "needle" and len(hit["text"]) <= replace.SHOWN_COLUMNS and hit["cut"] is True


def test_search_honours_gitignore_and_skips_binary_files(ctx):
    (ctx.root / ".gitignore").write_text("ignored/\n")
    (ctx.root / "ignored").mkdir()
    (ctx.root / "ignored" / "x.py").write_text("needle\n")
    (ctx.root / "blob.bin").write_bytes(b"needle\0\1\2")
    (ctx.root / "ok.py").write_text("needle\n")
    assert [h["path"] for h in hits(ctx, "needle")["results"]] == ["ok.py"]


def test_search_reads_a_file_that_isnt_utf8_as_best_it_can(ctx):
    (ctx.root / "latin.txt").write_bytes("caf\xe9 needle\n".encode("latin-1"))
    [hit] = hits(ctx, "needle")["results"]
    assert hit["path"] == "latin.txt" and hit["text"][slice(*hit["spans"][0])] == "needle"


def test_the_glob_is_about_the_path_in_its_own_folder_or_the_name(ctx):
    (ctx.root / "deep" / "er").mkdir(parents=True)
    (ctx.root / "deep" / "er" / "x.py").write_text("needle\n")
    (ctx.root / "x.md").write_text("needle\n")
    assert [h["path"] for h in hits(ctx, "needle", "*.py")["results"]] == ["deep/er/x.py"]
    assert [h["path"] for h in hits(ctx, "needle", "deep/*")["results"]] == ["deep/er/x.py"]


def test_search_covers_every_folder_of_the_session_main_first(ctx, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "b.py").write_text("needle\n")
    (ctx.root / "a.py").write_text("needle\n")
    ctx.folders = [other.resolve()]
    assert [h["path"] for h in hits(ctx, "needle")["results"]] == ["a.py", str(other.resolve() / "b.py")]


def test_search_skips_a_link_that_leads_outside_the_sessions_folders(ctx, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("needle\n")
    (ctx.root / "leak.txt").symlink_to(outside)
    assert hits(ctx, "needle")["results"] == []


def test_search_stops_at_the_limit_and_says_so(ctx):
    (ctx.root / "many.txt").write_text("needle\n" * 5)
    out = replace.search(ctx, Query("needle"), "", limit=3)
    assert len(out["results"]) == 3 and out["truncated"] is True
    out = replace.search(ctx, Query("needle"), "", limit=5)
    assert len(out["results"]) == 5 and out["truncated"] is False


def test_search_matches_each_line_without_its_ending(ctx):
    (ctx.root / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    assert [h["line"] for h in hits(ctx, "one$", regex=True)["results"]] == [1]
    (ctx.root / "bom.py").write_bytes(b"\xef\xbb\xbfimport os\n")
    assert [h["path"] for h in hits(ctx, "^import", regex=True)["results"]] == ["bom.py"]


def test_ignoring_case_finds_what_re_finds_even_where_case_folding_differs(ctx):
    # re takes the Turkish İ and ı for i, and the Kelvin sign for k; the quick whole-file test mustn't skip such a file.
    (ctx.root / "tr.txt").write_text("KELVİN\nkelvın\nKelvin\n")
    assert [h["line"] for h in hits(ctx, "kelvin")["results"]] == [1, 2, 3]
    assert [h["line"] for h in hits(ctx, "KELVIN", word=True)["results"]] == [1, 2, 3]


def test_a_search_stops_when_a_newer_one_starts(ctx):
    for n in range(5):
        (ctx.root / f"f{n}.txt").write_text("needle\n")
    looked = []
    out = replace.search(ctx, Query("needle"), "f*.txt", cancelled=lambda: looked.append(1) or len(looked) > 2)
    assert out["cancelled"] is True and len(out["results"]) == 2


# -- task 2.1: plan a replacement ------------------------------------------------------------------------------------


def planned(ctx, text, with_, glob="", unsaved=(), **switches):
    return replace.plan(ctx, Query(text, **switches), with_, glob, unsaved)


def changed(p):
    return {c.path: c.after for c in p.changes}


def test_a_plan_replaces_every_match_in_each_file_and_counts_them(ctx):
    p = planned(ctx, "add", "plus")
    assert changed(p) == {"agent/core.py": "def plus(a, b):\n    return a - b\n",
                          "tests/test_core.py": "from agent.core import plus\n\ndef test_plus():\n"
                                                "    assert plus(1, 2) == 3\n"}
    assert [(c.path, c.count) for c in p.changes] == [("agent/core.py", 1), ("tests/test_core.py", 3)]
    assert p.matches == 4 and p.skipped == []
    assert all(c.before == (ctx.root / c.path).read_text() for c in p.changes)
    assert (ctx.root / "agent" / "core.py").read_text() == "def add(a, b):\n    return a - b\n"  # nothing written


def test_a_plan_follows_the_switches(ctx):
    (ctx.root / "x.txt").write_text("Add add added\n")
    assert changed(planned(ctx, "add", "X", "x.txt")) == {"x.txt": "X X Xed\n"}
    assert changed(planned(ctx, "add", "X", "x.txt", case=True)) == {"x.txt": "Add X Xed\n"}
    assert changed(planned(ctx, "add", "X", "x.txt", word=True)) == {"x.txt": "X X added\n"}


def test_groups_in_the_replacement(ctx):
    (ctx.root / "x.py").write_text("user_id = 1\norder_id = 2\n")
    p = planned(ctx, r"(\w+)_id", "$1Id", "x.py", regex=True, case=True)
    assert changed(p) == {"x.py": "userId = 1\norderId = 2\n"}
    (ctx.root / "y.py").write_text("a.b\n")
    assert changed(planned(ctx, r"(\w)\.(\w)", "$2.$1", "y.py", regex=True)) == {"y.py": "b.a\n"}


def test_a_group_that_took_no_part_is_empty(ctx):
    (ctx.root / "x.txt").write_text("ab b\n")
    assert changed(planned(ctx, r"(a)?b", "[$1]", "x.txt", regex=True)) == {"x.txt": "[a] []\n"}


def test_a_group_the_expression_doesnt_have_is_refused(ctx):
    with pytest.raises(ReplaceError, match=r"\$3.*2 groups"):
        planned(ctx, r"(a)(d)d", "$3", regex=True)
    with pytest.raises(ReplaceError, match=r"\$1.*no groups"):
        planned(ctx, "add", "$1", regex=True)


def test_a_dollar_or_a_backslash_that_isnt_a_group_is_itself(ctx):
    (ctx.root / "x.txt").write_text("price\n")
    for with_, after in [("$0", "$0"), ("$$", "$$"), ("$x", "$x"), ("cost$", "cost$"), (r"\1\n\g<0>", r"\1\n\g<0>"),
                         ("$10", "price0")]:
        assert changed(planned(ctx, "(price)", with_, "x.txt", regex=True)) == {"x.txt": after + "\n"}, with_
    # Without regular expressions, $1 is just text.
    assert changed(planned(ctx, "price", "$1", "x.txt")) == {"x.txt": "$1\n"}


def test_an_expression_that_can_match_nothing_replaces_only_real_matches(ctx):
    (ctx.root / "x.txt").write_text("baac\nccc\n")
    assert changed(planned(ctx, "a*", "A", "x.txt", regex=True)) == {"x.txt": "bAc\nccc\n"}
    assert changed(planned(ctx, "^", "# ", "x.txt", regex=True)) == {}


def test_line_endings_a_byte_order_mark_and_the_last_line_are_kept_exactly(ctx):
    raw = b"\xef\xbb\xbfadd\r\nx add\n\radd\r\nlast add"
    (ctx.root / "mixed.txt").write_bytes(raw)
    [c] = planned(ctx, "add", "sum", "mixed.txt").changes
    assert c.after.encode() == raw.replace(b"add", b"sum")
    assert c.count == 4


def test_matching_is_line_by_line_as_the_search_shows(ctx):
    (ctx.root / "x.txt").write_text("a\nb\r\nc\n")
    assert changed(planned(ctx, r"\s+", "_", "x.txt", regex=True)) == {}  # no line has any space in it
    assert changed(planned(ctx, "$", "", "x.txt", regex=True)) == {}
    assert changed(planned(ctx, r"b$", "B", "x.txt", regex=True)) == {"x.txt": "a\nB\r\nc\n"}  # before its \r\n


def test_binary_files_that_arent_utf8_and_big_ones_are_skipped_and_named(ctx):
    (ctx.root / "blob.bin").write_bytes(b"needle\0\1")
    (ctx.root / "latin.txt").write_bytes("café needle\n".encode("latin-1"))
    (ctx.root / "big.txt").write_text("needle\n" + "x" * replace.MAX_BYTES)
    (ctx.root / "none.bin").write_bytes(b"\0\1\2")  # holds no match: not named
    (ctx.root / "ok.txt").write_text("needle\n")
    p = planned(ctx, "needle", "pin")
    assert changed(p) == {"ok.txt": "pin\n"}
    assert p.skipped == [{"path": "big.txt", "why": "over 1 MB"}, {"path": "blob.bin", "why": "binary"},
                         {"path": "latin.txt", "why": "not UTF-8 text (byte 3 is 0xe9)"}]


def test_a_file_with_unsaved_edits_is_skipped_and_named(ctx):
    p = planned(ctx, "add", "plus", unsaved=["agent/core.py", "nothing/here.py"])
    assert set(changed(p)) == {"tests/test_core.py"}
    assert p.skipped == [{"path": "agent/core.py", "why": "has unsaved edits in the editor"}]


def test_a_link_out_of_the_sessions_folders_is_skipped_and_named(ctx, tmp_path):
    outside = tmp_path / "secret.py"
    outside.write_text("add\n")
    (ctx.root / "leak.py").symlink_to(outside)
    p = planned(ctx, "add", "plus")
    assert "leak.py" not in changed(p)
    assert {"path": "leak.py", "why": "a link to a file outside this session's folders"} in p.skipped
    assert outside.read_text() == "add\n"


def test_a_link_to_a_file_that_is_replaced_itself_is_named_not_planned_twice(ctx):
    (ctx.root / "alias.py").symlink_to(ctx.root / "agent" / "core.py")
    p = planned(ctx, "add", "plus")
    assert "agent/core.py" in changed(p) and "alias.py" not in changed(p)
    assert {"path": "alias.py", "why": "the same file as agent/core.py"} in p.skipped


def test_a_plan_covers_every_folder(ctx, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "b.py").write_text("add\n")
    ctx.folders = [other.resolve()]
    assert changed(planned(ctx, "add", "plus", "*.py"))[str(other.resolve() / "b.py")] == "plus\n"


def test_more_than_200_files_is_refused_with_how_to_narrow_it(ctx):
    for n in range(replace.MAX_FILES + 1):
        (ctx.root / f"f{n:03}.txt").write_text("needle\n")
    with pytest.raises(ReplaceError, match="more than 200 files.*files to include"):
        planned(ctx, "needle", "pin")
    assert len(planned(ctx, "needle", "pin", "f1*.txt").changes) == 100


def test_every_file_a_replacement_changes_is_one_the_search_lists(ctx):
    """The rule: with the same text, switches and filter, Preview replace changes only files the search lists (apart
    from the skipped ones it names). Cases where ripgrep's search and a Python walk disagreed: a hidden folder, a line
    over 300 columns, an expression in Python's dialect, the glob, a CRLF file and a BOM."""
    (ctx.root / ".github").mkdir()
    (ctx.root / ".github" / "ci.yml").write_text("run: add\n")
    (ctx.root / "wide.py").write_text("x = [" + "1, " * 200 + "add]\n")
    (ctx.root / "win.txt").write_bytes(b"add\r\nadd\r\n")
    (ctx.root / "bom.py").write_bytes(b"\xef\xbb\xbfadd = 1\n")
    (ctx.root / "deep" / "er").mkdir(parents=True)
    (ctx.root / "deep" / "er" / "x.py").write_text("addy add\n")
    (ctx.root / "latin.txt").write_bytes("add \xe9\n".encode("latin-1"))
    cases = [("add", {}, ""), ("add", {"word": True}, ""), ("add", {"case": True}, "*.py"),
             (r"^add\b", {"regex": True}, ""), (r"(?<=\[)1|add\]$", {"regex": True}, ""), ("ADD", {}, "deep/*")]
    for text, switches, glob in cases:
        listed = {h["path"] for h in replace.search(ctx, Query(text, **switches), glob)["results"]}
        p = replace.plan(ctx, Query(text, **switches), "Z", glob)
        assert set(changed(p)) <= listed, (text, switches, glob)
        assert set(changed(p)) | {s["path"] for s in p.skipped} == listed, (text, switches, glob)


# -- task 2.2: changes that know who made them -----------------------------------------------------------------------


def preview(ctx, text, with_, **kw):
    return replace.propose(ctx, replace.plan(ctx, Query(text), with_, **kw), replace.label(Query(text), with_))


def test_an_old_database_gets_the_source_column_and_its_changes_are_codepilots(tmp_path):
    import sqlite3

    from codepilot.store import Store

    home = tmp_path / "old"
    home.mkdir()
    db = sqlite3.connect(home / "codepilot.db")  # the proposals table as it was before this column
    db.executescript("""
        CREATE TABLE sessions (id TEXT PRIMARY KEY, repo TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
            tier TEXT NOT NULL DEFAULT 'main', auto_approve INTEGER NOT NULL DEFAULT 0,
            summary TEXT NOT NULL DEFAULT '',
            pending TEXT, created REAL NOT NULL, updated REAL NOT NULL);
        CREATE TABLE proposals (id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, path TEXT NOT NULL,
            old_text TEXT NOT NULL, new_text TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending', reported INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
            before_text TEXT, after_text TEXT, check_text TEXT, applied_at REAL, advice TEXT);
        INSERT INTO sessions (id, repo, created, updated) VALUES ('s1', '/x', 1, 1);
        INSERT INTO proposals (session_id, path, old_text, new_text, created) VALUES ('s1', 'a.py', 'a', 'b', 1);
    """)
    db.commit()
    db.close()
    store = Store(home)
    [old] = store.list_proposals("s1")
    assert old.source == "agent"
    mine = store.add_proposal("s1", "b.py", "x", "y", "Replace", source="user")
    assert store.get_proposal(mine.id).source == "user"
    store._db.close()
    assert Store(home).get_proposal(old.id).source == "agent"  # opening it again changes nothing


def test_propose_makes_one_waiting_change_per_file_as_the_users_and_writes_nothing(ctx):
    made = preview(ctx, "add", "plus")
    assert [(p.path, p.source, p.status, p.reason) for p in made] == [
        ("agent/core.py", "user", "pending", 'Replace "add" with "plus"'),
        ("tests/test_core.py", "user", "pending", 'Replace "add" with "plus"')]
    assert (ctx.root / "agent" / "core.py").read_text() == "def add(a, b):\n    return a - b\n"


def test_the_label_says_the_switches():
    assert replace.label(Query("a.b", regex=True, case=True, word=True), "x") == \
        'Replace "a.b" with "x" (regular expression, match case, whole word)'


@pytest.mark.parametrize("auto", ["session", "everywhere"])
def test_a_preview_never_writes_even_with_auto_apply(ctx, cfg, auto):
    from dataclasses import replace as dc_replace

    if auto == "session":
        ctx.auto_apply = True
    else:
        ctx.cfg = dc_replace(cfg, auto_apply_edits=True)
    made = preview(ctx, "add", "plus")
    assert {p.status for p in made} == {"pending"}
    assert "add" in (ctx.root / "agent" / "core.py").read_text()


def test_a_second_preview_supersedes_everything_the_first_left_waiting(ctx):
    (ctx.root / "x.txt").write_text("sub\n")
    first = preview(ctx, "add", "plus")
    agents = ctx.store.add_proposal(ctx.session_id, "agent/core.py", "a - b", "a + b", "fix")  # codepilot's: stays
    second = preview(ctx, "sub", "minus")
    statuses = {p.id: p.status for p in ctx.store.list_proposals(ctx.session_id)}
    assert [statuses[p.id] for p in first] == ["superseded", "superseded"]
    assert [statuses[p.id] for p in second] == ["pending"] and statuses[agents.id] == "pending"


def test_a_planned_change_applies_and_undoes_to_the_exact_bytes(ctx):
    from codepilot.tools import apply_proposal, revert_proposal

    raw = b"\xef\xbb\xbfadd\r\nx\nadd"
    (ctx.root / "w.txt").write_bytes(raw)
    [p] = preview(ctx, "add", "sum", glob="w.txt")
    before, after = apply_proposal(ctx.root, p)
    assert (ctx.root / "w.txt").read_bytes() == b"\xef\xbb\xbfsum\r\nx\nsum"
    ctx.store.record_applied(p.id, before, after)
    revert_proposal(ctx.root, ctx.store.get_proposal(p.id))
    assert (ctx.root / "w.txt").read_bytes() == raw


def test_a_replacement_in_an_added_folder_lands_there_and_undo_restores_it(ctx, tmp_path):
    from codepilot.tools import apply_proposal, revert_proposal

    other = (tmp_path / "other").resolve()
    other.mkdir()
    (other / "b.py").write_text("add = 1\n")
    ctx.folders = [other]
    [p] = preview(ctx, "add", "plus", glob="b.py")
    assert p.path == str(other / "b.py")
    before, after = apply_proposal(ctx.root, p, ctx.folders)
    assert (other / "b.py").read_text() == "plus = 1\n" and not (ctx.root / "b.py").exists()
    ctx.store.record_applied(p.id, before, after)
    revert_proposal(ctx.root, ctx.store.get_proposal(p.id), ctx.folders)
    assert (other / "b.py").read_text() == "add = 1\n"


def test_codepilot_hears_only_of_a_replacement_that_was_applied(ctx):
    [p] = preview(ctx, "add", "plus", glob="agent/*")
    store = ctx.store
    for status, said in [("applied", "The user replaced text in agent/core.py themselves (change #{id}: "
                                     'Replace "add" with "plus").'),
                         ("rejected", None), ("outdated", None), ("superseded", None), ("reverted", None),
                         ("failed", None), ("discarded", None)]:
        store.set_proposal_status(p.id, status)
        assert replace.outcome_note(store.get_proposal(p.id)) == (said and said.format(id=p.id)), status


@pytest.mark.parametrize("edit", ["append", "prepend", "inside"])
def test_your_change_applies_only_to_the_file_exactly_as_previewed(ctx, edit):
    """The whole file before is still "found once" after a line is added around it: that's not unchanged."""
    from codepilot.tools import ToolError, apply_proposal, can_apply

    [p] = preview(ctx, "add", "plus", glob="agent/*")
    path = ctx.root / "agent" / "core.py"
    text = path.read_text()
    path.write_text({"append": text + "# more\n", "prepend": "# more\n" + text,
                     "inside": text.replace("a - b", "a - b  # add")}[edit])
    assert not can_apply(ctx.root, p)
    with pytest.raises(ToolError, match="changed"):
        apply_proposal(ctx.root, p)
