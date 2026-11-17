"""
Local sync state (%LOCALAPPDATA%\\GUCFriendMailAgent\\state.db): which
EWS items were already uploaded, the high-water mark, the history window
start, and the lockout-guard flag. Contains ids and timestamps only --
no email content and no credentials.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class StateStore:

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS processed (external_id TEXT PRIMARY KEY, uploaded_at TEXT NOT NULL)"
            )
            connection.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)")
            connection.commit()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(str(self.path))
        try:
            yield connection
        finally:
            connection.close()

    # ---- processed ids ------------------------------------------------

    def is_processed(self, external_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute("SELECT 1 FROM processed WHERE external_id = ?", (external_id,)).fetchone()
        return row is not None

    def mark_processed(self, external_ids: list[str]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.executemany(
                "INSERT OR IGNORE INTO processed (external_id, uploaded_at) VALUES (?, ?)",
                [(external_id, now) for external_id in external_ids],
            )
            connection.commit()

    def processed_count(self) -> int:
        with self._connect() as connection:
            return connection.execute("SELECT COUNT(*) FROM processed").fetchone()[0]

    # ---- key/value ----------------------------------------------------

    def _get(self, key: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def _set(self, key: str, value: str | None) -> None:
        with self._connect() as connection:
            connection.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, value))
            connection.commit()

    def _get_time(self, key: str) -> datetime | None:
        value = self._get(key)
        return datetime.fromisoformat(value) if value else None

    def high_water_mark(self) -> datetime | None:
        return self._get_time("high_water_mark")

    def set_high_water_mark(self, value: datetime) -> None:
        self._set("high_water_mark", value.isoformat())

    def window_start(self) -> datetime | None:
        return self._get_time("window_start")

    def set_window_start(self, value: datetime) -> None:
        self._set("window_start", value.isoformat())

    def needs_reconnect(self) -> bool:
        return self._get("needs_reconnect") == "1"

    def set_needs_reconnect(self, value: bool) -> None:
        self._set("needs_reconnect", "1" if value else "0")

    def last_sync(self) -> str | None:
        return self._get("last_sync")

    def set_last_sync(self, value: str) -> None:
        self._set("last_sync", value)

    def token_revoked(self) -> bool:
        return self._get("token_revoked") == "1"

    def set_token_revoked(self, value: bool) -> None:
        self._set("token_revoked", "1" if value else "0")
