"""A Jupyter notebook (`.ipynb`) as codepilot reads, shows and changes it. Pure: text in, text or data out.

Nobody rewrites a notebook's JSON. `scan` reads the file once and knows where each cell, and each cell's `source`,
`outputs` and `execution_count`, is in the text, so a change can be a splice of the named cells' bytes and everything
else (other cells, metadata, key order, indentation, line endings, the final newline) stays as it was.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import uuid
from dataclasses import dataclass, field
from json.decoder import scanstring

from . import textfile

SUFFIX = ".ipynb"
MAX_BYTES = 50 << 20  # a notebook larger than this isn't opened as one
MAX_OUTPUT_CHARS = 200_000  # an output's text or HTML in the view, before it's cut
IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/svg+xml")
SHOWN_TYPES = {"text/plain", "text/html", *IMAGE_TYPES}
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")
_WS = re.compile(r"[ \t\n\r]*")
_CONFLICT = re.compile(r"^(<<<<<<<|>>>>>>>) ", re.M)
_DECODER = json.JSONDecoder()


class NotebookError(ValueError):
    """Why a file can't be read as a notebook, in a sentence a person can read."""


def is_notebook(path) -> bool:
    return str(path).lower().endswith(SUFFIX)


@dataclass
class Cell:
    index: int  # 0-based
    value: dict
    span: tuple[int, int]  # the cell's whole JSON object in the text
    keys: dict[str, tuple[int, int]] = field(default_factory=dict)  # each key's value, in the text

    @property
    def number(self) -> int:  # as people count them, and as the page shows them
        return self.index + 1

    @property
    def kind(self) -> str:
        return str(self.value.get("cell_type", ""))

    @property
    def id(self) -> str | None:
        v = self.value.get("id")
        return v if isinstance(v, str) else None

    @property
    def source(self) -> str:
        return joined(self.value.get("source", ""))


@dataclass
class Notebook:
    text: str
    cells: list[Cell]
    meta: dict
    nbformat: int
    nbformat_minor: int
    cells_span: tuple[int, int]  # the `cells` list, brackets included

    @property
    def kernel(self) -> str:
        ks = self.meta.get("kernelspec") if isinstance(self.meta.get("kernelspec"), dict) else {}
        return str(ks.get("display_name") or ks.get("name") or "")

    @property
    def language(self) -> str:
        li = self.meta.get("language_info") if isinstance(self.meta.get("language_info"), dict) else {}
        ks = self.meta.get("kernelspec") if isinstance(self.meta.get("kernelspec"), dict) else {}
        return str(li.get("name") or ks.get("language") or "python").lower()


def joined(value) -> str:
    """A multiline string as nbformat stores it: one string, or a list of lines."""
    if isinstance(value, list):
        return "".join(v for v in value if isinstance(v, str))
    return value if isinstance(value, str) else ""


def _ws(text: str, at: int) -> int:
    return _WS.match(text, at).end()


def _object(text: str, at: int, cells: list | None = None) -> tuple[dict, dict[str, tuple[int, int]], int]:
    """The object at `at`, walked by hand: its keys' values with where each value is. Returns (keys, spans, end).
    With `cells`, a top-level `cells` list is walked here too, each of its objects added to `cells`, so the bulk of a
    notebook is parsed once."""
    if text[at:at + 1] != "{":
        raise ValueError(at)
    out, spans, at = {}, {}, _ws(text, at + 1)
    if text[at:at + 1] == "}":
        return out, spans, at + 1
    while True:
        if text[at:at + 1] != '"':
            raise ValueError(at)
        key, at = scanstring(text, at + 1)
        at = _ws(text, at)
        if text[at:at + 1] != ":":
            raise ValueError(at)
        at = _ws(text, at + 1)
        if key == "cells" and cells is not None and text[at:at + 1] == "[":
            del cells[:]  # (a second "cells" key wins, as in json.loads)
            value, end = _cell_list(text, at, cells)
        else:
            value, end = _DECODER.raw_decode(text, at)
        out[key], spans[key] = value, (at, end)
        at = _ws(text, end)
        if text[at:at + 1] == ",":
            at = _ws(text, at + 1)
            continue
        if text[at:at + 1] == "}":
            return out, spans, at + 1
        raise ValueError(at)


def _cell_list(text: str, at: int, cells: list) -> tuple[list, int]:
    """The `cells` array at `at`: each object becomes a Cell (anything else is kept as it is, and refused later)."""
    values, at = [], _ws(text, at + 1)
    if text[at:at + 1] == "]":
        return values, at + 1
    while True:
        if text[at:at + 1] == "{":
            value, keys, end = _object(text, at)
            cells.append(Cell(len(values), value, (at, end), keys))
        else:
            value, end = _DECODER.raw_decode(text, at)
        values.append(value)
        at = _ws(text, end)
        if text[at:at + 1] == ",":
            at = _ws(text, at + 1)
            continue
        if text[at:at + 1] == "]":
            return values, at + 1
        raise ValueError(at)


