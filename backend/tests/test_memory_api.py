"""
GET/DELETE /memory endpoint tests via the real FastAPI app (TestClient).
No Groq calls needed -- these seed memories directly through the app's
real memory_service (same database the API reads from) rather than
going through /ask, keeping this fast and quota-free.

Every memory created here is deleted in teardown so the suite never
pollutes the real guc_friend.db.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app, memory_service

from conftest import TEST_USER_ID

client = TestClient(app)


@pytest.fixture
def cleanup_memories():
    memory_ids = []

    yield memory_ids

    for memory_id in memory_ids:
        memory_service.delete_memory(TEST_USER_ID, memory_id)


def _seed(cleanup_memories, memory="Test memory fact.", importance="HIGH", confidence=0.9):
    row = memory_service.database.create_memory(
        user_id=TEST_USER_ID,
        category="semantic",
        memory=memory,
        embedding=[0.1, 0.2, 0.3],
        importance=importance,
        confidence=confidence,
    )

    cleanup_memories.append(row["id"])

    return row


def test_list_memory_includes_seeded_fact(cleanup_memories):
    seeded = _seed(cleanup_memories, memory="User is a Computer Engineering major.")

    response = client.get("/memory")

    assert response.status_code == 200
    body = response.json()

    assert any(item["id"] == seeded["id"] for item in body)
    match = next(item for item in body if item["id"] == seeded["id"])
    assert match["memory"] == "User is a Computer Engineering major."
    assert match["importance"] == "HIGH"


def test_list_memory_never_exposes_user_id_field(cleanup_memories):
    _seed(cleanup_memories)

    body = client.get("/memory").json()

    assert all("user_id" not in item for item in body)


def test_patch_memory_updates_text_and_marks_it_explicit(cleanup_memories):
    seeded = _seed(cleanup_memories, memory="User prefers Java.", confidence=0.5)

    response = client.patch(f"/memory/{seeded['id']}", json={"memory": "User prefers Python."})

    assert response.status_code == 200
    body = response.json()
    assert body["memory"] == "User prefers Python."
    assert body["source"] == "explicit"
    # A direct user edit is explicit -- confidence floors up even if it started low.
    assert body["confidence"] >= 0.75


def test_patch_memory_importance_only_leaves_text_unchanged(cleanup_memories):
    seeded = _seed(cleanup_memories, memory="User prefers concise answers.", importance="LOW")

    response = client.patch(f"/memory/{seeded['id']}", json={"importance": "HIGH"})

    assert response.status_code == 200
    body = response.json()
    assert body["memory"] == "User prefers concise answers."
    assert body["importance"] == "HIGH"


def test_patch_nonexistent_memory_returns_404():
    response = client.patch("/memory/does-not-exist", json={"memory": "x"})

    assert response.status_code == 404


def test_patch_memory_with_no_fields_returns_400(cleanup_memories):
    seeded = _seed(cleanup_memories)

    response = client.patch(f"/memory/{seeded['id']}", json={})

    assert response.status_code == 400


def test_delete_one_memory(cleanup_memories):
    seeded = _seed(cleanup_memories)

    response = client.delete(f"/memory/{seeded['id']}")
    assert response.status_code == 200

    body = client.get("/memory").json()
    assert not any(item["id"] == seeded["id"] for item in body)

    # Already deleted -- don't double-delete in teardown.
    cleanup_memories.remove(seeded["id"])


def test_delete_nonexistent_memory_returns_404():
    response = client.delete("/memory/does-not-exist")

    assert response.status_code == 404


def test_delete_all_memory_clears_everything(cleanup_memories):
    first = _seed(cleanup_memories, memory="Fact one.")
    second = _seed(cleanup_memories, memory="Fact two.")

    response = client.delete("/memory")
    assert response.status_code == 200
    assert response.json()["count"] >= 2

    body = client.get("/memory").json()
    assert not any(item["id"] in {first["id"], second["id"]} for item in body)

    # Already deleted -- don't double-delete in teardown.
    cleanup_memories.clear()
