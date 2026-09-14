"""
Pure unit tests for ChatDatabase against a temp SQLite file.
No network, no LLM, no shared state with the real guc_friend.db.
"""

import sqlite3
import time

import pytest

from app.chat.database import ChatDatabase


@pytest.fixture
def db(tmp_path):
    return ChatDatabase(db_path=tmp_path / "test.db")


def test_create_chat(db):
    chat = db.create_chat(title="Test Chat")

    assert chat["title"] == "Test Chat"
    assert chat["id"]
    assert chat["created_at"] == chat["updated_at"]


def test_create_chat_default_title(db):
    chat = db.create_chat()

    assert chat["title"] == "New Chat"


def test_get_chat_returns_none_for_missing(db):
    assert db.get_chat("nonexistent") is None


def test_get_chat_includes_empty_messages(db):
    chat = db.create_chat()

    fetched = db.get_chat(chat["id"])

    assert fetched["messages"] == []


def test_list_chats_empty(db):
    assert db.get_chats() == []


def test_list_chats_ordered_by_updated_at_desc(db):
    chat_a = db.create_chat(title="A")
    time.sleep(0.02)
    chat_b = db.create_chat(title="B")
    time.sleep(0.02)

    # Touch chat_a so it becomes the most recently updated.
    db.add_message(chat_id=chat_a["id"], role="user", content="hi")

    chats = db.get_chats()

    assert chats[0]["id"] == chat_a["id"]
    assert chats[1]["id"] == chat_b["id"]


def test_add_message_persists_in_order(db):
    chat = db.create_chat()

    db.add_message(chat_id=chat["id"], role="user", content="first")
    db.add_message(chat_id=chat["id"], role="assistant", content="second")

    fetched = db.get_chat(chat["id"])

    assert [m["content"] for m in fetched["messages"]] == ["first", "second"]
    assert [m["role"] for m in fetched["messages"]] == ["user", "assistant"]


def test_add_message_updates_chat_timestamp(db):
    chat = db.create_chat()
    original_updated_at = chat["updated_at"]

    time.sleep(0.02)
    db.add_message(chat_id=chat["id"], role="user", content="hi")

    fetched = db.get_chat(chat["id"])

    assert fetched["updated_at"] > original_updated_at


def test_update_title(db):
    chat = db.create_chat(title="Old")

    db.update_title(chat_id=chat["id"], title="New")

    fetched = db.get_chat(chat["id"])

    assert fetched["title"] == "New"


def test_delete_chat_returns_true_and_removes_it(db):
    chat = db.create_chat()

    assert db.delete_chat(chat["id"]) is True
    assert db.get_chat(chat["id"]) is None


def test_delete_chat_returns_false_for_missing(db):
    assert db.delete_chat("nonexistent") is False


def test_delete_chat_cascades_messages(db, tmp_path):
    chat = db.create_chat()
    db.add_message(chat_id=chat["id"], role="user", content="hi")

    db.delete_chat(chat["id"])

    connection = sqlite3.connect(str(tmp_path / "test.db"))
    count = connection.execute(
        "SELECT COUNT(*) FROM messages WHERE chat_id = ?",
        (chat["id"],),
    ).fetchone()[0]
    connection.close()

    assert count == 0


def test_delete_all_chats(db):
    db.create_chat()
    db.create_chat()

    db.delete_all_chats()

    assert db.get_chats() == []


def test_message_sources_persist_and_reload(db):
    """
    Regression test: assistant message sources must survive being
    reloaded from the database, not just be returned in the immediate
    /ask response. (Sources were silently lost on reload before the
    `sources` column existed.)
    """

    chat = db.create_chat()

    sources = [
        {"document": "Remarking regulations (2).pdf", "page": 1},
        {"document": "Remarking regulations (2).pdf", "page": 2},
    ]

    db.add_message(
        chat_id=chat["id"],
        role="assistant",
        content="Here are the remarking regulations.",
        sources=sources,
    )

    fetched = db.get_chat(chat["id"])

    assert fetched["messages"][0]["sources"] == sources


def test_message_without_sources_returns_empty_list(db):
    chat = db.create_chat()

    db.add_message(chat_id=chat["id"], role="user", content="hi")

    fetched = db.get_chat(chat["id"])

    assert fetched["messages"][0]["sources"] == []


def test_migration_adds_sources_column_to_pre_existing_db(tmp_path):
    """
    A database created before the `sources` column existed must not
    break, and must gain the column, on the next startup.
    """

    db_path = tmp_path / "legacy.db"

    connection = sqlite3.connect(str(db_path))
    connection.execute(
        """
        CREATE TABLE chats (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.commit()
    connection.close()

    legacy_db = ChatDatabase(db_path=db_path)
    chat = legacy_db.create_chat()

    legacy_db.add_message(
        chat_id=chat["id"],
        role="assistant",
        content="answer",
        sources=[{"document": "x.pdf", "page": 1}],
    )

    fetched = legacy_db.get_chat(chat["id"])

    assert fetched["messages"][0]["sources"] == [{"document": "x.pdf", "page": 1}]
