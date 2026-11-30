"""Memories: what codepilot learns about you and a project, kept across sessions (spec workspace-memory).

Each memory is one readable Markdown file, front matter then the memory, under ~/.codepilot/memory/:

  global/<name>.md                    everywhere: about you, and corrections and lessons that hold in any project
  folders/<slug>-<digest>/<name>.md   this project: the session's main folder (the notes file's slug and digest)

The folder a file is in is its scope. Each folder also has .history/: the version before every change and removal,
so Undo puts a file back byte for byte. The file's name is the memory's name, and a file edited by hand is read as it
is. Nothing here deletes a memory on its own: forget and undo are the user's (or codepilot's, shown to the user).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from .context import DEFAULT_TOKENS_PER_CHAR
from .diagnostics import SECRET_PATTERNS
from .store import Store

KINDS = {"you": "about you", "correction": "correction", "fact": "project fact", "lesson": "lesson",
         "pointer": "pointer"}
SCOPES = {"everywhere": "everywhere", "project": "this project"}
ONLY = {"you": "everywhere", "fact": "project", "pointer": "project"}  # 1.3: these kinds have one place
NEEDS_REASON = {"correction", "lesson"}
MODES = ("on", "ask", "off")
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_NAME = 60
MAX_CHARS = 2000  # the memory itself with its why and how: one thing, not a document
MAX_DESCRIPTION = 200
IMPORT_DESCRIPTION = 120
BUDGET_TOKENS = 3000  # what a session is given at the start (2.4), counted as the context meter counts
HISTORY = ".history"
CHANGES = ".changes"  # every change by its id, and whether it was undone: Undo names one, so it runs once
PENDING = ".pending"  # Ask first: memories waiting for Keep or Discard, and what became of each
_ID = re.compile(r"^[0-9a-f]{16}$")
_FRONT = re.compile(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)(.*)$", re.DOTALL)
_REASONS = re.compile(r"^(.*?)(?:\n[ \t]*\*\*Why:\*\*[ \t]*(.*?))?(?:\n[ \t]*\*\*How to apply:\*\*[ \t]*(.*))?$",
                      re.DOTALL)
_LOCK = threading.RLock()
# What each of diagnostics' patterns finds, in words; keyed by its replacement, which names it there.
_SECRETS = {"[aws-access-key]": "an AWS access key", "[anthropic-key]": "an Anthropic API key",
            "[api-key]": "an API key", "[github-token]": "a GitHub token", "[slack-token]": "a Slack token",
            "Bearer [redacted]": "a bearer token", r"\1[user]:[redacted]@": "a password in a URL",
            "[email]": "an email address", "[jwt]": "a JSON web token"}
# Backticked text names a path when it has a / or one of these suffixes (so `os.path.join` and `make test` don't).
PATH_SUFFIXES = {"py", "pyi", "js", "mjs", "cjs", "ts", "tsx", "jsx", "json", "jsonl", "md", "mdx", "txt", "toml",
                 "yaml", "yml", "ini", "cfg", "conf", "env", "html", "htm", "css", "scss", "sh", "bash", "zsh", "rs",
                 "go", "java", "kt", "kts", "rb", "php", "c", "h", "cc", "cpp", "hpp", "cs", "swift", "sql", "ipynb",
                 "lock", "xml", "csv", "tsv", "mk", "gradle", "tf", "tfvars", "proto", "graphql", "vue", "svelte",
                 "lua", "r", "pl", "ps1", "bat", "cmake", "properties", "log"}
_BACKTICKED = re.compile(r"`([^`\n]+)`")
_NOT_A_PATH = re.compile(r"[\s*?<>{}\[\]()|$\"',;=]|://")


class MemoryRefused(ValueError):
    """A memory that can't be kept as it is, and why, in words the model and the user can act on."""


class Conflict(MemoryRefused):
    """A memory's file changed on disk after it was opened in the editor."""


