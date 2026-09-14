"""
Shared SQLite migration helper. Every per-domain database class
(ChatDatabase, MemoryDatabase, UserDatabase) uses the same
_connect()-context-manager + idempotent-migration pattern; this is the
one piece of that pattern worth factoring out, since "add this column
if it isn't already there" was otherwise re-derived six lines at a time
per table. Deliberately not a bigger migration framework (no Alembic) --
see CLAUDE.md's Phase 7 notes for why.
"""

import sqlite3


def ensure_column(connection: sqlite3.Connection, table: str, column: str, ddl: str) -> None:

    existing_columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}

    if column not in existing_columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")
