"""Learning at the moments that teach (spec workspace-memory, task 4): a sentence in the result of the tool that marks
a moment, at most once a turn; /reflect; compaction's candidates waiting for Keep or Discard. The model is FakeLLM;
memories and folders are made in each test, with invented content."""

import pytest

from fakes import FakeLLM, tool_use

from codepilot import memory, memory_moments, skills
from codepilot.agent import Agent
from codepilot.memory import Memories

S = memory_moments.SENTENCE
F = memory_moments.FIXED  # after something works that had failed
OK = "exit code 0\n3 passed"
BAD = "exit code 1\n1 failed, 2 passed"


def fresh():
    return {}, {}


# -- the rules, pure (3.2) --------------------------------------------------------------------------------------------

def test_a_spec_task_marked_done_is_a_moment():
    turn, sess = fresh()
    assert memory_moments.moment("update_task", {"task": "2", "status": "done"},
                                 "Task 2 (Add a test) is now done: 3 passed.", False, turn, sess) == S


@pytest.mark.parametrize("inp,out,err", [({"task": "2", "status": "in_progress"}, "Task 2 is now in_progress.", False),
                                         ({"task": "2", "status": "done"}, "tests failed: 1 failed", True)])
def test_a_task_not_done_is_no_moment(inp, out, err):
    assert memory_moments.moment("update_task", inp, out, err, *fresh()) is None


def test_tests_passing_after_they_failed_in_the_same_turn():
    turn, sess = fresh()
    assert memory_moments.moment("run_tests", {}, OK, False, turn, sess) is None  # passing with no failure before
    assert memory_moments.moment("run_tests", {}, BAD, False, turn, sess) is None
    assert memory_moments.moment("run_tests", {}, OK, False, turn, sess) == F


def test_a_failure_in_an_earlier_turn_doesnt_count():
    turn, sess = fresh()
    memory_moments.moment("run_tests", {}, BAD, False, turn, sess)
    assert memory_moments.moment("run_tests", {}, OK, False, {}, sess) is None  # a new turn


def test_a_command_that_works_after_the_same_program_failed():
    turn, sess = fresh()
    assert memory_moments.moment("run_command", {"command": "make e2e"}, BAD, False, turn, sess) is None
    assert memory_moments.moment("run_command", {"command": "ls"}, OK, False, turn, sess) is None  # another program
    assert memory_moments.moment("run_command", {"command": "make e2e-setup && make e2e"}, OK, False, turn, sess) == F


def test_verify_passing_after_it_failed_in_the_session():
    turn, sess = fresh()
    failed = "Verified pending change #3: newly failing (4s, on a copy of the workspace; nothing was applied)."
    passed = "Verified pending change #4: pass (3s, on a copy of the workspace; nothing was applied)."
    assert memory_moments.moment("verify_changes", {}, passed, False, turn, sess) is None
    assert memory_moments.moment("verify_changes", {}, failed, False, turn, sess) is None
    assert memory_moments.moment("verify_changes", {}, passed, False, {}, sess) == F  # a later turn: the session's


def test_at_most_once_a_turn():
    turn, sess = fresh()
    done = ("update_task", {"task": "1", "status": "done"}, "Task 1 (x) is now done.", False)
    assert memory_moments.moment(*done, turn, sess) == S
    assert memory_moments.moment(*done, turn, sess) is None
    assert memory_moments.moment(*done, {}, sess) == S  # next turn


@pytest.mark.parametrize("tool", ["read_file", "search_code", "propose_edit", "remember", "list_files"])
def test_no_moment_without_one(tool):
    assert memory_moments.moment(tool, {}, OK, False, *fresh()) is None


# -- through the agent: the sentence ends the tool's result ------------------------------------------------------

def _run(cfg, store, repo, script):
    """A turn whose commands you approve as they come (run_command always asks)."""
    llm = FakeLLM(script)
    agent = Agent(cfg, store, llm=llm)
    sess = store.create_session(str(repo), "main")
    events = list(agent.chat(sess.id, "go"))
    while events[-1]["type"] == "approval_needed":
        events = list(agent.resume(sess.id, approve=True))
    return llm, events


