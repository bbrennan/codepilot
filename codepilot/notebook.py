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
from dataclasses import dataclass, field
from json.decoder import scanstring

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
