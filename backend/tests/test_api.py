"""
API contract tests against the real FastAPI app via TestClient.

These hit the real ChatService/ChatDatabase (the actual guc_friend.db),
so every test that creates a chat cleans it up in teardown to avoid
polluting real chat history.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture
def new_chat():
    response = client.post("/chats", json={"title": "pytest-temp"})
    chat = response.json()

    yield chat

    client.delete(f"/chats/{chat['id']}")


def test_root():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["status"] == "online"


def test_health():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_create_chat(new_chat):
    assert new_chat["title"] == "pytest-temp"
    assert new_chat["id"]
    assert new_chat["created_at"]


def test_list_chats_includes_created(new_chat):
    response = client.get("/chats")

    ids = [c["id"] for c in response.json()["chats"]]

    assert new_chat["id"] in ids


def test_get_chat(new_chat):
    response = client.get(f"/chats/{new_chat['id']}")

    assert response.status_code == 200
    assert response.json()["messages"] == []


def test_get_nonexistent_chat_returns_404():
    response = client.get("/chats/does-not-exist")

    assert response.status_code == 404


def test_update_chat_title(new_chat):
    response = client.patch(
        f"/chats/{new_chat['id']}",
        json={"title": "renamed"},
    )

    assert response.status_code == 200
    assert response.json()["title"] == "renamed"


def test_update_chat_empty_title_rejected(new_chat):
    response = client.patch(
        f"/chats/{new_chat['id']}",
        json={"title": "   "},
    )

    assert response.status_code == 400


def test_update_nonexistent_chat_returns_404():
    response = client.patch(
        "/chats/does-not-exist",
        json={"title": "x"},
    )

    assert response.status_code == 404


def test_delete_chat():
    created = client.post("/chats", json={"title": "to-delete"}).json()

    response = client.delete(f"/chats/{created['id']}")

    assert response.status_code == 200
    assert client.get(f"/chats/{created['id']}").status_code == 404


def test_delete_nonexistent_chat_returns_404():
    response = client.delete("/chats/does-not-exist")

    assert response.status_code == 404


def test_ask_empty_question_returns_400():
    response = client.post(
        "/ask",
        json={"question": "   ", "history": []},
    )

    assert response.status_code == 400
