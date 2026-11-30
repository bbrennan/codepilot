"""codepilot saving what it should (fix/memory-saving): a nudge in the turn context when your message reads like a
lasting correction, a concrete moment sentence after something works that had failed, and rule 3.6 loosened for a
fact you stated or one that took more than one try to find. The model is the scripted FakeLLM."""

import pytest
from fakes import FakeLLM

from codepilot import memory, memory_moments, memory_tools, prompts
from codepilot.agent import Agent


@pytest.mark.parametrize("text", [
    "Always run the tests with uv run.",
    "never use git stash here",
    "Don't explain each step before you do it.",
    "Stop adding type hints to test functions.",
    "From now on, write commit messages in the imperative.",
    "In this repo we use worktrees, not branches checked out in place.",
    "Please do not reformat files you didn't change.",
    "Going forward, put new endpoints in their own module.",
])
def test_a_message_that_reads_like_a_lasting_correction_gets_the_nudge(text):
    assert memory_moments.correction(text) == memory_moments.NUDGE


@pytest.mark.parametrize("text", [
    "What does calc/totals.py do?",
    "Fix the failing test in tests/test_prices.py.",
    "Rename t to running_total.",
    "Can you run the tests?",
    "",
    "Why does `always_on` default to False?",  # a word in code, not an instruction
    "The function never returns None, right?",  # a question about the code
])
def test_an_ordinary_message_gets_none(text):
    assert memory_moments.correction(text) is None


def test_the_nudge_says_what_to_save_and_what_not():
    for words in ("remember", "correction", "this task only"):
        assert words in memory_moments.NUDGE


def _turn(cfg, store, repo, text, llm):
    sess = store.create_session(str(repo), "main")
    list(Agent(cfg, store, llm=llm).chat(sess.id, text))
    return " ".join(b.get("text", "") for b in llm.calls[0]["messages"][-1]["content"])


def test_the_nudge_goes_in_the_turn_context_once(cfg, store, repo):
    sent = _turn(cfg, store, repo, "From now on, always use uv run.", FakeLLM([[{"text": "Ok."}]]))
    assert sent.count(memory_moments.NUDGE) == 1
    assert sent.index(memory_moments.NUDGE) > sent.index("<turn_context>")


def test_no_nudge_for_an_ordinary_message(cfg, store, repo):
    sent = _turn(cfg, store, repo, "What does agent/core.py do?", FakeLLM([[{"text": "It adds."}]]))
    assert memory_moments.NUDGE not in sent


def test_no_nudge_with_memory_off(cfg, store, repo):
    memory.set_settings(cfg.home, mode="off")
    sent = _turn(cfg, store, repo, "Always use uv run.", FakeLLM([[{"text": "Ok."}]]))
    assert memory_moments.NUDGE not in sent


def test_the_nudge_never_changes_the_system_prompt_or_the_tools(cfg, store, repo):
    sess = store.create_session(str(repo), "main")
    llm = FakeLLM([[{"text": "Hi."}], [{"text": "Ok."}], [{"text": "Sure."}]])
    agent = Agent(cfg, store, llm=llm)
    for text in ("hello", "Never use git stash in this repo.", "thanks"):
        list(agent.chat(sess.id, text))
    assert all(c["system"] == llm.calls[0]["system"] and c["tools"] == llm.calls[0]["tools"] for c in llm.calls)
    assert memory_moments.NUDGE not in str(llm.calls[1]["system"])


def test_the_moment_sentence_after_a_fix_names_what_a_later_session_would_trip_over():
    turn, session = {}, {}
    memory_moments.moment("run_tests", {}, "1 failed", True, turn, session)
    said = memory_moments.moment("run_tests", {}, "2 passed", False, turn, session)
    assert said == memory_moments.FIXED
    for words in ("failed", "cause", "remember", "lesson", "this project", "general knowledge"):
        assert words in said


def test_a_spec_task_done_keeps_the_general_sentence():
    said = memory_moments.moment("update_task", {"status": "done"}, "Task 1 is now done.", False, {}, {})
    assert said == memory_moments.SENTENCE


def test_rule_3_6_lets_a_fact_the_user_stated_or_one_hard_to_find_be_saved():
    for text in (prompts.STATIC, memory_tools.tool_entries(None)[0].description):
        assert "unless the user stated it or it took more than one try to find" in text


@pytest.mark.parametrize("text", [
    "For context, our staging database is staging-db.internal on port 5544.",
    "FYI the CI runs on Python 3.11.",
    "Heads up: the e2e tests need `make e2e-setup` once on a new machine.",
    "Note that deploys go through the release branch.",
    "Just so you know, the tickets are in the team's tracker.",
])
def test_a_message_that_states_a_fact_gets_the_fact_nudge(text):
    assert memory_moments.correction(text) == memory_moments.FACT_NUDGE


def test_a_correction_and_a_fact_in_one_message_get_one_nudge():
    assert memory_moments.correction("FYI the port is 5544. Never hard-code it.") == memory_moments.NUDGE


def test_the_fact_nudge_says_what_to_save_and_what_not():
    for words in ("remember", "fact", "later session", "this task only"):
        assert words in memory_moments.FACT_NUDGE
