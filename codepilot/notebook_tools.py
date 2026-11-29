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
