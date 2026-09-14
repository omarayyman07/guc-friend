"""
Consistent error envelope: {"error": {"code", "message", "request_id"}}
for every error response, plus the X-Request-ID header on every
response (success or error). No RAG/LLM involved -- these exercise the
error-handling plumbing itself (app/core/request_context.py), not AI
behavior.
"""

import app.main as app_main
from fastapi.testclient import TestClient

from app.config import CORS_ALLOWED_ORIGINS

client = TestClient(app_main.app)
ALLOWED_ORIGIN = CORS_ALLOWED_ORIGINS[0]


def test_404_uses_the_error_envelope():
    response = client.get("/chats/does-not-exist")

    assert response.status_code == 404
    body = response.json()

    assert body["error"]["code"] == 404
    assert "not found" in body["error"]["message"].lower()
    assert body["error"]["request_id"]
    assert "X-Request-ID" in response.headers


def test_request_id_is_echoed_back_when_client_supplies_one():
    response = client.get("/chats/does-not-exist", headers={"X-Request-ID": "test-fixed-id-123"})

    assert response.headers["X-Request-ID"] == "test-fixed-id-123"
    assert response.json()["error"]["request_id"] == "test-fixed-id-123"


def test_validation_error_is_sanitized_and_uses_the_envelope():
    response = client.post("/auth/register", json={"email": "not-an-email", "password": "short"})

    assert response.status_code == 422
    body = response.json()

    assert body["error"]["code"] == 422
    assert "request_id" in body["error"]
    # Never a raw pydantic traceback / internal field dump.
    assert "Traceback" not in response.text


def test_unhandled_exception_returns_sanitized_500(monkeypatch):
    """
    Starlette's ServerErrorMiddleware re-raises after handling a 500 so
    a real ASGI server can still log it -- by then the sanitized
    response has already been generated and would be exactly what a
    real client receives. TestClient's default raise_server_exceptions
    surfaces that re-raise as a test failure regardless, so this uses a
    client with it disabled specifically to inspect the actual response
    a deployed client would get.
    """

    def _boom(*args, **kwargs):
        raise RuntimeError("a secret internal detail that must never reach the client")

    monkeypatch.setattr(app_main.chat_service, "get_chat", _boom)

    lenient_client = TestClient(app_main.app, raise_server_exceptions=False)
    response = lenient_client.get("/chats/anything")

    assert response.status_code == 500
    body = response.json()

    assert body["error"]["code"] == 500
    assert "secret internal detail" not in response.text
    assert "Traceback" not in response.text
    assert body["error"]["request_id"]


def test_unexpected_500_still_carries_cors_headers_for_allowed_origin(monkeypatch):
    """
    Regression test for the Phase 7 hardening pass: an unexpected 500
    must behave like every other response with respect to CORS, not
    just with respect to the error envelope/request ID. This failed
    before the app/main.py middleware-registration reorder (CORSMiddleware
    used to be added *before* RequestIDMiddleware, making CORS the
    *inner* layer -- RequestIDMiddleware's own fallback 500, built after
    catching an exception that escaped everything inside it including
    CORS, never passed back through CORS's header-injection). CORS is
    now registered after (= outside) RequestIDMiddleware, so this must
    pass for any response RequestIDMiddleware produces, fallback 500
    included.
    """

    def _boom(*args, **kwargs):
        raise RuntimeError("a secret internal detail that must never reach the client")

    monkeypatch.setattr(app_main.chat_service, "get_chat", _boom)

    lenient_client = TestClient(app_main.app, raise_server_exceptions=False)
    response = lenient_client.get("/chats/anything", headers={"Origin": ALLOWED_ORIGIN})

    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"
    # The fix must not come at the cost of the existing guarantees.
    assert response.headers.get("X-Request-ID")
    assert response.json()["error"]["code"] == 500
    assert "secret internal detail" not in response.text


def test_unexpected_500_has_no_cors_header_for_disallowed_origin(monkeypatch):
    """
    The CORS fix must not turn into an accidental wildcard -- an origin
    that was never allowed must still get no Access-Control-Allow-Origin
    on a 500, exactly as it would on any other response.
    """

    def _boom(*args, **kwargs):
        raise RuntimeError("a secret internal detail that must never reach the client")

    monkeypatch.setattr(app_main.chat_service, "get_chat", _boom)

    lenient_client = TestClient(app_main.app, raise_server_exceptions=False)
    response = lenient_client.get("/chats/anything", headers={"Origin": "http://evil.example.com"})

    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") is None


def test_missing_token_returns_401_envelope(real_auth):
    response = client.get("/chats")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == 401
