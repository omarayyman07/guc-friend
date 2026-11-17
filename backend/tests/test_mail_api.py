"""Mail API: pilot gate, ingest-token auth (and its narrow scope), delete-all, cross-user isolation. TestClient, no Groq."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app, mail_service
from tests.conftest import TEST_USER, TEST_USER_ID

client = TestClient(app)

EMAIL = {
    "external_id": "ews-api-1",
    "subject": "CSEN 401 Quiz 2 rescheduled",
    "sender_name": "Dr. Hany",
    "sender_email": "hany@guc.edu.eg",
    "received_at": "2026-11-03T09:30:00Z",
    "body_text": "Quiz 2 for CSEN 401 is moved to Sunday 9 November at 10:00 in room C7.301.",
    "attachments": [],
}


@pytest.fixture
def allow(monkeypatch):
    """Allowlist the given account emails for the duration of one test; always cleans up mail data."""

    allowed = set()
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", allowed)
    touched = []

    def _allow(email, user_id):
        allowed.add(email.lower())
        touched.append(user_id)

    yield _allow

    for user_id in touched:
        mail_service.delete_all(user_id)
        mail_service.database.revoke_tokens(user_id)


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_status_unavailable_when_not_allowlisted(monkeypatch):
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", set())
    response = client.get("/mail/status")
    assert response.status_code == 200
    assert response.json() == {"available": False}
    assert client.post("/mail/token").status_code == 403


def test_token_create_and_ping(allow):
    allow(TEST_USER.email, TEST_USER_ID)
    token = client.post("/mail/token").json()["token"]
    assert token.startswith("gfm_")
    assert client.get("/mail/ingest/ping", headers=_bearer(token)).json() == {"ok": True}
    status = client.get("/mail/status").json()
    assert status["available"] is True and status["token_active"] is True
    assert "token" not in status


def test_ingest_requires_token():
    assert client.post("/mail/ingest", json={"emails": [EMAIL]}).status_code == 401
    assert client.post("/mail/ingest", json={"emails": [EMAIL]}, headers=_bearer("gfm_bogus")).status_code == 401


def test_jwt_rejected_on_ingest(allow, real_auth):
    email = f"mail-jwt-{uuid.uuid4().hex[:8]}@guc-friend.test"
    registered = client.post("/auth/register", json={"email": email, "password": "pilot-password-123"}).json()
    jwt = registered["access_token"]
    allow(email, registered["user"]["id"])
    response = client.post("/mail/ingest", json={"emails": [EMAIL]}, headers=_bearer(jwt))
    assert response.status_code == 401


def test_ingest_token_rejected_on_chats_route(allow, real_auth):
    allow(TEST_USER.email, TEST_USER_ID)
    from app.main import mail_service as service
    token = service.database.create_token(TEST_USER_ID)
    assert client.get("/chats", headers=_bearer(token)).status_code == 401
    assert client.get("/mail/status", headers=_bearer(token)).status_code == 401


def test_ingest_then_delete_all_revokes_token(allow):
    allow(TEST_USER.email, TEST_USER_ID)
    token = client.post("/mail/token").json()["token"]

    first = client.post("/mail/ingest", json={"emails": [EMAIL]}, headers=_bearer(token))
    assert first.status_code == 200 and first.json() == {"accepted": 1, "duplicates": 0}
    again = client.post("/mail/ingest", json={"emails": [EMAIL]}, headers=_bearer(token))
    assert again.json() == {"accepted": 0, "duplicates": 1}
    assert client.get("/mail/status").json()["message_count"] == 1

    deleted = client.delete("/mail")
    assert deleted.status_code == 200 and deleted.json()["deleted_messages"] == 1
    assert client.get("/mail/status").json()["message_count"] == 0
    assert client.get("/mail/ingest/ping", headers=_bearer(token)).status_code == 401


def test_revoke_token_endpoint(allow):
    allow(TEST_USER.email, TEST_USER_ID)
    token = client.post("/mail/token").json()["token"]
    assert client.delete("/mail/token").status_code == 200
    assert client.get("/mail/ingest/ping", headers=_bearer(token)).status_code == 401


def test_two_users_isolated_via_api(allow, real_auth):
    users = []
    for _ in range(2):
        email = f"mail-iso-{uuid.uuid4().hex[:8]}@guc-friend.test"
        body = client.post("/auth/register", json={"email": email, "password": "pilot-password-123"}).json()
        allow(email, body["user"]["id"])
        users.append({"id": body["user"]["id"], "headers": _bearer(body["access_token"])})

    a, b = users
    token_a = client.post("/mail/token", headers=a["headers"]).json()["token"]
    assert client.post("/mail/ingest", json={"emails": [EMAIL]}, headers=_bearer(token_a)).json()["accepted"] == 1

    assert client.get("/mail/status", headers=b["headers"]).json()["message_count"] == 0
    assert mail_service.search(b["id"], "When is the CSEN 401 quiz 2?").citations == []
    assert mail_service.search(a["id"], "When is the CSEN 401 quiz 2?").citations

    # B deleting "all my mail" leaves A's mail untouched.
    client.delete("/mail", headers=b["headers"])
    assert client.get("/mail/status", headers=a["headers"]).json()["message_count"] == 1


def test_oversize_batch_rejected_422(allow):
    allow(TEST_USER.email, TEST_USER_ID)
    token = client.post("/mail/token").json()["token"]
    emails = [{**EMAIL, "external_id": f"ews-{i}"} for i in range(21)]
    assert client.post("/mail/ingest", json={"emails": emails}, headers=_bearer(token)).status_code == 422
    huge = {**EMAIL, "body_text": "x" * 50_001}
    assert client.post("/mail/ingest", json={"emails": [huge]}, headers=_bearer(token)).status_code == 422
