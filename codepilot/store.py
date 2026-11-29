"""Local persistence: chat sessions and messages (short-term memory), proposals, and per-repo notes."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Marks a message steered into a running turn: part of that turn, not the start of another.
QUEUED_PREFIX = "(Sent while you were working) "

# No foreign key on purpose: deleting a chat doesn't refund it, so its usage has to outlive it for today's total and
# the daily cap.
USAGE_TABLE = """CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read INTEGER NOT NULL DEFAULT 0,
    cache_write INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL,
    local INTEGER NOT NULL DEFAULT 0,
    rewound INTEGER NOT NULL DEFAULT 0
);
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    repo TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    tier TEXT NOT NULL,
    auto_approve INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    pending TEXT,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_session ON messages(session_id, id);
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    old_text TEXT NOT NULL,
    new_text TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    reported INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
-- A file's text as an applied change found it and left it (for Undo), each kept once, by hash. One that differs from
-- another (base) in one place keeps only that place: what it shares with base at the start (head) and the end (tail)
-- are base's, and data is the middle. zlib-compressed UTF-8. See Store._keep.
CREATE TABLE IF NOT EXISTS texts (
    hash TEXT PRIMARY KEY,
    base TEXT,
    head INTEGER NOT NULL DEFAULT 0,
    tail INTEGER NOT NULL DEFAULT 0,
    depth INTEGER NOT NULL DEFAULT 0,
    data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    body TEXT NOT NULL,
    told INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
"""


@dataclass
class Session:
    id: str
    repo: str
    title: str
    tier: str
    auto_approve: bool
    summary: str
    pending: dict | None
    created: float
    updated: float
    mode: str = "act"
    context_state: dict | None = None
    model: str = ""  # explicit model chosen in the UI; empty = use the tier's model
    folders: list[str] = field(default_factory=list)  # added folders (folders.py); `repo` is the main one

    def public(self) -> dict:
        return {
            "id": self.id, "repo": self.repo, "title": self.title, "tier": self.tier,
            "auto_approve": self.auto_approve, "has_summary": bool(self.summary),
            "mode": {"act": "build"}.get(self.mode, self.mode), "model": self.model,
            "pending": self.pending is not None, "created": self.created, "updated": self.updated,
            "folders": list(self.folders),
        }


@dataclass
class Proposal:
    id: int
    session_id: str
    path: str
    old_text: str
    new_text: str
    reason: str
    status: str
    before_text: str | None = None
    after_text: str | None = None
    check_text: str | None = None
    applied_at: float | None = None  # when it was applied: undo goes newest-applied first, not by number
    advice: list | None = None  # what the package guard found about dependencies this change adds
    source: str = "agent"  # who made it: "agent" (codepilot proposed it) or "user" (the Search view's replace)


def _encode(obj: Any) -> Any:
    if isinstance(obj, bytes):
        return {"__b64__": base64.b64encode(obj).decode()}
    if isinstance(obj, dict):
        return {k: _encode(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_encode(v) for v in obj]
    return obj


def _history_chunks(content: list[dict], size: int = 1200) -> list[str]:
    """Searchable text of one message (text, tool calls, tool results), in pieces small enough to quote."""
    parts: list[str] = []
    for b in content:
        if "text" in b:
            parts.append(b["text"])
        elif "toolUse" in b:
            parts.append(f"[tool {b['toolUse'].get('name')}] {json.dumps(b['toolUse'].get('input') or {})}")
        elif "toolResult" in b:
            parts += [c["text"] for c in b["toolResult"].get("content", []) if c.get("text")]
    text = "\n".join(p for p in parts if p).strip()
    return [text[i:i + size] for i in range(0, len(text), size)] if text else []


def _decode(obj: Any) -> Any:
    if isinstance(obj, dict):
        if set(obj) == {"__b64__"}:
            return base64.b64decode(obj["__b64__"])
        return {k: _decode(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_decode(v) for v in obj]
    return obj


def _shared(a: str, b: str, at_start: bool) -> int:
    """How many characters a and b share at the start (or the end), found by halving with slice compares, which run at
    C speed: a character at a time takes seconds on 5 MB."""
    lo, hi = 0, min(len(a), len(b))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        same = a[:mid] == b[:mid] if at_start else a[len(a) - mid:] == b[len(b) - mid:]
        lo, hi = (mid, hi) if same else (lo, mid - 1)
    return lo


def _pack(text: str) -> bytes:
    return zlib.compress(text.encode("utf-8", "surrogatepass"), 6)


def _unpack(data: bytes) -> str:
    return zlib.decompress(data).decode("utf-8", "surrogatepass")


class Store:
    def __init__(self, home: Path):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "notes").mkdir(exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.home / "codepilot.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA + USAGE_TABLE)
        self._texts: dict[str, str] = {}  # texts read lately, by hash (Store._text)
        self._migrate()

    def _migrate(self) -> None:
        """Add columns introduced after a database was created."""
        wanted = {"sessions": [("mode", "TEXT NOT NULL DEFAULT 'act'"), ("context_state", "TEXT"),
                               ("model", "TEXT NOT NULL DEFAULT ''"), ("folders", "TEXT NOT NULL DEFAULT '[]'")],
                  "proposals": [("before_text", "TEXT"), ("after_text", "TEXT"), ("check_text", "TEXT"),
                                ("applied_at", "REAL"), ("advice", "TEXT"),
                                ("source", "TEXT NOT NULL DEFAULT 'agent'"),
                                # (texts.hash: newer changes keep their texts there; older rows keep them in the row)
                                ("before_ref", "TEXT"), ("after_ref", "TEXT")],
                  "usage": [("local", "INTEGER NOT NULL DEFAULT 0"), ("rewound", "INTEGER NOT NULL DEFAULT 0")]}
        with self._lock, self._db:
            for table, cols in wanted.items():
                have = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
                for name, decl in cols:
                    if name not in have:
                        self._db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
            if self._db.execute("PRAGMA foreign_key_list(usage)").fetchone():
                self._drop_usage_cascade()

    def _drop_usage_cascade(self) -> None:
        """SQLite can't drop a foreign key, so usage is rebuilt, in one transaction so a crash can't lose it."""
        columns = ("id, session_id, model, input_tokens, output_tokens, cache_read, cache_write, created, local, "
                   "rewound")
        self._db.execute("BEGIN")
        self._db.execute("ALTER TABLE usage RENAME TO usage_cascading")
        self._db.execute(USAGE_TABLE)
        self._db.execute(f"INSERT INTO usage ({columns}) SELECT {columns} FROM usage_cascading")
        self._db.execute("DROP TABLE usage_cascading")

    # -- sessions -------------------------------------------------------------------------------

    def create_session(self, repo: str, tier: str, auto_approve: bool = False) -> Session:
        now = time.time()
        sid = uuid.uuid4().hex[:12]
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO sessions (id, repo, tier, auto_approve, created, updated, mode)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (sid, repo, tier, int(auto_approve), now, now, "build"),
            )
        return self.get_session(sid)

    def get_session(self, sid: str) -> Session:
        with self._lock:
            row = self._db.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
        if row is None:
            raise KeyError(f"no session {sid}")
        return self._session(row)

    def has_session(self, sid: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM sessions WHERE id = ?", (sid,)).fetchone() is not None

    def list_sessions(self, limit: int = 50) -> list[Session]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM sessions ORDER BY updated DESC LIMIT ?", (limit,)).fetchall()
        return [self._session(r) for r in rows]

    def update_session(self, sid: str, **fields: Any) -> None:
        allowed = {"title", "tier", "auto_approve", "summary", "pending", "repo", "mode", "context_state", "model",
                   "folders"}
        if not fields or not set(fields) <= allowed:
            raise ValueError(f"bad session fields: {set(fields) - allowed}")
        if "pending" in fields:
            fields["pending"] = None if fields["pending"] is None else json.dumps(_encode(fields["pending"]))
        if "context_state" in fields:
            fields["context_state"] = None if fields["context_state"] is None else json.dumps(fields["context_state"])
        if "auto_approve" in fields:
            fields["auto_approve"] = int(bool(fields["auto_approve"]))
        if "folders" in fields:
            fields["folders"] = json.dumps([str(p) for p in fields["folders"]])
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._db:
            self._db.execute(f"UPDATE sessions SET {cols}, updated = ? WHERE id = ?",
                             (*fields.values(), time.time(), sid))

    def delete_session(self, sid: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            self._drop_unused_texts()

    @staticmethod
    def _session(row: sqlite3.Row) -> Session:
        return Session(
            id=row["id"], repo=row["repo"], title=row["title"], tier=row["tier"],
            auto_approve=bool(row["auto_approve"]), summary=row["summary"],
            pending=_decode(json.loads(row["pending"])) if row["pending"] else None,
            created=row["created"], updated=row["updated"], mode=row["mode"] or "act",
            context_state=json.loads(row["context_state"]) if row["context_state"] else None,
            model=row["model"] or "", folders=json.loads(row["folders"] or "[]"),
        )

    # -- messages -------------------------------------------------------------------------------

    def add_message(self, sid: str, role: str, content: list[dict]) -> int:
        now = time.time()
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO messages (session_id, role, content, created) VALUES (?, ?, ?, ?)",
                (sid, role, json.dumps(_encode(content)), now),
            )
            self._db.execute("UPDATE sessions SET updated = ? WHERE id = ?", (now, sid))
            return cur.lastrowid

    def messages(self, sid: str, include_archived: bool = False) -> list[tuple[int, dict]]:
        sql = "SELECT id, role, content FROM messages WHERE session_id = ?"
        if not include_archived:
            sql += " AND archived = 0"
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY id", (sid,)).fetchall()
        return [(r["id"], {"role": r["role"], "content": _decode(json.loads(r["content"]))}) for r in rows]

    def live_messages(self, sid: str) -> list[dict]:
        return [m for _, m in self.messages(sid)]

    def last_message(self, sid: str) -> tuple[int, dict] | None:
        rows = self.messages(sid)
        return rows[-1] if rows else None

    def replace_content(self, mid: int, content: list[dict]) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE messages SET content = ? WHERE id = ?", (json.dumps(_encode(content)), mid))

    def is_archived(self, mid: int) -> bool:
        with self._lock:
            row = self._db.execute("SELECT archived FROM messages WHERE id = ?", (mid,)).fetchone()
        return bool(row and row["archived"])

    def delete_messages_from(self, sid: str, mid: int) -> int:
        """Delete a message and everything after it in the session (rewinding the conversation).

        Its usage stays, because it was billed, but is marked: it no longer belongs to any turn.
        """
        with self._lock, self._db:
            self._db.execute("UPDATE usage SET rewound = 1 WHERE session_id = ? AND created >= "
                             "(SELECT created FROM messages WHERE id = ?)", (sid, mid))
            return self._db.execute("DELETE FROM messages WHERE session_id = ? AND id >= ?", (sid, mid)).rowcount

    def archive_messages(self, sid: str, ids: list[int]) -> None:
        if not ids:
            return
        with self._lock, self._db:
            self._db.executemany("UPDATE messages SET archived = 1 WHERE session_id = ? AND id = ?",
                                 [(sid, i) for i in ids])

    def search_history(self, sid: str, query: str, scope: str = "session", limit: int = 8) -> list[dict]:
        """BM25 keyword search over conversation history that is no longer in the model's context.

        scope "session": this session's archived (compacted) messages. scope "workspace": also every
        message of earlier sessions on the same folder. Built in memory per query; histories are small.
        """
        terms = re.findall(r"\w{2,}", query)
        if not terms:
            return []
        sql = "SELECT m.id, m.session_id, m.role, m.content, m.created, s.title FROM messages m " \
              "JOIN sessions s ON s.id = m.session_id WHERE (m.session_id = ? AND m.archived = 1)"
        args: list[Any] = [sid]
        if scope == "workspace":
            sql += " OR (m.session_id != ? AND s.repo = (SELECT repo FROM sessions WHERE id = ?) AND s.repo != '')"
            args += [sid, sid]
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        fts = sqlite3.connect(":memory:")
        fts.execute("CREATE VIRTUAL TABLE h USING fts5(body, mid UNINDEXED, sid UNINDEXED, role UNINDEXED, "
                    "created UNINDEXED, title UNINDEXED)")
        for r in rows:
            for chunk in _history_chunks(_decode(json.loads(r["content"]))):
                fts.execute("INSERT INTO h VALUES (?, ?, ?, ?, ?, ?)",
                            (chunk, r["id"], r["session_id"], r["role"], r["created"], r["title"]))
        match = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
        hits = fts.execute("SELECT body, mid, sid, role, created, title FROM h WHERE h MATCH ? "
                           "ORDER BY bm25(h) LIMIT ?", (match, limit)).fetchall()
        fts.close()
        return [{"text": b, "message_id": m, "session_id": s, "role": ro, "created": c, "session_title": t}
                for b, m, s, ro, c, t in hits]

    # -- proposals ------------------------------------------------------------------------------

    def add_proposal(self, sid: str, path: str, old_text: str, new_text: str, reason: str,
                     pid: int | None = None, source: str = "agent") -> Proposal:
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT INTO proposals (id, session_id, path, old_text, new_text, reason, created, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, sid, path, old_text, new_text, reason, time.time(), source),
            )
        return self.get_proposal(cur.lastrowid)

    def get_proposal(self, pid: int) -> Proposal:
        with self._lock:
            row = self._db.execute("SELECT * FROM proposals WHERE id = ?", (pid,)).fetchone()
        if row is None:
            raise KeyError(f"no proposal {pid}")
        before = self._text(row["before_ref"]) if row["before_ref"] else row["before_text"]
        after = self._text(row["after_ref"]) if row["after_ref"] else row["after_text"]
        return Proposal(row["id"], row["session_id"], row["path"], row["old_text"], row["new_text"],
                        row["reason"], row["status"], before, after, row["check_text"],
                        row["applied_at"], json.loads(row["advice"]) if row["advice"] else [], row["source"])

    def list_proposals(self, sid: str) -> list[Proposal]:
        with self._lock:
            rows = self._db.execute("SELECT id FROM proposals WHERE session_id = ? ORDER BY id", (sid,)).fetchall()
        return [self.get_proposal(r["id"]) for r in rows]

    def set_proposal_advice(self, pid: int, advice: list[dict]) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE proposals SET advice = ? WHERE id = ?", (json.dumps(advice), pid))

    def set_proposal_path(self, pid: int, path: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE proposals SET path = ? WHERE id = ?", (path, pid))

    def set_proposal_status(self, pid: int, status: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE proposals SET status = ?, reported = 0 WHERE id = ?", (status, pid))

    def message_created(self, mid: int, sid: str | None = None) -> float | None:
        sql, args = "SELECT created FROM messages WHERE id = ?", [mid]
        if sid is not None:
            sql, args = sql + " AND session_id = ?", args + [sid]
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return row["created"] if row else None

    def discard_pending_since(self, sid: str, since: float) -> list[int]:
        """codepilot's pending proposals made at or after `since` (the conversation was rewound past them). The user's
        own (a replacement waiting for review) don't belong to the conversation, so they stay."""
        with self._lock, self._db:
            rows = self._db.execute("SELECT id FROM proposals WHERE session_id = ? AND status = 'pending' "
                                    "AND source != 'user' AND created >= ?", (sid, since)).fetchall()
            ids = [r["id"] for r in rows]
            self._db.executemany("UPDATE proposals SET status = 'discarded', reported = 1 WHERE id = ?",
                                 [(i,) for i in ids])
        return ids

    def applied_since(self, sid: str, since: float) -> list[Proposal]:
        """Applied proposals made at or after `since` (the same rule as discard_pending_since), most recently
        applied first. Changes are reviewed in any order, so that's not their number order."""
        with self._lock:
            rows = self._db.execute("SELECT id FROM proposals WHERE session_id = ? AND status = 'applied' "
                                    "AND created >= ? ORDER BY COALESCE(applied_at, 0) DESC, id DESC",
                                    (sid, since)).fetchall()
        return [self.get_proposal(r["id"]) for r in rows]

    def record_applied(self, pid: int, before: str | None, after: str, check: str = "") -> None:
        """Mark applied, keep before/after text for undo, and any post-apply check findings. The texts are kept once
        each (texts): a change's before is usually the last change's after, and its after differs from its before in
        one place, so ten edits to a 5 MB notebook cost about one copy, not twenty."""
        with self._lock, self._db:
            row = self._db.execute("SELECT session_id, path FROM proposals WHERE id = ?", (pid,)).fetchone()
            last = self._db.execute(
                "SELECT after_ref FROM proposals WHERE session_id = ? AND path = ? AND after_ref IS NOT NULL "
                "AND id != ? ORDER BY applied_at DESC LIMIT 1", (row["session_id"], row["path"], pid)).fetchone() \
                if row else None
            before_ref = self._keep(before, last["after_ref"] if last else None) if before is not None else None
            after_ref = self._keep(after, before_ref)
            self._db.execute("UPDATE proposals SET status = 'applied', reported = 0, before_text = NULL, "
                             "after_text = NULL, before_ref = ?, after_ref = ?, check_text = ?, applied_at = ? "
                             "WHERE id = ?", (before_ref, after_ref, check or None, time.time(), pid))

    # -- texts: kept once, and against a near one ----------------------------------------------------------------------
    TEXT_DEPTH = 16  # a text kept against another, against another...: past this many, it's kept whole again

    def _keep(self, text: str, near: str | None) -> str:
        """text's hash, keeping it if it isn't kept yet: as the place where it differs from `near` (another kept
        text) when that's under half of it, else whole. (Called inside a transaction.)"""
        key = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
        if self._db.execute("SELECT 1 FROM texts WHERE hash = ?", (key,)).fetchone():
            return key
        base = self._db.execute("SELECT depth FROM texts WHERE hash = ?", (near,)).fetchone() if near else None
        if base is not None and base["depth"] < self.TEXT_DEPTH:
            other = self._text(near)
            head = _shared(text, other, at_start=True)
            tail = _shared(text[head:], other[head:], at_start=False)
            middle = text[head:len(text) - tail]
            if len(middle) * 2 < len(text):
                self._db.execute("INSERT INTO texts (hash, base, head, tail, depth, data) VALUES (?, ?, ?, ?, ?, ?)",
                                 (key, near, head, tail, base["depth"] + 1, _pack(middle)))
                return key
        self._db.execute("INSERT INTO texts (hash, data) VALUES (?, ?)", (key, _pack(text)))
        return key

    def _text(self, key: str) -> str:
        cached = self._texts.get(key)
        if cached is not None:
            return cached
        with self._lock:
            row = self._db.execute("SELECT * FROM texts WHERE hash = ?", (key,)).fetchone()
        if row is None:
            raise KeyError(f"no text {key}")
        text = _unpack(row["data"])
        if row["base"]:
            other = self._text(row["base"])
            text = other[:row["head"]] + text + other[len(other) - row["tail"]:]
        self._texts[key] = text
        while len(self._texts) > 8:  # (the last few: a chain of edits to one file reads each from the one before)
            self._texts.pop(next(iter(self._texts)))
        return text

    def _drop_unused_texts(self) -> None:
        """Texts no change keeps any more, nor any text that is kept against them. (Inside a transaction.)"""
        used = {r[0] for r in self._db.execute("SELECT before_ref FROM proposals WHERE before_ref IS NOT NULL "
                                               "UNION SELECT after_ref FROM proposals WHERE after_ref IS NOT NULL")}
        bases = dict(self._db.execute("SELECT hash, base FROM texts").fetchall())
        keep, todo = set(), list(used)
        while todo:
            key = todo.pop()
            if key in keep or key not in bases:
                continue
            keep.add(key)
            if bases[key]:
                todo.append(bases[key])
        gone = [k for k in bases if k not in keep]
        self._db.executemany("DELETE FROM texts WHERE hash = ?", [(k,) for k in gone])
        for k in gone:
            self._texts.pop(k, None)

    def mark_reported(self, pid: int) -> None:
        """The model has heard this proposal's outcome (an auto-applied change, told in its tool result)."""
        with self._lock, self._db:
            self._db.execute("UPDATE proposals SET reported = 1 WHERE id = ?", (pid,))

    def take_unreported_outcomes(self, sid: str) -> list[Proposal]:
        """Proposals the user has acted on since the model last heard about them."""
        with self._lock, self._db:
            rows = self._db.execute(
                "SELECT id FROM proposals WHERE session_id = ? AND status != 'pending' AND reported = 0 ORDER BY id",
                (sid,)).fetchall()
            self._db.executemany("UPDATE proposals SET reported = 1 WHERE id = ?", [(r["id"],) for r in rows])
        return [self.get_proposal(r["id"]) for r in rows]

    # -- verification receipts (pending changes tested on a copy before review) -----------------

    def add_receipt(self, sid: str, receipt: dict) -> int:
        with self._lock, self._db:
            return self._db.execute(
                "INSERT INTO receipts (session_id, fingerprint, status, body, created) VALUES (?, ?, ?, ?, ?)",
                (sid, receipt["fingerprint"], receipt["status"], json.dumps(receipt), time.time())).lastrowid

    def latest_receipt(self, sid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT id, body, told FROM receipts WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                                   (sid,)).fetchone()
        return {**json.loads(row["body"]), "id": row["id"], "told": bool(row["told"])} if row else None

    def mark_receipt_told(self, rid: int) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE receipts SET told = 1 WHERE id = ?", (rid,))

    # -- token usage ----------------------------------------------------------------------------

    def add_usage(self, sid: str, model: str, usage: dict, local: bool = False) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO usage (session_id, model, input_tokens, output_tokens, cache_read, cache_write,"
                " created, local) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, model, usage.get("inputTokens", 0), usage.get("outputTokens", 0),
                 usage.get("cacheReadInputTokens", 0), usage.get("cacheWriteInputTokens", 0), time.time(), int(local)),
            )

    def usage(self, sid: str) -> dict:
        with self._lock:
            rows = self._db.execute(
                "SELECT model, local, COUNT(*) AS calls, SUM(input_tokens) AS input, SUM(output_tokens) AS output, "
                "SUM(cache_read) AS cache_read, SUM(cache_write) AS cache_write FROM usage WHERE session_id = ? "
                "GROUP BY model, local", (sid,)).fetchall()
        return {"by_model": [dict(r) for r in rows]}

    def usage_since(self, since: float) -> list[dict]:
        """Usage by model across all sessions."""
        with self._lock:
            rows = self._db.execute(
                "SELECT model, local, COUNT(*) AS calls, SUM(input_tokens) AS input, SUM(output_tokens) AS output, "
                "SUM(cache_read) AS cache_read, SUM(cache_write) AS cache_write FROM usage WHERE created >= ? "
                "GROUP BY model, local", (since,)).fetchall()
        return [dict(r) for r in rows]

    def usage_rows(self, sid: str) -> list[dict]:
        """One row per model call, leaving out rewound turns: their times now fall inside the turn before."""
        with self._lock:
            rows = self._db.execute("SELECT model, local, input_tokens AS input, output_tokens AS output, cache_read, "
                                    "cache_write, created FROM usage WHERE session_id = ? AND rewound = 0 ORDER BY id",
                                    (sid,)).fetchall()
        return [dict(r) for r in rows]

    def turn_starts(self, sid: str) -> list[tuple[int, float, str]]:
        """(message id, created, text) of each message that started a turn, compacted ones included."""
        with self._lock:
            rows = self._db.execute("SELECT id, created, content FROM messages WHERE session_id = ? AND role = 'user' "
                                    "ORDER BY id", (sid,)).fetchall()
        starts = []
        for row in rows:
            # A new message can follow tool results (a stopped turn resuming) or steering, in the same message.
            texts = [b["text"] for b in json.loads(row["content"]) if "text" in b]
            text = next((t for t in texts if not t.startswith(("<turn_context>", QUEUED_PREFIX))), None)
            if text is not None:
                starts.append((row["id"], row["created"], text))
        return starts

    # -- per-repo notes (memory that outlives a session) ---------------------------------------

    @staticmethod
    def folder_key(repo: str) -> str:
        """A folder's name in codepilot's home: its notes file, and its memories' folder (memory.py)."""
        resolved = str(Path(repo).expanduser().resolve())
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(resolved).name)[:40]
        digest = hashlib.sha1(resolved.encode()).hexdigest()[:8]
        return f"{slug}-{digest}"

    def notes_path(self, repo: str) -> Path:
        return self.home / "notes" / f"{self.folder_key(repo)}.md"

    def read_notes(self, repo: str) -> str:
        path = self.notes_path(repo)
        return path.read_text() if path.exists() else ""

    def add_note(self, repo: str, note: str) -> None:
        path = self.notes_path(repo)
        with self._lock, path.open("a") as fh:
            fh.write(f"- {note.strip()}\n")