@dataclass
class Memory:
    name: str
    kind: str
    scope: str  # everywhere | project: the folder the file is in
    description: str
    text: str
    why: str = ""
    how: str = ""
    overrides: str = ""  # a project memory: the global memory it replaces in this folder (1.4)
    created: str = ""
    updated: str = ""
    used: str = ""
    session: str = ""
    error: str = ""  # a file that can't be used, and why: listed for the user, never given to the model
    path: Path | None = field(default=None, compare=False)

    def body(self) -> str:
        parts = [self.text.strip()]
        if self.why.strip():
            parts.append(f"**Why:** {self.why.strip()}")
        if self.how.strip():
            parts.append(f"**How to apply:** {self.how.strip()}")
        return "\n\n".join(parts)

    def file_text(self) -> str:
        meta = [f"name: {self.name}", f"kind: {self.kind}", f"description: {self.description}"]
        if self.overrides:
            meta.append(f"overrides: {self.overrides}")
        meta += [f"created: {self.created}", f"updated: {self.updated}", f"used: {self.used}",
                 f"session: {self.session}".rstrip()]
        return "---\n" + "\n".join(meta) + "\n---\n" + self.body() + "\n"

    def public(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "path"} | {"path": str(self.path or "")}


@dataclass
class Change:
    """What one save, update, move or forget did, enough to undo it exactly. `steps` are (file, its copy in .history
    before the change, or "" if it didn't exist), relative to the memory folder: the page sends a change back for
    Undo, so it must not be able to name any other file."""
    action: str  # saved | updated | moved | forgotten | undone
    name: str
    scope: str
    previous: str = ""  # an update that renamed the memory: its old name
    from_scope: str = ""  # a move, or an update that moved it
    steps: list[tuple[str, str]] = field(default_factory=list)
    id: str = ""  # in .changes/, once recorded

    @property
    def history(self) -> str:
        return self.steps[0][1] if self.steps else ""

    def to_dict(self) -> dict:
        return {"action": self.action, "name": self.name, "scope": self.scope, "previous": self.previous,
                "from_scope": self.from_scope, "steps": [list(s) for s in self.steps], "id": self.id}

    @classmethod
    def from_dict(cls, data: dict) -> Change:
        try:
            steps = [(str(f), str(c)) for f, c in data.get("steps") or []]
            return cls(str(data["action"]), str(data["name"]), str(data["scope"]), str(data.get("previous") or ""),
                       str(data.get("from_scope") or ""), steps, str(data.get("id") or ""))
        except (KeyError, TypeError, ValueError):
            raise MemoryRefused("that change can't be undone: it isn't one codepilot made") from None


@dataclass
class Given:
    """What a session is given at the start (2.1): the text, and what it holds."""
    text: str
    full: list[str] = field(default_factory=list)
    index: list[str] = field(default_factory=list)
    overridden: list[str] = field(default_factory=list)
    left_out: int = 0


@dataclass
class ImportReport:
    imported: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def tokens(text: str) -> int:
    """What text costs in a request, as the context meter estimates it before a reply calibrates it."""
    return round(len(text) * DEFAULT_TOKENS_PER_CHAR)


def secret(text: str) -> str | None:
    """What in this text looks like a secret, in words, or None. diagnostics' patterns: the logs redact the same."""
    for pattern, repl in SECRET_PATTERNS:
        found = pattern.search(text or "")
        if found:
            what = _SECRETS.get(repl) or f"a {found.group(1).lower()} with its value"
            return f"{what} ({found.group(0)[:4]}…)"
    return None


def name_from(text: str) -> str:
    """A memory name from the first words of a text."""
    words = re.findall(r"[a-z0-9]+", text.lower())[:6]
    name = ""
    for w in words:
        if len(name) + len(w) + 1 > MAX_NAME:
            break
        name = f"{name}-{w}" if name else w
    return name or "memory"


