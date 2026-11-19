"""
Session-wide auth fixture for the existing test suite.

Phase 7 makes every route require a real authenticated user. Rather
than rewriting ~250 existing calls across every test file, this
installs a FastAPI dependency override (the standard, idiomatic way to
test auth-protected routes) pointing `get_current_user` at one fixed,
real test user -- a row actually created in the test run's database via
AuthService, so any code path that re-fetches the user by id still
works. Every existing test then runs exactly as before, transparently
authenticated as this one identity.

test_auth.py and test_authorization.py are the only places that clear
this override to exercise the real login/registration/cross-user flow
with more than one real user.
"""

import os
from pathlib import Path

# Must run before `app.config`/`app.core.rate_limit` are imported by
# anything (including other test modules that `from app.main import
# app` before this file's own imports run) -- pytest loads a
# directory's conftest.py first, so this is the one place that's
# guaranteed. The existing suite makes dozens of real /ask calls under
# one shared test identity; without a generous limit here, Phase 7's
# new rate limiting would make the *test run itself* flaky by tripping
# on request volume that isn't a real abuse pattern. Threshold-crossing
# behavior is verified deterministically in test_rate_limiting.py via a
# dependency override instead of relying on these production defaults.
os.environ.setdefault("RATE_LIMIT_AI_PER_MINUTE", "100000")
os.environ.setdefault("RATE_LIMIT_API_PER_MINUTE", "100000")
os.environ.setdefault("RATE_LIMIT_AUTH_PER_MINUTE", "100000")
os.environ.setdefault("RATE_LIMIT_MAIL_IMPORT_PER_MINUTE", "100000")
# The shipped public-website index (site_index.db) is real data built by
# `manage.py crawl-site`; tests must not depend on whether it exists locally.
# Tests that need website evidence build their own temp index.
os.environ.setdefault("SITE_INDEX_PATH", str(Path(__file__).parent / "fixtures" / "no_site_index.db"))

import pytest

from app.auth.dependencies import get_current_user
from app.auth.models import UserPublic
from app.main import app, auth_service

TEST_USER_EMAIL = "pytest-fixture-user@guc-friend.test"
TEST_USER_PASSWORD = "pytest-fixture-password-123"


def _get_or_create_test_user() -> UserPublic:

    existing = auth_service.database.get_user_by_email(TEST_USER_EMAIL)

    if existing is not None:
        return auth_service.get_user(existing["id"])

    return auth_service.register(TEST_USER_EMAIL, TEST_USER_PASSWORD)


TEST_USER: UserPublic = _get_or_create_test_user()
TEST_USER_ID: str = TEST_USER.id


def _override_get_current_user() -> UserPublic:
    return TEST_USER


app.dependency_overrides[get_current_user] = _override_get_current_user


@pytest.fixture
def real_auth():
    """
    Used by tests that need to exercise the real auth dependency (login,
    registration, cross-user isolation) instead of the session-wide
    override. Restores the override afterward so later tests are
    unaffected.
    """

    app.dependency_overrides.pop(get_current_user, None)

    yield

    app.dependency_overrides[get_current_user] = _override_get_current_user
