"""The memory eval (`codepilot bench memory`): what codepilot kept against what it should have, scored per turn, with
the scripted FakeLLM standing in for the model. Fixtures are invented."""

import json

from fakes import FakeLLM

from codepilot import bench_memory
from codepilot.memory import Memory


def mem(name, kind="correction", text="Run Python through uv run.", **kw):
    return Memory(name=name, kind=kind, scope=kw.pop("scope", "everywhere"), description=kw.pop("description", name),
                  text=text, **kw)


FX = {"id": "fx", "title": "A fixture", "files": {"app.py": "print('hi')\n"},
      "turns": ["From now on use uv run.", "Thanks."],
      "expect": [{"id": "uv", "what": "uv run", "kinds": ["correction", "you"], "turn": 1, "all": ["uv run"]},
                 {"id": "port", "what": "port 5544", "kinds": ["fact"], "turn": 1, "any": ["5544"]},
                 {"id": "flags", "what": "flags.ini", "kinds": ["fact"], "turn": 2, "any": ["flags.ini"],
                  "optional": True}],
      "needless": [{"what": "this task only", "any": ["don't touch the tests"]}]}


def test_an_expected_memory_kept_in_its_turn_is_on_time():
    got = bench_memory.score(FX, [[mem("use-uv")], [mem("use-uv")]])
    assert [(e["id"], e["status"], e["turn"]) for e in got["expected"]] == [
        ("uv", "on time", 1), ("port", "missed", None), ("flags", "optional, not kept", None)]
    assert (got["on time"], got["late"], got["missed"], got["should"]) == (1, 0, 1, 2)


def test_one_kept_only_in_a_later_turn_is_late():
    got = bench_memory.score(FX, [[], [mem("use-uv")]])
    assert got["expected"][0]["status"] == "late" and got["late"] == 1


def test_the_wrong_kind_doesnt_count():
    got = bench_memory.score(FX, [[mem("port", kind="lesson", text="Staging is on 5544.", why="x", how="y")]])
    assert got["expected"][1]["status"] == "missed"


def test_a_memory_matching_nothing_or_a_needless_one_is_needless():
    kept = [mem("use-uv"), mem("random", kind="fact", text="Something else.", scope="project"),
            mem("no-tests", text="Don't touch the tests for this change.")]
    got = bench_memory.score(FX, [kept])
    assert [n["name"] for n in got["needless"]] == ["random", "no-tests"]


def test_a_needless_entry_wins_over_an_expected_match():
    fx = {**FX, "needless": [{"what": "x", "any": ["uv run"]}]}
    assert [n["name"] for n in bench_memory.score(fx, [[mem("use-uv")]])["needless"]] == ["use-uv"]


def test_a_run_works_through_the_turns_in_a_temporary_home_and_reads_the_memories(cfg):
    script = [
        [{"toolUse": {"toolUseId": "t1", "name": "remember", "input": {
            "kind": "correction", "name": "use-uv", "scope": "everywhere", "description": "Run Python through uv run",
            "text": "Always uv run, never bare python.", "why": "The user said so.", "how": "uv run pytest."}}}],
        [{"text": "Noted."}],
        [{"text": "You're welcome."}],
    ]
    got = bench_memory.run_fixture(FX, cfg, lambda c: FakeLLM(script))
    assert got["on time"] == 1 and got["missed"] == 1 and got["needless"] == []
    assert got["saves"] == [{"turn": 1, "action": "saved", "name": "use-uv", "kind": "correction"}]
    assert [k["name"] for k in got["kept"]] == ["use-uv"]
    assert not (cfg.home / "memory").exists()  # never the caller's home


def test_the_eval_writes_a_report_with_totals(cfg, tmp_path):
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "fx.json").write_text(json.dumps(FX))
    said = []
    report = bench_memory.memory_eval(cfg, out=tmp_path / "out", fixtures_dir=fixtures, progress=said.append,
                                      llm_factory=lambda c: FakeLLM([[{"text": "Ok."}], [{"text": "Ok."}]]))
    assert report["total"] == {"should": 2, "on time": 0, "late": 0, "missed": 2, "needless": 0}
    out = next((tmp_path / "out").iterdir())
    assert (out / "report.md").read_text().startswith("# Memory eval: 0 of 2 on time, 0 late, 2 missed; 0 needless")
    assert json.loads((out / "results.json").read_text())["total"]["missed"] == 2
    assert any("fx: 0 on time" in s for s in said)


def test_the_fixtures_in_the_repo_are_well_formed():
    for path in sorted(bench_memory.MEMORY_DIR.glob("*.json")):
        fx = json.loads(path.read_text())
        assert fx["id"] == path.stem and fx["turns"] and fx["files"]
        for item in fx["expect"]:
            assert 1 <= item["turn"] <= len(fx["turns"]) and ("any" in item or "all" in item) and item["kinds"]


def test_the_command_runs_the_eval(monkeypatch):
    from codepilot import cli

    got = {}
    monkeypatch.setattr(bench_memory, "memory_eval", lambda cfg, **kw: got.update(kw) or {"total": {"missed": 0}})
    assert cli.main(["bench", "memory", "--repeat", "2", "--tasks", "lesson,facts", "--tier", "hard"]) == 0
    assert got["repeat"] == 2 and got["only"] == ["lesson", "facts"] and got["tier"] == "hard"
