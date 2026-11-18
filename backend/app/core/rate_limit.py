"""
Per-tier rate limiting as a FastAPI dependency, not global middleware --
different routes declare different tiers (auth/api/ai) cleanly this way.

RateLimiter is a small interface specifically so a future RedisRateLimiter
can be a drop-in swap (same fixed-window check_and_increment() shape)
without touching any route. This project is a single local-dev-scale
process today, so an in-memory implementation is genuinely sufficient --
introducing Redis now would be exactly the "unnecessary infrastructure"
this project's own conventions warn against.
"""

import time
from abc import ABC, abstractmethod
from collections import defaultdict
from threading import Lock

from fastapi import Depends, HTTPException, Request

from ..auth.dependencies import get_current_user
from ..auth.models import UserPublic
from ..config import (
    RATE_LIMIT_AI_PER_MINUTE,
    RATE_LIMIT_API_PER_MINUTE,
    RATE_LIMIT_AUTH_PER_MINUTE,
    RATE_LIMIT_MAIL_IMPORT_PER_MINUTE,
    RATE_LIMIT_MAIL_INGEST_PER_MINUTE,
    RATE_LIMIT_VOICE_PER_MINUTE,
)

_WINDOW_SECONDS = 60

_TIER_LIMITS = {
    "auth": RATE_LIMIT_AUTH_PER_MINUTE,
    "api": RATE_LIMIT_API_PER_MINUTE,
    "ai": RATE_LIMIT_AI_PER_MINUTE,
    # Voice (STT/TTS) is its own tier: each call hits a paid provider and
    # carries an audio payload, so it warrants a tighter, separate cap
    # than ordinary "api" traffic.
    "voice": RATE_LIMIT_VOICE_PER_MINUTE,
    # Mail-agent uploads, keyed by the ingest token's user (see
    # app/mail/dependencies.py) -- not by a JWT, which the agent never has.
    "mail_ingest": RATE_LIMIT_MAIL_INGEST_PER_MINUTE,
    # Website import submissions (each one is a GUC sign-in attempt), kept
    # low so GUC Friend can't be used to guess GUC passwords.
    "mail_import": RATE_LIMIT_MAIL_IMPORT_PER_MINUTE,
}


class RateLimiter(ABC):

    @abstractmethod
    def check_and_increment(self, bucket: str, key: str, limit: int) -> bool:
        """Returns True if this call is allowed (and records it), False if the caller is over `limit` for this fixed window."""


class InMemoryRateLimiter(RateLimiter):
    """
    Fixed-window counter per (bucket, key). Not exact under concurrent
    access at extreme scale, but this app has no such scale -- a
    threading.Lock around a dict is more than sufficient and needs no
    external service.
    """

    def __init__(self):
        self._lock = Lock()
        self._counts: dict[tuple[str, str, int], int] = defaultdict(int)

    def check_and_increment(self, bucket: str, key: str, limit: int) -> bool:

        window = int(time.time() // _WINDOW_SECONDS)
        counter_key = (bucket, key, window)

        with self._lock:

            self._counts[counter_key] += 1
            count = self._counts[counter_key]

            # Bounded cleanup: drop any window older than the current one
            # so this dict can't grow forever across a long-running process.
            stale_keys = [k for k in self._counts if k[2] < window]
            for stale_key in stale_keys:
                del self._counts[stale_key]

        return count <= limit


_limiter_singleton = InMemoryRateLimiter()


def get_rate_limiter() -> RateLimiter:
    return _limiter_singleton


def rate_limit(bucket: str):
    """
    Dependency factory: `Depends(rate_limit("ai"))`. "auth" is keyed by
    client IP (no identity exists yet at login/register time -- this is
    brute-force protection before an identity is even established);
    "api"/"ai" are keyed by authenticated user id.
    """

    limit = _TIER_LIMITS[bucket]

    if bucket == "auth":

        def _check(request: Request, limiter: RateLimiter = Depends(get_rate_limiter)):

            key = request.client.host if request.client else "unknown"

            if not limiter.check_and_increment(bucket, key, limit):
                raise HTTPException(status_code=429, detail="Too many requests. Please try again shortly.")

        return _check

    def _check(
        current_user: UserPublic = Depends(get_current_user),
        limiter: RateLimiter = Depends(get_rate_limiter),
    ):

        if not limiter.check_and_increment(bucket, current_user.id, limit):
            raise HTTPException(status_code=429, detail="Too many requests. Please try again shortly.")

    return _check
