"""
MemoryRetriever tests against the real local embedding model (fastembed,
free/local -- no Groq call). Verifies genuine semantic matching (not
just keyword overlap), bounded context, and the relevance floor.
"""

import pytest

from app.ingestion.embeddings import EmbeddingModel
from app.memory.database import MemoryDatabase
from app.memory.retriever import MemoryRetriever


@pytest.fixture(scope="module")
def embedding_model():
    return EmbeddingModel()


@pytest.fixture
def db(tmp_path):
    return MemoryDatabase(db_path=tmp_path / "test_memory.db")


@pytest.fixture
def retriever(db, embedding_model):
    return MemoryRetriever(db, embedding_model)


def _store(db, embedding_model, user_id, memory, importance="HIGH", confidence=0.9):
    db.create_memory(
        user_id=user_id,
        category="semantic",
        memory=memory,
        embedding=embedding_model.embed_query(memory),
        importance=importance,
        confidence=confidence,
    )


def test_semantic_match_without_keyword_overlap(db, embedding_model, retriever):
    """
    The exact case the memory system exists for: "Computer Engineering
    major" and "electives" share no words at all, so this only works
    via real semantic similarity, not lexical matching.
    """

    _store(db, embedding_model, "user-a", "User is a Computer Engineering major.")

    context = retriever.retrieve("user-a", "What electives should I look at?", min_relevance=0.2)

    assert len(context.memories) == 1
    assert "Computer Engineering" in context.memories[0].memory


def test_irrelevant_memory_is_not_retrieved(db, embedding_model, retriever):
    _store(db, embedding_model, "user-a", "User's favorite color is blue.")

    context = retriever.retrieve("user-a", "What is the minimum attendance requirement?", min_relevance=0.5)

    assert context.memories == []


def test_no_memories_returns_empty_context(retriever):
    context = retriever.retrieve("user-with-no-memories", "Any question", min_relevance=0.0)

    assert context.memories == []
    assert context.context_text == ""


def test_retrieval_is_bounded_by_max_results(db, embedding_model, retriever, monkeypatch):
    import app.memory.retriever as retriever_module

    monkeypatch.setattr(retriever_module, "MEMORY_MAX_RESULTS", 2)

    for i in range(5):
        _store(db, embedding_model, "user-a", f"User's course number {i} is MATH 30{i}.")

    context = retriever.retrieve("user-a", "What courses is the user taking?", min_relevance=0.0)

    assert len(context.memories) == 2


def test_retrieval_respects_character_budget(db, embedding_model, retriever, monkeypatch):
    import app.memory.retriever as retriever_module

    monkeypatch.setattr(retriever_module, "MEMORY_MAX_CONTEXT_TOKENS", 40)

    for i in range(5):
        _store(db, embedding_model, "user-a", f"User's course number {i} is a long course name MATH 30{i}.")

    context = retriever.retrieve("user-a", "What courses is the user taking?", min_relevance=0.0)

    assert len(context.context_text) <= 40 + 100  # one line's worth of slack, never unbounded
    assert len(context.memories) >= 1


def test_low_confidence_memory_is_excluded_from_retrieval_even_with_high_similarity(db, embedding_model, retriever):
    """
    Section 9/19: confidence must gate retrieval, not just storage -- a
    memory below the confidence floor must never be surfaced, even when
    it's the most semantically similar thing in the whole table.
    """

    _store(db, embedding_model, "user-a", "User is a Computer Engineering major.", confidence=0.2)

    context = retriever.retrieve("user-a", "What electives should I look at?", min_relevance=0.0, min_confidence=0.5)

    assert context.memories == []


def test_retrieved_memories_get_last_used_touched(db, embedding_model, retriever):
    _store(db, embedding_model, "user-a", "User is a Computer Engineering major.")

    context = retriever.retrieve("user-a", "What electives should I look at?", min_relevance=0.2)
    assert len(context.memories) == 1

    stored = db.list_memories("user-a")[0]
    assert stored["last_used_at"] is not None
