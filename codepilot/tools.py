"""Tools the model can call. File access is confined to the session's workspace directory."""

from __future__ import annotations

import errno
import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import (checks, deps_guard, folders, github, gitcmd, images, notebook, plans, procenv, skills, spec_profiles,
               specs, steering, task_tests, task_tree, textfile, traces, webtools)
from .config import Config
from .store import Store

MAX_OUTPUT = 20_000
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache",
             ".ruff_cache", "dist", "build", ".tox", ".idea", ".vscode", "cdk.out", ".aws-sam"}
TRACE_DIR_NAMES = {"traces", "trace", "logs", "log", ".traces", "journeys", "eval_results", "results"}
TRACE_SUFFIXES = {".json", ".jsonl", ".ndjson", ".log", ".txt"}


class ToolError(Exception):
    """A tool failed in a way the model should see and can recover from."""


def _exists(path: Path) -> bool:
    """Path.exists() as Python 3.12 has it: a name the filesystem rejects (too long, say) raises, and the server answers
    it with a 400 (http_input.py). From 3.14, Path.exists() answers False for every OSError instead."""
    try:
        path.stat()
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP):
            return False
        raise
    return True


@dataclass
class ToolContext:
    root: Path | None  # None until the user names a workspace
    cfg: Config
    store: Store
    session_id: str
    logs_client_factory: Callable[[], Any] | None = None
    events: list[dict] = field(default_factory=list)
    auto_apply: bool = False  # this session writes edits immediately (CODEPILOT_AUTO_APPLY does it everywhere)
    cancelled: Callable[[], bool] = lambda: False  # the user pressed Stop (long-running tools check it)
    tool_use_id: str = ""  # the call being executed
    folders: list[Path] = field(default_factory=list)  # the session's added folders (folders.py), resolved
    plan_updates: list = field(default_factory=list)  # update_plan calls in this loop, results maybe not stored yet

    def resolve(self, rel: str | None, must_exist: bool = True) -> Path:
        if self.root is None:
            raise ToolError("no workspace open yet; ask the user which directory to work in, then open_workspace")
        rel = (rel or ".").strip() or "."
        path = Path(rel).expanduser()
        path = (path if path.is_absolute() else self.root / path).resolve()
        if not folders.inside(path, [self.root, *self.folders]):
            raise ToolError(f"{rel!r} is outside the session's folders")
        if must_exist and not _exists(path):
            raise ToolError(f"{rel!r} does not exist")
        return path

    def rel(self, path: Path) -> str:
        if path != self.root and self.root not in path.parents:  # in an added folder: its full path
            return str(path)
        return str(path.relative_to(self.root)) if path != self.root else "."


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    fn: Callable[..., str] | None
    needs_approval: bool = False
    needs_workspace: bool = True
    read_only: bool = True  # read-only tools are available to the explore sub-agent
    # per-call approval decision from (input, workspace root), e.g. gh read vs write, or an image outside the workspace
    approval_fn: Callable[[dict, Path | None], bool] | None = None
    auto_approvable: bool = False  # the session's "auto-run" switch skips approval (tests, checks)

    def requires_approval(self, tool_input: dict, auto_run: bool, root: Path | None = None) -> bool:
        if self.approval_fn is not None:  # (auto-run skips it too, for a tool that runs tests)
            return self.approval_fn(tool_input, root) and not (self.auto_approvable and auto_run)
        if self.auto_approvable and auto_run:
            return False
        return self.needs_approval

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "inputSchema": {"json": self.schema}}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


def clip(text: str, limit: int = MAX_OUTPUT, tail: bool = False) -> str:
    if len(text) <= limit:
        return text
    cut = len(text) - limit
    if tail:
        return f"[... {cut} earlier characters omitted ...]\n" + text[-limit:]
    return text[:limit] + f"\n[... {cut} more characters omitted; narrow the request ...]"


def _folder_of(ctx: ToolContext, path: Path) -> Path:
    """The session folder (main or added) a path is in."""
    return next((r for r in ctx.folders if folders.inside(path, [r])), ctx.root)


def iter_files(ctx: ToolContext, base: Path) -> list[Path]:
    """Files under base, honouring .gitignore when its folder (main or added) is a git checkout."""
    top = _folder_of(ctx, base)
    if (top / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(top), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
             str(base.relative_to(top)) if base != top else "."],
            capture_output=True, timeout=60,
        )
        if proc.returncode == 0:
            files = [top / p for p in proc.stdout.decode(errors="replace").split("\0") if p]
            return [f for f in files if f.is_file()]
    if base.is_file():
        return [base]
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        out += [Path(dirpath) / f for f in sorted(filenames)]
    return out


