import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture
def chat_with_message():
    """Real chat + message via /ask, cleaned up after the test."""

    response = client.post(
        "/ask",
        json={"question": "hi", "history": []},
    )
    body = response.json()

    yield body["chat_id"], body["message_id"]

    client.delete(f"/chats/{body['chat_id']}")


def test_submit_positive_feedback(chat_with_message):
    chat_id, message_id = chat_with_message

    response = client.post(
        "/feedback",
        json={"chat_id": chat_id, "message_id": message_id, "rating": "up"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["rating"] == "up"
    assert body["chat_id"] == chat_id
    assert body["message_id"] == message_id


def test_submit_negative_feedback_with_reason(chat_with_message):
    chat_id, message_id = chat_with_message

    response = client.post(
        "/feedback",
        json={
            "chat_id": chat_id,
            "message_id": message_id,
            "rating": "down",
            "reason": "Wrong source",
            "comment": "Not quite right",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["reason"] == "Wrong source"
    assert body["comment"] == "Not quite right"


def test_invalid_rating_rejected(chat_with_message):
    chat_id, message_id = chat_with_message

    response = client.post(
        "/feedback",
        json={"chat_id": chat_id, "message_id": message_id, "rating": "sideways"},
    )

    assert response.status_code == 400


def test_feedback_for_nonexistent_chat_returns_404():
    response = client.post(
        "/feedback",
        json={"chat_id": "does-not-exist", "message_id": 1, "rating": "up"},
    )

    assert response.status_code == 404
