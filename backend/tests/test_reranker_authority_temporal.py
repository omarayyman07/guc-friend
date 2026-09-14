"""
The Phase 8 additive scoring terms (authority, temporal, diversity cap)
-- pure, no network. Existing test_rag.py::test_reranker_orders_by_relevance
and test_reranker_respects_top_k already cover that documents without
any of these new fields behave exactly as before; these tests cover the
new terms specifically.
"""

import pytest

from app.rag.reranker import Reranker


def _doc(document, text="matching content", distance=0.3, **extra):
    return {"document": document, "page": 1, "chunk_id": 0, "text": text, "distance": distance, **extra}


def test_higher_authority_document_wins_a_near_tie():
    reranker = Reranker()

    documents = [
        _doc("low.pdf", "attendance policy details", document_type="assignment"),
        _doc("high.pdf", "attendance policy details", document_type="regulation"),
    ]

    ranked = reranker.rerank(query="attendance policy", documents=documents, top_k=2)

    assert ranked[0]["document"] == "high.pdf"


def test_superseded_document_is_penalized_for_a_present_tense_query():
    reranker = Reranker()

    documents = [
        _doc("old.pdf", "attendance policy details", superseded=True),
        _doc("new.pdf", "attendance policy details", superseded=False),
    ]

    ranked = reranker.rerank(query="what is the current attendance policy?", documents=documents, top_k=2)

    assert ranked[0]["document"] == "new.pdf"
    assert ranked[0]["rerank_score"] > ranked[1]["rerank_score"]


def test_superseded_document_is_not_penalized_for_an_explicitly_historical_query():
    reranker = Reranker()

    documents = [
        _doc("old.pdf", "attendance policy details", superseded=True),
        _doc("new.pdf", "attendance policy details", superseded=False),
    ]

    ranked = reranker.rerank(query="what was the attendance policy in 2023?", documents=documents, top_k=2)

    # Same base score, no temporal penalty for either -- must remain tied, not favor "new" arbitrarily.
    assert ranked[0]["rerank_score"] == ranked[1]["rerank_score"]


def test_unspecified_authority_and_non_superseded_matches_original_formula():
    """A document with no Phase 8 metadata at all must score identically to the pre-Phase-8 formula (small, uniform authority bonus only)."""

    reranker = Reranker()

    documents = [_doc("plain.pdf", "some matching content")]

    ranked = reranker.rerank(query="some matching content", documents=documents, top_k=1)

    base_score = (
        0.45 * ranked[0]["vector_score"]
        + 0.35 * ranked[0]["keyword_score"]
        + 0.15 * ranked[0]["phrase_score"]
        + 0.05 * ranked[0]["document_score"]
    )

    assert ranked[0]["rerank_score"] == pytest.approx(
        base_score + ranked[0]["authority_bonus"] + ranked[0]["metadata_match_bonus"]
    )


def test_diversity_cap_limits_chunks_from_one_document():
    reranker = Reranker()

    documents = [_doc("dominant.pdf", f"matching content {i}", distance=0.1) for i in range(5)]
    documents += [_doc("other.pdf", "matching content elsewhere", distance=0.15)]

    ranked = reranker.rerank(query="matching content", documents=documents, top_k=4)

    dominant_count = sum(1 for document in ranked if document["document"] == "dominant.pdf")

    assert dominant_count < 4
    assert any(document["document"] == "other.pdf" for document in ranked)


def test_metadata_course_match_beats_incidental_keyword_repetition():
    """
    The real Phase 8 bug found via evaluation: a course's own document
    (course code only in metadata, never repeated in its body text) must
    still outrank an unrelated document that happens to mention the
    course code many times in an unrelated table.
    """

    reranker = Reranker()

    documents = [
        _doc("unrelated_schedule.pdf", "MATH301 CSEN202 CSEN202 CSEN202 exam schedule table", distance=0.5),
        _doc("csen202_assignment.pdf", "Introduction to Computer Programming practice assignment 8",
             distance=0.5, course="CSEN 202"),
    ]

    ranked = reranker.rerank(query="CSEN202", documents=documents, top_k=2)

    assert ranked[0]["document"] == "csen202_assignment.pdf"


def test_metadata_match_bonus_is_zero_without_a_query_course_code():
    reranker = Reranker()

    documents = [_doc("plain.pdf", "some content", course="CSEN 202")]

    ranked = reranker.rerank(query="tell me something", documents=documents, top_k=1)

    assert ranked[0]["metadata_match_bonus"] == 0.0


def test_diversity_cap_never_shrinks_result_when_not_enough_other_documents():
    reranker = Reranker()

    documents = [_doc("only.pdf", f"matching content {i}", distance=0.1) for i in range(5)]

    ranked = reranker.rerank(query="matching content", documents=documents, top_k=4)

    assert len(ranked) == 4
