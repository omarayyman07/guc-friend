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
