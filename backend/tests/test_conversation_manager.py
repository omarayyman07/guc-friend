import pytest

from app.ai.conversation_manager import ConversationManager
from app.config import SUMMARIZE_AFTER_MESSAGES, RECENT_MESSAGES_KEPT_VERBATIM
from app.llm.provider import LLMProvider


@pytest.fixture(scope="module")
def manager():
    provider = LLMProvider()
    return ConversationManager(provider.client)


def _short_history(n):
    return [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"message {i}"}
        for i in range(n)
    ]


def test_short_conversation_is_not_summarized(manager):
    history = _short_history(SUMMARIZE_AFTER_MESSAGES)  # exactly at threshold, not over

    recent, summary = manager.prepare("chat-1", history)

    assert summary is None
    assert recent == history


def test_long_conversation_gets_summarized(manager):
    history = [
        {"role": "user", "content": "What is Math 301?"},
        {"role": "assistant", "content": "Math 301 is a calculus and differential equations course."},
        {"role": "user", "content": "What are the prerequisites?"},
        {"role": "assistant", "content": "The prerequisites are Math 101 and Math 201."},
        {"role": "user", "content": "How many credits is it?"},
        {"role": "assistant", "content": "It is worth 5 credits."},
        {"role": "user", "content": "What about the grading breakdown?"},
        {"role": "assistant", "content": "35% midterm, 45% final, 10% quizzes, 10% assignments."},
        {"role": "user", "content": "How many tutorials can I miss?"},
        {"role": "assistant", "content": "You may miss up to two tutorials."},
        {"role": "user", "content": "What's the final exam format?"},
        {"role": "assistant", "content": "The final exam is written, covering all lectures."},
        {"role": "user", "content": "Is attendance mandatory?"},
        {"role": "assistant", "content": "Yes, attendance is mandatory for tutorials."},
    ]

    recent, summary = manager.prepare("chat-2", history)

    assert summary is not None
    assert len(summary) > 0
    assert len(recent) == RECENT_MESSAGES_KEPT_VERBATIM
    assert recent == history[-RECENT_MESSAGES_KEPT_VERBATIM:]


def test_summary_is_cached_for_identical_older_content(manager):
    history = [
        {"role": "user", "content": f"filler question {i}"} if i % 2 == 0
        else {"role": "assistant", "content": f"filler answer {i}"}
        for i in range(14)
    ]

    _, summary_1 = manager.prepare("chat-3", history)
    hits_before = manager._cache.hits

    _, summary_2 = manager.prepare("chat-3", history)

    assert summary_1 == summary_2
    assert manager._cache.hits > hits_before
