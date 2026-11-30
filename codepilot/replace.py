"""The Search view's matcher and file list, the one both its results and Preview replace use.

Both go through `matcher` and `scan`, so a replacement can't reach a file, a line or a part of a line that the search
didn't show. That's why the view doesn't use `search_code` (the model's tool): with ripgrep installed it skips hidden
folders such as `.github/`, has its own regular-expression dialect and glob rule, and drops lines over 300 columns.

A file is matched line by line, each line without its ending (and the first without a byte order mark), so `^`, `$`
and `\\s` mean the same in the results as in what gets replaced. A match is at least one character: `^` alone, or `a*`
where there's no "a", is not a result.
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import folders, notebook
from .store import Proposal, Store
from .tools import ToolContext, iter_files

SHOWN_COLUMNS = 300  # a result's text is cut to this many characters around its first match
CONTEXT_BEFORE = 40  # of which this many come before the match, when the line is cut
STREAM_BYTES = 32 << 20  # a file larger than this is searched a line at a time, not read whole
BOM = "﻿"


class ReplaceError(Exception):
    """What the user asked for can't be done as asked (a bad expression, too many files): said to them, as a 400."""


@dataclass(frozen=True)
class Query:
    text: str
    regex: bool = False  # off: the text is matched as it is
    case: bool = False  # off: upper and lower case are the same
    word: bool = False  # on: no letter, digit or underscore right before or after a match


def matcher(q: Query) -> re.Pattern:
    """The compiled query. Whole word is written as lookarounds rather than \\b, which never matches next to a
    character that isn't a word character: "(foo" as a whole word would otherwise find nothing."""
    if not q.text:
        raise ReplaceError("Type something to search for.")
    body = q.text if q.regex else re.escape(q.text)
    if q.word:
        body = rf"(?<!\w)(?:{body})(?!\w)"
    try:
        return re.compile(body, 0 if q.case else re.IGNORECASE)
    except re.error as exc:
        raise ReplaceError(f"Not a valid regular expression: {exc}") from None
    except (OverflowError, RecursionError):  # e.g. a{99999999999}, or thousands of nested groups
        raise ReplaceError("That regular expression is too large.") from None


def spans(pattern: re.Pattern, line: str) -> list[tuple[int, int]]:
    """Where the pattern matches in one line (no line ending in it): every match of at least one character."""
    return [m.span() for m in pattern.finditer(line) if m.end() > m.start()]


def matches_empty(pattern: re.Pattern) -> bool:
    """It can match no characters at all (^, $, a*): those matches are never results."""
    return pattern.search("") is not None


@dataclass
class Lines:
    rows: list[tuple[str, str]] = field(default_factory=list)  # (the line, its ending: "\r\n", "\n" or "")
    bom: bool = False

    def text(self) -> str:
        return (BOM if self.bom else "") + "".join(body + end for body, end in self.rows)


def lines(text: str) -> Lines:
    """A file's text cut into lines, each ending kept exactly: only "\\n" ends a line, and "\\r\\n" is one ending. A lone
    "\\r" stays inside its line, as git and the editor see it."""
    bom = text.startswith(BOM)
    rows = [(part[:-1], "\r\n") if part.endswith("\r") else (part, "\n")
            for part in text.removeprefix(BOM).split("\n")]
    last, _ = rows.pop()  # what follows the last "\n": empty when the file ends with one
    if last:
        rows.append((last, ""))
    return Lines(rows, bom)


@dataclass
class Entry:
    path: Path  # as listed (a link is listed as itself)
    skip: str = ""  # why it isn't searched or changed; empty when it is