def _is_binary(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return b"\0" in fh.read(4096)
    except OSError:
        return True


# -- tool implementations -------------------------------------------------------------------------


def list_files(ctx: ToolContext, path: str = ".", pattern: str = "", limit: int = 400) -> str:
    base = ctx.resolve(path)
    found = iter_files(ctx, base)
    if pattern:  # about the path in its own folder (an added folder's are shown in full)
        found = [f for f in found if fnmatch.fnmatch(str(f.relative_to(_folder_of(ctx, f))), pattern)
                 or fnmatch.fnmatch(f.name, pattern)]
    files = [ctx.rel(f) for f in found]
    total = len(files)
    lines = files[: max(1, min(limit, 2000))]
    suffix = f"\n[{total - len(lines)} more files not shown]" if total > len(lines) else ""
    return ("\n".join(lines) or "(no files)") + suffix


def read_file(ctx: ToolContext, path: str, start_line: int = 1, end_line: int | None = None) -> str:
    _not_a_notebook(path, "read it with read_notebook")
    target = ctx.resolve(path)
    if target.is_dir():
        raise ToolError(f"{path!r} is a directory; use list_files")
    if _is_binary(target):
        raise ToolError(f"{path!r} looks binary")
    lines = target.read_text(errors="replace").splitlines()
    start = max(1, start_line)
    end = min(len(lines), end_line or start + 499)
    if start > len(lines):
        return f"(file has {len(lines)} lines)"
    body = "\n".join(f"{n:>5}  {lines[n - 1]}" for n in range(start, end + 1))
    more = f"\n[file has {len(lines)} lines; showing {start}-{end}]" if end < len(lines) or start > 1 else ""
    return clip(body + more)


def _rg_search(ctx: ToolContext, base: Path, pattern: str, glob: str, max_results: int) -> str | None:
    """ripgrep when installed: much faster on big repos and respects .gitignore. None means fall back."""
    rg = shutil.which("rg")
    if not rg:
        return None
    argv = [rg, "-n", "--no-heading", "--color", "never", "--max-columns", "300", "-e", pattern]
    if glob:
        argv += ["--glob", glob]
    argv += ["--", ctx.rel(base)]
    try:
        proc = subprocess.run(argv, cwd=ctx.root, capture_output=True, text=True, timeout=60, errors="replace",
                              check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode == 1:
        return "(no matches)"
    if proc.returncode != 0:
        return None  # e.g. a regex rg doesn't support; the Python engine will try
    lines = proc.stdout.splitlines()
    out = [f"{ln.split(':', 2)[0].removeprefix('./')}:{ln.split(':', 2)[1]}: {ln.split(':', 2)[2]}"
           for ln in lines[:max_results] if ln.count(":") >= 2]
    more = "\n[result limit reached; narrow the search]" if len(lines) > max_results else ""
    return "\n".join(out) + more


def search_code(ctx: ToolContext, pattern: str, path: str = ".", glob: str = "", max_results: int = 100) -> str:
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ToolError(f"invalid regex: {exc}") from exc
    if (path or ".") != "." or not ctx.folders:
        return _search_in(ctx, ctx.resolve(path), regex, pattern, glob, max_results)
    # No folder given: every one of the session's folders, main first, within one result budget.
    found: list[str] = []
    for base in [ctx.root, *(f for f in ctx.folders if f.is_dir())]:
        out = _search_in(ctx, base, regex, pattern, glob, max_results - len(found))
        if out != "(no matches)":
            found += out.splitlines()
        if "[result limit reached" in out or len(found) >= max_results:
            break
    return "\n".join(found) or "(no matches)"


def _search_in(ctx: ToolContext, base: Path, regex: re.Pattern, pattern: str, glob: str, max_results: int) -> str:
    fast = _rg_search(ctx, base, pattern, glob, max_results)
    if fast is not None:
        return fast
    hits: list[str] = []
    for file in iter_files(ctx, base):
        rel, top = ctx.rel(file), _folder_of(ctx, file)
        mine = str(file.relative_to(top))  # the glob is about the path in its own folder, not the full path
        if glob and not (fnmatch.fnmatch(mine, glob) or fnmatch.fnmatch(file.name, glob)):
            continue
        if _is_binary(file):
            continue
        try:
            with file.open(errors="replace") as fh:
                for n, line in enumerate(fh, 1):
                    if regex.search(line):
                        hits.append(f"{rel}:{n}: {line.rstrip()[:300]}")
                        if len(hits) >= max_results:
                            return "\n".join(hits) + "\n[result limit reached; narrow the search]"
        except OSError:
            continue
    return "\n".join(hits) or "(no matches)"


def git(ctx: ToolContext, args: str) -> str:
    argv = shlex.split(args)
    try:
        gitcmd.check_read_only(argv)
    except gitcmd.NotReadOnly as exc:
        raise ToolError(f"{exc}. This tool only reads; to change the repository, use run_command (the user "
                        "approves it)") from None
    proc = subprocess.run(["git", "--no-pager", "-C", str(ctx.root), *argv], capture_output=True, text=True,
                          timeout=120, errors="replace")
    out = proc.stdout + (f"\n[stderr]\n{proc.stderr}" if proc.stderr.strip() else "")
    if proc.returncode != 0:
        raise ToolError(clip(out or f"git exited {proc.returncode}"))
    return clip(out or "(no output)")


def _run_command(ctx: ToolContext, argv: list[str] | str, timeout: int, what: str) -> str:
    """Run argv (or a shell string via bash -c) in the workspace and return a header plus clipped output."""
    if isinstance(argv, str):
        shown, argv = argv, ["/bin/bash", "-c", argv]
    else:
        if shutil.which(argv[0]) is None:
            raise ToolError(f"{what} command {argv[0]!r} not found on PATH")
        shown = shlex.join(argv)
    started = time.monotonic()
    try:
        code, out, err = procenv.run(argv, ctx.root, timeout)  # non-interactive: nobody can type into it
    except subprocess.TimeoutExpired:
        raise ToolError(f"{what} timed out after {timeout}s") from None
    took = time.monotonic() - started
    header = f"$ {shown}\nexit code {code} in {took:.1f}s\n"
    return header + clip(out + ("\n[stderr]\n" + err if err.strip() else ""), tail=True)


def detect_test_cmd(root: Path | None, cfg: Config) -> str:
    """CODEPILOT_TEST_CMD if set, else a guess from the workspace's build files ('' if none)."""
    if cfg.test_cmd:
        return cfg.test_cmd
    if root is None:
        return ""
    def has(name: str) -> bool:
        return (root / name).exists()

    if has("pyproject.toml") or has("pytest.ini") or has("setup.py") or has("tests"):
        return "uv run pytest -q" if has("uv.lock") else "python3 -m pytest -q"
    if has("package.json"):
        return "npm test --silent"
    if has("go.mod"):
        return "go test ./..."
    if has("Cargo.toml"):
        return "cargo test"
    if has("Makefile") and any(line.startswith("test:") for line in (root / "Makefile").read_text().splitlines()):
        return "make test"
    return ""


def run_tests(ctx: ToolContext, args: str = "") -> str:
    cmd = detect_test_cmd(ctx.root, ctx.cfg)
    if not cmd:
        raise ToolError("no test command known for this workspace; use run_command with the right command")
    return _run_command(ctx, shlex.split(cmd) + shlex.split(args), 900, "test")


def run_command(ctx: ToolContext, command: str, timeout_seconds: int = 600) -> str:
    return _run_command(ctx, command, max(5, min(timeout_seconds, 3600)), "command")


def open_workspace(ctx: ToolContext, path: str) -> str:
    target = Path(path).expanduser().resolve()
    if not target.is_dir():
        raise ToolError(f"{target} is not a directory")
    ctx.store.update_session(ctx.session_id, repo=str(target))
    ctx.root = target
    ctx.events.append({"type": "workspace", "repo": str(target)})
    entries = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir() if p.name not in SKIP_DIRS)
    test = detect_test_cmd(target, ctx.cfg)
    return (f"Workspace is now {target}.\nTop-level entries: {', '.join(entries[:80])}\n"
            f"Detected test command: {test or '(none)'}")


def update_plan(ctx: ToolContext, items: list) -> str:
    event = plans.event_for(ctx.store, ctx.session_id, ctx.tool_use_id, items, ctx.plan_updates)
    ctx.plan_updates.append((ctx.tool_use_id, items))
    ctx.events.append(event)
    return plans.summary(event)


def load_skill(ctx: ToolContext, name: str) -> str:
    skill = skills.find(name, ctx.root, ctx.cfg.home)
    if skill is None:
        doc = steering.find(name, ctx.root, ctx.cfg.home)
        if doc is not None:
            return steering.render(doc, ctx.root, "loaded on request")
    if skill is not None and skill.user_only:
        raise ToolError(f"{name!r} is a user-invoked skill (the user runs it with /{name})")
    if skill is None:
        names = ", ".join(sk.name for sk in skills.discover(ctx.root, ctx.cfg.home))
        raise ToolError(f"no skill named {name!r}; available: {names}")
    return skill.body


def _gh_argv(args: str) -> list[str]:
    try:
        return shlex.split(args.removeprefix("gh ").strip())
    except ValueError as exc:
        raise ToolError(f"args isn't valid shell syntax ({exc}); check the quoting, e.g. --body 'it'\"'\"'s fine' "
                        "or --body \"it's fine\"") from None


def _gh_writes(tool_input: dict, _root: Path | None) -> bool:
    """A write needs approval. Arguments that can't be parsed can't run either: the call fails and the model is told."""
    try:
        return github.classify(_gh_argv(str(tool_input.get("args", "")))) == "write"
    except ToolError:
        return False


def github_cli(ctx: ToolContext, args: str) -> str:
    argv = _gh_argv(args)
    kind = github.classify(argv)
    if kind is None:
        raise ToolError("not an allowed gh command. Read: pr list/view/diff/checks, issue list/view, run list/view "
                        "(--log-failed), repo view, search ..., api <GET endpoint>. With approval: pr create/comment/"
                        "review/edit/checkout/merge/close, issue create/comment/edit, run rerun, api writes. "
                        "--watch isn't available: call `pr checks <n>` again later instead.")
    code, out = github.run(ctx.root or Path.home(), shlex.join(argv), ctx.cfg.github_host)
    if code != 0:
        raise ToolError(clip(out or f"gh exited {code}"))
    return clip(github.pretty(out) or "(no output)")


def run_checks(ctx: ToolContext, kind: str = "all", paths: str = "") -> str:
    if kind not in ("all", "lint", "types", "security"):
        raise ToolError("kind must be all, lint, types or security")
    targets = [str(ctx.resolve(p).relative_to(ctx.root)) for p in shlex.split(paths)] if paths else None
    return clip(checks.run_all(ctx.root, kind, targets))


def scratch_dir(ctx: ToolContext) -> Path:
    d = ctx.cfg.home / "scratch" / ctx.session_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_scratch(ctx: ToolContext, name: str, content: str) -> str:
    """Write a throwaway file (repro script, harness, fixture) outside the workspace."""
    base = scratch_dir(ctx).resolve()
    target = (base / name).resolve()
    if target == base or base not in target.parents:
        raise ToolError("scratch file name must stay inside the scratch folder")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    return (f"Wrote {len(content)} chars to {target}\nRun it with run_command, e.g. `python3 {target}` "
            "(the command runs in the workspace root, so imports of workspace code resolve).")


def trace_outline(ctx: ToolContext, path: str) -> str:
    return clip(traces.outline_text(_locate_trace(ctx, path)))


def trace_roots(ctx: ToolContext) -> list[Path]:
    """Configured trace directories, or conventional ones (traces/, logs/, ...) found near the top of the repo."""
    if ctx.cfg.trace_dirs:
        roots = []
        for d in ctx.cfg.trace_dirs:
            p = Path(d).expanduser()
            p = (p if p.is_absolute() else ctx.root / p).resolve()
            if p.exists():
                roots.append(p)
        return roots
    found = []
    for dirpath, dirnames, _ in os.walk(ctx.root):
        depth = len(Path(dirpath).relative_to(ctx.root).parts)
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for d in list(dirnames):
            if d.lower() in TRACE_DIR_NAMES:
                found.append(Path(dirpath) / d)
                dirnames.remove(d)
        if depth >= 3:
            dirnames[:] = []
    return found


def _trace_files(ctx: ToolContext) -> list[Path]:
    files = []
    for root in trace_roots(ctx):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            files += [Path(dirpath) / f for f in filenames if Path(f).suffix.lower() in TRACE_SUFFIXES]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def _display(ctx: ToolContext, path: Path) -> str:
    try:
        return ctx.rel(path)
    except ValueError:
        return str(path)


def search_traces(ctx: ToolContext, query: str, max_results: int = 40) -> str:
    files = _trace_files(ctx)
    if not files:
        return "(no trace/log files found; set CODEPILOT_TRACE_DIRS, or use cloudwatch_logs if configured)"
    try:
        regex = re.compile(query, re.IGNORECASE)
    except re.error:
        regex = re.compile(re.escape(query), re.IGNORECASE)
    hits = []
    for file in files:
        try:
            with file.open(errors="replace") as fh:
                for n, line in enumerate(fh, 1):
                    if regex.search(line):
                        hits.append(f"{_display(ctx, file)}:{n}: {line.strip()[:1500]}")
                        if len(hits) >= max_results:
                            return clip("\n".join(hits) + "\n[result limit reached; narrow the query]")
        except OSError:
            continue
    return clip("\n".join(hits)) if hits else f"(no matches in {len(files)} trace/log files)"


def list_traces(ctx: ToolContext, limit: int = 100) -> str:
    files = _trace_files(ctx)
    if not files:
        return "(no trace/log files found; set CODEPILOT_TRACE_DIRS)"
    rows = []
    for f in files[:limit]:
        st = f.stat()
        rows.append(f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}  {st.st_size:>10,}  "
                    f"{_display(ctx, f)}")
    more = f"\n[{len(files) - limit} more]" if len(files) > limit else ""
    return "modified          bytes  file (newest first)\n" + "\n".join(rows) + more


