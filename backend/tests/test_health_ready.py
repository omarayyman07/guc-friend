"""
/health and /ready -- both unauthenticated, both cheap (no real AI call).
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_is_public_and_cheap():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_ready_reports_ok_when_dependencies_are_up():
    response = client.get("/ready")

    assert response.status_code == 200
    body = response.json()

    assert body["status"] == "ready"
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["embedding_model"] == "ok"
    assert body["checks"]["groq_api_key"] == "configured"


def test_ready_does_not_require_authentication():
    """No Authorization header at all -- /ready must not 401."""

    response = client.get("/ready", headers={})

    assert response.status_code in (200, 503)
