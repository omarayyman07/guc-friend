from contextlib import contextmanager
from pathlib import Path
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone

from ..config import VECTOR_DB_DIR
from ..db_utils import ensure_column


# The one definition of where mutable state lives -- auth, memory and
# analytics all import this. Env-overridable so a deployment can point
# it at a persistent volume; unset, it resolves exactly as before.
DATABASE_PATH = Path(os.getenv("DATABASE_PATH") or Path(VECTOR_DB_DIR).parent / "guc_friend.db")


class ChatDatabase:

    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or DATABASE_PATH

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self._initialize()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(
            str(self.db_path)
        )

        connection.row_factory = sqlite3.Row

        try:
            yield connection
        finally:
            connection.close()

    def _initialize(self):

        with self._connect() as connection:

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(chat_id)
                        REFERENCES chats(id)
                        ON DELETE CASCADE
                )
                """
            )

            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_messages_chat_id
                ON messages(chat_id)
                """
            )

            # Safe, idempotent migrations: add columns only if they
            # aren't already there. (Earlier versions of this table
            # didn't store sources, so assistant answers lost their
            # citations as soon as a chat was reloaded -- verification
            # must not repeat that mistake.)
            ensure_column(connection, "messages", "sources", "sources TEXT")
            ensure_column(connection, "messages", "verification", "verification TEXT")

            # Phase 7: ownership. Nullable, not backfilled with a fake
            # owner -- pre-auth chats stay unowned (inaccessible through
            # the authenticated API, correctly) until claim_orphaned_
            # chats() attaches them to the first real user to register.
            ensure_column(connection, "chats", "user_id", "user_id TEXT")

            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_chats_user_id ON chats(user_id)"
            )

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id TEXT NOT NULL,
                    message_id INTEGER NOT NULL,
                    rating TEXT NOT NULL,
                    reason TEXT,
                    comment TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(chat_id)
                        REFERENCES chats(id)
                        ON DELETE CASCADE,
                    FOREIGN KEY(message_id)
                        REFERENCES messages(id)
                        ON DELETE CASCADE
                )
                """
            )

            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_feedback_message_id
                ON feedback(message_id)
                """
            )

            connection.commit()

    @staticmethod
    def _now():

        return datetime.now(
            timezone.utc
        ).isoformat()

    def create_chat(
        self,
        title: str = "New Chat",
        user_id: str | None = None,
    ):

        chat_id = str(
            uuid.uuid4()
        )

        now = self._now()

        with self._connect() as connection:

            connection.execute(
                """
                INSERT INTO chats (
                    id,
                    title,
                    user_id,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    chat_id,
                    title,
                    user_id,
                    now,
                    now,
                ),
            )

            connection.commit()

        return {
            "id": chat_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
        }

    def get_chats(self, user_id: str | None = None):
        """
        user_id=None returns every chat regardless of owner -- used only
        by direct-database unit tests and the no-auth `delete_all_chats`
        path, never by an authenticated API route (main.py always passes
        the real user_id).
        """

        query = "SELECT id, title, created_at, updated_at FROM chats"
        params: tuple = ()

        if user_id is not None:
            query += " WHERE user_id = ?"
            params = (user_id,)

        query += " ORDER BY updated_at DESC"

        with self._connect() as connection:

            rows = connection.execute(query, params).fetchall()

        return [
            dict(row)
            for row in rows
        ]

    def get_chat(
        self,
        chat_id: str,
        user_id: str | None = None,
    ):
        """
        user_id=None matches any owner (used by direct-database tests
        and internal orchestrator calls on an already-authorized
        chat_id); when given, a mismatched or NULL owner is
        indistinguishable from "doesn't exist" -- callers get None
        either way, which main.py turns into a 404, never a 403, so a
        client can't even confirm another user's chat exists.
        """

        query = "SELECT id, title, created_at, updated_at FROM chats WHERE id = ?"
        params: tuple = (chat_id,)

        if user_id is not None:
            query += " AND user_id = ?"
            params = (chat_id, user_id)

        with self._connect() as connection:

            chat = connection.execute(query, params).fetchone()

            if chat is None:
                return None

            messages = connection.execute(
                """
                SELECT
                    id,
                    role,
                    content,
                    sources,
                    verification,
                    created_at
                FROM messages
                WHERE chat_id = ?
                ORDER BY id ASC
                """,
                (chat_id,),
            ).fetchall()

        result = dict(chat)

        result["messages"] = [
            self._deserialize_message(message)
            for message in messages
        ]

        return result

    @staticmethod
    def _deserialize_message(row):

        message = dict(row)

        raw_sources = message.pop(
            "sources",
            None,
        )

        message["sources"] = (
            json.loads(raw_sources)
            if raw_sources
            else []
        )

        raw_verification = message.pop(
            "verification",
            None,
        )

        message["verification"] = (
            json.loads(raw_verification)
            if raw_verification
            else None
        )

        return message

    def add_message(
        self,
        chat_id: str,
        role: str,
        content: str,
        sources: list | None = None,
        verification: dict | None = None,
    ):

        now = self._now()

        serialized_sources = (
            json.dumps(sources)
            if sources
            else None
        )

        serialized_verification = (
            json.dumps(verification)
            if verification
            else None
        )

        with self._connect() as connection:

            cursor = connection.execute(
                """
                INSERT INTO messages (
                    chat_id,
                    role,
                    content,
                    sources,
                    verification,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    chat_id,
                    role,
                    content,
                    serialized_sources,
                    serialized_verification,
                    now,
                ),
            )

            connection.execute(
                """
                UPDATE chats
                SET updated_at = ?
                WHERE id = ?
                """,
                (
                    now,
                    chat_id,
                ),
            )

            connection.commit()

            return {
                "id": cursor.lastrowid,
                "chat_id": chat_id,
                "role": role,
                "content": content,
                "sources": sources or [],
                "verification": verification,
                "created_at": now,
            }

    def update_title(
        self,
        chat_id: str,
        title: str,
    ):

        now = self._now()

        with self._connect() as connection:

            connection.execute(
                """
                UPDATE chats
                SET
                    title = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    title,
                    now,
                    chat_id,
                ),
            )

            connection.commit()

    def delete_chat(
        self,
        chat_id: str,
        user_id: str | None = None,
    ) -> bool:

        query = "DELETE FROM chats WHERE id = ?"
        params: tuple = (chat_id,)

        if user_id is not None:
            query += " AND user_id = ?"
            params = (chat_id, user_id)

        with self._connect() as connection:

            connection.execute(
                "PRAGMA foreign_keys = ON"
            )

            cursor = connection.execute(query, params)

            connection.commit()

            return cursor.rowcount > 0

    def claim_orphaned_chats(self, user_id: str) -> int:
        """
        One-time migration helper: pre-auth chats (created before this
        system existed, user_id=NULL) become usable again by attaching
        them to the first real user who ever registers, rather than
        being deleted or left permanently inaccessible.
        """

        with self._connect() as connection:

            cursor = connection.execute(
                "UPDATE chats SET user_id = ? WHERE user_id IS NULL",
                (user_id,),
            )

            connection.commit()

            return cursor.rowcount

    def delete_all_chats(self):

        with self._connect() as connection:

            connection.execute(
                "PRAGMA foreign_keys = ON"
            )

            connection.execute(
                "DELETE FROM messages"
            )

            connection.execute(
                "DELETE FROM chats"
            )

            connection.commit()

    def add_feedback(
        self,
        chat_id: str,
        message_id: int,
        rating: str,
        reason: str | None = None,
        comment: str | None = None,
    ):

        now = self._now()

        with self._connect() as connection:

            cursor = connection.execute(
                """
                INSERT INTO feedback (
                    chat_id,
                    message_id,
                    rating,
                    reason,
                    comment,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    chat_id,
                    message_id,
                    rating,
                    reason,
                    comment,
                    now,
                ),
            )

            connection.commit()

            return {
                "id": cursor.lastrowid,
                "chat_id": chat_id,
                "message_id": message_id,
                "rating": rating,
                "reason": reason,
                "comment": comment,
                "created_at": now,
            }