def _locate_trace(ctx: ToolContext, path: str) -> Path:
    """Resolve a trace path inside the repo or a configured trace dir (which may live outside the repo)."""
    p = Path(path).expanduser()
    roots = trace_roots(ctx)
    candidates = [p] if p.is_absolute() else [ctx.root / p] + [r / p for r in roots]
    allowed = [ctx.root, *roots]
    for cand in candidates:
        cand = cand.resolve()
        if cand.is_file() and any(cand == a or a in cand.parents for a in allowed):
            return cand
    raise ToolError(f"trace file {path!r} not found in the repo or trace directories")


def read_trace(ctx: ToolContext, path: str, start_line: int = 1, end_line: int | None = None) -> str:
    target = _locate_trace(ctx, path)
    lines = target.read_text(errors="replace").splitlines()
    if len(lines) == 1 and target.suffix.lower() == ".json":
        # Minified JSON: pretty-print so line ranges are meaningful.
        try:
            lines = json.dumps(json.loads(lines[0]), indent=1).splitlines()
        except json.JSONDecodeError:
            pass
    end = min(len(lines), end_line or start_line + 199)
    body = "\n".join(f"{n:>5}  {lines[n - 1][:4000]}" for n in range(max(1, start_line), end + 1))
    return clip(body + f"\n[{len(lines)} lines total]")


