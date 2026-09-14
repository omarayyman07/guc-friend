"""
The most important test file in Phase 7: proves user A cannot read,
rename, delete, or otherwise touch user B's chats, messages, or
memories -- via the real HTTP API with two real, distinct authenticated
users (not the shared test identity every other file runs as).

A mismatched owner is deliberately indistinguishable from "doesn't
exist" throughout this API (404, never 403) -- see app/chat/database.py
-- so a client can't even confirm another user's resource exists.
"""

import uuid

from fastapi.testclient import TestClient

from app.main import app, memory_service

client = TestClient(app)


def _register_and_login() -> dict:
    email = f"pytest-auth-{uuid.uuid4().hex[:12]}@guc-friend.test"
    password = "correct-horse-battery"

    register_response = client.post("/auth/register", json={"email": email, "password": password})
    assert register_response.status_code == 201

    user_id = register_response.json()["user"]["id"]
    token = register_response.json()["access_token"]

    return {"user_id": user_id, "headers": {"Authorization": f"Bearer {token}"}}


def test_user_cannot_read_another_users_chat(real_auth):
    user_a = _register_and_login()
    user_b = _register_and_login()

    created = client.post("/chats", json={"title": "A's private chat"}, headers=user_a["headers"])
    assert created.status_code == 200
    chat_id = created.json()["id"]

    try:
        response = client.get(f"/chats/{chat_id}", headers=user_b["headers"])
        assert response.status_code == 404
    finally:
        client.delete(f"/chats/{chat_id}", headers=user_a["headers"])


def test_user_cannot_rename_another_users_chat(real_auth):
    user_a = _register_and_login()
    user_b = _register_and_login()

    chat_id = client.post("/chats", json={"title": "Original"}, headers=user_a["headers"]).json()["id"]

    try:
        response = client.patch(f"/chats/{chat_id}", json={"title": "Hijacked"}, headers=user_b["headers"])
        assert response.status_code == 404

        # Confirm the title was actually untouched, not just that the
        # response code looked right.
        still_a = client.get(f"/chats/{chat_id}", headers=user_a["headers"])
        assert still_a.json()["title"] == "Original"
    finally:
        client.delete(f"/chats/{chat_id}", headers=user_a["headers"])


def test_user_cannot_delete_another_users_chat(real_auth):
    user_a = _register_and_login()
    user_b = _register_and_login()

    chat_id = client.post("/chats", json={"title": "A's chat"}, headers=user_a["headers"]).json()["id"]

    try:
        response = client.delete(f"/chats/{chat_id}", headers=user_b["headers"])
        assert response.status_code == 404

        # Still there, still owned by A.
        still_there = client.get(f"/chats/{chat_id}", headers=user_a["headers"])
        assert still_there.status_code == 200
    finally:
        client.delete(f"/chats/{chat_id}", headers=user_a["headers"])


def test_users_chat_list_never_includes_another_users_chats(real_auth):
    user_a = _register_and_login()
    user_b = _register_and_login()

    a_chat = client.post("/chats", json={"title": "A only"}, headers=user_a["headers"]).json()
    b_chat = client.post("/chats", json={"title": "B only"}, headers=user_b["headers"]).json()

    try:
        a_ids = {chat["id"] for chat in client.get("/chats", headers=user_a["headers"]).json()["chats"]}
        b_ids = {chat["id"] for chat in client.get("/chats", headers=user_b["headers"]).json()["chats"]}

        assert a_chat["id"] in a_ids and a_chat["id"] not in b_ids
        assert b_chat["id"] in b_ids and b_chat["id"] not in a_ids
    finally:
        client.delete(f"/chats/{a_chat['id']}", headers=user_a["headers"])
        client.delete(f"/chats/{b_chat['id']}", headers=user_b["headers"])


def test_cannot_ask_into_another_users_chat_via_id_manipulation(real_auth):
    """
    User B supplying user A's real chat_id in an /ask request must be
    rejected before any generation happens -- proven by the fact this
    fails fast with 404, not by waiting on a real LLM call.
    """

    user_a = _register_and_login()
    user_b = _register_and_login()

    chat_id = client.post("/chats", json={"title": "A's chat"}, headers=user_a["headers"]).json()["id"]

    try:
        response = client.post(
            "/ask",
            json={"chat_id": chat_id, "question": "Hi", "history": []},
            headers=user_b["headers"],
        )
        assert response.status_code == 404
    finally:
        client.delete(f"/chats/{chat_id}", headers=user_a["headers"])


def test_user_cannot_delete_another_users_memory(real_auth):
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
        response = client.delete(f"/memory/{seeded['id']}", headers=user_b["headers"])
        assert response.status_code == 404

        # Still there under A.
        a_memories = client.get("/memory", headers=user_a["headers"]).json()
        assert any(item["id"] == seeded["id"] for item in a_memories)
    finally:
        memory_service.delete_memory(user_a["user_id"], seeded["id"])


def test_users_memory_list_never_includes_another_users_memory(real_auth):
    user_a = _register_and_login()
    user_b = _register_and_login()

    seeded = memory_service.database.create_memory(
        user_id=user_a["user_id"],
        category="semantic",
        memory="A's other private fact.",
        embedding=[0.1, 0.2, 0.3],
        importance="HIGH",
        confidence=0.9,
    )

    try:
        b_memories = client.get("/memory", headers=user_b["headers"]).json()
        assert not any(item["id"] == seeded["id"] for item in b_memories)
    finally:
        memory_service.delete_memory(user_a["user_id"], seeded["id"])