def test_the_sentence_ends_the_result_of_the_tool_that_marked_it(cfg, store, repo):
    fail = "python -c \"import sys; sys.exit(1)\""
    work = "python -c \"print('ok')\""
    llm, _ = _run(cfg, store, repo, [[tool_use("c1", "run_command", command=fail)],
                                     [tool_use("c2", "run_command", command=work)], [{"text": "Done."}]])
    second = llm.calls[2]["messages"][-1]["content"][0]["toolResult"]["content"][-1]["text"]
    first = llm.calls[1]["messages"][-1]["content"][0]["toolResult"]["content"][-1]["text"]
    assert second.startswith(F) and F not in first  # first: at the end of a passing result it was read past


def test_no_sentence_with_memory_off(cfg, store, repo):
    memory.set_settings(cfg.home, mode="off")
    fail = "python -c \"import sys; sys.exit(1)\""
    llm, _ = _run(cfg, store, repo, [[tool_use("c1", "run_command", command=fail)],
                                     [tool_use("c2", "run_command", command="python -c 1")], [{"text": "Done."}]])
    assert F not in str(llm.calls[2]["messages"][-1])


def test_the_system_prompt_is_unchanged_by_a_moment(cfg, store, repo):
    fail = "python -c \"import sys; sys.exit(1)\""
    llm, _ = _run(cfg, store, repo, [[tool_use("c1", "run_command", command=fail)],
                                     [tool_use("c2", "run_command", command="python -c 1")], [{"text": "Done."}]])
    assert llm.calls[0]["system"] == llm.calls[2]["system"] and llm.calls[0]["tools"] == llm.calls[2]["tools"]


# -- /reflect (3.3) ---------------------------------------------------------------------------------------------------

def test_reflect_is_a_skill_only_you_can_invoke(repo, cfg):
    found = skills.slash_command("/reflect", repo, cfg.home)
    assert found and found[0].name == "reflect" and found[0].user_only
    body = found[0].body
    for words in ("at most five", "remember", "update", "Nothing worth keeping"):
        assert words in body


def test_reflect_sends_its_request_with_the_message(cfg, store, repo):
    llm = FakeLLM([[{"text": "Kept two."}]])
    sess = store.create_session(str(repo), "main")
    events = list(Agent(cfg, store, llm=llm).chat(sess.id, "/reflect"))
    sent = " ".join(b.get("text", "") for b in llm.calls[0]["messages"][-1]["content"])
    assert '<skill name="reflect">' in sent and "at most five" in sent
    assert {"type": "skill", "name": "reflect"} in events


# -- compaction's candidates (3.4) ------------------------------------------------------------------------------------

CANDIDATES = """## Goal
Fix the totals.

## Worth remembering
```json
[{"kind": "lesson", "name": "round-half-up", "scope": "project", "description": "Invoice totals round half up",
  "text": "Use Decimal with ROUND_HALF_UP for totals.", "why": "Float sums were a cent off.",
  "how": "Never sum floats for money."},
 {"kind": "you", "name": "likes-diffs", "scope": "everywhere", "description": "Likes to see the diff first",
  "text": "Show the diff before explaining it."},
 {"kind": "fact", "name": "bad-one", "scope": "everywhere", "description": "x", "text": "a fact can't be global"},
 {"kind": "fact", "name": "fourth", "scope": "project", "description": "x", "text": "one too many"}]
```"""


class SummaryLLM(FakeLLM):
    def __init__(self, script, summary):
        super().__init__(script)
        self.summary = summary

    def complete(self, model, system, prompt, max_tokens=4000, on_usage=None):
        self.calls.append({"complete": prompt, "system": system})
        return self.summary


def _compact(cfg, store, repo, summary):
    llm = SummaryLLM([[{"text": "one"}], [{"text": "two"}]], summary)
    agent = Agent(cfg, store, llm=llm)
    sess = store.create_session(str(repo), "main")
    list(agent.chat(sess.id, "first"))
    list(agent.chat(sess.id, "second"))
    events = list(agent.compact(sess.id))
    return sess.id, events, llm


