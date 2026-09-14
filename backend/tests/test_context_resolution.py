"""
Context resolution tests -- the stage that turns a possibly
context-dependent question into a standalone one before retrieval.
Hits the real Groq API for the LLM-backed cases, per project rule (no
mocking of the LLM). Every chat-independent -- these tests don't touch
the database.
"""

from app.rag.query_rewriter import QueryRewriter
from app.rag.retriever import Retriever


def test_resolve_empty_question_short_circuits():
    rewriter = QueryRewriter()

    result = rewriter.resolve("", history=[{"role": "user", "content": "hi"}])

    assert result.resolved_question == ""
    assert result.is_follow_up is False


def test_resolve_no_history_is_not_a_follow_up():
    rewriter = QueryRewriter()

    result = rewriter.resolve("What are we taking in Math 301?", history=[])

    assert result.resolved_question == "What are we taking in Math 301?"
    assert result.is_follow_up is False
    assert result.confidence == 1.0


def test_resolve_explicit_follow_up_resolves_reference():
    rewriter = QueryRewriter()

    history = [
        {"role": "user", "content": "Tell me about Math 301."},
        {"role": "assistant", "content": "Math 301 is a calculus and differential equations course."},
    ]

    result = rewriter.resolve("What are the prerequisites?", history=history)

    assert result.is_follow_up is True
    assert "301" in result.resolved_question
    assert 0.0 <= result.confidence <= 1.0


def test_resolve_new_subject_is_not_a_follow_up():
    rewriter = QueryRewriter()

    history = [
        {"role": "user", "content": "Tell me about Math 301."},
        {"role": "assistant", "content": "Math 301 is a calculus and differential equations course."},
    ]

    result = rewriter.resolve("What are the tuition fees for the whole university?", history=history)

    assert result.is_follow_up is False


def test_rewrite_is_a_thin_wrapper_over_resolve():
    rewriter = QueryRewriter()

    history = [
        {"role": "user", "content": "Tell me about Math 301."},
        {"role": "assistant", "content": "Math 301 is a calculus and differential equations course."},
    ]

    assert rewriter.rewrite("What are the prerequisites?", history) == (
        rewriter.resolve("What are the prerequisites?", history).resolved_question
    )


def test_resolve_result_is_cached():
    rewriter = QueryRewriter()

    history = [
        {"role": "user", "content": "Tell me about Math 301."},
        {"role": "assistant", "content": "Math 301 is a calculus and differential equations course."},
    ]

    rewriter.resolve("What are the prerequisites for it?", history)
    hits_before = rewriter._cache.hits

    rewriter.resolve("What are the prerequisites for it?", history)

    assert rewriter._cache.hits > hits_before


def test_retriever_honors_a_precomputed_resolved_query():
    """
    When the caller already resolved context (as the orchestrator does
    before calling retrieve()), Retriever must use that directly instead
    of re-deriving it -- this is what prevents a duplicate LLM call for
    the same (question, history) pair.
    """

    retriever = Retriever(top_k=15)

    results = retriever.retrieve(
        query="what about it",
        history=[],
        resolved_query="What are we taking in Math 301?",
    )

    assert len(results) > 0
    assert any("MATH301" in r["document"] for r in results)
    assert results[0]["retrieval_query"] == "What are we taking in Math 301?"
