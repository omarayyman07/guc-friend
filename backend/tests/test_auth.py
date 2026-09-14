"""
Real authentication flow: registration, login, invalid credentials,
token validation (missing/malformed/expired), and the protected-
endpoint-without-a-token case. Uses `real_auth` (see conftest.py) to
temporarily disable the session-wide auth override so these exercise
the actual JWT issuance/validation path with real users, not the fixed
test identity every other test runs as.

Every user created here is a distinct row in the real guc_friend.db
(no cleanup helper exists for users -- see known limitations in the
Phase 7 report), so emails are unique per test to avoid collisions
across repeated runs.
"""

import time
import uuid

import jwt
from fastapi.testclient import TestClient

from app.config import JWT_ALGORITHM, JWT_SECRET_KEY
from app.main import app

client = TestClient(app)


def _unique_email() -> str:
    return f"pytest-{uuid.uuid4().hex[:12]}@guc-friend.test"


def test_register_returns_token_and_public_user(real_auth):
    email = _unique_email()

    response = client.post("/auth/register", json={"email": email, "password": "correct-horse-battery"})

    assert response.status_code == 201
    body = response.json()

    assert body["access_token"]
    assert body["user"]["email"] == email
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]


def test_register_duplicate_email_returns_400(real_auth):
    email = _unique_email()

    first = client.post("/auth/register", json={"email": email, "password": "correct-horse-battery"})
    second = client.post("/auth/register", json={"email": email, "password": "a-different-password"})

    assert first.status_code == 201
    assert second.status_code == 400


def test_register_rejects_short_password(real_auth):
    response = client.post("/auth/register", json={"email": _unique_email(), "password": "short"})

    assert response.status_code == 422


def test_register_rejects_invalid_email(real_auth):
    response = client.post("/auth/register", json={"email": "not-an-email", "password": "correct-horse-battery"})

    assert response.status_code == 422


def test_login_with_correct_credentials_returns_token(real_auth):
    email = _unique_email()
    password = "correct-horse-battery"

    client.post("/auth/register", json={"email": email, "password": password})

    response = client.post("/auth/login", json={"email": email, "password": password})

    assert response.status_code == 200
    assert response.json()["access_token"]


def test_login_with_wrong_password_returns_401(real_auth):
    email = _unique_email()

    client.post("/auth/register", json={"email": email, "password": "correct-horse-battery"})

    response = client.post("/auth/login", json={"email": email, "password": "wrong-password"})

    assert response.status_code == 401


def test_login_with_unknown_email_returns_401(real_auth):
    response = client.post("/auth/login", json={"email": _unique_email(), "password": "whatever123"})

    assert response.status_code == 401


def test_valid_token_grants_access_to_protected_endpoint(real_auth):
    email = _unique_email()
    password = "correct-horse-battery"

    client.post("/auth/register", json={"email": email, "password": password})
    token = client.post("/auth/login", json={"email": email, "password": password}).json()["access_token"]

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["email"] == email


def test_protected_endpoint_without_token_returns_401(real_auth):
    response = client.get("/chats")

    assert response.status_code == 401


def test_malformed_token_returns_401(real_auth):
    response = client.get("/chats", headers={"Authorization": "Bearer not-a-real-jwt"})

    assert response.status_code == 401


def test_expired_token_returns_401(real_auth):
    email = _unique_email()
    client.post("/auth/register", json={"email": email, "password": "correct-horse-battery"})

    expired_payload = {
        "sub": "some-user-id",
        "email": email,
        "role": "user",
        "iat": int(time.time()) - 7200,
        "exp": int(time.time()) - 3600,
    }
    expired_token = jwt.encode(expired_payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    response = client.get("/chats", headers={"Authorization": f"Bearer {expired_token}"})

    assert response.status_code == 401


def test_token_for_deleted_or_unknown_user_id_returns_401(real_auth):
    """A structurally valid, unexpired token whose subject doesn't exist must still be rejected."""

    payload = {
        "sub": str(uuid.uuid4()),
        "email": "ghost@guc-friend.test",
        "role": "user",
        "iat": int(time.time()),
        "exp": int(time.time()) + 3600,
    }
    token = jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    response = client.get("/chats", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


# --- Invite-only registration ---------------------------------------
#
# The allowlist is read through the config module at call time, so
# these set it with monkeypatch rather than an env var (which config
# only reads once, at import).


def test_registration_is_open_when_no_invite_codes_are_configured(real_auth, monkeypatch):
    monkeypatch.setattr("app.config.REGISTRATION_INVITE_CODES", [])

    response = client.post(
        "/auth/register", json={"email": _unique_email(), "password": "correct-horse-battery"}
    )

    assert response.status_code == 201


def test_registration_requires_a_code_once_invite_codes_are_configured(real_auth, monkeypatch):
    monkeypatch.setattr("app.config.REGISTRATION_INVITE_CODES", ["guc-pilot-2026"])

    response = client.post(
        "/auth/register", json={"email": _unique_email(), "password": "correct-horse-battery"}
    )

    assert response.status_code == 400
    assert "invite code" in response.json()["error"]["message"].lower()


def test_registration_rejects_a_wrong_invite_code(real_auth, monkeypatch):
    monkeypatch.setattr("app.config.REGISTRATION_INVITE_CODES", ["guc-pilot-2026"])

    response = client.post(
        "/auth/register",
        json={"email": _unique_email(), "password": "correct-horse-battery", "invite_code": "not-the-code"},
    )

    assert response.status_code == 400


def test_registration_accepts_a_valid_invite_code(real_auth, monkeypatch):
    monkeypatch.setattr("app.config.REGISTRATION_INVITE_CODES", ["guc-pilot-2026", "second-code"])

    response = client.post(
        "/auth/register",
        json={
            "email": _unique_email(),
            "password": "correct-horse-battery",
            "invite_code": "  guc-pilot-2026  ",
        },
    )

    assert response.status_code == 201


def test_health_reports_whether_an_invite_is_required_without_leaking_codes(monkeypatch):
    monkeypatch.setattr("app.main.REGISTRATION_INVITE_CODES", ["guc-pilot-2026"])

    body = client.get("/health").json()

    assert body["invite_required"] is True
    assert "guc-pilot-2026" not in str(body)