def scan(ctx: ToolContext, glob: str = "") -> Iterator[Entry]:
    """The files the search looks in: every folder of the session, main first, as the model's file tools list them
    (.gitignore honoured where the folder is a checkout, hidden files included). A link that leads outside the
    session's folders is listed with the reason, never read. Only the file itself can be a link: neither git nor the
    walk goes into a linked folder."""
    tops = [ctx.root, *(f for f in ctx.folders if f.is_dir())]
    for top in tops:
        for file in iter_files(ctx, top):
            if glob:  # about the path in its own folder, not the full path
                mine = str(file.relative_to(top))
                if not (fnmatch.fnmatch(mine, glob) or fnmatch.fnmatch(file.name, glob)):
                    continue
            entry = Entry(file)
            if file.is_symlink() and not folders.inside(file.resolve(), tops):
                entry.skip = "a link to a file outside this session's folders"
            yield entry


def _bodies(text: str) -> list[str]:
    """Each line of the text without its ending, as lines() cuts it (only faster: no endings kept)."""
    rows = text.removeprefix(BOM).split("\n")
    if not rows[-1]:
        rows.pop()
    return [r[:-1] if r.endswith("\r") else r for r in rows] if "\r" in text else rows


def _streamed(fh) -> Iterator[str]:
    """A very large file's lines, a line at a time, cut as _bodies() cuts them (on b"\n" only)."""
    with fh:
        for n, raw in enumerate(fh):
            line = raw.decode("utf-8", "replace")
            line = line[:-2] if line.endswith("\r\n") else line[:-1] if line.endswith("\n") else line
            yield line.removeprefix(BOM) if n == 0 else line


def prefilter(q: Query):
    """A quick test of a whole file's text that is true whenever one of its lines matches (it may be true when none
    does), or None for an expression. Most files hold no match, and this skips them in one call.

    Text the user typed has no line break in it, so it's found on a line exactly when it's found in the file. Ignoring
    case, `re` matches a character to another when their lower cases agree, and then their case foldings agree too
    (checked over all of Unicode), except that it also takes the Turkish İ and ı for i: a file with either is searched
    line by line. An expression gets no such test: `x$` or `x(?!\\s)` can match at the end of a line and not before its
    line break."""
    if q.regex:
        return None
    if q.case:
        return lambda text: q.text in text
    folded = q.text.casefold()
    dotted = "i" in folded
    return lambda text: folded in text.casefold() or (dotted and ("\u0130" in text or "\u0131" in text))


def _rows(path: Path, quick) -> Iterator[str] | list[str] | None:
    """A file's lines for the search, decoded as best it can (a Latin-1 file is still searched); None when it's
    binary (a NUL in its first 8,000 bytes: git's rule) or can't be read. [] when `quick` says nothing matches."""
    try:
        fh = path.open("rb")
        if os.fstat(fh.fileno()).st_size > STREAM_BYTES:
            binary = b"\0" in fh.read(8000)
            fh.seek(0)
            if not binary:
                return _streamed(fh)
            fh.close()
            return None
        with fh:
            data = fh.read()
    except OSError:
        return None
    if b"\0" in data[:8000]:
        return None
    text = data.decode("utf-8", "replace")
    if quick is not None and not quick(text):
        return []
    return _bodies(text)


def _shown(line: str, found: list[tuple[int, int]]) -> tuple[str, list[list[int]], bool]:
    """A long line is cut to SHOWN_COLUMNS around its first match; the spans move with it. True: cut at its start."""
    if len(line) <= SHOWN_COLUMNS:
        return line, [[s, e] for s, e in found], False
    start = max(0, min(found[0][0] - CONTEXT_BEFORE, len(line) - SHOWN_COLUMNS))
    end = start + SHOWN_COLUMNS
    return line[start:end], [[s - start, min(e, end) - start] for s, e in found if s < end], start > 0


