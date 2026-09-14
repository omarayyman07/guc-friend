"""
Document metadata/relationship registry + the lexical (SQLite FTS5)
search index, in one dedicated file (knowledge_index.db) -- separate
from Chroma (embeddings, app/database.py) and guc_friend.db (chats/
memory/auth/analytics). Mirrors the project's established
_connect()-context-manager + idempotent-migration pattern (see
ChatDatabase/UserDatabase).

FTS5 ranking (bm25()) and Chroma's cosine distance are on incompatible
scales, which is exactly why fusion (app/rag/fusion.py) is rank-based
(Reciprocal Rank Fusion) rather than a weighted blend of raw scores --
this class only needs to return each match's *position*, not a
cross-comparable score.
"""

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .models import DocumentMetadata
from ..config import KNOWLEDGE_INDEX_PATH
from ..db_utils import ensure_column
from ..rag.normalization import extract_identifiers

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")


def _fts_match_query(text: str) -> str:
    """Builds a safe FTS5 MATCH expression from free text -- quoting every token avoids FTS5 syntax errors on characters like '-' or '"' in the raw query."""

    tokens = _TOKEN_RE.findall(text)

    if not tokens:
        return ""

    return " OR ".join(f'"{token}"' for token in tokens)


class KnowledgeDatabase:

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or KNOWLEDGE_INDEX_PATH

        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._initialize()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row

        try:
            yield connection
        finally:
            connection.close()

    def _initialize(self):

        with self._connect() as connection:

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    document_type TEXT,
                    source TEXT NOT NULL,
                    faculty TEXT,
                    department TEXT,
                    program TEXT,
                    course TEXT,
                    semester TEXT,
                    academic_year TEXT,
                    publication_date TEXT,
                    effective_date TEXT,
                    expiration_date TEXT,
                    version TEXT,
                    language TEXT NOT NULL DEFAULT 'en',
                    authority TEXT,
                    tags TEXT NOT NULL DEFAULT '[]',
                    superseded INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            ensure_column(connection, "documents", "superseded", "superseded INTEGER NOT NULL DEFAULT 0")

            connection.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS chunk_text USING fts5(
                    document_id UNINDEXED,
                    chunk_id UNINDEXED,
                    page UNINDEXED,
                    identifiers,
                    text
                )
                """
            )

            connection.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    # ------------------------------------------------------------------
    # Document metadata registry
    # ------------------------------------------------------------------

    def upsert_document(self, metadata: DocumentMetadata) -> None:

        now = self._now()

        with self._connect() as connection:

            connection.execute(
                """
                INSERT INTO documents (
                    document_id, title, document_type, source, faculty, department,
                    program, course, semester, academic_year, publication_date,
                    effective_date, expiration_date, version, language, authority,
                    tags, superseded, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id) DO UPDATE SET
                    title=excluded.title, document_type=excluded.document_type,
                    source=excluded.source, faculty=excluded.faculty,
                    department=excluded.department, program=excluded.program,
                    course=excluded.course, semester=excluded.semester,
                    academic_year=excluded.academic_year,
                    publication_date=excluded.publication_date,
                    effective_date=excluded.effective_date,
                    expiration_date=excluded.expiration_date,
                    version=excluded.version, language=excluded.language,
                    authority=excluded.authority, tags=excluded.tags,
                    superseded=excluded.superseded, updated_at=excluded.updated_at
                """,
                (
                    metadata.document_id, metadata.title, metadata.document_type, metadata.source,
                    metadata.faculty, metadata.department, metadata.program, metadata.course,
                    metadata.semester, metadata.academic_year, metadata.publication_date,
                    metadata.effective_date, metadata.expiration_date, metadata.version,
                    metadata.language, metadata.authority, json.dumps(metadata.tags),
                    int(metadata.superseded), now, now,
                ),
            )

            connection.commit()

    @staticmethod
    def _row_to_metadata(row: sqlite3.Row) -> DocumentMetadata:

        data = dict(row)
        data["tags"] = json.loads(data.get("tags") or "[]")
        data["superseded"] = bool(data.get("superseded", 0))

        return DocumentMetadata(**data)

    def get_document(self, document_id: str) -> DocumentMetadata | None:

        with self._connect() as connection:
            row = connection.execute("SELECT * FROM documents WHERE document_id = ?", (document_id,)).fetchone()

        return self._row_to_metadata(row) if row is not None else None

    def list_documents(self) -> list[DocumentMetadata]:

        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM documents ORDER BY source").fetchall()

        return [self._row_to_metadata(row) for row in rows]

    def mark_superseded(self, document_id: str, superseded: bool) -> None:

        with self._connect() as connection:

            connection.execute(
                "UPDATE documents SET superseded = ?, updated_at = ? WHERE document_id = ?",
                (int(superseded), self._now(), document_id),
            )

            connection.commit()

    def delete_document(self, document_id: str) -> None:

        with self._connect() as connection:
            connection.execute("DELETE FROM documents WHERE document_id = ?", (document_id,))
            connection.execute("DELETE FROM chunk_text WHERE document_id = ?", (document_id,))
            connection.commit()

    # ------------------------------------------------------------------
    # Lexical (FTS5) index
    # ------------------------------------------------------------------

    def index_chunks(self, document_id: str, chunks: list[dict]) -> None:
        """
        `chunks` are the same dicts DocumentChunker.chunk() produces
        (needs "chunk_id" and "text"). Callers are expected to have
        already called delete_document() for this document_id if
        re-indexing -- mirrors VectorDatabase's own delete-then-add
        pattern so both stores stay symmetric.
        """

        if not chunks:
            return

        with self._connect() as connection:

            for chunk in chunks:

                identifiers = " ".join(extract_identifiers(chunk["text"]))

                connection.execute(
                    "INSERT INTO chunk_text (document_id, chunk_id, page, identifiers, text) VALUES (?, ?, ?, ?, ?)",
                    (document_id, str(chunk["chunk_id"]), chunk.get("page"), identifiers, chunk["text"]),
                )

            connection.commit()

    def search_lexical(self, query: str, top_k: int = 15) -> list[dict]:
        """Free-text FTS5 search over chunk text, best match first (bm25() ascending -- more negative is more relevant in SQLite FTS5)."""

        match_query = _fts_match_query(query)

        if not match_query:
            return []

        with self._connect() as connection:

            try:
                rows = connection.execute(
                    """
                    SELECT document_id, chunk_id, page, text
                    FROM chunk_text
                    WHERE chunk_text MATCH ?
                    ORDER BY bm25(chunk_text)
                    LIMIT ?
                    """,
                    (match_query, top_k),
                ).fetchall()
            except sqlite3.OperationalError:
                # A pathological query (e.g. only FTS5 syntax characters
                # survive tokenization into nothing useful) must degrade
                # to "no lexical candidates," never crash retrieval.
                return []

        return [dict(row) for row in rows]

    def find_document_ids_by_course(self, course: str) -> list[str]:
        """
        Document-level metadata match -- a course code that identifies a
        document (e.g. from its filename) but is never repeated verbatim
        in its chunk text would otherwise be unreachable by lexical/exact
        chunk search alone. This is what makes metadata genuinely
        *filter/source* candidates (Section 7), not just re-rank ones
        already found some other way.
        """

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT document_id FROM documents WHERE course = ?",
                (course,),
            ).fetchall()

        return [row["document_id"] for row in rows]

    def get_chunks_for_document(self, document_id: str, limit: int = 10) -> list[dict]:
        """Bounded prefix of a document's own chunks, in chunk order -- used to seed candidates for a document matched by metadata rather than by text search."""

        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT document_id, chunk_id, page, text
                FROM chunk_text
                WHERE document_id = ?
                ORDER BY CAST(chunk_id AS INTEGER)
                LIMIT ?
                """,
                (document_id, limit),
            ).fetchall()

        return [dict(row) for row in rows]

    def search_exact(self, identifier: str, top_k: int = 15) -> list[dict]:
        """Exact-identifier lookup against the dedicated `identifiers` column (course codes, numbers, percentages)."""

        normalized = identifier.strip()

        if not normalized:
            return []

        with self._connect() as connection:

            try:
                rows = connection.execute(
                    """
                    SELECT document_id, chunk_id, page, text
                    FROM chunk_text
                    WHERE identifiers MATCH ?
                    LIMIT ?
                    """,
                    (f'"{normalized}"', top_k),
                ).fetchall()
            except sqlite3.OperationalError:
                return []

        return [dict(row) for row in rows]
