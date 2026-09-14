import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..chat.database import DATABASE_PATH
from ..db_utils import ensure_column


class MemoryDatabase:
    """
    Persists memories (and the single local-user identity placeholder)
    in the same SQLite file the rest of the app already uses. Mirrors
    ChatDatabase's pattern: a _connect() context manager and idempotent
    migrations via PRAGMA table_info checks, so re-running this on an
    existing database never destroys data.
    """

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or DATABASE_PATH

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
                CREATE TABLE IF NOT EXISTS local_identity (
                    id TEXT PRIMARY KEY
                )
                """
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    memory TEXT NOT NULL,
                    embedding TEXT NOT NULL,
                    importance TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    source_chat_id TEXT,
                    source_message_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_used_at TEXT,
                    expires_at TEXT
                )
                """
            )

            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_memories_user_status
                ON memories(user_id, status)
                """
            )

            # Phase 11: additive columns, every one nullable/defaulted so
            # existing Phase 3 rows keep working unchanged. Same
            # idempotent pattern ChatDatabase/UserDatabase already use --
            # see app/db_utils.py.
            ensure_column(connection, "memories", "source", "source TEXT DEFAULT 'inferred_strong'")
            ensure_column(connection, "memories", "supersedes_memory_id", "supersedes_memory_id TEXT")
            ensure_column(connection, "memories", "structured_value", "structured_value TEXT")
            ensure_column(connection, "memories", "access_count", "access_count INTEGER DEFAULT 0")

            connection.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def get_or_create_local_identity(self) -> str:
        """
        Placeholder for real per-user identity until Phase 7 adds auth:
        one UUID, generated once, reused for every request from this
        backend instance. Every memory read/write goes through this --
        never a client-supplied id.
        """

        with self._connect() as connection:

            row = connection.execute(
                "SELECT id FROM local_identity LIMIT 1"
            ).fetchone()

            if row is not None:
                return row["id"]

            user_id = str(uuid.uuid4())

            connection.execute(
                "INSERT INTO local_identity (id) VALUES (?)",
                (user_id,),
            )

            connection.commit()

            return user_id

    def create_memory(
        self,
        user_id: str,
        category: str,
        memory: str,
        embedding: list[float],
        importance: str,
        confidence: float,
        source_chat_id: str | None = None,
        source_message_id: int | None = None,
        expires_at: str | None = None,
        source: str = "inferred_strong",
        structured_value: dict | None = None,
        supersedes_memory_id: str | None = None,
    ) -> dict:

        memory_id = str(uuid.uuid4())
        now = self._now()
        structured_value_json = json.dumps(structured_value) if structured_value is not None else None

        with self._connect() as connection:

            connection.execute(
                """
                INSERT INTO memories (
                    id, user_id, category, memory, embedding, importance,
                    confidence, status, source_chat_id, source_message_id,
                    created_at, updated_at, last_used_at, expires_at,
                    source, structured_value, supersedes_memory_id, access_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, NULL, ?, ?, ?, ?, 0)
                """,
                (
                    memory_id,
                    user_id,
                    category,
                    memory,
                    json.dumps(embedding),
                    importance,
                    confidence,
                    source_chat_id,
                    source_message_id,
                    now,
                    now,
                    expires_at,
                    source,
                    structured_value_json,
                    supersedes_memory_id,
                ),
            )

            connection.commit()

        return {
            "id": memory_id,
            "user_id": user_id,
            "category": category,
            "memory": memory,
            "importance": importance,
            "confidence": confidence,
            "status": "active",
            "created_at": now,
            "updated_at": now,
            "last_used_at": None,
            "expires_at": expires_at,
            "source": source,
            "structured_value": structured_value,
            "supersedes_memory_id": supersedes_memory_id,
            "access_count": 0,
        }

    def get_active_memories(self, user_id: str) -> list[dict]:
        """Active, non-expired memories for a user, including embeddings -- used for retrieval and dedup search."""

        now = self._now()

        with self._connect() as connection:

            rows = connection.execute(
                """
                SELECT * FROM memories
                WHERE user_id = ?
                  AND status = 'active'
                  AND (expires_at IS NULL OR expires_at > ?)
                ORDER BY created_at DESC
                """,
                (user_id, now),
            ).fetchall()

        return [self._deserialize(row) for row in rows]

    def get_memory(self, user_id: str, memory_id: str) -> dict | None:

        with self._connect() as connection:

            row = connection.execute(
                "SELECT * FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            ).fetchone()

        return self._deserialize(row) if row is not None else None

    @staticmethod
    def _deserialize(row) -> dict:

        record = dict(row)
        raw_embedding = record.pop("embedding", None)
        record["embedding"] = json.loads(raw_embedding) if raw_embedding else []

        raw_structured_value = record.pop("structured_value", None)
        record["structured_value"] = json.loads(raw_structured_value) if raw_structured_value else None

        # Rows written before Phase 11 have NULL for these -- give them
        # honest, harmless defaults rather than leaving None where a
        # caller expects a string/int.
        record["source"] = record.get("source") or "inferred_strong"
        record["access_count"] = record.get("access_count") or 0

        return record

    def update_memory(
        self,
        memory_id: str,
        memory: str,
        embedding: list[float],
        importance: str,
        confidence: float,
        source: str | None = None,
    ) -> None:
        """
        Restate an existing memory in place (dedup path) -- same id,
        refreshed content. `source` is optional so a plain restatement
        (dedup) doesn't have to specify one -- pass it explicitly (e.g.
        "explicit") for a direct user-initiated edit (PATCH /memory/{id}).
        """

        now = self._now()

        with self._connect() as connection:

            if source is not None:
                connection.execute(
                    """
                    UPDATE memories
                    SET memory = ?, embedding = ?, importance = ?, confidence = ?, updated_at = ?, source = ?
                    WHERE id = ?
                    """,
                    (memory, json.dumps(embedding), importance, confidence, now, source, memory_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE memories
                    SET memory = ?, embedding = ?, importance = ?, confidence = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (memory, json.dumps(embedding), importance, confidence, now, memory_id),
                )

            connection.commit()

    def bump_confidence(self, memory_id: str, new_confidence: float) -> None:
        """Repeated-confirmation path (Section 12) -- strengthens an existing memory's confidence and access count instead of creating a near-duplicate row."""

        now = self._now()

        with self._connect() as connection:

            connection.execute(
                """
                UPDATE memories
                SET confidence = ?, updated_at = ?, access_count = COALESCE(access_count, 0) + 1
                WHERE id = ?
                """,
                (new_confidence, now, memory_id),
            )

            connection.commit()

    def supersede_memory(self, memory_id: str) -> None:
        """Soft-retire a memory a newer fact has contradicted -- kept for audit, excluded from retrieval."""

        now = self._now()

        with self._connect() as connection:

            connection.execute(
                "UPDATE memories SET status = 'superseded', updated_at = ? WHERE id = ?",
                (now, memory_id),
            )

            connection.commit()

    def touch_last_used(self, memory_ids: list[str]) -> None:
        """
        Called whenever a memory is actually surfaced by retrieval --
        Section 19's access tracking. Only a count, never a log of what
        the memory said or when/why it was used beyond this timestamp.
        """

        if not memory_ids:
            return

        now = self._now()
        placeholders = ",".join("?" for _ in memory_ids)

        with self._connect() as connection:

            connection.execute(
                f"UPDATE memories SET last_used_at = ?, access_count = COALESCE(access_count, 0) + 1 WHERE id IN ({placeholders})",
                (now, *memory_ids),
            )

            connection.commit()

    def list_memories(self, user_id: str) -> list[dict]:
        """Active memories only -- what the user is told GUC Friend "remembers"; superseded rows are an internal audit trail, not user-facing."""

        return self.get_active_memories(user_id)

    def delete_memory(self, user_id: str, memory_id: str) -> bool:

        with self._connect() as connection:

            cursor = connection.execute(
                "DELETE FROM memories WHERE id = ? AND user_id = ?",
                (memory_id, user_id),
            )

            connection.commit()

            return cursor.rowcount > 0

    def delete_all_memories(self, user_id: str) -> int:

        with self._connect() as connection:

            cursor = connection.execute(
                "DELETE FROM memories WHERE user_id = ?",
                (user_id,),
            )

            connection.commit()

            return cursor.rowcount
