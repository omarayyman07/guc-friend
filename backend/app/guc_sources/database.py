"""
Storage for CMS and student-portal data, in guc_friend.db (on /data).

Never in chroma_db/ or knowledge_index.db: those are rebuilt from the
release on every boot, so anything written there at runtime would vanish.

Per-user rows (portal items, CMS announcements, file links, last connect)
are always read and deleted by user_id. CMS file text is stored once per
download path and reused, but a user only ever reaches the files their
own course page listed (guc_user_files) -- CMS pages may differ by group.

No GUC credential of any kind is stored here.
"""

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from ..chat.database import DATABASE_PATH


class GucSourcesDatabase:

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
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS guc_connections (
                    user_id TEXT PRIMARY KEY,
                    last_connect_at TEXT NOT NULL,
                    last_status TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS guc_user_chunks (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    item_date TEXT,
                    course_code TEXT,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    embedding BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS guc_cms_files (
                    path TEXT PRIMARY KEY,
                    course_code TEXT,
                    course_name TEXT,
                    title TEXT NOT NULL,
                    type_label TEXT,
                    week TEXT,
                    stored_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS guc_cms_file_chunks (
                    id TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    embedding BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS guc_user_files (
                    user_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    PRIMARY KEY (user_id, path)
                );
                CREATE INDEX IF NOT EXISTS idx_guc_user_chunks_user ON guc_user_chunks(user_id, source);
                CREATE INDEX IF NOT EXISTS idx_guc_file_chunks_path ON guc_cms_file_chunks(path);
                CREATE INDEX IF NOT EXISTS idx_guc_user_files_user ON guc_user_files(user_id);
                """
            )
            connection.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    # ---- per-user chunks ---------------------------------------------

    def replace_user_chunks(self, user_id: str, source: str, rows: list[dict]) -> int:
        with self._connect() as connection:
            connection.execute("DELETE FROM guc_user_chunks WHERE user_id = ? AND source = ?", (user_id, source))
            connection.executemany(
                """
                INSERT INTO guc_user_chunks
                    (id, user_id, source, kind, title, item_date, course_code, chunk_index, text, embedding)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (str(uuid.uuid4()), user_id, source, row["kind"], row["title"], row.get("item_date"),
                     row.get("course_code"), row["chunk_index"], row["text"], row["embedding"])
                    for row in rows
                ],
            )
            connection.commit()
        return len(rows)

    def get_user_chunks(self, user_id: str) -> list[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute(
                "SELECT * FROM guc_user_chunks WHERE user_id = ? ORDER BY source, title, chunk_index", (user_id,)
            ).fetchall()

    # ---- CMS files (shared by path) ----------------------------------

    def known_file_paths(self) -> set[str]:
        with self._connect() as connection:
            return {row["path"] for row in connection.execute("SELECT path FROM guc_cms_files")}

    def store_file(self, meta: dict, chunks: list[tuple[str, bytes]]) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM guc_cms_file_chunks WHERE path = ?", (meta["path"],))
            connection.execute(
                """
                INSERT OR REPLACE INTO guc_cms_files
                    (path, course_code, course_name, title, type_label, week, stored_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (meta["path"], meta.get("course_code"), meta.get("course_name"), meta["title"],
                 meta.get("type_label"), meta.get("week"), self._now()),
            )
            connection.executemany(
                "INSERT INTO guc_cms_file_chunks (id, path, chunk_index, text, embedding) VALUES (?, ?, ?, ?, ?)",
                [(str(uuid.uuid4()), meta["path"], index, text, embedding) for index, (text, embedding) in enumerate(chunks)],
            )
            connection.commit()

    def link_user_files(self, user_id: str, paths: list[str]) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM guc_user_files WHERE user_id = ?", (user_id,))
            connection.executemany(
                "INSERT OR IGNORE INTO guc_user_files (user_id, path) VALUES (?, ?)",
                [(user_id, path) for path in paths],
            )
            connection.commit()

    def linked_paths(self, user_id: str) -> list[str]:
        with self._connect() as connection:
            return [row["path"] for row in connection.execute("SELECT path FROM guc_user_files WHERE user_id = ?", (user_id,))]

    def get_user_file_chunks(self, user_id: str) -> list[sqlite3.Row]:
        with self._connect() as connection:
            return connection.execute(
                """
                SELECT c.path, c.chunk_index, c.text, c.embedding,
                       f.course_code, f.course_name, f.title, f.type_label, f.week
                FROM guc_user_files u
                JOIN guc_cms_files f ON f.path = u.path
                JOIN guc_cms_file_chunks c ON c.path = u.path
                WHERE u.user_id = ?
                ORDER BY c.path, c.chunk_index
                """,
                (user_id,),
            ).fetchall()

    def delete_unlinked_files(self, min_age_seconds: int = 1800) -> int:
        """
        Remove CMS files no user links to -- but only ones stored at least
        min_age_seconds ago: a connect that's still running stores files
        first and links them at the end, so a younger unlinked file may be
        about to be linked by someone else's connect.
        """
        cutoff = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - min_age_seconds, timezone.utc)
        with self._connect() as connection:
            orphans = [row["path"] for row in connection.execute(
                "SELECT path FROM guc_cms_files WHERE path NOT IN (SELECT path FROM guc_user_files) AND stored_at < ?",
                (cutoff.isoformat(),),
            )]
            connection.executemany("DELETE FROM guc_cms_file_chunks WHERE path = ?", [(p,) for p in orphans])
            connection.executemany("DELETE FROM guc_cms_files WHERE path = ?", [(p,) for p in orphans])
            connection.commit()
        return len(orphans)

    # ---- connection / status / delete ----------------------------------

    def set_connection(self, user_id: str, status: str, at: datetime | None = None) -> None:
        stamp = (at or datetime.now(timezone.utc)).isoformat()
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO guc_connections (user_id, last_connect_at, last_status) VALUES (?, ?, ?)",
                (user_id, stamp, status),
            )
            connection.commit()

    def get_connection(self, user_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM guc_connections WHERE user_id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

    def counts(self, user_id: str) -> dict:
        with self._connect() as connection:
            portal = connection.execute(
                "SELECT COUNT(*) FROM guc_user_chunks WHERE user_id = ? AND source = 'portal' AND chunk_index = 0",
                (user_id,),
            ).fetchone()[0]
            files = connection.execute("SELECT COUNT(*) FROM guc_user_files WHERE user_id = ?", (user_id,)).fetchone()[0]
        return {"portal_items": portal, "cms_files": files}

    def delete_user(self, user_id: str) -> dict:
        with self._connect() as connection:
            chunks = connection.execute("DELETE FROM guc_user_chunks WHERE user_id = ?", (user_id,)).rowcount
            links = connection.execute("DELETE FROM guc_user_files WHERE user_id = ?", (user_id,)).rowcount
            connection.execute("DELETE FROM guc_connections WHERE user_id = ?", (user_id,))
            connection.commit()
        return {"chunks": chunks, "file_links": links}