def _why_not_json(text: str) -> NotebookError:
    # Looked for only here: a conflict marker at the start of a line can't be inside valid JSON (a string can't hold a
    # line break), and searching 50 MB for one takes longer than reading it.
    if _CONFLICT.search(text):
        return NotebookError("It has merge conflict markers (<<<<<<<), so it isn't JSON until the conflict is "
                             "resolved.")
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        return NotebookError(f"It isn't JSON (line {exc.lineno}: {exc.msg[0].lower() + exc.msg[1:]}).")
    return NotebookError("It's JSON, but not a notebook: a notebook is one object with a list of cells.")


def scan(text: str) -> Notebook:
    """The notebook in `text`, with where each cell is. Raises NotebookError saying why it isn't one."""
    start, cells = _ws(text, 1 if text.startswith("\ufeff") else 0), []
    try:  # one pass, by hand at the top and through the cells; json's own parser only on failure, for its message
        top, spans, end = _object(text, start, cells)
        if _ws(text, end) != len(text):
            raise ValueError(end)
    except (ValueError, IndexError):  # (json.JSONDecodeError is a ValueError)
        raise _why_not_json(text[start:]) from None
    if not isinstance(top.get("cells"), list):
        raise NotebookError("It's JSON, but not a notebook: it has no list of cells.")
    major = top.get("nbformat")
    if not isinstance(major, int) or major < 4:
        raise NotebookError(f"It's an old notebook format ({major if isinstance(major, int) else 'unknown'}). Open "
                            "it in Jupyter and save it once to bring it up to format 4.")
    for i, value in enumerate(top["cells"]):
        if not isinstance(value, dict):
            raise NotebookError(f"Cell {i + 1} isn't a cell (each cell is a JSON object).")
    meta = top.get("metadata") if isinstance(top.get("metadata"), dict) else {}
    minor = top.get("nbformat_minor") if isinstance(top.get("nbformat_minor"), int) else 0
    return Notebook(text, cells, meta, major, minor, spans["cells"])


# -- what the page draws ----------------------------------------------------------------------------------------------


def plain(text: str) -> str:
    """Terminal colour codes removed (a traceback is full of them)."""
    return ANSI.sub("", text) if "\x1b" in text else text


def _cut(text: str, limit: int = MAX_OUTPUT_CHARS) -> dict:
    return {"text": text[:limit], "cut": len(text) > limit, "chars": len(text)}


def image_bytes(mime: str, data) -> bytes:
    """An image output's bytes: base64 for a bitmap (nbformat may break it into lines), the text itself for SVG."""
    text = joined(data)
    if mime == "image/svg+xml":
        return text.encode("utf-8")
    try:
        return base64.b64decode(text)  # (line breaks and other stray characters are skipped)
    except (binascii.Error, ValueError):
        return b""


