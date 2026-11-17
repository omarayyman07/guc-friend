"""
Rate limiting: unit tests on the InMemoryRateLimiter itself (fast,
deterministic, no timing dependency), plus end-to-end tests that a
route actually enforces a limit via a dependency-override with a fake
limiter -- not the real per-minute defaults, which the whole suite
deliberately runs with generous overrides (see conftest.py) so that
running ~250 tests quickly never trips a false "abuse" limit itself.
"""

import app.main as app_main
from fastapi.testclient import TestClient

from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter

client = TestClient(app_main.app)


def test_in_memory_limiter_allows_up_to_the_limit():
    limiter = InMemoryRateLimiter()

    assert limiter.check_and_increment("api", "user-a", limit=3) is True
    assert limiter.check_and_increment("api", "user-a", limit=3) is True
    assert limiter.check_and_increment("api", "user-a", limit=3) is True


def test_in_memory_limiter_blocks_after_the_limit():
    limiter = InMemoryRateLimiter()

    for _ in range(5):
        limiter.check_and_increment("api", "user-a", limit=5)

    assert limiter.check_and_increment("api", "user-a", limit=5) is False


def test_in_memory_limiter_keys_are_independent():
    limiter = InMemoryRateLimiter()

    for _ in range(5):
        limiter.check_and_increment("api", "user-a", limit=5)

    # A different user's own budget is untouched by user-a's usage.
    assert limiter.check_and_increment("api", "user-b", limit=5) is True


def test_in_memory_limiter_buckets_are_independent():
    limiter = InMemoryRateLimiter()

    for _ in range(5):
        limiter.check_and_increment("ai", "user-a", limit=5)

    # Same key, different bucket (e.g. "api" vs "ai") -- separate budget.
    assert limiter.check_and_increment("api", "user-a", limit=5) is True


class _DenyAfterN:
    """
    A fake RateLimiter that ignores the `limit` argument it's given and
    instead denies after its own fixed count -- used to deterministically
    exercise the real `rate_limit()` dependency/route wiring without
    depending on the actual configured per-minute numbers (which the
    rest of the suite intentionally overrides to be very large).
    """

    def __init__(self, allow: int):
        self.allow = allow
        self.calls = 0

    def check_and_increment(self, bucket: str, key: str, limit: int) -> bool:
        self.calls += 1
        return self.calls <= self.allow


def test_api_tier_dependency_returns_429_once_denied():
    fake_limiter = _DenyAfterN(allow=1)
    app_main.app.dependency_overrides[get_rate_limiter] = lambda: fake_limiter

    try:
        first = client.get("/chats")
        second = client.get("/chats")

        assert first.status_code == 200
        assert second.status_code == 429
        assert second.json()["error"]["code"] == 429
    finally:
        app_main.app.dependency_overrides.pop(get_rate_limiter, None)


def test_auth_tier_dependency_returns_429_before_checking_credentials():
    """
    The auth bucket protects the login endpoint itself (brute-force
    protection before any identity exists) -- a blocked call never even
    reaches the credential check, so garbage credentials still produce
    429, not 401, once the limiter says no.
    """

    fake_limiter = _DenyAfterN(allow=1)
    app_main.app.dependency_overrides[get_rate_limiter] = lambda: fake_limiter

    try:
        first = client.post("/auth/login", json={"email": "nobody@guc-friend.test", "password": "wrong"})
        second = client.post("/auth/login", json={"email": "nobody@guc-friend.test", "password": "wrong"})

        assert first.status_code == 401
        assert second.status_code == 429
    finally:
        app_main.app.dependency_overrides.pop(get_rate_limiter, None)


# --- Daily per-user question quota (DAILY_QUESTION_LIMIT_PER_USER) ---------
#
# Enforced by the enforce_daily_question_limit dependency, which counts the
# user's successful /ask + /ask/stream rows in request_logs over a rolling
# 24h window. These tests point it at a temp AnalyticsDatabase and never let
# a request reach the orchestrator (the 429 fires first), so no Groq calls.

import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.analytics import AnalyticsDatabase
from tests.conftest import TEST_USER, TEST_USER_ID


def _log(db: AnalyticsDatabase, user_id: str, endpoint: str = "/ask", status: int = 200, hours_ago: float = 0):
    db.record_request(request_id=str(uuid.uuid4()), endpoint=endpoint, method="POST",
                      status_code=status, latency_ms=10, user_id=user_id)
    if hours_ago:
        created = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
        with sqlite3.connect(str(db.db_path)) as conn:
            conn.execute("UPDATE request_logs SET created_at = ? WHERE rowid = (SELECT MAX(rowid) FROM request_logs)", (created,))


@pytest.fixture
def temp_analytics(tmp_path, monkeypatch):
    db = AnalyticsDatabase(db_path=tmp_path / "analytics.db")
    monkeypatch.setattr(app_main, "analytics_database", db)
    return db


def test_count_user_requests_only_counts_recent_successful_ask_calls_for_that_user(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "analytics.db")

    _log(db, "user-a", "/ask")
    _log(db, "user-a", "/ask/stream")
    _log(db, "user-a", "/ask", status=500)        # failed: not counted
    _log(db, "user-a", "/ask", status=429)        # refused: not counted
    _log(db, "user-a", "/chats")                  # not a question
    _log(db, "user-a", "/ask", hours_ago=25)      # outside the 24h window
    _log(db, "user-b", "/ask")                    # someone else

    assert db.count_user_requests("user-a", ["/ask", "/ask/stream"], since_hours=24) == 2
    assert db.count_user_requests("user-b", ["/ask", "/ask/stream"], since_hours=24) == 1


def test_daily_quota_returns_429_with_a_clear_message_once_reached(temp_analytics, monkeypatch):
    monkeypatch.setattr(app_main, "DAILY_QUESTION_LIMIT_PER_USER", 2)
    _log(temp_analytics, TEST_USER_ID, "/ask")
    _log(temp_analytics, TEST_USER_ID, "/ask/stream")

    for path in ("/ask", "/ask/stream"):
        response = client.post(path, json={"question": "What is MATH 301?", "history": []})
        assert response.status_code == 429
        message = response.json()["error"]["message"]
        assert "limit of 2 questions in 24 hours" in message
        assert "chats are saved" in message


def test_daily_quota_allows_users_under_the_limit(temp_analytics, monkeypatch):
    monkeypatch.setattr(app_main, "DAILY_QUESTION_LIMIT_PER_USER", 2)
    _log(temp_analytics, TEST_USER_ID, "/ask")
    _log(temp_analytics, "another-user", "/ask")
    _log(temp_analytics, "another-user", "/ask")

    # One question used of two: the dependency lets the request through.
    assert app_main.enforce_daily_question_limit(TEST_USER) is None


def test_daily_quota_is_off_when_limit_is_zero(temp_analytics, monkeypatch):
    monkeypatch.setattr(app_main, "DAILY_QUESTION_LIMIT_PER_USER", 0)
    for _ in range(50):
        _log(temp_analytics, TEST_USER_ID, "/ask")

    assert app_main.enforce_daily_question_limit(TEST_USER) is None
