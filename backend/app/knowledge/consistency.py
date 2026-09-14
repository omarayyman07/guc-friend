"""
Cross-store consistency between the vector store (Chroma, documents
identified by `document` metadata = the ingested filename) and the
knowledge registry (`KnowledgeDatabase`, documents identified by
`document_id_from_filename(filename)`). Phase 8's ingestion writes both
symmetrically for every real document -- a Chroma document with no
matching registry entry is either a manually-added note (deliberately
outside this scheme, `source_type == "manual"`) or a stale orphan left
by a pipeline version that predates the current one.

This is exactly the general, non-hardcoded mechanism that would have
caught the real `MATH301_Winter2025` (no extension, legacy
`page_N_chunk_0` chunk ids, missing `file_type`/`source_type`) stale
duplicate found during Phase 8 manual verification -- it isn't about
that one filename, it flags any future orphan the same way.
"""

from .identity import document_id_from_filename

MANUAL_SOURCE_TYPE = "manual"


def find_orphaned_vector_documents(vector_documents: list[dict], known_document_ids: set[str]) -> list[str]:
    """
    `vector_documents` is VectorDatabase.list_documents()'s return shape
    (each a dict with at least "document" and "source_type").
    `known_document_ids` is the set of document_ids KnowledgeDatabase
    actually has a registry row for. Returns the list of Chroma document
    names that have no registry counterpart and aren't a manual entry --
    real ingestion always writes both stores together, so any such name
    predates that guarantee.
    """

    orphans = []

    for document in vector_documents:

        if document.get("source_type") == MANUAL_SOURCE_TYPE:
            continue

        name = document.get("document")

        if name and document_id_from_filename(name) not in known_document_ids:
            orphans.append(name)

    return orphans
