"""Limits on one agent run (steps, tokens), on the history sent with it, and their error message."""
from __future__ import annotations

from agent_core.errors import error_code, friendly_error_message
from agent_core.loop import AgentCancelled, AgentLoopError, TokenBudgetExceeded
from desktop_runtime import main as runtime
from desktop_runtime.main import MAX_HISTORY_MESSAGES, ChatMessage, trim_history


def msgs(n: int, first: str = "user") -> list[ChatMessage]:
    roles = ["user", "assistant"] if first == "user" else ["assistant", "user"]
    return [ChatMessage(role=roles[i % 2], content=f"m{i}") for i in range(n)]


def test_short_history_is_sent_whole():
    history = msgs(6)
    assert trim_history(history) == history


def test_long_history_keeps_only_the_most_recent_messages():
    history = msgs(60)
    kept = trim_history(history)
    assert len(kept) <= MAX_HISTORY_MESSAGES
    assert kept[-1] == history[-1]
    assert kept[0].role == "user"


def test_trimmed_history_never_starts_with_a_reply_without_its_question():
    history = msgs(MAX_HISTORY_MESSAGES + 5, first="user")
    # make the cut land on an assistant message
    kept = trim_history(history)
    assert kept and kept[0].role == "user"
    assert trim_history([]) == []


def test_running_out_of_steps_or_tokens_gets_a_plain_message_and_a_budget_code():
    for exc in (TokenBudgetExceeded("used 120000 of 100000"), AgentLoopError("Exceeded max_iterations (8)")):
        assert "narrower question" in friendly_error_message(exc)
        assert error_code(exc) == "budget"


def test_a_user_stop_is_not_reported_as_a_budget_problem():
    assert error_code(AgentCancelled("Run was cancelled.")) == "error"
    assert friendly_error_message(AgentCancelled("Run was cancelled.")) == "Run was cancelled."


def test_system_prompt_tells_the_model_not_to_read_files_and_to_batch_parts():
    assert "pd.read_csv" in runtime.BASE_SYSTEM and "one execute_code call" in runtime.BASE_SYSTEM


def test_limits_are_sane():
    assert 4 <= runtime.MAX_AGENT_STEPS <= 15
    assert runtime.MAX_RUN_TOKENS >= 50_000
