"""codepilot's notebook tools. A notebook is read as cells (notebook.py), never as JSON: one chart's base64 is tens of
thousands of tokens, and a real notebook's JSON doesn't fit. tools.py registers these, and its plain file tools refuse
a notebook and name them."""

from __future__ import annotations

from . import images as images_mod
from . import notebook, textfile
from .tools import MAX_OUTPUT, ToolContext, ToolError, WithImages


def _scanned(ctx: ToolContext, path: str) -> tuple[str, notebook.Notebook]:
    target = ctx.resolve(path)
    if not target.is_file() or not notebook.is_notebook(target):
        raise ToolError(f"{path} isn't a notebook (.ipynb): use read_file for other files")
    if target.stat().st_size > notebook.MAX_BYTES:
        raise ToolError(f"{path} is over {notebook.MAX_BYTES >> 20} MB, too large to read as a notebook")
    try:
        return ctx.rel(target), notebook.scan(textfile.read(target))
    except (notebook.NotebookError, textfile.NotUTF8) as exc:
        raise ToolError(f"{path} can't be read as a notebook: {exc}") from None


def read_notebook(ctx: ToolContext, path: str, cells: str = "", outputs: str = "summary") -> str:
    _rel, nb = _scanned(ctx, path)
    full = outputs == "full"
    try:
        text = notebook.reading(nb, cells or None, "full" if full else "summary", limit=MAX_OUTPUT)
    except notebook.NotebookError as exc:
        raise ToolError(str(exc)) from None
    if not full:
        return text
    blocks, notes = [], []
    for number, n, mime, data in notebook.images(nb, cells or None):
        if len(blocks) == images_mod.MAX_PER_MESSAGE:
            notes.append(f"only the first {images_mod.MAX_PER_MESSAGE} images are attached: ask for fewer cells to see "
                         "the rest")
            break
        try:
            blocks.append(images_mod.block(data))
        except images_mod.ImageError as exc:
            notes.append(f"cell {number}, output {n + 1} ({mime}) can't be attached: {exc}")
    out = WithImages(text + "".join(f"\n({note})" for note in notes)
                     + (f"\n\n{len(blocks)} image(s) attached below, in order." if blocks else ""))
    out.images = blocks
    return out


def edit_notebook(ctx: ToolContext, path: str, action: str, cell: str = "", source: str = "",
                  cells: list | None = None, reason: str = "") -> str:
    """A change to named cells, proposed as any change is: the smallest piece of the file it touches, as it is and as
    it will be, handed to propose_edit (tools.py) unchanged. So review, Apply, Undo, auto-apply, Verify and undoing a
    turn are the ones every file has. A path that doesn't exist yet takes an insert: a new notebook."""
    from .tools import propose_edit  # (the code behind the model's propose_edit, without its refusal of notebooks)

    target = ctx.resolve(path, must_exist=False)
    if not notebook.is_notebook(target):
        raise ToolError(f"{path} isn't a notebook (.ipynb): use propose_edit for other files")
    edit = {"action": action, "cell": str(cell), "after": str(cell), "source": source, "cells": cells or []}
    if not target.exists():
        if action != "insert":
            raise ToolError(f"{path} doesn't exist. To make a new notebook, insert cells into it")
        if not edit["cells"]:
            raise ToolError("Nothing was proposed: there are no cells to insert.")
        try:
            made = notebook.new(edit["cells"])
        except notebook.NotebookError as exc:
            raise ToolError(f"Nothing was proposed: {exc}") from None
        return propose_edit(ctx, path, "", made, reason)
    try:
        text = textfile.read(target)
    except textfile.NotUTF8 as exc:
        raise ToolError(f"{exc}, so it isn't a notebook that can be changed") from None
    try:
        nb = notebook.scan(text)
        named = str(cell).strip()
        if named and action in ("replace", "delete", "insert") and named.isdigit() and any(c.id for c in nb.cells) \
                and not any(c.id == named for c in nb.cells):
            c = notebook.cell_at(nb, named)
            raise notebook.NotebookError(f"This notebook's cells have ids: name cell {named} by its id, {c.id} "
                                         "(numbers move when cells are added or deleted).")
        old, new = notebook.splice(text, edit)
        notebook.check(text.replace(old, new, 1))
    except notebook.NotebookError as exc:
        raise ToolError(f"Nothing was proposed: {exc}") from None
    said = propose_edit(ctx, path, old, new, reason)
    if action == "replace" and notebook.cell_at(nb, named).kind == "code":
        said += " Its outputs and run number are cleared by the change: run the notebook to get them back."
    return said