def stale(memory: Memory, folders: Sequence[Path]) -> list[str]:
    """The paths a memory names in backticks that exist in none of the session's folders (5.1)."""
    out: list[str] = []
    for part in (memory.text, memory.why, memory.how, memory.description):
        for raw in _BACKTICKED.findall(part or ""):
            ref = re.sub(r":\d+(?::\d+)?$", "", raw.strip())
            if not ref or _NOT_A_PATH.search(ref) or ref in out:
                continue
            bare = ref.rstrip("/")
            if not ("/" in ref or Path(bare).suffix[1:].lower() in PATH_SUFFIXES
                    or re.fullmatch(r"\.[A-Za-z0-9_-]+", bare)):
                continue
            path = Path(ref).expanduser()
            found = path.exists() if path.is_absolute() else any((f / ref).exists() for f in folders)
            if not found:
                out.append(ref)
    return out


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _meta(block: str) -> dict[str, str]:
    meta = {}
    for line in block.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and not key.startswith((" ", "\t")):
            meta[key.strip()] = _unquote(value)
    return meta


_ONE_PLACE = {"you": "a memory about you is always everywhere", "fact": "a project fact is always this project's",
              "pointer": "a pointer is always this project's"}


def _scope_rule(kind: str, scope: str) -> str | None:
    if kind in ONLY and ONLY[kind] != scope:
        return _ONE_PLACE[kind]
    return None