def cloudwatch_logs(ctx: ToolContext, log_group: str, filter_pattern: str = "", hours: float = 24,
                    limit: int = 50) -> str:
    if not any(log_group == g or (g.endswith("*") and log_group.startswith(g[:-1])) for g in ctx.cfg.log_groups):
        raise ToolError(f"log group not allowed; configured groups: {ctx.cfg.log_groups}")
    if ctx.logs_client_factory is None:
        raise ToolError("CloudWatch client unavailable")
    client = ctx.logs_client_factory()
    start = int((time.time() - hours * 3600) * 1000)
    kwargs: dict[str, Any] = {"logGroupName": log_group, "startTime": start, "limit": min(limit, 200)}
    if filter_pattern:
        kwargs["filterPattern"] = filter_pattern
    try:
        resp = client.filter_log_events(**kwargs)
    except Exception as exc:
        raise ToolError(f"CloudWatch error: {exc}") from exc
    events = resp.get("events", [])
    if not events:
        return "(no matching events)"
    rows = [f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(e['timestamp'] / 1000))}Z "
            f"[{e.get('logStreamName', '')[-24:]}] {e['message'].strip()[:3000]}" for e in events]
    return clip("\n".join(rows))


def propose_edit(ctx: ToolContext, path: str, old_text: str, new_text: str, reason: str = "") -> str:
    target = ctx.resolve(path, must_exist=False)
    if target.exists():
        try:
            content = textfile.read(target)
        except textfile.NotUTF8 as exc:
            raise ToolError(f"{exc}, so it can't be changed without corrupting it. Tell the user. It can be converted "
                            "to UTF-8 first, but only once they confirm its encoding: guessing wrong (Latin-1 for "
                            "Windows-1252, whose € and curly quotes differ) still gives valid UTF-8, with the damage "
                            "hidden.") from None
        if old_text == "":
            raise ToolError("old_text is empty but the file exists; quote the exact text to replace")
        count, after = textfile.find(content, old_text, new_text)
        if count == 0:
            raise ToolError("old_text not found in file; re-read the file and quote it exactly (including indentation)")
        if count > 1:
            raise ToolError(f"old_text occurs {count} times; include more surrounding lines so it is unique")
    else:
        if old_text != "":
            raise ToolError(f"{path!r} does not exist; to create it pass old_text as an empty string")
        content, after = "", new_text
    rel = ctx.rel(target)
    for older in ctx.store.list_proposals(ctx.session_id):  # a new version of the same change replaces it (not yours)
        if older.status == "pending" and older.path == rel and older.old_text == old_text and older.source != "user":
            ctx.store.set_proposal_status(older.id, "superseded")
            ctx.events.append({"type": "proposal", "proposal": proposal_view(ctx.store.get_proposal(older.id), "")})
    proposal = ctx.store.add_proposal(ctx.session_id, rel, old_text, new_text, reason)
    diff = unified_diff(rel, content, after)
    advice = deps_guard.check(deps_guard.added(rel, textfile.lf(content), textfile.lf(after))) if ctx.cfg.deps_check \
        else []
    if advice:
        ctx.store.set_proposal_advice(proposal.id, advice)
        proposal = ctx.store.get_proposal(proposal.id)
    missing = "".join(f"\nNote: `{a['name']}` is not on {deps_guard.REGISTRY[a['eco']]}; check the name."
                      for a in advice if a["level"] == "danger")
    if ctx.cfg.auto_apply_edits or ctx.auto_apply:
        before, written = apply_proposal(ctx.root, proposal, ctx.folders)
        found = checks.quick_check(ctx.root, rel)
        ctx.store.record_applied(proposal.id, before, written, found)
        ctx.store.mark_reported(proposal.id)  # the model hears it here, not next turn (only this one: not yours)
        for pid in retire_stale_proposals(ctx.store, ctx.session_id, ctx.root):  # e.g. your replacement of this file
            ctx.events.append({"type": "proposal", "proposal": proposal_view(ctx.store.get_proposal(pid), "")})
        proposal = ctx.store.get_proposal(proposal.id)
        ctx.events.append({"type": "proposal", "proposal": proposal_view(proposal, diff)})
        note = f"\nAutomatic checks on the file found:\n{found}" if found else ""
        return f"Applied change #{proposal.id} to {rel} (auto-apply is on; the user can undo it).{note}{missing}"
    ctx.events.append({"type": "proposal", "proposal": proposal_view(proposal, diff)})
    return f"Proposed change #{proposal.id} to {rel} (pending the user's approval; not yet applied).{missing}"


def verify_changes(ctx: ToolContext) -> str:
    from . import verification  # it builds on this module

    receipt = verification.verify_session(ctx.store, ctx.cfg, ctx.session_id, ctx.root, ctx.cancelled)
    if receipt is None:
        return "No changes are pending, so there's nothing to verify."
    ctx.store.mark_receipt_told(receipt["id"])  # the agent reads it here, so the next turn context needn't repeat it
    ctx.events.append({"type": "verification", "receipt": {**receipt, "told": True}})
    return verification.describe(receipt)


def recall(ctx: ToolContext, query: str, scope: str = "session", limit: int = 6) -> str:
    hits = ctx.store.search_history(ctx.session_id, query, scope if scope in ("session", "workspace") else "session",
                                    max(1, min(int(limit or 6), 15)))
    if not hits:
        where = "this session's compacted history" if scope != "workspace" else "earlier history for this folder"
        return f"No matches in {where}. The current conversation is already in context."
    out = []
    for h in hits:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(h["created"]))
        src = "" if h["session_id"] == ctx.session_id else f", session '{h['session_title'] or h['session_id'][:8]}'"
        out.append(f"--- {h['role']} message #{h['message_id']} ({when}{src})\n{h['text']}")
    return "\n".join(out)


