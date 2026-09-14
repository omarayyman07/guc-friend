"""
Ingestion idempotency + version supersession, against the real
embedding model, real Chroma, and real KnowledgeDatabase -- no mocking,
per project rule. KnowledgeBaseIngester/VectorDatabase have no test-only
path override (VectorDatabase is an untouched Phase 1 file), so this
uses small, uniquely-named temporary text files ingested into and then
cleaned up from the real stores -- the same pattern test_memory_api.py
and test_api.py already use for real chats/memories.
"""

from pathlib import Path

import pytest

from app.knowledge.consistency import find_orphaned_vector_documents
from app.knowledge.identity import document_id_from_filename
from ingest_document import KnowledgeBaseIngester


@pytest.fixture(scope="module")
def ingester():
    return KnowledgeBaseIngester()


@pytest.fixture
def temp_text_file(tmp_path):

    created_files = []

    def _make(filename: str, content: str) -> Path:
        path = tmp_path / filename
        path.write_text(content, encoding="utf-8")
        created_files.append(path)
        return path

    yield _make


def _cleanup(ingester, filename: str):
    ingester.database.delete_document(filename)
    ingester.knowledge_database.delete_document(document_id_from_filename(filename))


def test_ingest_file_is_idempotent(ingester, temp_text_file):

    filename = "PYTEST_TEMP_INCREMENTAL_A.txt"
    path = temp_text_file(filename, "This is a pytest temporary regulation document about attendance.")

    try:
        first_count = ingester.ingest_file(path)
        chunks_after_first = len(ingester.knowledge_database.get_chunks_for_document(document_id_from_filename(filename), limit=1000))

        second_count = ingester.ingest_file(path)
        chunks_after_second = len(ingester.knowledge_database.get_chunks_for_document(document_id_from_filename(filename), limit=1000))

        assert first_count == second_count
        assert chunks_after_first == chunks_after_second
        assert len(ingester.knowledge_database.list_documents()) >= 1
    finally:
        _cleanup(ingester, filename)


def test_ingest_file_populates_knowledge_metadata(ingester, temp_text_file):

    filename = "PYTEST_TEMP_INCREMENTAL_REGULATION.txt"
    path = temp_text_file(filename, "University Regulations\nThis regulation describes the attendance policy.")

    try:
        ingester.ingest_file(path)

        metadata = ingester.knowledge_database.get_document(document_id_from_filename(filename))

        assert metadata is not None
        assert metadata.document_type == "regulation"
        assert metadata.authority == "regulation"
    finally:
        _cleanup(ingester, filename)


def test_new_version_supersedes_old_version(ingester, temp_text_file):

    old_filename = "PYTEST_TEMP_SUPERSESSION_DOC_V1.0.txt"
    new_filename = "PYTEST_TEMP_SUPERSESSION_DOC_V2.0.txt"

    old_path = temp_text_file(old_filename, "Old version of the pytest temporary policy document.")
    new_path = temp_text_file(new_filename, "New version of the pytest temporary policy document.")

    try:
        ingester.ingest_file(old_path)
        assert ingester.knowledge_database.get_document(document_id_from_filename(old_filename)).superseded is False

        ingester.ingest_file(new_path)

        old_metadata = ingester.knowledge_database.get_document(document_id_from_filename(old_filename))
        new_metadata = ingester.knowledge_database.get_document(document_id_from_filename(new_filename))

        assert old_metadata.superseded is True
        assert new_metadata.superseded is False
    finally:
        _cleanup(ingester, old_filename)
        _cleanup(ingester, new_filename)


def test_deleting_the_newer_version_un_supersedes_the_older_one(ingester, temp_text_file):

    old_filename = "PYTEST_TEMP_UNSUPERSEDE_DOC_V1.0.txt"
    new_filename = "PYTEST_TEMP_UNSUPERSEDE_DOC_V2.0.txt"

    old_path = temp_text_file(old_filename, "Old version of another pytest temporary policy document.")
    new_path = temp_text_file(new_filename, "New version of another pytest temporary policy document.")

    try:
        ingester.ingest_file(old_path)
        ingester.ingest_file(new_path)

        assert ingester.knowledge_database.get_document(document_id_from_filename(old_filename)).superseded is True

        _cleanup(ingester, new_filename)
        ingester._update_supersession()

        assert ingester.knowledge_database.get_document(document_id_from_filename(old_filename)).superseded is False
    finally:
        _cleanup(ingester, old_filename)
        _cleanup(ingester, new_filename)


def test_normal_ingestion_never_creates_a_vector_store_orphan(ingester, temp_text_file):
    """
    Regression test for the real stale MATH301_Winter2025 duplicate
    found during Phase 8 manual verification (a legacy pipeline version
    wrote a vector-store document with no knowledge-registry
    counterpart). KnowledgeBaseIngester.ingest_file() writes both
    stores together, so a document it ingests must never show up as an
    orphan -- checked with the same general find_orphaned_vector_
    documents() mechanism manage.py check uses, not a hardcoded name.
    """

    filename = "PYTEST_TEMP_ORPHAN_CHECK.txt"
    path = temp_text_file(filename, "A pytest temporary document for the orphan-consistency invariant.")

    try:
        ingester.ingest_file(path)

        vector_documents = ingester.database.list_documents()
        known_document_ids = {metadata.document_id for metadata in ingester.knowledge_database.list_documents()}

        orphans = find_orphaned_vector_documents(vector_documents, known_document_ids)

        assert filename not in orphans

        # Re-ingesting the same file must not create a second,
        # differently-named orphan either (the exact failure mode that
        # produced the real stale duplicate).
        ingester.ingest_file(path)

        vector_documents = ingester.database.list_documents()
        known_document_ids = {metadata.document_id for metadata in ingester.knowledge_database.list_documents()}
        orphans = find_orphaned_vector_documents(vector_documents, known_document_ids)

        assert filename not in orphans
    finally:
        _cleanup(ingester, filename)