def search(ctx: ToolContext, q: Query, glob: str = "", limit: int = 300,
           cancelled: Callable[[], bool] = lambda: False) -> dict:
    """The Search view's results: each line with a match, and where on it each match is. Stops after `limit` lines
    (`truncated` says there were more), or when `cancelled` says a newer search has started (on a big folder a
    search takes seconds, and each key typed starts one)."""
    pattern, quick = matcher(q), prefilter(q)
    results: list[dict] = []
    for entry in scan(ctx, glob):
        if cancelled():
            return {"results": results, "truncated": False, "cancelled": True}
        rows = None if entry.skip else _rows(entry.path, quick)
        if isinstance(rows, list) and not any(map(pattern.search, rows)):  # (in one call: most files hold no match)
            continue
        for n, line in enumerate(rows or (), 1):
            if not pattern.search(line) or not (found := spans(pattern, line)):
                continue
            if len(results) == limit:
                getattr(rows, "close", lambda: None)()  # (a streamed file: close it now)
                return {"results": results, "truncated": True}
            text, where, cut = _shown(line, found)
            results.append({"path": ctx.rel(entry.path), "line": n, "text": text, "spans": where,
                            **({"cut": True} if cut else {})})
    return {"results": results, "truncated": False}


# -- replace: a plan of changes, one per file, for review (nothing is written here) ---------------------------------

MAX_FILES = 200  # more files than this with matches: narrow the search first
MAX_BYTES = 1 << 20  # a file larger than this is skipped (each change keeps the whole file twice)
GROUP = re.compile(r"\$([1-9])")
LABEL_START = 'Replace "'  # how a replacement's reason starts (label), so it is told apart from your other changes


def template(q: Query, pattern: re.Pattern, replacement: str) -> Callable[[re.Match], str]:
    """What a match becomes. Literal text unless regex is on; then `$1`…`$9` are groups (one digit: `$10` is group 1
    then "0"), a group that took no part is empty, and every other `$` or backslash is itself."""
    if not q.regex:
        return lambda m: replacement
    parts = GROUP.split(replacement)  # text, group, text, group, …, text
    wanted = max((int(g) for g in parts[1::2]), default=0)
    if wanted > pattern.groups:
        has = f"{pattern.groups} group{'s' if pattern.groups != 1 else ''}" if pattern.groups else "no groups"
        raise ReplaceError(f"There's no ${wanted} in the replacement's expression: it has {has}.")
    return lambda m: "".join(p if i % 2 == 0 else (m.group(int(p)) or "") for i, p in enumerate(parts))


@dataclass
class Change:
    path: str  # as the session names it
    before: str
    after: str
    count: int


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)  # {path, why}: a file with a match that won't be changed

    @property
    def matches(self) -> int:
        return sum(c.count for c in self.changes)


def replaced(text: str, pattern: re.Pattern, expand: Callable[[re.Match], str]) -> tuple[str, int]:
    """The text with each match replaced, line by line as the search matches, every line ending, the byte order mark
    and the last line kept exactly; and how many matches there were. A match of no characters is left alone."""
    cut, count = lines(text), 0

    def one(m: re.Match) -> str:
        nonlocal count
        if m.end() == m.start():
            return ""
        count += 1
        return expand(m)

    cut.rows = [(pattern.sub(one, body), end) for body, end in cut.rows]
    return cut.text(), count