def _active_spec(ctx: ToolContext):
    name = (ctx.store.get_session(ctx.session_id).context_state or {}).get("spec")
    spec = specs.get(ctx.root, name) if name and ctx.root else None
    if spec is None:
        raise ToolError("No spec is active. The user starts one in the Specs view or in Spec mode.")
    return spec


def write_spec(ctx: ToolContext, doc: str, content: str) -> str:
    spec = _active_spec(ctx)
    if doc not in specs.PHASES[:3]:
        raise ToolError("doc must be requirements, design or tasks")
    phase = spec.phase
    if not spec_profiles.may_write(spec.profile, phase, doc):
        raise ToolError(f"The spec is in the {phase} phase; the user approves it before you write {doc}.")
    path = spec.doc(doc)
    content, put_back = content.rstrip() + "\n", []
    if doc == "tasks" and phase == "implement" and path.is_file():  # the progress so far stays (update_task moves it)
        content, put_back = specs.keep_progress(path.read_text(errors="replace"), content)
    path.write_text(content)
    rel = ctx.rel(path)
    ctx.events.append({"type": "spec", "name": spec.name, "doc": doc, "path": rel})
    if phase != "implement":
        return f"Wrote {rel}. Ask the user to review it in the Spec tab."
    kept = (f" Kept the checkboxes of {', '.join(put_back)} as they were: a task's checkbox changes with update_task, "
            "which runs its tests.") if put_back else ""
    return f"Updated {rel}.{kept}"


def update_task(ctx: ToolContext, task: str, status: str, tests: list | None = None, untested: str = "") -> str:
    spec = _active_spec(ctx)
    if spec.phase != "implement":
        raise ToolError("Tasks are tracked once the task list is approved.")
    if status not in ("todo", "in_progress", "done"):
        raise ToolError("status must be todo, in_progress or done")
    task = task_tree.normalise(task)  # "Task 1.1", "1.1." and "1.1 Title" are 1.1
    refused = task_tree.refusal(spec.tasks, task, status)  # unknown, ambiguous, or a heading with open sub-tasks
    if refused:
        raise ToolError(refused)
    if already := task_tree.settled(spec.tasks, task, status):
        return already
    done = None
    if status == "done":  # only when its tests pass (task_tests.py)
        pending = [p.id for p in ctx.store.list_proposals(ctx.session_id)  # codepilot's (yours wait for you)
                   if p.status == "pending" and p.source != "user"]
        try:
            done = task_tests.check(pending, tests, untested, detect_test_cmd(ctx.root, ctx.cfg),
                                    lambda argv: _run_command(ctx, argv, 900, "test"), ctx.root)
        except task_tests.NotDone as exc:
            raise ToolError(str(exc)) from None
    t = specs.set_task_status(spec.doc("tasks"), str(task), status)
    if done:
        specs.set_task_tests(spec.doc("tasks"), t.id, done.line)
    ctx.events.append({"type": "spec", "name": spec.name, "task": t.id, "status": status,
                       **(done.event if done else {})})
    now = specs.parse_tasks(spec.doc("tasks").read_text(errors="replace"))
    return f"Task {t.id} ({t.title}) is now {status}" + (f": {done.said}" if done else ".") + task_tree.note(now, t.id)


class WithImages(str):
    """A tool result that also carries images (see view_image)."""

    images: list[dict]


def _image_file(source: str, root: Path | None) -> Path:
    path = Path(source).expanduser()
    if not path.is_absolute():
        if root is None:
            raise ToolError("no workspace is open; give the image's full path")
        path = root / path
    return path.resolve()


def image_outside_workspace(tool_input: dict, root: Path | None) -> bool:
    """view_image asks first for a file outside the workspace (a screenshot on the Desktop, say)."""
    source = str(tool_input.get("source", "")).strip()
    if re.match(r"https?://", source, re.I):
        return False
    try:
        path = _image_file(source, root)
    except ToolError:
        return False  # the call fails anyway
    return root is None or (path != root and root not in path.parents)


def view_image(ctx: ToolContext, source: str) -> str:
    """Look at an image: a file (in the workspace, or elsewhere once the user approves) or an http(s) URL."""
    source = source.strip().strip("'\"")
    try:
        if re.match(r"https?://", source, re.I):
            data = images.fetch(source)
        else:
            path = _image_file(source, ctx.root)
            found = images.find_file(path)
            if found is None:
                near = sorted(p.name for p in path.parent.glob("*") if images.is_image_name(p.name))[:10] \
                    if path.parent.is_dir() else []
                raise ToolError(f"{source!r} doesn't exist" + (f". Images in that folder: {', '.join(near)}"
                                                              if near else ""))
            data = images.load_path(found)
        img = images.block(data)
    except images.ImageError as exc:
        raise ToolError(str(exc)) from None
    out = WithImages(f"Image {source} ({img['image']['format']}, {len(data) / 1024:.0f} KB) is attached below.")
    out.images = [img]
    return out


def library_docs(ctx: ToolContext, library: str, question: str) -> str:
    try:
        return webtools.library_docs(library, question, ctx.cfg.context7_api_key)
    except webtools.WebError as exc:
        raise ToolError(str(exc)) from None


def web_fetch(ctx: ToolContext, url: str) -> str:
    try:
        page = webtools.fetch_page(url.strip())
    except webtools.WebError as exc:
        raise ToolError(str(exc)) from None
    if page["kind"] == "image":
        try:
            img = images.block(page["bytes"])
        except images.ImageError as exc:
            raise ToolError(str(exc)) from None
        out = WithImages(f"Image from {page['url']} is attached below.")
        out.images = [img]
        return out
    head = f"# {page['title']}\n" if page["title"] else ""
    return f"{head}Source: {page['url']}\n\n{page['text']}"


def web_search(ctx: ToolContext, query: str) -> str:
    try:
        return webtools.web_search(query, ctx.cfg.brave_api_key)
    except webtools.WebError as exc:
        raise ToolError(str(exc)) from None


def remember(ctx: ToolContext, note: str) -> str:
    ctx.store.add_note(str(ctx.root), note)
    return "Saved to this workspace's notes."


