"""
Authority/supersession-aware contradiction resolution -- extends
test_context_manager.py's existing (still-passing, unchanged) plain
conflict-detection tests. Pure, no network.
"""

from app.ai.context_manager import build_context, resolve_conflicts


def _doc(document, page, text, score=0.5, chunk_id=0, **extra):
    return {"document": document, "page": page, "chunk_id": chunk_id, "text": text, "rerank_score": score, **extra}


def test_higher_authority_source_wins_and_suppresses_the_other():
    documents = [
        _doc("assignment.pdf", 1, "The remarking deadline for exam results is 3 working days after announcement.",
             document_type="assignment"),
        _doc("regulation.pdf", 1, "The remarking deadline for exam results is 5 working days after announcement.",
             document_type="regulation"),
    ]

    result = build_context(documents)

    assert len(result["conflicts"]) == 1
    assert result["conflicts"][0]["resolution"] == "b"
    assert len(result["resolved_evidence"]) == 1
    assert result["resolved_evidence"][0]["document"] == "regulation.pdf"
    assert "assignment.pdf" not in result["context_text"]


def test_superseded_document_loses_to_current_one():
    documents = [
        _doc("old.pdf", 1, "The remarking deadline for exam results is 3 working days after announcement.",
             superseded=True),
        _doc("new.pdf", 1, "The remarking deadline for exam results is 5 working days after announcement.",
             superseded=False),
    ]

    result = build_context(documents)

    assert result["conflicts"][0]["resolution"] == "b"
    assert result["resolved_evidence"][0]["document"] == "new.pdf"


def test_supersession_takes_priority_over_authority():
    """A superseded regulation still loses to a current, lower-authority source -- version currency comes first."""

    documents = [
        _doc("old_regulation.pdf", 1, "The remarking deadline for exam results is 3 working days after announcement.",
             document_type="regulation", superseded=True),
        _doc("new_assignment.pdf", 1, "The remarking deadline for exam results is 5 working days after announcement.",
             document_type="assignment", superseded=False),
    ]

    result = build_context(documents)

    assert result["conflicts"][0]["resolution"] == "b"
    assert result["resolved_evidence"][0]["document"] == "new_assignment.pdf"


def test_tied_authority_and_version_stays_unresolved_and_keeps_both():
    documents = [
        _doc("a.pdf", 1, "The remarking deadline for exam results is 3 working days after announcement."),
        _doc("b.pdf", 1, "The remarking deadline for exam results is 5 working days after announcement."),
    ]

    result = build_context(documents)

    assert result["conflicts"][0]["resolution"] == "unresolved"
    assert len(result["resolved_evidence"]) == 2
    assert "NOTE" in result["context_text"]


def test_resolve_conflicts_never_suppresses_down_to_zero_evidence():
    """Suppression must never leave the answer with nothing -- resolved_evidence falls back to the full evidence set if that would happen."""

    documents = [
        _doc("a.pdf", 1, "The remarking deadline for exam results is 3 working days after announcement.",
             document_type="assignment"),
        _doc("b.pdf", 1, "The remarking deadline for exam results is 5 working days after announcement.",
             document_type="regulation"),
    ]

    result = build_context(documents)

    assert len(result["resolved_evidence"]) >= 1


def test_resolve_conflicts_is_a_standalone_function():
    evidence = [
        _doc("assignment.pdf", 1, "The remarking deadline for exam results is 3 working days after announcement.",
             document_type="assignment"),
        _doc("regulation.pdf", 1, "The remarking deadline for exam results is 5 working days after announcement.",
             document_type="regulation"),
    ]

    conflicts = resolve_conflicts(evidence)

    assert len(conflicts) == 1
    assert conflicts[0]["reason"]