def plan(ctx: ToolContext, q: Query, replacement: str, glob: str = "", unsaved: Iterable[str] = ()) -> Plan:
    """One change per file with matches, in the files the search looks in (scan). A file is skipped, and named with
    the reason, when it holds a match but can't be changed safely here: a link out of the session's folders (never
    read), over 1 MB, binary, not UTF-8 (writing it back would corrupt it), open with unsaved edits (the search and
    the change read the disk, not the editor), a link to a file that is changed under its own name, or a notebook."""
    pattern = matcher(q)
    expand = template(q, pattern, replacement)
    quick, unsaved = prefilter(q), set(unsaved)
    out, owners = Plan(), {}  # owners: each changed file's real path, and the name it's changed under

    def holds_match(data: bytes) -> bool:
        return any(spans(pattern, line) for line in _bodies(data.decode("utf-8", "replace")))

    for entry in scan(ctx, glob):
        shown = ctx.rel(entry.path)
        if entry.skip:
            out.skipped.append({"path": shown, "why": entry.skip})
            continue
        try:
            if entry.path.stat().st_size > MAX_BYTES:
                rows = _rows(entry.path, quick)
                if rows is not None and any(spans(pattern, line) for line in rows):
                    out.skipped.append({"path": shown, "why": "over 1 MB"})
                continue
            data = entry.path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8000]:
            if holds_match(data):
                out.skipped.append({"path": shown, "why": "binary"})
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            if holds_match(data):
                why = f"not UTF-8 text (byte {exc.start} is 0x{data[exc.start]:02x})"
                out.skipped.append({"path": shown, "why": why})
            continue
        if quick is not None and not quick(text):
            continue
        after, count = replaced(text, pattern, expand)
        if not count:
            continue
        if notebook.is_notebook(shown):  # its text is JSON: replacing in it would change outputs and break quoting
            out.skipped.append({"path": shown, "why": "a notebook: change its cells in the notebook"})
            continue
        if shown in unsaved:
            out.skipped.append({"path": shown, "why": "has unsaved edits in the editor"})
            continue
        real = entry.path.resolve()
        if real in owners:
            out.skipped.append({"path": shown, "why": f"the same file as {owners[real]}"})
            continue
        owners[real] = shown
        if after == text:  # every match replaced by itself
            continue
        if len(out.changes) == MAX_FILES:
            raise ReplaceError(f"That would change more than {MAX_FILES} files. Narrow it with files to include "
                               "(e.g. src/*.py) or a longer search text, then preview again.")
        out.changes.append(Change(shown, text, after, count))
    return out


def label(q: Query, replacement: str) -> str:
    """What the change says it is, in the Review tab and the Changes view: the replacement, and the switches on."""
    on = [name for name, flag in (("regular expression", q.regex), ("match case", q.case), ("whole word", q.word))
          if flag]
    return f'{LABEL_START}{q.text}" with "{replacement}"' + (f" ({', '.join(on)})" if on else "")


def is_replacement(p: Proposal) -> bool:
    """A change made by a replace preview, not by codepilot or by another of yours (Promote's steering doc)."""
    return p.source == "user" and p.reason.startswith(LABEL_START)


def superseded_by_preview(store: Store, sid: str) -> list[int]:
    """A new preview replaces every change an earlier one left waiting (yours from a replace, not codepilot's or a
    promotion): it is what you want now."""
    old = [p.id for p in store.list_proposals(sid) if p.status == "pending" and is_replacement(p)]
    for pid in old:
        store.set_proposal_status(pid, "superseded")
    return old


def propose(ctx: ToolContext, planned: Plan, reason: str) -> list[Proposal]:
    """The plan as changes waiting for review, one per file, made by the user. Each is the whole file, before and
    after: unique by construction, so applying it checks the file is still exactly as previewed. Never applied here,
    whatever auto-apply says: replace is reviewed like any change."""
    superseded_by_preview(ctx.store, ctx.session_id)
    return [ctx.store.add_proposal(ctx.session_id, c.path, c.before, c.after, reason, source="user")
            for c in planned.changes]


def outcome_note(p: Proposal) -> str | None:
    """What codepilot is told, in the next turn context, of a change the user made: that they applied it, in their
    words, never as if codepilot had proposed it. Rejected, superseded, outdated or undone ones are nothing it did or
    needs: it reads a file before changing it, and a change made against an old version fails cleanly."""
    if p.status != "applied":
        return None
    if p.old_text == "":  # a new file (Promote's steering doc): a replacement always has the file it changed
        return f"The user created {p.path} themselves (change #{p.id}: {p.reason})."
    return f"The user replaced text in {p.path} themselves (change #{p.id}: {p.reason})."