def _model_propose_edit(ctx: ToolContext, path: str, old_text: str, new_text: str, reason: str = "") -> str:
    """The model's propose_edit: a notebook is refused in front of it. edit_notebook proposes through propose_edit
    itself, so the refusal can't be inside it."""
    _not_a_notebook(path, "change it with edit_notebook")
    return propose_edit(ctx, path, old_text, new_text, reason)


def _not_a_notebook(path: str, how: str) -> None:
    """The plain file tools refuse a notebook: its JSON is mostly outputs (base64), and editing it as text breaks it."""
    if notebook.is_notebook(path.strip()):
        raise ToolError(f"{path.strip()} is a notebook: {how} (cells, not JSON)")


# -- proposals ------------------------------------------------------------------------------------


def unified_diff(rel: str, before: str, after: str) -> str:
    """Every proposal's diff is made here: a notebook's by cell (notebook.py), any other file's as text."""
    return notebook.diff(rel, before, after) if notebook.is_notebook(rel) else textfile.unified(rel, before, after)


def proposal_view(proposal, diff: str) -> dict:
    return {"id": proposal.id, "path": proposal.path, "reason": proposal.reason, "status": proposal.status,
            "diff": diff, "advice": proposal.advice or [], "source": proposal.source}


def apply_proposal(root: Path, proposal, added: Sequence[Path] = ()) -> tuple[str | None, str]:
    """Write an approved proposal to disk, re-validating against the current file. Returns (before, after);
    before is None when the proposal created the file."""
    target = (root / proposal.path).resolve()
    if not folders.inside(target, [root, *added]):
        raise ToolError("the change is outside the session's folders")
    if proposal.old_text == "":
        if target.exists():
            raise ToolError(f"{proposal.path} now exists; refusing to overwrite")
        target.parent.mkdir(parents=True, exist_ok=True)
        textfile.write(target, proposal.new_text)
        return None, proposal.new_text
    try:
        content = textfile.read(target)
    except textfile.NotUTF8 as exc:  # it changed to another encoding since the proposal
        raise ToolError(f"{exc}, so the change wasn't applied: it would corrupt the file") from None
    if _whole_file(proposal) and content != proposal.old_text:
        raise ToolError(f"{proposal.path} changed since your preview")
    count, after = textfile.find(content, proposal.old_text, proposal.new_text)
    if count != 1:
        raise ToolError(f"{proposal.path} changed since the proposal (old text found {count} times); ask for a new one")
    textfile.write(target, after)
    return content, after


def _whole_file(proposal) -> bool:
    """The user's replacement (replace.py) is the whole file, before and after: it applies only to the file exactly as
    previewed. Its old text would still be "found once" in a file with a line added before or after it."""
    return getattr(proposal, "source", "agent") == "user"


def can_apply(root: Path, proposal, added: Sequence[Path] = ()) -> bool:
    """Whether a pending proposal still applies cleanly to the file as it is now."""
    target = (root / proposal.path).resolve()
    if not folders.inside(target, [root, *added]):
        return False
    if proposal.old_text == "":
        return not target.exists()
    try:
        content = textfile.read(target, errors="replace")
    except OSError:
        return False
    if _whole_file(proposal):
        return content == proposal.old_text
    return textfile.find(content, proposal.old_text, proposal.new_text)[0] == 1


def retire_stale_proposals(store: Store, sid: str, root: Path | None) -> list[int]:
    """Pending proposals that can no longer apply (their file changed: a newer version was applied, the user
    edited it, ...) become "outdated", so they stop waiting for review. Returns their ids."""
    if root is None:
        return []
    added = folders.added(store.get_session(sid)) if store.has_session(sid) else []
    stale = [p.id for p in store.list_proposals(sid) if p.status == "pending" and not can_apply(root, p, added)]
    for pid in stale:
        store.set_proposal_status(pid, "outdated")
    return stale


def revert_proposal(root: Path, proposal, added: Sequence[Path] = ()) -> None:
    """Undo an applied proposal, but only if the file still holds exactly what the proposal wrote."""
    if proposal.status != "applied" or proposal.after_text is None:
        raise ToolError("only applied changes can be undone")
    target = (root / proposal.path).resolve()
    if not folders.inside(target, [root, *added]):
        raise ToolError("the change is outside the session's folders")
    if not target.exists() or textfile.read(target, errors="replace") != proposal.after_text:
        raise ToolError(f"{proposal.path} has changed since it was applied; undo it by hand or ask codepilot")
    if proposal.before_text is None:
        target.unlink()
    else:
        textfile.write(target, proposal.before_text)


# -- registry -------------------------------------------------------------------------------------