def _write(path: Path, data: bytes) -> None:
    """Written whole or not at all: a temporary file renamed into place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


write_atomic = _write  # (memory_promote.py records its promotions the same way)


class Memories:
    """The memories a session can see: global ones, and its main folder's (`root`). `folders` are all the session's
    folders, for checking the paths a memory names. `clock` gives the time (tests fix it)."""

    def __init__(self, home: Path, root: Path | None, folders: Sequence[Path] = (),
                 clock: Callable[[], datetime] = datetime.now):
        self.home = Path(home)
        self.root = Path(root).expanduser().resolve() if root else None
        self.folders = [self.root, *folders] if self.root else list(folders)
        self.clock = clock
        self.base = self.home / "memory"

    # -- where -------------------------------------------------------------------------------------------------------

    def dir(self, scope: str) -> Path:
        if scope == "everywhere":
            return self.base / "global"
        if scope != "project":
            raise MemoryRefused(f"unknown scope {scope!r}: use everywhere or project")
        if self.root is None:
            raise MemoryRefused("no folder is open, so a project memory has nowhere to go")
        return self.base / "folders" / Store.folder_key(str(self.root))

    def _scopes(self) -> list[str]:
        return ["everywhere", "project"] if self.root else ["everywhere"]

    def _today(self) -> str:
        return self.clock().date().isoformat()

    # -- reading -----------------------------------------------------------------------------------------------------

    def _read(self, path: Path, scope: str) -> Memory:
        name = path.stem

        def bad(reason: str, **kw) -> Memory:
            return Memory(name=name, kind=kw.get("kind", ""), scope=scope, description=kw.get("description", ""),
                          text=kw.get("text", ""), error=reason, path=path)
        try:
            raw = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            return bad("it isn't UTF-8 text")
        except OSError as exc:
            return bad(f"it can't be read ({exc.strerror or exc})")
        found = _FRONT.match(raw)
        if not found:
            return bad("it has no front matter (a --- block with its kind and description at the top)")
        meta = _meta(found.group(1))
        parts = _REASONS.match(found.group(2).replace("\r\n", "\n").strip())
        text, why, how = ((g or "").strip() for g in parts.groups())
        kind, description = meta.get("kind", ""), meta.get("description", "")
        if not NAME.match(name) or len(name) > MAX_NAME:
            return bad("its file name isn't a memory name (lower-case words joined by -)", kind=kind, text=text)
        if kind not in KINDS:
            return bad(f"its kind {kind!r} isn't one of: {', '.join(KINDS)}", text=text, description=description)
        problem = _scope_rule(kind, scope) or ("" if description else "it has no description") or \
            ("" if text else "it is empty")
        leak = next(filter(None, (secret(v) for v in (description, text, why, how))), None)
        if leak:
            problem = f"it holds what looks like a secret: {leak}"
        mem = Memory(name=name, kind=kind, scope=scope, description=description, text=text, why=why, how=how,
                     overrides=meta.get("overrides", ""), created=meta.get("created", ""),
                     updated=meta.get("updated", ""), used=meta.get("used", ""), session=meta.get("session", ""),
                     path=path)
        return replace(mem, error=problem) if problem else mem

    def list(self) -> list[Memory]:
        """Every memory file the session can see, global first, with any that can't be used (`error` says why)."""
        out = []
        for scope in self._scopes():
            d = self.dir(scope)
            if d.is_dir():
                out += [self._read(p, scope) for p in sorted(d.glob("*.md")) if not p.name.startswith(".")]
        return out

    def get(self, name: str, scope: str | None = None) -> Memory | None:
        """A usable memory by name; without a scope, the project's wins (1.4)."""
        if not NAME.match(name or "") or len(name) > MAX_NAME:
            return None
        for s in [scope] if scope else reversed(self._scopes()):
            path = self.dir(s) / f"{name}.md"
            if path.is_file():
                mem = self._read(path, s)
                if not mem.error:
                    return mem
        return None

    def free_name(self, name: str, scope: str) -> str:
        n, candidate = 1, name
        while (self.dir(scope) / f"{candidate}.md").exists():
            n += 1
            suffix = f"-{n}"
            candidate = name[:MAX_NAME - len(suffix)].rstrip("-") + suffix
        return candidate

    # -- checks ------------------------------------------------------------------------------------------------------

    def check(self, mem: Memory) -> None:
        """Refuse a memory that breaks a rule (1.1, 1.3, 1.7), saying which."""
        if not NAME.match(mem.name or "") or len(mem.name) > MAX_NAME:
            raise MemoryRefused(f"{mem.name!r} isn't a memory name: lower-case words and digits joined by -, at most "
                                f"{MAX_NAME} characters, e.g. run-tests-with-make")
        if mem.kind not in KINDS:
            raise MemoryRefused(f"unknown kind {mem.kind!r}: use one of {', '.join(KINDS)}")
        if mem.scope not in SCOPES:
            raise MemoryRefused(f"unknown scope {mem.scope!r}: use everywhere or project")
        rule = _scope_rule(mem.kind, mem.scope)
        if rule:
            raise MemoryRefused(f"{rule}: save it with scope {ONLY[mem.kind]!r}")
        description = mem.description.strip()
        if not description or "\n" in description or len(description) > MAX_DESCRIPTION:
            raise MemoryRefused(f"the description must be one line of at most {MAX_DESCRIPTION} characters")
        if not mem.text.strip():
            raise MemoryRefused("the memory's text is empty")
        if mem.kind in NEEDS_REASON and not mem.why.strip():
            raise MemoryRefused(f"a {mem.kind} needs why it holds (why)")
        if mem.kind in NEEDS_REASON and not mem.how.strip():
            raise MemoryRefused(f"a {mem.kind} needs how to apply it (how)")
        size = len(mem.text.strip()) + len(mem.why.strip()) + len(mem.how.strip())
        if size > MAX_CHARS:
            raise MemoryRefused(f"a memory is at most {MAX_CHARS:,} characters with its why and how ({size:,} here): "
                                "keep one memory to one thing")
        for value in (mem.description, mem.text, mem.why, mem.how, mem.overrides):
            leak = secret(value)
            if leak:
                raise MemoryRefused(f"this looks like a secret: {leak}. Memories never hold keys, tokens, passwords "
                                    "or email addresses; leave it out, or say where it is kept instead")
        if mem.overrides:
            if mem.scope != "project" or not self.get(mem.overrides, scope="everywhere"):
                raise MemoryRefused("overrides names the global memory a project memory replaces in this folder; "
                                    f"there is no global memory {mem.overrides!r}")

    # -- changing ----------------------------------------------------------------------------------------------------

    def _stamp(self) -> str:
        return self.clock().strftime("%Y%m%dT%H%M%S")

    def _rel(self, path: Path) -> str:
        return str(path.relative_to(self.base))

    def _keep(self, path: Path) -> tuple[str, str]:
        """(file, a copy of it in its folder's .history, or "" if there is no file) before it changes."""
        if not path.is_file():
            return self._rel(path), ""
        stamp, n = self._stamp(), 1
        copy = path.parent / HISTORY / f"{path.stem}.{stamp}.md"
        while copy.exists():
            n += 1
            copy = path.parent / HISTORY / f"{path.stem}.{stamp}-{n}.md"
        _write(copy, path.read_bytes())
        return self._rel(path), self._rel(copy)

    def save(self, mem: Memory, *, updates: str = "") -> Change:
        """Keep a memory. Over one of the same name, or with `updates` naming another, it is an update (3.5): the old
        version goes to .history first, and its created date stays."""
        mem = replace(mem, name=mem.name.strip(), description=mem.description.strip(), text=mem.text.strip(),
                      why=mem.why.strip(), how=mem.how.strip(), overrides=mem.overrides.strip(), error="")
        self.check(mem)
        today = self._today()
        with _LOCK:
            target = self.dir(mem.scope) / f"{mem.name}.md"
            old: Memory | None = None
            if updates:
                old = self.get(updates, mem.scope) or self.get(updates)
                if old is None:
                    raise MemoryRefused(f"there is no memory named {updates!r} to update")
                if old.path != target and target.exists():
                    raise MemoryRefused(f"there is already a memory named {mem.name!r} {SCOPES[mem.scope]}")
            elif target.exists():
                old = self._read(target, mem.scope)
            steps = []
            if old is not None and old.path and old.path != target:
                steps.append(self._keep(old.path))
            steps.append(self._keep(target))
            created = (old.created if old else "") or today
            _write(target, replace(mem, created=created, updated=today, used=today).file_text().encode())
            if old is not None and old.path and old.path != target:
                old.path.unlink()
            if old is None:
                _bump_since_tidy(self.home)
            return self._record(Change("updated" if old else "saved", mem.name, mem.scope,
                                       previous=old.name if old and old.name != mem.name else "",
                                       from_scope=old.scope if old and old.scope != mem.scope else "", steps=steps))

    def forget(self, name: str, scope: str | None = None) -> Change:
        with _LOCK:
            mem = self.get(name, scope) or self._bad(name, scope)
            if mem is None:
                raise MemoryRefused(f"there is no memory named {name!r}")
            step = self._keep(mem.path)
            mem.path.unlink()
            return self._record(Change("forgotten", mem.name, mem.scope, steps=[step]))

    def _bad(self, name: str, scope: str | None) -> Memory | None:
        """A file that can't be used can still be forgotten."""
        return next((m for m in self.list() if m.name == name and m.error and (scope in (None, m.scope))), None)

    def move(self, name: str, to: str, scope: str | None = None) -> Change:
        """Move a memory to the other scope, the file unchanged (its folder is its scope)."""
        with _LOCK:
            mem = self.get(name, scope)
            if mem is None:
                raise MemoryRefused(f"there is no memory named {name!r}")
            if to not in SCOPES or to == mem.scope:
                raise MemoryRefused(f"{name!r} is already {SCOPES.get(to, to)}" if to == mem.scope else
                                    f"unknown scope {to!r}: use everywhere or project")
            rule = _scope_rule(mem.kind, to)
            if rule:
                raise MemoryRefused(rule)
            target = self.dir(to) / mem.path.name
            if target.exists():
                raise MemoryRefused(f"there is already a memory named {name!r} {SCOPES[to]}")
            steps = [self._keep(mem.path), self._keep(target)]
            _write(target, mem.path.read_bytes())
            mem.path.unlink()
            return self._record(Change("moved", name, to, from_scope=mem.scope, steps=steps))

    def undo(self, change: Change) -> Change:
        """Put back every file a change touched, byte for byte (4.5). What is there now is kept in .history first, so
        an undo loses nothing either; the change it returns undoes the undo."""
        base = self.base.resolve()
        plan = []
        for file, copy in change.steps:
            path, saved = (self.base / file).resolve(), (self.base / copy).resolve() if copy else None
            if base not in path.parents or path.suffix != ".md" or path.parent.name == HISTORY or \
                    (saved is not None and (base not in saved.parents or saved.parent.name != HISTORY)):
                raise MemoryRefused("that change can't be undone: it names a file that isn't a memory")
            if saved is not None and not saved.is_file():
                raise MemoryRefused("that change can't be undone: its saved copy is gone")
            plan.append((path, saved))
        if not plan:
            raise MemoryRefused("that change can't be undone: it changed nothing")
        with _LOCK:
            now = [self._keep(path) for path, _ in reversed(plan)]
            for path, saved in reversed(plan):
                if saved is None:
                    path.unlink(missing_ok=True)
                else:
                    _write(path, saved.read_bytes())
            return self._record(Change("undone", change.name, change.from_scope or change.scope, steps=now))

    # -- changes by id (Undo from the chat or the Memory view names one) -----------------------------------------

    def _record(self, change: Change) -> Change:
        change.id = secrets.token_hex(8)
        _write(self.base / CHANGES / f"{change.id}.json",
               json.dumps({"change": change.to_dict(), "undone": False}).encode())
        return change

    def recorded(self, change_id: str) -> tuple[Change, bool]:
        """A recorded change, and whether it has been undone."""
        path = self.base / CHANGES / f"{change_id}.json"
        try:
            if not _ID.match(change_id or ""):
                raise FileNotFoundError
            data = json.loads(path.read_text())
            return Change.from_dict(data["change"]), bool(data.get("undone"))
        except (OSError, ValueError, KeyError, TypeError):
            raise MemoryRefused("there is no such change to undo") from None

    def undo_id(self, change_id: str) -> Change:
        """Undo a recorded change, once."""
        with _LOCK:
            change, undone = self.recorded(change_id)
            if undone:
                raise MemoryRefused("that change is already undone")
            back = self.undo(change)
            _write(self.base / CHANGES / f"{change_id}.json",
                   json.dumps({"change": change.to_dict(), "undone": True, "by": back.id}).encode())
            return back

    # -- Ask first: memories waiting for Keep or Discard (4.2) ---------------------------------------------------

    def propose(self, mem: Memory, *, updates: str = "", session: str = "") -> dict:
        """A memory to keep once the user says so. Checked now, so a refusal is said at once, and again when kept."""
        mem = replace(mem, session=session or mem.session)
        self.check(replace(mem, name=mem.name.strip(), description=mem.description.strip(), text=mem.text.strip()))
        self.dir(mem.scope)  # a project memory needs a folder
        return self._wait(mem, updates=updates.strip())

    def propose_forget(self, name: str, scope: str | None = None, *, reason: str = "", session: str = "") -> dict:
        """A memory to forget once the user accepts it (a tidy turn's removal, 5.2): Keep forgets it, with Undo."""
        mem = self.get(name.strip(), scope)
        if mem is None:
            raise MemoryRefused(f"there is no memory named {name!r}")
        return self._wait(replace(mem, session=session or mem.session), action="forget", reason=reason.strip())

    def _wait(self, mem: Memory, **extra) -> dict:
        entry = {"id": secrets.token_hex(8), "status": "waiting", "action": "save", "updates": "", **extra,
                 "folder": Store.folder_key(str(self.root)) if mem.scope == "project" else "",
                 "memory": {k: v for k, v in mem.public().items() if k not in ("path", "error")},
                 "at": self.clock().isoformat(timespec="seconds"), "seq": time.time_ns()}  # (two in one second)
        _write(self.base / PENDING / f"{entry['id']}.json", json.dumps(entry).encode())
        return entry

    def proposal(self, pid: str) -> dict:
        try:
            if not _ID.match(pid or ""):
                raise FileNotFoundError
            return json.loads((self.base / PENDING / f"{pid}.json").read_text())
        except (OSError, ValueError):
            raise MemoryRefused("there is no such memory waiting") from None

    def pending(self) -> list[dict]:
        """What waits for this session's Keep or Discard: global ones, and its main folder's."""
        here = Store.folder_key(str(self.root)) if self.root else None
        out = []
        folder = self.base / PENDING
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                entry = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if entry.get("status") == "waiting" and entry.get("folder", "") in ("", here):
                out.append(entry)
        return sorted(out, key=lambda e: (e.get("at", ""), e.get("seq", 0)))

    def _settle(self, pid: str, status: str, **extra) -> dict:
        entry = self.proposal(pid)
        if entry.get("status") != "waiting":
            raise MemoryRefused(f"that memory was already {entry.get('status')}")
        entry.update(status=status, **extra)
        _write(self.base / PENDING / f"{pid}.json", json.dumps(entry).encode())
        return entry

    def keep(self, pid: str) -> Change:
        with _LOCK:
            entry = self.proposal(pid)
            if entry.get("status") != "waiting":
                raise MemoryRefused(f"that memory was already {entry.get('status')}")
            fields = {k: v for k, v in entry["memory"].items() if k in Memory.__dataclass_fields__}
            if entry.get("action") == "forget":
                change = self.forget(fields["name"], fields["scope"])
            else:
                change = self.save(Memory(**fields), updates=entry.get("updates", ""))
            self._settle(pid, "kept", change=change.id)
            return change

    def discard(self, pid: str) -> None:
        with _LOCK:
            self._settle(pid, "discarded")

    # -- a memory's file, saved from the editor (4.6) -----------------------------------------------------------------

    def write_file(self, name: str, scope: str, content: str, base_mtime: str | None = None,
                   force: bool = False) -> Change:
        """Save a memory's file as typed, with the version before it in history. What it holds is read as it is: a
        file that breaks a rule is listed with the reason and never given to the model."""
        with _LOCK:
            path = self.dir(scope) / f"{name}.md"
            if not NAME.match(name or "") or len(name) > MAX_NAME or not path.is_file():
                raise MemoryRefused(f"there is no memory named {name!r} {SCOPES.get(scope, scope)}")
            if base_mtime and not force and str(path.stat().st_mtime_ns) != str(base_mtime):
                raise Conflict(f"{name}.md changed on disk since you opened it")
            step = self._keep(path)
            _write(path, content.encode())
            return self._record(Change("updated", name, scope, steps=[step]))

    def mark_used(self, name: str, scope: str | None = None) -> None:
        """Record that a memory was read today (5.4). Only its `used` line changes, and no history is kept: reading
        isn't a change to undo."""
        with _LOCK:
            mem = self.get(name, scope)
            if mem is None or mem.used == self._today():
                return
            raw = mem.path.read_bytes().decode("utf-8")
            front = _FRONT.match(raw)
            line = f"used: {self._today()}"
            block = front.group(1)
            if re.search(r"(?m)^used:.*$", block):
                block = re.sub(r"(?m)^used:.*?(?=\r?$)", line, block, count=1)
            else:
                block += ("\r\n" if "\r\n" in raw else "\n") + line
            _write(mem.path, (raw[:front.start(1)] + block + raw[front.end(1):]).encode())

    # -- what a session is given (2.1, 1.4, 2.4, 5.1) -------------------------------------------------------------

    def given(self, budget: int = BUDGET_TOKENS) -> Given:
        usable = [m for m in self.list() if not m.error]
        mine = {m.name: m for m in usable if m.scope == "project"}
        overridden: dict[str, str] = {}  # global name -> the project memory that replaces it
        for m in mine.values():
            for g in (m.name, m.overrides):
                if g and any(x.scope == "everywhere" and x.name == g for x in usable):
                    overridden.setdefault(g, m.name)
        candidates = [m for m in usable if not (m.scope == "everywhere" and m.name in overridden)]
        if not candidates:
            return Given("")
        candidates.sort(key=lambda m: (m.used or m.updated, m.updated, m.name), reverse=True)
        head = ("Memories kept from earlier sessions. They may be out of date: read one with read_memory before acting "
                "on it, and check that a file it names still exists. Where a project memory and a global one disagree, "
                "the project's holds in this folder.")
        full_head = "About the user, and corrections, in full:"
        index_head = "Index of the rest (read_memory(name) for the whole memory):"
        notes = [f"- {g} (everywhere) is overridden here by this project's {p}." for g, p in overridden.items()]
        left_line = ("{n} older memories were left out to stay within the budget; the user can Tidy them in the "
                     "Memory view.")
        reserve = len(head) + len(full_head) + len(index_head) + sum(len(n) + 1 for n in notes) + \
            len(left_line) + len(str(len(candidates))) + 12

        def entry(m: Memory) -> str:
            gone = stale(m, self.folders)
            mark = " (may be out of date)" if gone else ""
            label = f"{m.name} ({KINDS[m.kind]}, {SCOPES[m.scope]}, {m.updated})"
            if m.kind in ("you", "correction"):
                return f"### {label}{mark}\n{m.body()}"
            return f"- {label}: {m.description}{mark}"

        chosen, size = [], reserve
        for m in candidates:
            text = entry(m)
            if tokens("x" * (size + len(text) + 2)) > budget:
                break
            chosen.append((m, text))
            size += len(text) + 2
        full = [(m, t) for m, t in chosen if m.kind in ("you", "correction")]
        full.sort(key=lambda mt: mt[0].scope != "everywhere")  # global first; stable, so most recent first in each
        index = [(m, t) for m, t in chosen if m.kind not in ("you", "correction")]
        parts = [head]
        if full:
            parts.append(full_head + "\n\n" + "\n\n".join(t for _, t in full))
        if notes:
            parts.append("\n".join(notes))
        if index:
            parts.append(index_head + "\n" + "\n".join(t for _, t in index))
        left = len(candidates) - len(chosen)
        if left:
            parts.append(left_line.format(n=left))
        return Given("\n\n".join(parts), full=[m.name for m, _ in full], index=[m.name for m, _ in index],
                     overridden=list(overridden), left_out=left)

    # -- the notes import (1.6) ---------------------------------------------------------------------------------------

    def import_notes(self, notes: Path) -> ImportReport:
        """Each line of a folder's old notes file becomes a project fact, and the file is kept, renamed, so it isn't
        imported twice. A line already kept as a fact is skipped; one holding a secret is left in the renamed file."""
        report = ImportReport()
        if self.root is None or not notes.is_file():
            return report
        with _LOCK:
            known = {m.text for m in self.list() if m.scope == "project" and not m.error}
            for number, raw in enumerate(notes.read_text(errors="replace").splitlines(), 1):
                line = re.sub(r"^[-*+]\s+", "", raw.strip()).strip()
                if not line or raw.lstrip().startswith("#") or line in known:
                    continue
                leak = secret(line)
                if leak:
                    report.skipped.append(f"line {number}: it looks like {leak.split(' (')[0]}")
                    continue
                if len(line) > MAX_CHARS:
                    report.skipped.append(f"line {number}: it is over {MAX_CHARS:,} characters")
                    continue
                description = line if len(line) <= IMPORT_DESCRIPTION else \
                    line[:IMPORT_DESCRIPTION - 1].rstrip() + "…"
                name = self.free_name(name_from(line), "project")
                self.save(Memory(name=name, kind="fact", scope="project", description=description, text=line,
                                 session="notes"))
                known.add(line)
                report.imported.append(name)
            target, n = notes.with_suffix(".imported.md"), 1
            while target.exists():
                n += 1
                target = notes.with_name(f"{notes.stem}.imported-{n}.md")
            os.replace(notes, target)
        return report