def image_size(mime: str, data) -> int:
    """An image output's size in bytes, without decoding it (a notebook of charts is mostly base64)."""
    text = joined(data)
    if mime == "image/svg+xml":
        return len(text.encode("utf-8"))
    b64 = "".join(text.split())
    return max(0, len(b64) * 3 // 4 - b64[-2:].count("="))


def output_kind(out: dict) -> tuple[str, str | None]:
    """How an output is shown: "text", "error", "html", "image" or "other", and the type it's shown from. An output
    whose richest form needs script (a widget, Plotly, JavaScript) is "other": its plain text, and its type named."""
    kind = out.get("output_type")
    if kind == "stream":
        return "text", None
    if kind == "error":
        return "error", None
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    rich = [m for m in data if m != "text/plain"]
    unshown = [m for m in rich if m not in SHOWN_TYPES]
    if unshown:
        return "other", unshown[0]
    for mime in IMAGE_TYPES:
        if mime in data:
            return "image", mime
    if "text/html" in data:
        return "html", "text/html"
    return ("text", "text/plain") if "text/plain" in data or kind in ("execute_result", "display_data") \
        else ("other", kind or "unknown")


def view_output(out: dict, n: int) -> dict:
    kind, mime = output_kind(out)
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    if kind == "error":
        trace = "\n".join(plain(str(t)) for t in out.get("traceback") or [] if isinstance(t, str))
        return {"kind": "error", "ename": str(out.get("ename", "")), "evalue": plain(str(out.get("evalue", ""))),
                **_cut(trace)}
    if kind == "text":
        text = joined(out.get("text")) if out.get("output_type") == "stream" else joined(data.get("text/plain"))
        return {"kind": "text", "stream": out.get("name") if out.get("output_type") == "stream" else None,
                **_cut(plain(text))}
    if kind == "image":
        return {"kind": "image", "mime": mime, "size": image_size(mime, data[mime]), "n": n}
    if kind == "html":
        return {"kind": "html", **_cut(joined(data["text/html"]))}
    return {"kind": "other", "mime": mime, **_cut(plain(joined(data.get("text/plain"))))}


def view(nb: Notebook) -> dict:
    """What the notebook tab draws: each cell's source, run number and outputs. No image is inlined: each is asked
    for by its own request (an output's place, `n`), so a notebook of charts opens as fast as one of text."""
    cells = []
    for c in nb.cells:
        cell = {"n": c.number, "id": c.id, "type": c.kind, "source": c.source}
        if c.kind == "code":
            count = c.value.get("execution_count")
            cell["count"] = count if isinstance(count, int) else None
            outs = c.value.get("outputs") if isinstance(c.value.get("outputs"), list) else []
            cell["outputs"] = [view_output(o, i) for i, o in enumerate(outs) if isinstance(o, dict)]
        att = c.value.get("attachments")
        if isinstance(att, dict) and att:
            cell["attachments"] = sorted(att)
        cells.append(cell)
    return {"cells": cells, "kernel": nb.kernel, "language": nb.language, "nbformat": f"{nb.nbformat}.{nb.nbformat_minor}"}


def cell_at(nb: Notebook, ref) -> Cell:
    """A cell by its number (as shown, from 1) or its id."""
    ref = str(ref).strip()
    for c in nb.cells:
        if c.id is not None and c.id == ref:
            return c
    if ref.isdigit() and 1 <= int(ref) <= len(nb.cells):
        return nb.cells[int(ref) - 1]
    raise NotebookError(f"There's no cell {ref} (the notebook has {len(nb.cells)}).")


def image(nb: Notebook, cell, n: int | None = None, attachment: str | None = None) -> tuple[str, bytes]:
    """One image: a code cell's output `n`, or a Markdown cell's attachment by name. (mime, bytes)."""
    c = cell_at(nb, cell)
    if attachment is not None:
        bundle = (c.value.get("attachments") or {}).get(attachment)
        bundle = bundle if isinstance(bundle, dict) else {}
    else:
        outs = c.value.get("outputs") if isinstance(c.value.get("outputs"), list) else []
        out = outs[n] if n is not None and 0 <= n < len(outs) and isinstance(outs[n], dict) else {}
        bundle = out.get("data") if isinstance(out.get("data"), dict) else {}
    for mime in IMAGE_TYPES:
        if mime in bundle:
            data = image_bytes(mime, bundle[mime])
            if data:
                return mime, data
    raise NotebookError("That output isn't an image.")


# -- what codepilot reads ---------------------------------------------------------------------------------------------

SHORT_LINES = 5  # an output's first lines in the short form
FRAMES = 3  # an error's last frames in the short form


def select(nb: Notebook, cells: str | int | None) -> list[Cell]:
    """Cells by number ("4"), range ("3-5", either end may be left out) or id; all of them for None or ""."""
    ref = "" if cells is None else str(cells).strip()
    if not ref:
        return list(nb.cells)
    m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", ref)
    if m and (m.group(1) or m.group(2)):
        a, b = int(m.group(1) or 1), int(m.group(2) or len(nb.cells))
        if a > b or a < 1 or a > len(nb.cells):
            raise NotebookError(f"There are no cells {ref} (the notebook has {len(nb.cells)}).")
        return nb.cells[a - 1:min(b, len(nb.cells))]
    return [cell_at(nb, ref)]


def _size(n: int) -> str:
    return f"{n / (1 << 20):.1f} MB" if n >= 1 << 20 else f"{max(1, round(n / 1024))} KB" if n >= 1024 else f"{n} bytes"


def _lines(text: str, first: int | None) -> tuple[list[str], int]:
    lines = text.rstrip("\n").split("\n") if text.strip() else []
    return (lines if first is None else lines[:first]), len(lines)


def _output_reading(out: dict, full: bool) -> list[str]:
    kind, mime = output_kind(out)
    data = out.get("data") if isinstance(out.get("data"), dict) else {}
    if kind == "image":
        size = image_size(mime, data[mime])
        return [f"→ {mime}, {_size(size)}" + ("" if full else " (outputs='full' to look at it)")]
    if kind == "error":
        frames = [plain(str(t)).rstrip() for t in out.get("traceback") or [] if isinstance(t, str)]
        head = f"→ error {out.get('ename', '')}: {plain(str(out.get('evalue', '')))}"
        shown = frames if full else frames[-FRAMES:]
        note = "" if full or len(frames) <= FRAMES else f"  (last {FRAMES} of {len(frames)} frames)"
        return [head + note, *("   " + ln for f in shown for ln in f.split("\n"))]
    if kind == "text" and out.get("output_type") == "stream":
        text, label = plain(joined(out.get("text"))), f"→ {out.get('name', 'stdout')}"
    else:  # a result: its plain text, whatever richer forms it has (HTML tables, widgets) named
        text = plain(joined(data.get("text/plain")))
        label = "→ " + (f"{mime} as text" if kind in ("html", "other") and mime else "result")
    lines, total = _lines(text, None if full else SHORT_LINES)
    if not lines:
        return [label + " (no text)"]
    more = "" if total == len(lines) else f" ({total} lines, first {len(lines)})"
    return [label + more + ":", *("   " + ln for ln in lines)]


def cell_reading(c: Cell, full: bool = False) -> str:
    head = f"[{c.number}] {c.kind}" + (f" · id {c.id}" if c.id else "")
    if c.kind == "code":
        count = c.value.get("execution_count")
        head += f" · ran as [{count}]" if isinstance(count, int) else " · not run"
    src = c.source.removesuffix("\n").split("\n") if c.source else []
    width = len(str(len(src)))
    body = [f"   {i:>{width}}  {ln}" for i, ln in enumerate(src, 1)] or ["   (empty)"]
    outs = c.value.get("outputs") if c.kind == "code" and isinstance(c.value.get("outputs"), list) else []
    for o in outs:
        if isinstance(o, dict):
            body += _output_reading(o, full)
    return "\n".join([head, *body])


def outline(c: Cell) -> str:
    """One line for a cell that wasn't read: enough to ask for it."""
    first = next((ln.strip() for ln in c.source.split("\n") if ln.strip()), "")
    return f"[{c.number}] {c.kind}" + (f" · id {c.id}" if c.id else "") + (f": {first[:80]}" if first else "")


def reading(nb: Notebook, cells: str | int | None = None, outputs: str = "summary", limit: int = 40_000) -> str:
    """The cells as codepilot reads them: source with line numbers, each output in a short form (never base64), and
    when they don't all fit in `limit` characters, the rest one line each so it can ask for them."""
    chosen = select(nb, cells)
    full = outputs == "full"
    head = (f"Notebook: {len(nb.cells)} cells, kernel {nb.kernel or 'unknown'} ({nb.language}), "
            f"format {nb.nbformat}.{nb.nbformat_minor}" + ("" if len(chosen) == len(nb.cells) else
                                                          (f"; cell {chosen[0].number} below" if len(chosen) == 1 else
                                                           f"; cells {chosen[0].number}–{chosen[-1].number} below")))
    parts, used, rest = [head], len(head), []
    for c in chosen:
        block = cell_reading(c, full)
        if rest or used + len(block) + 2 > limit:
            if not rest and used + 200 < limit and len(parts) == 1:  # even one cell is too long: as much as fits
                parts.append(block[:limit - used - 120] + "\n   [... cut: ask for this cell's outputs less, or by line]")
                used = limit
                continue
            rest.append(c)
            continue
        parts.append(block)
        used += len(block) + 2
    if rest:
        parts.append(f"Not shown ({len(rest)} cells; ask for them with cells, e.g. '{rest[0].number}-{rest[-1].number}'):"
                     + "".join("\n" + outline(c) for c in rest))
    return "\n\n".join(parts)


def attachment(text: str, start: int | None, end: int | None, limit: int) -> tuple[str, str]:
    """A notebook @-referenced in a message (mentions.py): its reading, cells start to end when given, and the
    attribute naming them. One that can't be read is attached as its text, after the reason."""
    attrs = f' cells="{start}-{end}"' if start else ""
    try:
        nb = scan(text)
    except NotebookError as exc:
        return f"(not readable as a notebook: {exc})\n{text[:limit]}", ""
    try:
        return reading(nb, None if not start else str(start) if start == end else f"{start}-{end}", limit=limit), attrs
    except NotebookError as exc:  # cells it doesn't have
        return f"({exc})", attrs


def images(nb: Notebook, cells: str | int | None = None) -> list[tuple[int, int, str, bytes]]:
    """The image outputs of the cells asked for (all of them for None), in order: (cell number, output n, type, bytes),
    so codepilot can look at a chart."""
    found = []
    for c in select(nb, cells):
        outs = c.value.get("outputs") if c.kind == "code" and isinstance(c.value.get("outputs"), list) else []
        for n, out in enumerate(outs):
            if isinstance(out, dict) and output_kind(out)[0] == "image":
                mime = output_kind(out)[1]
                data = image_bytes(mime, out["data"][mime])
                if data:
                    found.append((c.number, n, mime, data))
    return found


# -- diffs by cell ----------------------------------------------------------------------------------------------------

_CELL_KEYS = ("source", "outputs", "execution_count", "id")


def _sides(text: str) -> tuple[list[dict], dict | None] | None:
    """A side of a diff as cells: (cells, the notebook's own fields, or None for a fragment), or None if it's neither
    a notebook nor cells. A proposal keeps fragments: one cell's JSON, or cells with the commas between them."""
    if not text.strip():
        return [], {}
    try:
        nb = scan(text)
        top = json.loads(text[_ws(text, 1 if text.startswith("﻿") else 0):])
        return [c.value for c in nb.cells], {k: v for k, v in top.items() if k != "cells"}
    except (NotebookError, ValueError):
        pass
    try:
        values = json.loads("[" + text.strip().strip(",").strip() + "]")
    except ValueError:
        return None
    if values and all(isinstance(v, dict) and isinstance(v.get("cell_type"), str) for v in values):
        return values, None
    return None


def _key(cell: dict) -> tuple[str, str]:
    return str(cell.get("cell_type", "")), joined(cell.get("source", ""))


def _pairs(old: list[dict], new: list[dict]) -> list[tuple[str, int | None, int | None]]:
    """What became of each cell, in the new order (a deleted one where it was): ("same" | "changed" | "moved", i, j),
    ("added", None, j), ("deleted", i, None). By id when every cell has one, else by type and source in order."""
    import difflib

    ids_old = [c.get("id") for c in old]
    ids_new = [c.get("id") for c in new]
    events: list[tuple[float, tuple]] = []
    if old and new and all(isinstance(i, str) for i in ids_old + ids_new):
        where_old = {cid: i for i, cid in enumerate(ids_old)}
        common_old = [cid for cid in ids_old if cid in set(ids_new)]
        common_new = [cid for cid in ids_new if cid in where_old]
        sm = difflib.SequenceMatcher(None, common_old, common_new, autojunk=False)
        in_order = {common_new[b.b + k] for b in sm.get_matching_blocks() for k in range(b.size)}
        for j, cid in enumerate(ids_new):
            if cid not in where_old:
                events.append((j, ("added", None, j)))
            else:
                i = where_old[cid]
                events.append((j, ("same" if old[i] == new[j] else "changed", i, j) if cid in in_order
                               else ("moved", i, j)))
        placed = {cid: j for j, cid in enumerate(ids_new)}
        for i, cid in enumerate(ids_old):
            if cid not in placed:
                before = next((placed[ids_old[k]] for k in range(i - 1, -1, -1) if ids_old[k] in placed), -1)
                events.append((before + 0.5, ("deleted", i, None)))
        return [e for _, e in sorted(events, key=lambda e: e[0])]
    sm = difflib.SequenceMatcher(None, [_key(c) for c in old], [_key(c) for c in new], autojunk=False)
    added, deleted = [], []
    for op, a1, a2, b1, b2 in sm.get_opcodes():
        if op == "equal":
            events += [(b1 + k, ("same" if old[a1 + k] == new[b1 + k] else "changed", a1 + k, b1 + k))
                       for k in range(a2 - a1)]
            continue
        n = min(a2 - a1, b2 - b1) if op == "replace" else 0
        for k in range(n):  # cells in the same place, of the same type: changed; else one gone and one new
            if old[a1 + k].get("cell_type") == new[b1 + k].get("cell_type"):
                events.append((b1 + k, ("changed", a1 + k, b1 + k)))
            else:
                deleted.append((a1 + k, b1 + k - 0.5))
                added.append(b1 + k)
        deleted += [(i, b1 + n - 0.5) for i in range(a1 + n, a2)]
        added += list(range(b1 + n, b2))
    for i, at in list(deleted):  # one gone here and the same one new there: moved
        j = next((j for j in added if _key(new[j]) == _key(old[i])), None)
        if j is not None:
            added.remove(j)
            deleted.remove((i, at))
            events.append((j, ("moved", i, j)))
    events += [(j, ("added", None, j)) for j in added] + [(at, ("deleted", i, None)) for i, at in deleted]
    return [e for _, e in sorted(events, key=lambda e: e[0])]


def _notes(o: dict, n: dict) -> list[str]:
    """What changed in a cell besides its source, one line each: outputs and run number never shown, only said."""
    notes = []
    outs_o = o.get("outputs") if isinstance(o.get("outputs"), list) else []
    outs_n = n.get("outputs") if isinstance(n.get("outputs"), list) else []
    run_o, run_n = o.get("execution_count"), n.get("execution_count")
    cleared = outs_o and not outs_n
    said = f"outputs: {len(outs_o)}, cleared" if cleared else "outputs changed" if outs_o != outs_n else ""
    if run_o != run_n and not (cleared and run_n is None):
        said += (", " if said else "") + f"run [{run_o if run_o is not None else ' '}] → [{run_n if run_n is not None else ' '}]"
    if said:
        notes.append(said)
    if {k: v for k, v in o.items() if k not in _CELL_KEYS} != {k: v for k, v in n.items() if k not in _CELL_KEYS}:
        notes.append("cell metadata changed")
    return notes


def _src_lines(source: str) -> list[str]:
    return source.splitlines()


def diff(rel: str, before: str, after: str) -> str:
    """A notebook's change by cell (requirement 3): each changed cell's source lines under a heading with its number and
    type, an added, deleted or moved cell shown as that, and outputs only said, in one line ("outputs: 3, cleared").
    Either side may be a whole notebook, cells (a proposal's fragment) or empty (a new file). A side that's none of
    these is diffed as text. The format is the unified diff every view already draws (diff.js)."""
    import difflib

    a, b = _sides(before), _sides(after)
    if a is None or b is None:
        return textfile.unified(rel, before, after)
    (old, top_o), (new, top_n) = a, b
    numbered = top_o is not None and top_n is not None

    def head(cells: list[dict], i: int) -> str:
        c = cells[i]
        name = str(i + 1) if numbered else (str(c["id"]) if isinstance(c.get("id"), str) else "")
        return f"cell {name} · {c.get('cell_type', '')}".replace("cell  ·", "cell ·")

    out: list[str] = []
    for kind, i, j in _pairs(old, new):
        if kind == "same":
            continue
        if kind == "added":
            src = _src_lines(joined(new[j].get("source", "")))
            out += [f"@@ -0,0 +1,{len(src)} @@ {head(new, j)} · added", *("+" + s for s in src)]
            continue
        if kind == "deleted":
            src = _src_lines(joined(old[i].get("source", "")))
            out += [f"@@ -1,{len(src)} +0,0 @@ {head(old, i)} · deleted", *("-" + s for s in src)]
            continue
        heading = head(new, j) + (f" · moved from {i + 1}" if kind == "moved" and numbered else
                                  " · moved" if kind == "moved" else "")
        src_o, src_n = _src_lines(joined(old[i].get("source", ""))), _src_lines(joined(new[j].get("source", "")))
        hunks = [ln + (f" {heading}" if ln.startswith("@@") else "")
                 for ln in list(difflib.unified_diff(src_o, src_n, n=3, lineterm=""))[2:]]
        notes = _notes(old[i], new[j])
        if not hunks and (notes or kind == "moved"):
            hunks = [f"@@ -0,0 +0,0 @@ {heading}"]
        out += hunks + ["\\ " + note for note in notes]
    if numbered and top_o and top_n and top_o != top_n:
        out += ["@@ -0,0 +0,0 @@ notebook", "\\ metadata changed"]
    if not out and numbered and before != after and before.strip() and after.strip():
        out += ["@@ -0,0 +0,0 @@ notebook", "\\ only the file's formatting changed"]
    return f"--- a/{rel}\n+++ b/{rel}\n" + "\n".join(out) + "\n" if out else ""


# -- changes: a splice of the named cells, never a rewrite --------------------------------------------------------------

CELL_TYPES = ("code", "markdown", "raw")


def _style(nb: Notebook) -> tuple[str | None, str, str]:
    """How the file writes JSON, read from its first key: the indent unit (None: all on one line, as json.dumps without
    an indent writes it) and the separators after ',' and ':'."""
    text = nb.text
    start = _ws(text, 1 if text.startswith("\ufeff") else 0) + 1  # (just inside the top-level "{")
    first = text.find('"', start)
    gap = text[start:first]
    unit = gap.rsplit("\n", 1)[1] if "\n" in gap else None
    colon = text.find(":", text.find('"', first + 1))
    comma = "," if unit is not None else (", " if ", " in text[:4000] else ",")
    return unit, comma, ":" + (" " if text[colon + 1:colon + 2] == " " else "")


def _indent_at(text: str, at: int) -> str:
    """The whitespace a line starts with, for the line `at` is on."""
    line = text.rfind("\n", 0, at) + 1
    m = _WS.match(text, line)
    return text[line:m.end()].replace("\n", "").replace("\r", "")


def _dumps(value, nb: Notebook, indent: str, sort: bool = False) -> str:
    """value as the file writes JSON, its continuation lines at `indent`, non-ASCII as itself."""
    unit, comma, colon = _style(nb)
    text = json.dumps(value, indent=unit, ensure_ascii=False, sort_keys=sort, separators=(comma, colon))
    return text.replace("\n", "\n" + indent) if unit is not None else text


def _source_value(source: str, like) -> list[str] | str:
    """A cell's source as nbformat stores it: a list of lines (each with its line break), or one string, as `like` is."""
    return source if isinstance(like, str) else source.splitlines(keepends=True)


def _endings(new: str, text: str) -> str:
    """Generated text in the file's line endings."""
    return textfile.like(new, text)


def _new_cell(nb: Notebook, spec: dict, taken: set[str]) -> dict:
    kind = spec.get("cell_type")
    if kind not in CELL_TYPES:
        raise NotebookError(f"A new cell's cell_type must be one of {', '.join(CELL_TYPES)}, not {kind!r}.")
    like = next((c.value.get("source") for c in nb.cells if "source" in c.value), [])
    cell: dict = {"cell_type": kind, "metadata": {}, "source": _source_value(str(spec.get("source", "")), like)}
    if (nb.nbformat, nb.nbformat_minor) >= (4, 5):  # ids only where the format has them
        cid = uuid.uuid4().hex[:8]
        while cid in taken:
            cid = uuid.uuid4().hex[:8]
        taken.add(cid)
        cell["id"] = cid
    if kind == "code":
        cell.update(execution_count=None, outputs=[])
    return cell


def _piece(text: str, a: int, b: int, new: str, cells: list[Cell], first: int, last: int) -> tuple[str, str]:
    """text[a:b] becomes new; widened to the neighbouring cells until the piece is found once in the file (two cells
    of a notebook without ids can be the same text)."""
    while text.count(text[a:b]) != 1:
        if first > 0:
            first -= 1
            new, a = text[cells[first].span[0]:a] + new, cells[first].span[0]
        elif last < len(cells) - 1:
            last += 1
            new, b = new + text[b:cells[last].span[1]], cells[last].span[1]
        else:
            break
    return text[a:b], new


def _insert(text: str, nb: Notebook, after: str, cells: list[dict] | str) -> tuple[str, str]:
    """The piece for cells put after the cell `after` (or at the top, for ""): new cells, written in the file's style,
    or one cell's own text (str), put back as it was."""
    unit, comma, _ = _style(nb)

    def written(indent: str, sep: str) -> str:
        return cells if isinstance(cells, str) else sep.join(_dumps(c, nb, indent, sort=True) for c in cells)

    if not nb.cells:  # `"cells": []` becomes the cells, at the file's indent
        s0, s1 = nb.cells_span
        key = text.rfind('"cells"', 0, s0)
        indent = _indent_at(text, key)
        if unit is None:
            listed = "[" + written("", comma) + "]"
        else:
            inner = indent + unit
            listed = "[\n" + inner + written(inner, ",\n" + inner) + "\n" + indent + "]"
        return _piece(text, key, s1, _endings(text[key:s0] + listed, text), [], 0, 0)
    # The piece takes in what's on the far side of the gap too (the next cell, the list's "]", or its "[" before the
    # first cell), so it's never the same text as a replace or a delete's piece: a newer change with the same old text
    # replaces a waiting one (tools.propose_edit), and these are different changes.
    anchor = cell_at(nb, after) if after else nb.cells[0]
    indent = _indent_at(text, anchor.span[0])
    sep = comma.rstrip() + ("\n" + indent if unit is not None else " " if comma.endswith(" ") else "")
    if not after:  # from the list's "[" to the end of the first cell
        a, gap, b = nb.cells_span[0], anchor.span[0], anchor.span[1]
        new = text[a:gap] + written(indent, sep) + sep + text[gap:b]
        return _piece(text, a, b, _endings(new, text), nb.cells, 0, 0)
    nxt = nb.cells[anchor.index + 1] if anchor.index + 1 < len(nb.cells) else None
    a, gap = anchor.span
    b = nxt.span[1] if nxt else nb.cells_span[1]  # to the end of the next cell, or past the list's "]"
    new = text[a:gap] + sep + written(indent, sep) + text[gap:b]
    return _piece(text, a, b, _endings(new, text), nb.cells, anchor.index, nxt.index if nxt else anchor.index)


def splice(text: str, edit: dict) -> tuple[str, str]:
    """The smallest piece of the file an edit changes, as it is and as it will be: (old, new), old found once in text.
    Everything else stays byte for byte. edit["action"]: "replace" (cell, source), "insert" (after: a cell, or "" for
    the top; cells: [{cell_type, source}]), "delete" (cell). A code cell whose source changes loses its outputs and
    run number: an output belongs to the code above it."""
    nb = scan(text)
    action = edit.get("action")
    if action == "replace":
        c = cell_at(nb, edit.get("cell", ""))
        a, b = c.span
        body = text[a:b]
        changes = [(c.keys["source"], _dumps(_source_value(str(edit.get("source", "")), c.value.get("source")), nb,
                                             _indent_at(text, c.keys["source"][0])))] if "source" in c.keys else []
        if c.kind == "code":
            changes += [(c.keys[k], v) for k, v in (("outputs", "[]"), ("execution_count", "null")) if k in c.keys]
        if "source" not in c.keys:
            raise NotebookError(f"Cell {c.number} has no source to replace.")
        for (s0, s1), value in sorted(changes, reverse=True):
            body = body[:s0 - a] + value + body[s1 - a:]
        return _piece(text, a, b, _endings(body, text), nb.cells, c.index, c.index)
    if action == "insert":
        specs = edit.get("cells") or []
        if not isinstance(specs, list) or not specs:
            raise NotebookError("There are no cells to insert.")
        taken = {c.id for c in nb.cells if c.id}
        made = [_new_cell(nb, s if isinstance(s, dict) else {}, taken) for s in specs]
        return _insert(text, nb, str(edit.get("after", "") or "").strip(), made)
    if action == "restore":  # a deleted cell put back as it was (its own bytes), after a cell or at the top
        raw = str(edit.get("raw", ""))
        try:
            value = json.loads(raw)
        except ValueError:
            value = None
        if not isinstance(value, dict) or value.get("cell_type") not in CELL_TYPES:
            raise NotebookError("That isn't a cell to put back.")
        return _insert(text, nb, str(edit.get("after", "") or "").strip(), raw)
    if action == "move":
        c = cell_at(nb, edit.get("cell", ""))
        up = edit.get("direction") == "up"
        other = c.index - 1 if up else c.index + 1
        if not 0 <= other < len(nb.cells):
            raise NotebookError(f"Cell {c.number} is already the {'first' if up else 'last'}.")
        first, second = (nb.cells[other], c) if up else (c, nb.cells[other])
        between = text[first.span[1]:second.span[0]]  # (the comma and line break between them, as they were)
        swapped = text[second.span[0]:second.span[1]] + between + text[first.span[0]:first.span[1]]
        return _piece(text, first.span[0], second.span[1], swapped, nb.cells, first.index, second.index)
    if action == "clear":  # outputs and run number: one code cell's, or (cell "") every one's
        named = str(edit.get("cell", "") or "").strip()
        targets = [cell_at(nb, named)] if named else nb.cells
        spans = [(c.keys[k], v) for c in targets if c.kind == "code"
                 for k, v in (("outputs", "[]"), ("execution_count", "null"))
                 if k in c.keys and text[c.keys[k][0]:c.keys[k][1]] != v]
        if not spans:
            raise NotebookError(f"Cell {targets[0].number} has no outputs to clear." if named else
                                "There are no outputs to clear.")
        firsts = [c for c in targets if any(c.span[0] <= s0 < c.span[1] for (s0, _), _ in spans)]
        a, b = firsts[0].span[0], firsts[-1].span[1]
        body = text[a:b]
        for (s0, s1), value in sorted(spans, reverse=True):
            body = body[:s0 - a] + value + body[s1 - a:]
        return _piece(text, a, b, body, nb.cells, firsts[0].index, firsts[-1].index)
    if action == "delete":
        c = cell_at(nb, edit.get("cell", ""))
        if len(nb.cells) == 1:  # the only cell: the list is left empty, as Jupyter writes one
            s0, s1 = nb.cells_span
            return _piece(text, s0, s1, "[]", nb.cells, 0, 0)
        if c.index + 1 < len(nb.cells):  # the cell, its comma and what's up to the next cell
            a, b = c.span[0], nb.cells[c.index + 1].span[0]
            return _piece(text, a, b, "", nb.cells, c.index, c.index + 1) if text.count(text[a:b]) == 1 else \
                _piece(text, a, nb.cells[c.index + 1].span[1], text[b:nb.cells[c.index + 1].span[1]], nb.cells,
                       c.index, c.index + 1)
        a, b = nb.cells[c.index - 1].span[1], c.span[1]  # the last: the comma before it, and it
        return _piece(text, a, b, "", nb.cells, c.index - 1, c.index) if text.count(text[a:b]) == 1 else \
            _piece(text, nb.cells[c.index - 1].span[0], b, text[nb.cells[c.index - 1].span[0]:a], nb.cells,
                   c.index - 1, c.index)
    raise NotebookError(f"Unknown action {action!r}: replace, insert or delete.")


def check(text: str) -> None:
    """A notebook as a change leaves it: JSON, a notebook, each cell with a known type and a source, a code cell with
    outputs and a run number, and no id twice. NotebookError names the cell at fault."""
    nb = scan(text)
    seen: dict[str, int] = {}
    for c in nb.cells:
        if c.kind not in CELL_TYPES:
            raise NotebookError(f"Cell {c.number} has no known type ({c.kind or 'none'}).")
        if "source" not in c.value or not isinstance(c.value["source"], (str, list)):
            raise NotebookError(f"Cell {c.number} has no source.")
        if c.kind == "code" and (not isinstance(c.value.get("outputs"), list) or "execution_count" not in c.value):
            raise NotebookError(f"Cell {c.number} is code but has no outputs or run number.")
        if c.id is not None:
            if c.id in seen:
                raise NotebookError(f"Cell {c.number}'s id {c.id} is also cell {seen[c.id]}'s.")
            seen[c.id] = c.number


def new(cells: list[dict]) -> str:
    """A notebook that didn't exist, as Jupyter writes one: format 4.5, a python3 kernel, ids, indent 1, keys sorted,
    a final newline."""
    empty = {"cells": [], "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python",
                                                      "name": "python3"},
                                       "language_info": {"name": "python"}},
             "nbformat": 4, "nbformat_minor": 5}
    nb = scan(json.dumps(empty, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    taken: set[str] = set()
    empty["cells"] = [_new_cell(nb, s if isinstance(s, dict) else {}, taken) for s in cells]
    return json.dumps(empty, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