def build_tools(cfg: Config) -> list[Tool]:
    from . import notebook_tools  # (it builds on this module)

    s, i, n = {"type": "string"}, {"type": "integer"}, {"type": "number"}
    tools = [
        Tool("open_workspace", "Switch this session to a directory on this machine (absolute path or ~/...). "
             "Call it when the user names a codebase to work on. The user approves the switch.",
             _obj({"path": s}, ["path"]), open_workspace, needs_approval=True, needs_workspace=False),
        Tool("list_files", "List files in the workspace (respects .gitignore). Use `pattern` (glob) to filter, "
             "e.g. '*.py' or 'tests/*'.",
             _obj({"path": {**s, "description": "Directory relative to the workspace root"}, "pattern": s,
                   "limit": i}), list_files),
        Tool("read_file", "Read a file with line numbers. Reads 500 lines by default; use start_line/end_line "
             "for more.", _obj({"path": s, "start_line": i, "end_line": i}, ["path"]), read_file),
        Tool("read_notebook", "Read a Jupyter notebook (.ipynb) as cells: each cell's number, id, type and source, and "
             "its outputs in short (the first lines of text, an error's last frames, an image's type and size). "
             "`cells` picks some: a number '4', a range '3-5' or an id. outputs='full' gives those cells' outputs "
             "whole, with their images attached so you can look at a chart. To run a whole notebook, use run_command "
             f"with: {cfg.notebook_run_cmd} <path>",
             _obj({"path": s, "cells": {**s, "description": "e.g. '4', '3-5', '7-' or a cell id; empty for all"},
                   "outputs": {"type": "string", "enum": ["summary", "full"]}}, ["path"]),
             notebook_tools.read_notebook),
        Tool("search_code", "Regex search over workspace files (Python `re` syntax). Returns file:line: text.",
             _obj({"pattern": s, "path": s, "glob": {**s, "description": "e.g. '*.py'"}, "max_results": i},
                  ["pattern"]), search_code),
        Tool("git", "Run a read-only git command in the workspace, e.g. 'status', 'diff main...HEAD', "
             "'log --oneline -20', 'show HEAD~1:path', 'blame -L 10,40 file.py'.",
             _obj({"args": s}, ["args"]), git),
        Tool("explore", "Delegate a read-only investigation to a sub-agent on the fast model, e.g. 'find where "
             "retries are configured and list every caller'. It reads files, searches, and inspects traces, then "
             "returns a concise report with file:line citations. Use it for broad searches so the main "
             "conversation stays small; run several in one turn for independent questions.",
             _obj({"task": {**s, "description": "What to find out and what to report back"}}, ["task"]), None),
        Tool("run_tests", "Run the workspace's test suite (CODEPILOT_TEST_CMD, else detected from build files), "
             "optionally with extra arguments such as a test path or '-k name'.",
             _obj({"args": {**s, "description": "Extra arguments appended to the test command"}}),
             run_tests, needs_approval=not cfg.auto_approve_tests, auto_approvable=True, read_only=False),
        Tool("run_checks", "Run the workspace's deterministic analysers: linters, type checkers and security "
             "scanners that are installed (e.g. ruff, mypy, pyright, eslint, tsc, go vet, clippy, bandit, gitleaks, "
             "semgrep). Ground truth: use it before and after changes, and in reviews and bug hunts.",
             _obj({"kind": {"type": "string", "enum": ["all", "lint", "types", "security"]},
                   "paths": {**s, "description": "Optional space-separated paths to limit the run"}}),
             run_checks, needs_approval=True, auto_approvable=True, read_only=False),
        Tool("run_command", "Run a shell command (bash) in the workspace root, e.g. a build, linter, eval or "
             "script. The user sees the exact command and approves each run. Don't use it to edit files; "
             "use propose_edit.",
             _obj({"command": s, "timeout_seconds": i}, ["command"]), run_command, needs_approval=True,
             read_only=False),
        Tool("list_traces", "List trace/log files (newest first) from the trace directories (CODEPILOT_TRACE_DIRS, "
             "or folders named traces/, logs/, results/ ... in the workspace).",
             _obj({"limit": i}), list_traces),
        Tool("trace_outline", "Summarise one JSON/JSONL trace file: record count, trace/session ids, and a "
             "timeline of spans (offset, duration, name, status) with errors flagged. Start here before "
             "reading a trace in full.", _obj({"path": s}, ["path"]), trace_outline),
        Tool("search_traces", "Regex/text search (case-insensitive) across trace and log files. Use it to find a "
             "session/trace id, an error message, a tool name, or a user query.",
             _obj({"query": s, "max_results": i}, ["query"]), search_traces),
        Tool("read_trace", "Read a trace/log file by path (workspace-relative, trace-dir-relative, or absolute "
             "within a trace dir), with line numbers.",
             _obj({"path": s, "start_line": i, "end_line": i}, ["path"]), read_trace),
        Tool("write_scratch", "Write a throwaway file outside the workspace (a repro script, test harness, or "
             "fixture) without touching the user's code. Returns its absolute path; run it with run_command. "
             "Use it to build a fast, deterministic reproduction before fixing a bug.",
             _obj({"name": {**s, "description": "File name, e.g. repro_price_filter.py"}, "content": s},
                  ["name", "content"]), write_scratch, read_only=False),
        Tool("propose_edit", "Propose a change to one file by exact string replacement. `old_text` must appear "
             "exactly once in the current file on disk; to create a new file pass old_text as ''. Nothing is "
             "written until the user approves. Combine nearby changes into one edit.",
             _obj({"path": s, "old_text": s, "new_text": s,
                   "reason": {**s, "description": "One line: why this change"}},
                  ["path", "old_text", "new_text"]), _model_propose_edit, read_only=False),
        Tool("edit_notebook", "Change a Jupyter notebook's cells (never edit its JSON with propose_edit): replace one "
             "cell's source, insert cells after a cell (or at the top with cell ''), or delete a cell. Name cells by "
             "id (as read_notebook shows them), or by number in a notebook without ids. Only the named cells change. "
             "Changing a code cell's source clears its outputs and run number. Like propose_edit, nothing is written "
             "until the user approves; inserting into a path that doesn't exist proposes a new notebook.",
             _obj({"path": s, "action": {"type": "string", "enum": ["replace", "insert", "delete"]},
                   "cell": {**s, "description": "The cell to replace or delete, or to insert after ('' = the top)"},
                   "source": {**s, "description": "replace: the cell's new source"},
                   "cells": {"type": "array", "description": "insert: the new cells, in order",
                             "items": _obj({"cell_type": {"type": "string", "enum": ["code", "markdown", "raw"]},
                                            "source": s}, ["cell_type", "source"])},
                   "reason": {**s, "description": "One line: why this change"}}, ["path", "action"]),
             notebook_tools.edit_notebook, read_only=False),
        Tool("update_plan", "Show the user a checklist for multi-step work and keep it current: send the full "
             "list each time with each item's status (todo, doing, done).",
             _obj({"items": {"type": "array", "items": _obj({"text": s, "status": {
                 "type": "string", "enum": ["todo", "doing", "done"]}}, ["text", "status"])}}, ["items"]),
             update_plan, needs_workspace=False, read_only=False),
        Tool("load_skill", "Load the full instructions of a skill listed in the system prompt before doing that "
             "kind of task.", _obj({"name": s}, ["name"]), load_skill, needs_workspace=False),
        Tool("recall", "Search the full original conversation that compaction summarised away (BM25 keyword "
             "search, exact text back). Use it when you need a detail the Memory summary lacks: the user's exact "
             "words, a value, an error message, a tool result. scope 'workspace' also searches earlier sessions on "
             "this folder.",
             _obj({"query": {**s, "description": "Keywords, e.g. 'rounding half_up invoice total'"},
                   "scope": {"type": "string", "enum": ["session", "workspace"]}, "limit": i}, ["query"]),
             recall, needs_workspace=False),
        Tool("write_spec", "Write a document of the active spec (spec mode): requirements, design or tasks. Writes "
             "the whole file; no approval needed. The user reviews and approves each phase in the Spec tab.",
             _obj({"doc": {"type": "string", "enum": ["requirements", "design", "tasks"]}, "content": s},
                  ["doc", "content"]), write_spec, read_only=False),
        Tool("update_task", "Mark a task of the active spec todo, in_progress or done (implementation phase), by its "
             "number, e.g. '2.1' (a sub-task; its heading, 2, ticks itself when its sub-tasks are done). For done, "
             "name in `tests` the tests that cover the task's acceptance criteria (test "
             "files or ids the test command takes): codepilot runs them, and the task is done only if they pass. A "
             "task with nothing to test (documentation, say) gives the reason in `untested` instead.",
             _obj({"task": s, "status": {"type": "string", "enum": ["todo", "in_progress", "done"]},
                   "tests": {"type": "array", "items": s}, "untested": s}, ["task", "status"]),
             update_task, read_only=False, auto_approvable=True,  # running its tests asks, as run_tests does
             approval_fn=lambda tool_input, _root: task_tests.asks(tool_input, cfg.auto_approve_tests)),
        *([Tool("verify_changes", "Test your pending changes (proposed, not yet applied) before the user reviews "
                "them: they're applied to a temporary copy of the workspace, where the test command and analysers "
                "run. Returns what passed and what newly fails. Call it before you end a turn that leaves changes "
                "pending, and fix what newly fails.", _obj({}), verify_changes, needs_approval=True,
                auto_approvable=True, read_only=False)] if cfg.verify else []),
        Tool("view_image", "Look at an image: a screenshot, diagram or chart, by file path (in the workspace, or "
             "anywhere else such as ~/Desktop, which the user approves) or http/https URL. PNG, JPEG, GIF, WebP or "
             "HEIC; large images are shrunk.", _obj({"source": s}, ["source"]), view_image,
             approval_fn=image_outside_workspace, needs_workspace=False),
        Tool("remember", "Save a durable fact about this workspace for future sessions (how to run things, where "
             "key code lives, recurring pitfalls). One line. Never store secrets.",
             _obj({"note": s}, ["note"]), remember, read_only=False),
    ]
    if cfg.web_tools:
        tools.append(Tool(
            "library_docs", "Current documentation and code examples for a library, framework or SDK (from Context7), "
            "e.g. library='fastapi', question='how to add a dependency with a database session'. Use it "
            "instead of guessing at APIs. Only the library name and question leave the machine: never put secrets "
            "or proprietary code in them.",
            _obj({"library": s, "question": s}, ["library", "question"]), library_docs, needs_workspace=False))
        tools.append(Tool(
            "web_fetch", "Read a web page as text (docs, an issue, a changelog), or an image by URL. The user approves "
            "each site. Don't put secrets or code from the workspace in URLs.",
            _obj({"url": s}, ["url"]), web_fetch, needs_approval=True, needs_workspace=False))
        if cfg.brave_api_key:
            tools.append(Tool(
                "web_search", "Search the web (Brave Search): titles, URLs and snippets. Read a result with web_fetch. "
                "Don't put secrets or proprietary code in queries.",
                _obj({"query": s}, ["query"]), web_search, needs_workspace=False))
    if cfg.github and github.available():
        tools.append(Tool(
            "github", "GitHub via the gh CLI, using the user's existing gh login, for the repo in the workspace (or "
            "any repo with -R owner/name). Read freely: 'pr list', 'pr view 12 --comments', 'pr diff 12', "
            "'pr checks 12', 'issue view 34', 'run list --limit 5', 'run view <id> --log-failed', "
            "'search code \"symbol\" -R org/repo', 'api repos/{owner}/{repo}/pulls/12/comments'. Prefer --json fields "
            "for compact output. Writes (pr create/comment/review, issue create/comment, run rerun, api writes) "
            "need the user's approval; draft the text carefully.",
            _obj({"args": {**s, "description": "Arguments after 'gh', e.g. 'pr view 12 --json title,body,files'"}},
                 ["args"]), github_cli, needs_workspace=False, approval_fn=_gh_writes))
    if cfg.log_groups:
        tools.append(Tool(
            "cloudwatch_logs", "Search CloudWatch Logs (read-only). Allowed groups: " + ", ".join(cfg.log_groups)
            + ". filter_pattern uses CloudWatch filter syntax, e.g. '\"session-123\"' or '{ $.level = \"ERROR\" }'.",
            _obj({"log_group": s, "filter_pattern": s, "hours": n, "limit": i}, ["log_group"]), cloudwatch_logs,
            needs_workspace=False))
    return tools


