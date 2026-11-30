"""An applied change keeps the file as it was and as it became, for Undo, exactly. Each whole text is kept once (a
change's before is usually the last one's after), and one that differs from another in one place is kept as that
place: ten edits to a 5 MB notebook no longer cost 2 × 5 MB each."""

import base64
import os
import sqlite3

import pytest

from codepilot.store import Store


def size(home):
    con = sqlite3.connect(home / "codepilot.db")
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.execute("VACUUM")
    con.close()
    return sum(p.stat().st_size for p in home.glob("codepilot.db*"))


def big_text(mb=5):
    """A notebook-sized text of invented, incompressible data (base64, as a chart is saved)."""
    return base64.b64encode(os.urandom(int(mb * (1 << 20) * 3 / 4))).decode()


@pytest.mark.parametrize("before, after", [
    ("a\r\nb\r\n", "a\r\nB\r\n"), ("", "new file\n"), (None, "created\n"), ("café — 🙂\n", "café — 😀\n"),
    ("same", "same"), ("x" * 10, ""),
])
def test_a_change_keeps_its_texts_exactly(tmp_path, before, after):
    store = Store(tmp_path)
    sid = store.create_session(str(tmp_path), "main").id
    p = store.add_proposal(sid, "f.txt", "o", "n", "r")
    store.record_applied(p.id, before, after, "checked")
    got = store.get_proposal(p.id)
    assert (got.before_text, got.after_text, got.check_text, got.status) == (before, after, "checked", "applied")
    assert Store(tmp_path).get_proposal(p.id).after_text == after  # (read back by a new connection too)


def test_ten_edits_to_a_five_megabyte_file_cost_about_one_copy(tmp_path):
    store = Store(tmp_path)
    sid = store.create_session(str(tmp_path), "main").id
    text, start = big_text(), size(tmp_path)
    texts = [text]
    for i in range(10):
        at = (i + 1) * 400_000
        after = text[:at] + f"<edit {i}>" + text[at + 2000:]  # (a cell's piece replaced, somewhere in the middle)
        p = store.add_proposal(sid, "big.ipynb", text[at:at + 2000], f"<edit {i}>", "r")
        store.record_applied(p.id, text, after)
        text = after
        texts.append(text)
    grown = size(tmp_path) - start
    assert grown < 8 * (1 << 20), f"{grown / (1 << 20):.1f} MB"  # was 2 x 5 MB a change
    for i, p in enumerate(store.list_proposals(sid)):
        assert (p.before_text, p.after_text) == (texts[i], texts[i + 1])


def test_a_long_run_of_edits_reads_back_exactly_and_quickly(tmp_path):
    import time

    store = Store(tmp_path)
    sid = store.create_session(str(tmp_path), "main").id
    text = big_text(1)
    for i in range(120):
        after = text.replace(text[5000 + i * 10:5010 + i * 10], f"{i:010d}", 1)
        store.record_applied(store.add_proposal(sid, "f", "o", "n", "r").id, text, after)
        text = after
    t = time.perf_counter()
    last = store.list_proposals(sid)[-1]
    assert last.after_text == text and time.perf_counter() - t < 2.0


def test_an_unrelated_before_is_kept_whole_and_texts_are_shared_between_sessions(tmp_path):
    store = Store(tmp_path)
    a, b = (store.create_session(str(tmp_path), "main").id for _ in range(2))
    one, two = big_text(1), big_text(1)
    store.record_applied(store.add_proposal(a, "f", "o", "n", "r").id, one, one + "!")
    store.record_applied(store.add_proposal(b, "f", "o", "n", "r").id, two, one)  # (someone else's file now)
    assert store.list_proposals(b)[0].before_text == two and store.list_proposals(b)[0].after_text == one


def test_deleting_a_session_drops_the_texts_only_it_used(tmp_path):
    store = Store(tmp_path)
    a, b = (store.create_session(str(tmp_path), "main").id for _ in range(2))
    shared, own = big_text(2), big_text(2)
    store.record_applied(store.add_proposal(a, "f", "o", "n", "r").id, shared, shared + "a")
    store.record_applied(store.add_proposal(b, "f", "o", "n", "r").id, shared, shared + "b")
    store.record_applied(store.add_proposal(b, "g", "o", "n", "r").id, own, own + "b")
    full = size(tmp_path)
    store.delete_session(b)
    assert size(tmp_path) < full - (1 << 20)  # b's own text went (about 1.5 MB, compressed)
    p = store.list_proposals(a)[0]
    assert (p.before_text, p.after_text) == (shared, shared + "a")  # a's, shared with b, stayed
    store.delete_session(a)
    assert size(tmp_path) < 1 << 20


def test_an_old_database_with_texts_in_its_rows_still_reads_and_gains_the_new_ones(tmp_path):
    con = sqlite3.connect(tmp_path / "codepilot.db")
    con.executescript("""
      CREATE TABLE sessions (id TEXT PRIMARY KEY, repo TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
        tier TEXT NOT NULL, auto_approve INTEGER NOT NULL DEFAULT 0, summary TEXT NOT NULL DEFAULT '',
        pending TEXT, created REAL NOT NULL, updated REAL NOT NULL);
      CREATE TABLE proposals (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(id)
        ON DELETE CASCADE, path TEXT NOT NULL, old_text TEXT NOT NULL, new_text TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', reported INTEGER NOT NULL DEFAULT 0,
        created REAL NOT NULL, before_text TEXT, after_text TEXT, check_text TEXT, applied_at REAL);
      INSERT INTO sessions VALUES ('s1', '/x', '', 'main', 0, '', NULL, 1, 1);
      INSERT INTO proposals (session_id, path, old_text, new_text, status, created, before_text, after_text)
        VALUES ('s1', 'a.py', 'a', 'b', 'applied', 1, 'old a\r\n', 'old b\r\n');""")
    con.commit()
    con.close()
    store = Store(tmp_path)
    p = store.get_proposal(1)
    assert (p.before_text, p.after_text, p.source) == ("old a\r\n", "old b\r\n", "agent")
    q = store.add_proposal("s1", "a.py", "b", "c", "r")
    store.record_applied(q.id, "old b\r\n", "old c\r\n")
    assert store.get_proposal(q.id).after_text == "old c\r\n" and Store(tmp_path).get_proposal(1).after_text == "old b\r\n"
