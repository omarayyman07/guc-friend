"""
Pure SQLite tests for MemoryDatabase -- no network, no LLM. Uses a
temp database file per test (via the same db_path override pattern as
ChatDatabase) so this never touches the real guc_friend.db.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.memory.database import MemoryDatabase


@pytest.fixture
def db(tmp_path):
    return MemoryDatabase(db_path=tmp_path / "test_memory.db")


def test_local_identity_is_created_once_and_reused(db):
    first = db.get_or_create_local_identity()
    second = db.get_or_create_local_identity()

    assert first == second


def test_create_and_list_memory(db):
    db.create_memory(
        user_id="user-a",
        category="semantic",
        memory="User is a Computer Engineering major.",
        embedding=[0.1, 0.2, 0.3],
        importance="HIGH",
        confidence=0.9,
    )

    memories = db.list_memories("user-a")

    assert len(memories) == 1
    assert memories[0]["memory"] == "User is a Computer Engineering major."
    assert memories[0]["status"] == "active"


def test_user_isolation(db):
    db.create_memory(
        user_id="user-a", category="semantic", memory="A's fact",
        embedding=[1.0, 0.0], importance="HIGH", confidence=0.9,
    )
    db.create_memory(
        user_id="user-b", category="semantic", memory="B's fact",
        embedding=[0.0, 1.0], importance="HIGH", confidence=0.9,
    )

    a_memories = db.list_memories("user-a")
    b_memories = db.list_memories("user-b")

    assert len(a_memories) == 1
    assert a_memories[0]["memory"] == "A's fact"
    assert len(b_memories) == 1
    assert b_memories[0]["memory"] == "B's fact"


def test_get_memory_does_not_leak_across_users(db):
    created = db.create_memory(
        user_id="user-a", category="semantic", memory="A's fact",
        embedding=[1.0], importance="HIGH", confidence=0.9,
    )

    assert db.get_memory("user-a", created["id"]) is not None
    assert db.get_memory("user-b", created["id"]) is None


def test_update_memory_keeps_same_id(db):
    created = db.create_memory(
        user_id="user-a", category="episodic", memory="User is taking MATH 301.",
        embedding=[1.0], importance="MEDIUM", confidence=0.7,
    )

    db.update_memory(
        memory_id=created["id"], memory="User is currently enrolled in MATH 301.",
        embedding=[1.0, 1.0], importance="MEDIUM", confidence=0.8,
    )

    memories = db.list_memories("user-a")

    assert len(memories) == 1
    assert memories[0]["id"] == created["id"]
    assert memories[0]["memory"] == "User is currently enrolled in MATH 301."


def test_supersede_memory_excludes_it_from_active_list(db):
    created = db.create_memory(
        user_id="user-a", category="episodic", memory="User is taking MATH 301.",
        embedding=[1.0], importance="MEDIUM", confidence=0.8,
    )

    db.supersede_memory(created["id"])
    db.create_memory(
        user_id="user-a", category="episodic", memory="User dropped MATH 301.",
        embedding=[1.0], importance="MEDIUM", confidence=0.8,
    )

    memories = db.list_memories("user-a")

    assert len(memories) == 1
    assert memories[0]["memory"] == "User dropped MATH 301."


def test_expired_memory_is_excluded_from_active_list(db):
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()

    db.create_memory(
        user_id="user-a", category="episodic", memory="Temporary detail.",
        embedding=[1.0], importance="LOW", confidence=0.6, expires_at=past,
    )

    assert db.list_memories("user-a") == []


def test_non_expired_memory_is_included(db):
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    db.create_memory(
        user_id="user-a", category="episodic", memory="Still relevant.",
        embedding=[1.0], importance="LOW", confidence=0.6, expires_at=future,
    )

    assert len(db.list_memories("user-a")) == 1


def test_delete_memory_requires_ownership(db):
    created = db.create_memory(
        user_id="user-a", category="semantic", memory="A's fact",
        embedding=[1.0], importance="HIGH", confidence=0.9,
    )

    assert db.delete_memory("user-b", created["id"]) is False
    assert db.delete_memory("user-a", created["id"]) is True
    assert db.list_memories("user-a") == []


def test_delete_all_memories_only_affects_that_user(db):
    db.create_memory(
        user_id="user-a", category="semantic", memory="A1", embedding=[1.0],
        importance="HIGH", confidence=0.9,
    )
    db.create_memory(
        user_id="user-a", category="semantic", memory="A2", embedding=[1.0],
        importance="HIGH", confidence=0.9,
    )
    db.create_memory(
        user_id="user-b", category="semantic", memory="B1", embedding=[1.0],
        importance="HIGH", confidence=0.9,
    )

    count = db.delete_all_memories("user-a")

    assert count == 2
    assert db.list_memories("user-a") == []
    assert len(db.list_memories("user-b")) == 1


def test_touch_last_used_updates_the_field(db):
    created = db.create_memory(
        user_id="user-a", category="semantic", memory="A fact",
        embedding=[1.0], importance="HIGH", confidence=0.9,
    )

    assert created["last_used_at"] is None

    db.touch_last_used([created["id"]])

    refreshed = db.get_memory("user-a", created["id"])

    assert refreshed["last_used_at"] is not None
