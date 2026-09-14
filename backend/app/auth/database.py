import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..chat.database import DATABASE_PATH
from ..db_utils import ensure_column


class UserDatabase:
    """
    Persists users in the same guc_friend.db file as everything else --
    mirrors ChatDatabase/MemoryDatabase's exact _connect()/idempotent-
    migration pattern rather than introducing a new one.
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
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

            ensure_column(connection, "users", "role", "role TEXT NOT NULL DEFAULT 'user'")

            connection.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def count_users(self) -> int:

        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS n FROM users").fetchone()

        return row["n"]

    def create_user(self, email: str, password_hash: str, role: str = "user") -> dict:

        user_id = str(uuid.uuid4())
        now = self._now()

        with self._connect() as connection:

            try:
                connection.execute(
                    """
                    INSERT INTO users (id, email, password_hash, role, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, email, password_hash, role, now, now),
                )
            except sqlite3.IntegrityError:
                raise ValueError("An account with this email already exists.")

            connection.commit()

        return {
            "id": user_id,
            "email": email,
            "password_hash": password_hash,
            "role": role,
            "created_at": now,
            "updated_at": now,
        }

    def get_user_by_email(self, email: str) -> dict | None:

        with self._connect() as connection:
            row = connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        return dict(row) if row is not None else None

    def get_user_by_id(self, user_id: str) -> dict | None:

        with self._connect() as connection:
            row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

        return dict(row) if row is not None else None
