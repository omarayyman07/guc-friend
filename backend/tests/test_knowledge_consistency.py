"""
Cross-store orphan detection -- pure, no network. This is the general
mechanism (not a MATH301-specific check) that caught the real stale
`MATH301_Winter2025` (no extension, pre-Phase-8 legacy duplicate) found
during Phase 8 manual verification, and that guards against a future
document ever ending up in the vector store without a matching
knowledge-registry record again.
"""

from app.knowledge.consistency import find_orphaned_vector_documents
from app.knowledge.identity import document_id_from_filename


def _vector_doc(name, source_type="document", file_type=".pdf", chunks=5):
    return {"document": name, "source_type": source_type, "file_type": file_type, "chunks": chunks}


def test_no_orphans_when_every_document_has_a_registry_match():
    vector_documents = [_vector_doc("MATH301_Winter2025.pdf")]
    known_ids = {document_id_from_filename("MATH301_Winter2025.pdf")}

    assert find_orphaned_vector_documents(vector_documents, known_ids) == []


def test_flags_a_document_with_no_registry_match():
    """The exact real-world shape found during Phase 8: a legacy name (no extension) with no registry counterpart."""

    vector_documents = [
        _vector_doc("MATH301_Winter2025", file_type=None),
        _vector_doc("MATH301_Winter2025.pdf"),
    ]
    known_ids = {document_id_from_filename("MATH301_Winter2025.pdf")}

    orphans = find_orphaned_vector_documents(vector_documents, known_ids)

    assert orphans == ["MATH301_Winter2025"]


def test_manual_entries_are_never_flagged_as_orphans():
    """Manually-added knowledge notes are deliberately outside the metadata/registry scheme -- not a staleness signal."""

    vector_documents = [_vector_doc("manual:Some Note", source_type="manual", file_type=None)]

    assert find_orphaned_vector_documents(vector_documents, known_document_ids=set()) == []


def test_empty_vector_store_has_no_orphans():
    assert find_orphaned_vector_documents([], known_document_ids=set()) == []


def test_document_with_no_name_is_never_flagged():
    """Defensive: a malformed entry with no 'document' key must not crash or be reported as an orphan."""

    vector_documents = [{"source_type": "document", "file_type": ".pdf", "chunks": 1}]

    assert find_orphaned_vector_documents(vector_documents, known_document_ids=set()) == []
