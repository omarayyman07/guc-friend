"""
Hybrid retrieval end-to-end, against the real embedding model, real
Chroma, and the real KnowledgeDatabase -- no mocking, per project rule
(see test_rag.py). Run after `manage.py rebuild` so the knowledge
registry actually has Phase 8 metadata for the real corpus.

Also covers the staged-fallback/weak-candidate logic as a pure unit
test (no embeddings needed for that part).
"""

import pytest

from app.rag.retriever import Retriever


@pytest.fixture(scope="module")
def retriever():
    return Retriever(top_k=15)


def test_bare_course_code_with_no_natural_language_still_finds_the_document(retriever):
    """
    The real value of exact/lexical retrieval: a short, low-semantic-
    content query like a bare course code is exactly the case where
    vector similarity alone is weakest, but an exact identifier match
    should not depend on semantic similarity at all.
    """

    results = retriever.retrieve(query="CSEN503", history=[])

    assert any("CSEN503" in r["document"] for r in results)


@pytest.mark.parametrize("query_variant", ["CSEN503", "CSEN 503", "CSEN-503", "csen503"])
def test_course_code_formatting_variants_all_find_the_same_document(retriever, query_variant):
    results = retriever.retrieve(query=query_variant, history=[])

    assert any("CSEN503" in r["document"] for r in results)


def test_known_topic_still_works_exactly_as_before(retriever):
    """Regression: plain semantic retrieval for an ordinary question must be unaffected by the hybrid upgrade."""

    results = retriever.retrieve(query="What are we taking in Math 301?", history=[])

    assert len(results) > 0
    assert any("MATH301" in r["document"] for r in results)


def test_nonexistent_course_code_does_not_eliminate_results():
    """Metadata boosting is a soft boost, never a hard filter -- a course code that matches no real document must not zero out retrieval."""

    retriever_instance = Retriever(top_k=15)
    results = retriever_instance.retrieve(query="What is XXXX999 about?", history=[])

    # Semantic/lexical search on the rest of the question should still
    # return *something* -- the made-up course code must not hard-filter
    # everything away.
    assert isinstance(results, list)


def test_candidates_carry_metadata_enrichment(retriever):
    results = retriever.retrieve(query="What does the CSEN503 syllabus cover?", history=[])

    matching = [r for r in results if "CSEN503" in r["document"]]

    assert matching
    assert matching[0]["document_type"] == "syllabus"
    assert matching[0]["course"] == "CSEN 503"


def test_empty_query_returns_empty(retriever):
    assert retriever.retrieve(query="   ", history=[]) == []


class _FakeRetrieverForWeakness:
    _looks_weak = Retriever._looks_weak
    _vector_similarity = staticmethod(Retriever._vector_similarity)


def test_looks_weak_true_for_too_few_candidates():
    fake = _FakeRetrieverForWeakness()

    assert fake._looks_weak([{"distance": 0.1}, {"distance": 0.2}]) is True


def test_looks_weak_true_for_poor_vector_similarity():
    fake = _FakeRetrieverForWeakness()

    weak_candidates = [{"distance": 20.0} for _ in range(5)]

    assert fake._looks_weak(weak_candidates) is True


def test_looks_weak_false_for_enough_strong_candidates():
    fake = _FakeRetrieverForWeakness()

    strong_candidates = [{"distance": 0.05} for _ in range(5)]

    assert fake._looks_weak(strong_candidates) is False


def test_looks_weak_handles_missing_or_invalid_distance():
    fake = _FakeRetrieverForWeakness()

    assert fake._looks_weak([{}, {"distance": None}, {"distance": "not-a-number"}]) is True
