"""Memory eval (`codepilot bench memory`): does codepilot keep what it should, when it should, and nothing else?

Each fixture in bench/memory/<id>.json is a small project (`files`) and the user's messages (`turns`), with the
memories it plants (`expect`: what, the kinds that count, the turn by which it should be kept, and words that find
it) and the ones it should not keep (`needless`: an instruction for this task only, say). The real model works
through the turns in a temporary home and folder, with edits applied and only safe commands approved, as
`bench run` does. After each turn the eval reads the memory files and scores:

  on time   an expected memory kept by the end of its turn
  late      kept, but only in a later turn
  missed    never kept (an `optional` one isn't counted as missed)
  needless  a memory kept that matches nothing expected, or matches a `needless` entry
"""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from . import bench
from .agent import Agent, make_llm
from .config import Config
from .memory import Memories, Memory
from .store import Store

MEMORY_DIR = bench.TASKS_DIR.parent / "memory"


def _words(mem: Memory) -> str:
    return " ".join(" ".join((mem.name.replace("-", " "), mem.description, mem.text, mem.why, mem.how)).lower().split())


def matches(item: dict, mem: Memory) -> bool:
    if item.get("kinds") and mem.kind not in item["kinds"]:
        return False
    text = _words(mem)
    if "all" in item:
        return all(w.lower() in text for w in item["all"])
    return any(w.lower() in text for w in item.get("any", []))


def score(fx: dict, kept_by_turn: list[list[Memory]]) -> dict:
    """What was kept against what should have been, from the memories there after each turn (1-based turns)."""
    final = kept_by_turn[-1] if kept_by_turn else []
    rows = []
    for item in fx["expect"]:
        first = next((t + 1 for t, kept in enumerate(kept_by_turn) if any(matches(item, m) for m in kept)), None)
        status = "missed" if first is None else "on time" if first <= item["turn"] else "late"
        if status == "missed" and item.get("optional"):
            status = "optional, not kept"
        rows.append({"id": item["id"], "what": item["what"], "status": status, "turn": first})
    needless = []
    for m in final:
        if any(matches({k: v for k, v in n.items() if k != "kinds"}, m) for n in fx.get("needless", [])) or \
                not any(matches(item, m) for item in fx["expect"]):
            needless.append({"name": m.name, "kind": m.kind, "scope": m.scope, "description": m.description})
    count = {s: sum(r["status"] == s for r in rows) for s in ("on time", "late", "missed")}
    return {"expected": rows, "needless": needless, **count,
            "should": sum(not i.get("optional") for i in fx["expect"])}


def _setup(fx: dict, work: Path) -> Path:
    repo = work / fx["id"]
    for rel, text in fx["files"].items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "baseline"]):
        bench._git(repo, *args)
    return repo


def _turn(agent: Agent, sid: str, text: str, timeout: float) -> list[dict]:
    events, started = [], time.monotonic()
    gen = agent.chat(sid, text)
    while gen is not None:
        nxt = None
        for ev in gen:
            events.append(ev)
            if time.monotonic() - started > timeout:
                agent.cancel(sid)
            if ev["type"] == "approval_needed":
                nxt = agent.resume(sid, bench.approve(ev["tools"]))
                break
        gen = nxt
    return events


def run_fixture(fx: dict, cfg: Config, llm_factory: Callable[[Config], Any], tier: str = "main",
                timeout: float = 300) -> dict:
    with tempfile.TemporaryDirectory(prefix="cpmemory-") as tmp:
        work = Path(tmp)
        repo = _setup(fx, work)
        c = replace(cfg, home=work / "home", auto_apply_edits=True, auto_approve_tests=True, github=False,
                    trace_dirs=[], log_groups=[], default_repo=None, test_cmd=fx.get("test_cmd", "python3 -m pytest -q"))
        store = Store(c.home)
        agent = Agent(c, store, llm=llm_factory(c))
        sess = store.create_session(str(repo), tier)
        kept_by_turn, saves, started = [], [], time.monotonic()
        for n, text in enumerate(fx["turns"], 1):
            events = _turn(agent, sess.id, text, timeout)
            saves += [{"turn": n, "action": e["action"], "name": e["memory"]["name"], "kind": e["memory"]["kind"]}
                      for e in events if e.get("type") == "memory" and e.get("action") != "read"]
            kept_by_turn.append([m for m in Memories(c.home, repo).list() if not m.error])
        final = [{k: getattr(m, k) for k in ("name", "kind", "scope", "description", "text", "why", "how")}
                 for m in kept_by_turn[-1]] if kept_by_turn else []
        usage = store.usage(sess.id)["by_model"]
        return {"fixture": fx["id"], "title": fx["title"], **score(fx, kept_by_turn), "saves": saves, "kept": final,
                "seconds": round(time.monotonic() - started, 1), "model_calls": sum(u["calls"] for u in usage)}


def memory_eval(cfg: Config, repeat: int = 1, only: list[str] | None = None, tier: str = "main",
                out: Path | None = None, llm_factory: Callable[[Config], Any] = make_llm,
                progress: Callable[[str], None] = print, fixtures_dir: Path = MEMORY_DIR) -> dict:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = (out or Path("bench/results")) / f"memory-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    progress(f"memory eval: {cfg.provider}, tier {tier}, {repeat} run(s) per fixture -> {out_dir}")
    runs = []
    for path in sorted(fixtures_dir.glob("*.json")):
        fx = json.loads(path.read_text())
        if only and fx["id"] not in only:
            continue
        for r in range(repeat):
            run = {**run_fixture(fx, cfg, llm_factory, tier), "run": r}
            runs.append(run)
            progress(f"  {fx['id']}{f' #{r}' if repeat > 1 else ''}: {run['on time']} on time, {run['late']} late, "
                     f"{run['missed']} missed of {run['should']}; {len(run['needless'])} needless")
    total = {k: sum(r[k] for r in runs) for k in ("should", "on time", "late", "missed")}
    total["needless"] = sum(len(r["needless"]) for r in runs)
    report = {"provider": cfg.provider, "tier": tier, "runs": runs, "total": total}
    (out_dir / "results.json").write_text(json.dumps(report, indent=2))
    lines = [f"# Memory eval: {total['on time']} of {total['should']} on time, {total['late']} late, "
             f"{total['missed']} missed; {total['needless']} needless", "", f"Provider `{cfg.provider}`, tier {tier}.",
             "", "| Fixture | On time | Late | Missed | Needless |", "|---|---|---|---|---|"]
    lines += [f"| {r['fixture']}{' #' + str(r['run']) if repeat > 1 else ''} | {r['on time']} | {r['late']} | "
              f"{r['missed']} | {len(r['needless'])} |" for r in runs]
    for r in runs:
        lines += ["", f"## {r['title']}{' #' + str(r['run']) if repeat > 1 else ''}", ""]
        lines += [f"- {e['status']}: {e['what']}" + (f" (turn {e['turn']})" if e["turn"] else "") for e in r["expected"]]
        lines += [f"- needless: {n['name']} ({n['kind']}, {n['scope']}): {n['description']}" for n in r["needless"]]
        lines += [f"- kept: {k['name']} ({k['kind']}, {k['scope']}): {k['description']}" for k in r["kept"]]
    (out_dir / "report.md").write_text("\n".join(lines) + "\n")
    progress(f"memory eval: {lines[0][2:]}. Report: {out_dir / 'report.md'}")
    return report

