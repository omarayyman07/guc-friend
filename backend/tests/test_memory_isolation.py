"""
Phase 11, Section 22: the explicit cross-user memory isolation proof.
Two existing tests in test_authorization.py already cover DELETE and
GET /memory cross-user (via the real HTTP API) -- this file covers what
they don't: the new PATCH endpoint, unauthenticated access, memory-ID
enumeration, and -- per Section 22's explicit instruction not to rely
only on application-level assumptions -- the actual retriever/database
query path directly (a semantically near-identical memory belonging to
another user must never surface, even when cosine similarity alone
would say it's the closest match in the whole table).

Uses the same real-two-user pattern test_authorization.py established.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.ingestion.embeddings import EmbeddingModel
from app.main import app, memory_service

client = TestClient(app)


def _register_and_login() -> dict:
    email = f"pytest-memiso-{uuid.uuid4().hex[:12]}@guc-friend.test"
    password = "correct-horse-battery"

    register_response = client.post("/auth/register", json={"email": email, "password": password})
    assert register_response.status_code == 201

    user_id = register_response.json()["user"]["id"]
    token = register_response.json()["access_token"]

    return {"user_id": user_id, "headers": {"Authorization": f"Bearer {token}"}}


@pytest.fixture(scope="module")
def embedding_model():
    return EmbeddingModel()


def test_unauthenticated_requests_cannot_list_memory(real_auth):
    # real_auth clears the session-wide fixture-user override (Phase 7's
    # tests/conftest.py) so this call is genuinely unauthenticated.
    response = client.get("/memory")

    assert response.status_code == 401


def test_unauthenticated_requests_cannot_delete_memory(real_auth):
    response = client.delete("/memory/some-id")

    assert response.status_code == 401


def test_unauthenticated_requests_cannot_patch_memory(real_auth):
    response = client.patch("/memory/some-id", json={"memory": "x"})

    assert response.status_code == 401


def test_user_cannot_patch_another_users_memory(real_auth):
    user_a = _register_and_login()
    user_b = _register_and_login()

    seeded = memory_service.database.create_memory(
        user_id=user_a["user_id"],
        category="semantic",
        memory="A's private fact.",
        embedding=[0.1, 0.2, 0.3],
        importance="HIGH",
        confidence=0.9,
    )

    try:
        response = client.patch(
            f"/memory/{seeded['id']}", json={"memory": "tampered"}, headers=user_b["headers"]
        )
        assert response.status_code == 404

        # Unchanged under A.
        a_memories = client.get("/memory", headers=user_a["headers"]).json()
        match = next(item for item in a_memories if item["id"] == seeded["id"])
        assert match["memory"] == "A's private fact."
    finally:
        memory_service.delete_memory(user_a["user_id"], seeded["id"])


def test_memory_id_enumeration_cannot_confirm_existence(real_auth):
    """
    A client probing a real memory id belonging to someone else gets
    the exact same 404 a nonexistent id would -- indistinguishable,
    same "mismatched owner looks like not found" guarantee Phase 7
    already established for chats.
    """

    user_a = _register_and_login()
    user_b = _register_and_login()

    seeded = memory_service.database.create_memory(
        user_id=user_a["user_id"],
        category="semantic",
        memory="A's enumerable fact.",
        embedding=[0.1, 0.2, 0.3],
        importance="HIGH",
        confidence=0.9,
    )

    try:
        real_id_response = client.delete(f"/memory/{seeded['id']}", headers=user_b["headers"])
        fake_id_response = client.delete("/memory/00000000-0000-0000-0000-000000000000", headers=user_b["headers"])

        assert real_id_response.status_code == fake_id_response.status_code == 404
        # Same shape and message -- request_id legitimately differs per request.
        assert real_id_response.json()["error"]["message"] == fake_id_response.json()["error"]["message"]
        assert set(real_id_response.json()["error"].keys()) == set(fake_id_response.json()["error"].keys())
    finally:
        memory_service.delete_memory(user_a["user_id"], seeded["id"])


def test_retriever_never_crosses_user_boundary_even_for_a_near_identical_semantic_match(embedding_model):
    """
    Section 22's explicit instruction: test the actual database/
    retrieval path directly, not just the API. User B has NO memories
    at all; user A has one that is an almost word-for-word semantic
    match for user B's question. If retrieval were not properly scoped
    by user_id at the query level, this would be the single most likely
    case to leak -- cosine similarity alone would rank it first.
    """

    user_a_id = f"isolation-test-user-a-{uuid.uuid4().hex[:8]}"
    user_b_id = f"isolation-test-user-b-{uuid.uuid4().hex[:8]}"

    text = "The student is a Computer Engineering major in their third year."
    memory_service.database.create_memory(
        user_id=user_a_id,
        category="profile",
        memory=text,
        embedding=embedding_model.embed_query(text),
        importance="HIGH",
        confidence=0.95,
    )

    try:
        context = memory_service.retriever.retrieve(
            user_b_id, "What year is the Computer Engineering major student in?", min_relevance=0.0
        )

        assert context.memories == []
    finally:
        for row in memory_service.database.get_active_memories(user_a_id):
            memory_service.database.delete_memory(user_a_id, row["id"])


def test_dedup_search_never_matches_across_users(embedding_model):
    """The extractor's own dedup/conflict search (find_similar) must be just as user-scoped as question-relevance retrieval."""

    user_a_id = f"isolation-test-user-a-{uuid.uuid4().hex[:8]}"
    user_b_id = f"isolation-test-user-b-{uuid.uuid4().hex[:8]}"

    text = "The student prefers concise answers."
    memory_service.database.create_memory(
        user_id=user_a_id,
        category="preference",
        memory=text,
        embedding=embedding_model.embed_query(text),
        importance="MEDIUM",
        confidence=0.8,
    )

    try:
        candidates = memory_service.retriever.find_similar(user_b_id, text, min_similarity=0.0)

        assert candidates == []
    finally:
        for row in memory_service.database.get_active_memories(user_a_id):
            memory_service.database.delete_memory(user_a_id, row["id"])
