from app.ai.citation_builder import build_citations


def test_builds_citation_per_unique_document_page():
    documents = [
        {"document": "a.pdf", "page": 1, "chunk_id": 0, "rerank_score": 0.9},
        {"document": "a.pdf", "page": 2, "chunk_id": 1, "rerank_score": 0.7},
    ]

    citations = build_citations(documents)

    assert len(citations) == 2
    assert citations[0] == {
        "document": "a.pdf",
        "page": 1,
        "chunk_id": 0,
        "relevance": 0.9,
    }


def test_deduplicates_same_document_and_page():
    documents = [
        {"document": "a.pdf", "page": 1, "chunk_id": 0, "rerank_score": 0.9},
        {"document": "a.pdf", "page": 1, "chunk_id": 5, "rerank_score": 0.5},
    ]

    citations = build_citations(documents)

    assert len(citations) == 1
    # Keeps the first (highest-ranked, since documents arrive pre-sorted).
    assert citations[0]["chunk_id"] == 0


def test_empty_documents_produce_no_citations():
    assert build_citations([]) == []


def test_missing_rerank_score_defaults_to_zero():
    documents = [{"document": "a.pdf", "page": 1, "chunk_id": 0}]

    citations = build_citations(documents)

    assert citations[0]["relevance"] == 0.0


def test_never_invents_a_citation_not_in_input():
    documents = [{"document": "a.pdf", "page": 1, "chunk_id": 0, "rerank_score": 0.9}]

    citations = build_citations(documents)

    assert all(c["document"] == "a.pdf" for c in citations)
    assert len(citations) == len(documents)