def _coerce(props: dict, tool_input: dict) -> dict:
    """Smaller models often send numbers as strings; convert to the schema's scalar types."""
    out = dict(tool_input)
    for key, value in tool_input.items():
        kind = props.get(key, {}).get("type")
        if value is None:
            out.pop(key)
        elif kind == "integer" and not isinstance(value, int):
            out[key] = int(float(value))
        elif kind == "number" and not isinstance(value, (int, float)):
            out[key] = float(value)
        elif kind == "string" and not isinstance(value, str):
            out[key] = json.dumps(value) if isinstance(value, (dict, list)) else str(value)
        elif kind in ("array", "object") and isinstance(value, str):
            try:
                out[key] = json.loads(value)
            except json.JSONDecodeError:
                if kind == "object":
                    raise ValueError(f"{key} must be a JSON object") from None
                out[key] = [line.strip() for line in value.splitlines() if line.strip()]
            expected = list if kind == "array" else dict
            if not isinstance(out[key], expected):
                raise ValueError(f"{key} must be a JSON {kind}")
    return out


def execute(tool: Tool, ctx: ToolContext, tool_input: dict) -> tuple[str, bool]:
    """Run a tool; returns (output, is_error)."""
    if tool.needs_workspace and ctx.root is None:
        return ("No workspace is open. Ask the user which directory to work in (or use the path they gave) "
                "and call open_workspace."), True
    missing = [k for k in tool.schema.get("required", []) if k not in tool_input]
    if missing:
        return f"missing required argument(s): {', '.join(missing)}", True
    unknown = set(tool_input) - set(tool.schema["properties"])
    if unknown:
        return f"unknown argument(s): {', '.join(sorted(unknown))}", True
    try:
        tool_input = _coerce(tool.schema["properties"], tool_input)
    except ValueError as exc:
        return f"bad argument: {exc}", True
    try:
        return tool.fn(ctx, **tool_input), False
    except ToolError as exc:
        return str(exc), True
    except (OSError, subprocess.SubprocessError, ValueError, TypeError) as exc:
        return f"{type(exc).__name__}: {exc}", True
