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
