"""
Component-level RAG tests against the real embedding model, the real
Chroma knowledge base, and the real reranker. No mocking — per project
rule, the RAG system is never replaced with a mock or fake.
"""

import pytest

from app.rag.retriever import Retriever
from app.rag.reranker import Reranker


@pytest.fixture(scope="module")
def retriever():
    return Retriever(top_k=15)


@pytest.fixture(scope="module")
def reranker():
    return Reranker()


def test_retriever_returns_results_for_known_topic(retriever):
    results = retriever.retrieve(
        query="What are we taking in Math 301?",
        history=[],
    )

    assert len(results) > 0
    assert any("MATH301" in r["document"] for r in results)


def test_retriever_deduplicates_candidates(retriever):
    results = retriever.retrieve(
        query="What are we taking in Math 301?",
        history=[],
    )

    keys = [
        (r["document"], r["page"], r["chunk_id"], r["text"])
        for r in results
    ]

    assert len(keys) == len(set(keys))


def test_retriever_empty_query_returns_empty(retriever):
    assert retriever.retrieve(query="   ", history=[]) == []


def test_reranker_orders_by_relevance(reranker):
    documents = [
        {
            "text": "irrelevant filler about campus parking permits",
            "document": "parking.pdf",
            "distance": 0.9,
        },
        {
            "text": "remarking regulations exam deadline three working days",
            "document": "Remarking regulations (2).pdf",
            "distance": 0.2,
        },
    ]

    ranked = reranker.rerank(
        query="remarking regulations",
        documents=documents,
        top_k=2,
    )

    assert ranked[0]["document"] == "Remarking regulations (2).pdf"
    assert ranked[0]["rerank_score"] >= ranked[1]["rerank_score"]


def test_reranker_respects_top_k(reranker):
    documents = [
        {"text": f"document number {i}", "document": f"{i}.pdf", "distance": 0.5}
        for i in range(10)
    ]

    ranked = reranker.rerank(
        query="document",
        documents=documents,
        top_k=3,
    )

    assert len(ranked) == 3