# -- settings: ~/.codepilot/memory/settings.json ----------------------------------------------------------------------

DEFAULTS = {"mode": "on", "tidied": "", "since_tidy": 0}


def _settings_path(home: Path) -> Path:
    return Path(home) / "memory" / "settings.json"


def settings(home: Path) -> dict:
    """How memories are kept (4.2) and when they were last tidied. On, when there is no file or it can't be read."""
    try:
        data = json.loads(_settings_path(home).read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    out = dict(DEFAULTS)
    if data.get("mode") in MODES:
        out["mode"] = data["mode"]
    if isinstance(data.get("tidied"), str):
        out["tidied"] = data["tidied"]
    if isinstance(data.get("since_tidy"), int) and data["since_tidy"] >= 0:
        out["since_tidy"] = data["since_tidy"]
    return out


def set_settings(home: Path, **changes) -> dict:
    if "mode" in changes and changes["mode"] not in MODES:
        raise MemoryRefused(f"unknown mode {changes['mode']!r}: use on, ask or off")
    with _LOCK:
        out = {**settings(home), **{k: v for k, v in changes.items() if k in DEFAULTS}}
        _write(_settings_path(home), (json.dumps(out, indent=2) + "\n").encode())
        return out


def _bump_since_tidy(home: Path) -> None:
    set_settings(home, since_tidy=settings(home)["since_tidy"] + 1)
