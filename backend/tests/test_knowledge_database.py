"""
KnowledgeDatabase -- pure SQLite (temp file), no network. Mirrors the
project's established ChatDatabase-style test pattern.
"""

import pytest

from app.knowledge.database import KnowledgeDatabase
from app.knowledge.models import DocumentMetadata


@pytest.fixture
def db(tmp_path):
    return KnowledgeDatabase(db_path=tmp_path / "test_knowledge.db")


def _metadata(document_id="doc-1", course=None, document_type=None, authority=None, superseded=False):
    return DocumentMetadata(
        document_id=document_id,
        title="Test Document",
        source=f"{document_id}.pdf",
        course=course,
        document_type=document_type,
        authority=authority,
        superseded=superseded,
    )


def test_upsert_and_get_document(db):
    metadata = _metadata(course="MATH 301", document_type="syllabus", authority="syllabus")
    db.upsert_document(metadata)

    fetched = db.get_document("doc-1")

    assert fetched is not None
    assert fetched.course == "MATH 301"
    assert fetched.document_type == "syllabus"


def test_get_missing_document_returns_none(db):
    assert db.get_document("does-not-exist") is None


def test_upsert_is_idempotent_and_updates_in_place(db):
    db.upsert_document(_metadata(course="MATH 301"))
    db.upsert_document(_metadata(course="MATH 302"))

    assert db.get_document("doc-1").course == "MATH 302"
    assert len(db.list_documents()) == 1


def test_list_documents_returns_all(db):
    db.upsert_document(_metadata(document_id="doc-1"))
    db.upsert_document(_metadata(document_id="doc-2"))

    ids = {metadata.document_id for metadata in db.list_documents()}

    assert ids == {"doc-1", "doc-2"}


def test_mark_superseded(db):
    db.upsert_document(_metadata(document_id="doc-1", superseded=False))
    db.mark_superseded("doc-1", True)

    assert db.get_document("doc-1").superseded is True


def test_delete_document_removes_metadata_and_chunks(db):
    db.upsert_document(_metadata(document_id="doc-1"))
    db.index_chunks("doc-1", [{"chunk_id": 0, "page": 1, "text": "MATH 301 attendance policy"}])

    db.delete_document("doc-1")

    assert db.get_document("doc-1") is None
    assert db.search_lexical("attendance") == []


def test_search_lexical_finds_matching_chunk(db):
    db.upsert_document(_metadata(document_id="doc-1"))
    db.index_chunks(
        "doc-1",
        [
            {"chunk_id": 0, "page": 1, "text": "The attendance policy requires at least 75 percent."},
            {"chunk_id": 1, "page": 2, "text": "Completely unrelated content about parking permits."},
        ],
    )

    results = db.search_lexical("attendance policy")

    assert len(results) == 1
    assert results[0]["document_id"] == "doc-1"
    assert results[0]["chunk_id"] == "0"


def test_search_lexical_empty_query_returns_empty(db):
    assert db.search_lexical("") == []
    assert db.search_lexical("   ") == []


def test_search_lexical_returns_empty_for_no_match(db):
    db.upsert_document(_metadata(document_id="doc-1"))
    db.index_chunks("doc-1", [{"chunk_id": 0, "page": 1, "text": "some content here"}])

    assert db.search_lexical("nonexistentword12345") == []


def test_search_exact_finds_course_code_identifier(db):
    db.upsert_document(_metadata(document_id="doc-1"))
    db.index_chunks(
        "doc-1",
        [
            {"chunk_id": 0, "page": 1, "text": "MATH 301 covers calculus and differential equations."},
            {"chunk_id": 1, "page": 2, "text": "CSEN 202 covers data structures."},
        ],
    )

    results = db.search_exact("MATH301")

    assert len(results) == 1
    assert results[0]["chunk_id"] == "0"


def test_search_exact_finds_percentage_identifier(db):
    db.upsert_document(_metadata(document_id="doc-1"))
    db.index_chunks("doc-1", [{"chunk_id": 0, "page": 1, "text": "You must attend at least 75% of tutorials."}])

    results = db.search_exact("75")

    assert len(results) == 1


def test_reindexing_same_document_is_idempotent(db):
    """Re-ingesting the same document (delete then re-add) must not accumulate duplicate rows."""

    db.upsert_document(_metadata(document_id="doc-1"))
    db.index_chunks("doc-1", [{"chunk_id": 0, "page": 1, "text": "MATH 301 attendance policy"}])

    db.delete_document("doc-1")
    db.upsert_document(_metadata(document_id="doc-1"))
    db.index_chunks("doc-1", [{"chunk_id": 0, "page": 1, "text": "MATH 301 attendance policy"}])

    assert len(db.list_documents()) == 1
    assert len(db.search_lexical("attendance")) == 1