def test_the_summary_asks_for_at_most_three_memories():
    section = memory_moments.SUMMARY_SECTION
    assert "## Worth remembering" in section and "at most three" in section
    from codepilot import prompts
    assert memory_moments.SUMMARY_SECTION in prompts.SUMMARIZE


def test_compaction_candidates_wait_for_keep_or_discard_and_leave_the_summary(cfg, store, repo):
    sid, events, _ = _compact(cfg, store, repo, CANDIDATES)
    assert store.get_session(sid).summary.startswith("## Goal\nFix the totals.")
    assert "Worth remembering" not in store.get_session(sid).summary
    waiting = Memories(cfg.home, repo).pending()
    assert [p["memory"]["name"] for p in waiting] == ["round-half-up", "likes-diffs"]  # the bad one dropped; at most 3
    assert Memories(cfg.home, repo).list() == []  # nothing kept until you say so
    shown = [e for e in events if e["type"] == "memory"]
    assert [(e["action"], e["memory"]["name"]) for e in shown] == [("pending", "round-half-up"),
                                                                     ("pending", "likes-diffs")]


def test_candidates_wait_even_with_memory_on(cfg, store, repo):
    assert memory.settings(cfg.home)["mode"] == "on"
    _compact(cfg, store, repo, CANDIDATES)
    assert len(Memories(cfg.home, repo).pending()) == 2


def test_no_candidates_with_memory_off_or_none_given(cfg, store, repo):
    memory.set_settings(cfg.home, mode="off")
    _compact(cfg, store, repo, CANDIDATES)
    assert Memories(cfg.home, repo).pending() == []
    memory.set_settings(cfg.home, mode="on")
    sid, _, _ = _compact(cfg, store, repo, "## Goal\nx\n\n## Worth remembering\nNothing worth keeping.")
    assert Memories(cfg.home, repo).pending() == [] and "Worth remembering" not in store.get_session(sid).summary


def test_a_broken_candidate_list_is_dropped_never_kept_in_the_summary(cfg, store, repo):
    sid, _, _ = _compact(cfg, store, repo, "## Goal\nx\n\n## Worth remembering\n```json\n[{not json\n```")
    assert Memories(cfg.home, repo).pending() == [] and "Worth remembering" not in store.get_session(sid).summary


def test_a_secret_in_a_candidate_is_dropped(cfg, store, repo):
    secret = CANDIDATES.replace("Show the diff before explaining it.", "Mail ann@example.com the diff.")
    _compact(cfg, store, repo, secret)
    assert [p["memory"]["name"] for p in Memories(cfg.home, repo).pending()] == ["round-half-up"]


def test_handoff_gets_them_through_the_same_summary(cfg, store, repo):
    llm = SummaryLLM([[{"text": "one"}]], CANDIDATES)
    agent = Agent(cfg, store, llm=llm)
    sess = store.create_session(str(repo), "main")
    list(agent.chat(sess.id, "first"))
    new = agent.handoff(sess.id)
    assert [p["memory"]["name"] for p in Memories(cfg.home, repo).pending()] == ["round-half-up", "likes-diffs"]
    assert "Worth remembering" not in store.get_session(new).summary


# -- seen in the real session (task 4's manual check): a summary suggested a memory that was already kept -------------

def test_a_candidate_already_kept_is_dropped_and_the_summary_is_told_what_is_kept(cfg, store, repo):
    from codepilot.memory import Memory
    Memories(cfg.home, repo).save(Memory(name="likes-diffs", kind="you", scope="everywhere",
                                         description="Likes the diff first", text="Diff first."))
    sid, _, llm = _compact(cfg, store, repo, CANDIDATES)
    assert [p["memory"]["name"] for p in Memories(cfg.home, repo).pending()] == ["round-half-up"]
    asked = next(c["complete"] for c in llm.calls if "complete" in c)
    assert "Memories already kept (don't suggest these again): likes-diffs" in asked


def test_without_memories_the_summary_is_told_none(cfg, store, repo):
    _, _, llm = _compact(cfg, store, repo, "## Goal\nx")
    asked = next(c["complete"] for c in llm.calls if "complete" in c)
    assert "Memories already kept" not in asked
