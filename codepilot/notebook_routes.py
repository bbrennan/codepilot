"""The notebook tab's endpoints: the notebook as the page draws it, and one image of it at a time. server.py routes
here and notebook.py knows the format. Blocking file reads: the server runs these in a worker thread."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import notebook, textfile
from .tools import ToolContext, ToolError

# As the raw endpoint serves an image: it can never run script in this page's origin (an SVG can carry script).
IMAGE_HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                 "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"}

# The last notebook read, by path and the file's mtime and size: a tab of 40 charts asks 40 times, once per image.
_last: dict = {}
_lock = threading.Lock()


def _err(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _scanned(path: Path, stamp: tuple) -> notebook.Notebook:
    with _lock:
        if _last.get("key") == (str(path), stamp):
            return _last["nb"]
    nb = notebook.scan(textfile.read(path))
    with _lock:
        _last.update(key=(str(path), stamp), nb=nb)
    return nb


def _open(ctx: ToolContext, request: Request) -> tuple[dict, notebook.Notebook | None] | Response:
    """(what the answer says about the file, the notebook) or an error response. A notebook that can't be read gives
    its reason in the first, and None."""
    asked = request.query_params.get("path", "")
    try:
        path = ctx.resolve(asked)
    except ToolError as exc:
        return _err(str(exc), 404)
    if not path.is_file() or not notebook.is_notebook(path):
        return _err("Not a notebook", 404)
    st = path.stat()
    shown = {"path": asked, "mtime": str(st.st_mtime_ns), "size": st.st_size}
    if st.st_size > notebook.MAX_BYTES:
        return {**shown, "error": f"It's {st.st_size / (1 << 20):.0f} MB, and notebooks open here up to "
                                  f"{notebook.MAX_BYTES >> 20} MB."}, None
    try:
        return shown, _scanned(path, (st.st_mtime_ns, st.st_size))
    except textfile.NotUTF8:
        return {**shown, "error": "It isn't UTF-8 text, so it isn't a notebook."}, None
    except notebook.NotebookError as exc:
        return {**shown, "error": str(exc)}, None


def view(ctx: ToolContext, request: Request) -> Response:
    got = _open(ctx, request)
    if isinstance(got, Response):
        return got
    shown, nb = got
    return JSONResponse({**shown, **notebook.view(nb)} if nb else shown)


def output(ctx: ToolContext, request: Request) -> Response:
    """One image: a code cell's output (?cell=&n=) or a Markdown cell's attachment (?cell=&att=). Images only."""
    got = _open(ctx, request)
    if isinstance(got, Response):
        return got
    nb, q = got[1], request.query_params
    if nb is None:
        return _err("Not a notebook that can be read", 404)
    n = int(q["n"]) if q.get("n", "").isdigit() else None
    if n is None and q.get("att") is None:
        return _err("Which output?", 404)
    try:
        mime, data = notebook.image(nb, q.get("cell", ""), n, q.get("att"))
    except notebook.NotebookError as exc:
        return _err(str(exc), 404)
    return Response(data, media_type=mime, headers=IMAGE_HEADERS)


# The Changes view: notebooks are left out of the one `git diff` and diffed here by cell, then put after it. So a
# notebook's diff is read as its cells, and one notebook's outputs can't use up the room every other file's diff has.
NOTEBOOKS = ":(exclude,icase)*.ipynb"
MAX_NOTEBOOK_DIFF = 1_000_000  # characters for each notebook's diff (outputs are only said, so this is plenty)


def git_diffs(run: Callable[..., str], root: Path, base: str) -> str:
    """Each changed notebook's diff by cell against `base` ("HEAD", or "" for the index before the first commit), as
    `git diff` writes a file's: run(*args) runs git in the repository and gives what it printed."""
    listed = run("diff", "--name-status", "-z", "--no-renames", *([base] if base else []), "--", "*.ipynb")
    fields, out = listed.split("\0"), []
    for status, rel in zip(fields[0::2], fields[1::2], strict=False):
        if not rel or not notebook.is_notebook(rel):
            continue
        before = "" if status.startswith("A") else run("show", f"{base}:{rel}")
        path = root / rel
        try:
            after = textfile.read(path, errors="replace") if path.is_file() else ""
        except OSError:
            after = ""
        body = notebook.diff(rel, before, after)[:MAX_NOTEBOOK_DIFF]
        if body:
            mode = "new file mode 100644\n" if status.startswith("A") else \
                "deleted file mode 100644\n" if status.startswith("D") else ""
            out.append(f"diff --git a/{rel} b/{rel}\n{mode}{body}")
    return "".join(out)


# Your own changes to cells (notebookedit.js): the same splice and check as codepilot's, written at once. A cell you
# change is the only text that changes, so a waiting change of codepilot's to another cell still applies, and one to
# this cell goes out of date, as any change does when its text changes under it.
ACTIONS = ("replace", "insert", "delete", "restore", "move", "clear")


def edit(ctx: ToolContext, data: dict, store) -> Response:
    from .tools import retire_stale_proposals

    asked = str(data.get("path") or "")
    try:
        path = ctx.resolve(asked)
    except ToolError as exc:
        return _err(str(exc), 404)
    if not path.is_file() or not notebook.is_notebook(path):
        return _err(f"{asked} isn't a notebook")
    if data.get("action") not in ACTIONS:
        return _err(f"Unknown action {data.get('action')!r}")
    base = data.get("base_mtime")
    if base and str(path.stat().st_mtime_ns) != str(base) and not data.get("force"):
        return _err(f"{asked} changed on disk since it was shown.", 409)
    try:
        text = textfile.read(path)
        nb = notebook.scan(text)
        undo = None
        if data["action"] == "delete":  # what Undo sends back: the cell's own text, after the cell before it
            c = notebook.cell_at(nb, data.get("cell", ""))
            undo = {"action": "restore", "after": (nb.cells[c.index - 1].id or str(c.index)) if c.index else "",
                    "raw": text[c.span[0]:c.span[1]]}
        old, new = notebook.splice(text, {**data, "after": data.get("cell", "")}
                                   if data["action"] in ("insert",) else data)
        after = text.replace(old, new, 1)
        notebook.check(after)
    except (notebook.NotebookError, textfile.NotUTF8) as exc:
        return _err(str(exc))
    textfile.write(path, after)
    outdated = retire_stale_proposals(store, ctx.session_id, ctx.root)
    st = path.stat()
    return JSONResponse({"path": asked, "mtime": str(st.st_mtime_ns), "size": st.st_size, "outdated": outdated,
                         **({"undo": undo} if undo else {}), **notebook.view(notebook.scan(after))})


def run_command(command: str) -> dict:
    """Run all's command for the page, and whether its program is on the path codepilot gives commands: when it isn't,
    the page says what to install rather than failing in the terminal."""
    import shlex
    import shutil

    from . import procenv

    try:
        program = shlex.split(command)[0] if command.strip() else ""
    except ValueError:
        program = command.split()[0] if command.split() else ""
    found = bool(program) and shutil.which(program, path=procenv.env().get("PATH")) is not None
    return {"command": command, "program": program, "found": found}
