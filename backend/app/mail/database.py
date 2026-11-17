"""
Per-user email storage for the personal mail sync agent.

Lives in the same guc_friend.db file as chats/memory (never in the
shared chroma_db/ or knowledge_index.db), and follows MemoryDatabase's
pattern: a _connect() context manager plus idempotent CREATE IF NOT
EXISTS migrations. Every read and delete takes a user_id -- there is no
unscoped query on mail data anywhere in this class.

No GUC credential of any kind is stored here. The only secret is the
ingest token, and only its SHA-256 digest is kept.
"""

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..chat.database import DATABASE_PATH
from .tokens import generate_token, hash_token


class MailDatabase:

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
                CREATE TABLE IF NOT EXISTS mail_ingest_tokens (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT,
                    revoked_at TEXT
                )
                """
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS mail_messages (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    sender_email TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(user_id, external_id)
                )
                """
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS mail_chunks (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    part_label TEXT NOT NULL,
                    text TEXT NOT NULL,
                    embedding BLOB NOT NULL
                )
                """
            )

            connection.execute("CREATE INDEX IF NOT EXISTS idx_mail_tokens_user ON mail_ingest_tokens(user_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_mail_messages_user ON mail_messages(user_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_mail_chunks_user ON mail_chunks(user_id)")

            connection.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    # ---- ingest tokens ------------------------------------------------

    def create_token(self, user_id: str) -> str:
        """New token for user_id (plaintext returned once); every older token is revoked."""

        token = generate_token()
        now = self._now()

        with self._connect() as connection:
            connection.execute(
                "UPDATE mail_ingest_tokens SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now, user_id),
            )
            connection.execute(
                "INSERT INTO mail_ingest_tokens (id, user_id, token_hash, created_at) VALUES (?, ?, ?, ?)",
                (str(uuid.uuid4()), user_id, hash_token(token), now),
            )
            connection.commit()

        return token

    def resolve_token(self, token: str) -> str | None:
        """user_id for an active token, else None. Records last use."""

        if not token:
            return None

        digest = hash_token(token)

        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, user_id FROM mail_ingest_tokens WHERE token_hash = ? AND revoked_at IS NULL",
                (digest,),
            ).fetchone()

            if row is None:
                return None

            connection.execute(
                "UPDATE mail_ingest_tokens SET last_used_at = ? WHERE id = ?",
                (self._now(), row["id"]),
            )
            connection.commit()

            return row["user_id"]

    def revoke_tokens(self, user_id: str) -> int:

        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE mail_ingest_tokens SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (self._now(), user_id),
            )
            connection.commit()
            return cursor.rowcount

    def token_info(self, user_id: str) -> dict | None:
        """Metadata of the active token (never the token or its hash)."""

        with self._connect() as connection:
            row = connection.execute(
                "SELECT created_at, last_used_at FROM mail_ingest_tokens "
                "WHERE user_id = ? AND revoked_at IS NULL ORDER BY created_at DESC LIMIT 1",
                (user_id,),
            ).fetchone()

        return dict(row) if row else None

    # ---- messages -----------------------------------------------------

    def insert_message(
        self,
        user_id: str,
        external_id: str,
        subject: str,
        sender_name: str,
        sender_email: str,
        received_at: str,
        chunks: list[tuple[str, str, bytes]],
    ) -> bool:
        """Stores one email and its chunks. Returns False (and stores nothing) if already present."""

        message_id = str(uuid.uuid4())

        with self._connect() as connection:
            try:
                connection.execute(
                    "INSERT INTO mail_messages (id, user_id, external_id, subject, sender_name, sender_email, "
                    "received_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (message_id, user_id, external_id, subject, sender_name, sender_email, received_at, self._now()),
                )
            except sqlite3.IntegrityError:
                return False

            connection.executemany(
                "INSERT INTO mail_chunks (id, user_id, message_id, chunk_index, part_label, text, embedding) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (str(uuid.uuid4()), user_id, message_id, index, part_label, text, embedding)
                    for index, (part_label, text, embedding) in enumerate(chunks)
                ],
            )
            connection.commit()

        return True

    def get_chunks(self, user_id: str) -> list[dict]:

        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT c.id, c.message_id, c.part_label, c.text, c.embedding,
                       m.subject, m.sender_name, m.received_at
                FROM mail_chunks c
                JOIN mail_messages m ON m.id = c.message_id AND m.user_id = c.user_id
                WHERE c.user_id = ?
                ORDER BY m.received_at, c.chunk_index
                """,
                (user_id,),
            ).fetchall()

        return [dict(row) for row in rows]

    def stats(self, user_id: str) -> dict:

        with self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS message_count, MAX(created_at) AS last_ingest_at FROM mail_messages WHERE user_id = ?",
                (user_id,),
            ).fetchone()

        return {"message_count": row["message_count"], "last_ingest_at": row["last_ingest_at"]}

    def delete_all(self, user_id: str) -> int:
        """Deletes every message and chunk belonging to user_id. Returns the message count deleted."""

        with self._connect() as connection:
            connection.execute("DELETE FROM mail_chunks WHERE user_id = ?", (user_id,))
            cursor = connection.execute("DELETE FROM mail_messages WHERE user_id = ?", (user_id,))
            connection.commit()
            return cursor.rowcount
