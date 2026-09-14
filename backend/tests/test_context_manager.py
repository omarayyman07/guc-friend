from app.ai.context_manager import build_context, MIN_EVIDENCE_SCORE


def _doc(document, page, text, score=0.5, chunk_id=0):
    return {
        "document": document,
        "page": page,
        "chunk_id": chunk_id,
        "text": text,
        "rerank_score": score,
    }


def test_builds_structured_context_text():
    documents = [_doc("a.pdf", 1, "Deadline is September 10.", score=0.9)]

    result = build_context(documents)

    assert "document: a.pdf" in result["context_text"]
    assert "page: 1" in result["context_text"]
    assert "Deadline is September 10." in result["context_text"]
    assert result["evidence"] == documents


def test_drops_near_zero_score_noise():
    documents = [
        _doc("a.pdf", 1, "Relevant content here about the topic.", score=0.9),
        _doc("b.pdf", 1, "Irrelevant noise chunk.", score=0.01),
    ]

    result = build_context(documents)

    assert len(result["evidence"]) == 1
    assert result["evidence"][0]["document"] == "a.pdf"


def test_never_returns_zero_evidence_purely_from_thresholding():
    documents = [_doc("a.pdf", 1, "Only chunk, low score.", score=0.001)]

    result = build_context(documents)

    assert len(result["evidence"]) == 1


def test_detects_conflicting_numbers_on_overlapping_topic():
    documents = [
        _doc(
            "a.pdf",
            1,
            "The remarking deadline for exam results is 3 working days after announcement.",
            score=0.8,
        ),
        _doc(
            "b.pdf",
            1,
            "The remarking deadline for exam results is 5 working days after announcement.",
            score=0.7,
        ),
    ]

    result = build_context(documents)

    assert len(result["conflicts"]) == 1
    assert "NOTE" in result["context_text"]


def test_no_conflict_flagged_for_unrelated_chunks():
    documents = [
        _doc("a.pdf", 1, "Math 301 covers calculus and differential equations.", score=0.8),
        _doc("b.pdf", 1, "The library closes at midnight on weekdays.", score=0.7),
    ]

    result = build_context(documents)

    assert result["conflicts"] == []


def test_same_document_page_never_flagged_as_conflict():
    documents = [
        _doc("a.pdf", 1, "Deadline is September 10.", score=0.8, chunk_id=0),
        _doc("a.pdf", 1, "Deadline is September 15.", score=0.7, chunk_id=1),
    ]

    result = build_context(documents)

    assert result["conflicts"] == []


def test_min_evidence_score_constant_is_small():
    # Sanity check the threshold itself hasn't drifted to something
    # that would silently drop legitimate low-but-real matches.
    assert 0 < MIN_EVIDENCE_SCORE < 0.2
