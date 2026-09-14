"""
Phase 12: AnalyticsDatabase.summarize() aggregation + the
require_admin-gated GET /admin/metrics route.

The summarize() tests use a temp DB file (no network, no shared state);
the route tests run against the real app -- the session-wide
get_current_user override (tests/conftest.py) points at a plain "user"
role, so require_admin returns 403 there without any extra setup, and
the 200 case overrides it with an admin identity.
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.auth.dependencies import require_admin
from app.auth.models import UserPublic
from app.core.analytics import AnalyticsDatabase
from app.core.request_context import _error_category
from app.main import app

client = TestClient(app)

_ADMIN = UserPublic(
    id="admin-test",
    email="admin@guc-friend.test",
    role="admin",
    created_at=datetime.now(timezone.utc).isoformat(),
)


@pytest.fixture
def as_admin():
    """Override only require_admin -- get_current_user (the session-wide conftest override) is left untouched."""

    app.dependency_overrides[require_admin] = lambda: _ADMIN
    yield
    app.dependency_overrides.pop(require_admin, None)


def _seed(db: AnalyticsDatabase, **kwargs):
    defaults = dict(
        request_id="r",
        endpoint="/ask",
        method="POST",
        status_code=200,
        latency_ms=100,
    )
    defaults.update(kwargs)
    defaults.setdefault("error_category", _error_category(defaults["status_code"]))
    db.record_request(**defaults)


def test_summarize_empty_db_is_all_zeros(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    summary = db.summarize()

    assert summary["total_requests"] == 0
    assert summary["successful_requests"] == 0
    assert summary["error_requests"] == 0
    assert summary["latency_ms"] == {"p50": 0, "p95": 0, "max": 0}
    assert summary["planner_activation_rate"] == 0.0
    assert summary["feedback"] == {"up": 0, "down": 0}


def test_summarize_counts_success_and_error_split(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    _seed(db, status_code=200)
    _seed(db, status_code=200)
    _seed(db, status_code=404, endpoint="/chats/x")
    _seed(db, status_code=500, endpoint="/ask")

    summary = db.summarize()

    assert summary["total_requests"] == 4
    assert summary["successful_requests"] == 2
    assert summary["error_requests"] == 2
    assert summary["errors_by_category"] == {"not_found": 1, "server_error": 1}


def test_summarize_latency_percentiles(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    for ms in (10, 20, 30, 40, 1000):
        _seed(db, latency_ms=ms)

    summary = db.summarize()

    assert summary["latency_ms"]["max"] == 1000
    assert summary["latency_ms"]["p50"] == 30
    assert summary["latency_ms"]["p95"] == 1000


def test_summarize_pipeline_and_intent_distribution(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    _seed(db, pipeline="knowledge", intent="knowledge_question")
    _seed(db, pipeline="knowledge", intent="knowledge_question")
    _seed(db, pipeline="greeting", intent="greeting")

    summary = db.summarize()

    assert summary["ai_requests_by_pipeline"] == {"knowledge": 2, "greeting": 1}
    assert summary["ai_requests_by_intent"] == {"knowledge_question": 2, "greeting": 1}
    assert summary["requests_by_endpoint"] == {"/ask": 3}


def test_summarize_planner_activation_rate_from_pipeline_suffix(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    _seed(db, endpoint="/ask", pipeline="knowledge")
    _seed(db, endpoint="/ask", pipeline="knowledge")
    _seed(db, endpoint="/ask", pipeline="knowledge+planner")
    _seed(db, endpoint="/chats", pipeline=None)  # not an /ask row -- excluded

    summary = db.summarize()

    assert summary["ask_requests"] == 3
    assert summary["planned_ask_requests"] == 1
    assert summary["planner_activation_rate"] == round(1 / 3, 3)


def test_summarize_respects_the_time_window(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    _seed(db)  # now

    old = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    with db._connect() as connection:
        connection.execute(
            "UPDATE request_logs SET created_at = ?",
            (old,),
        )
        connection.commit()

    assert db.summarize(since_hours=24)["total_requests"] == 0
    assert db.summarize(since_hours=72)["total_requests"] == 1


def test_summarize_tolerates_missing_feedback_table(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")
    _seed(db)

    # No `feedback` table exists in this isolated DB -- must not raise.
    assert db.summarize()["feedback"] == {"up": 0, "down": 0}


def test_summarize_voice_block(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    _seed(db, endpoint="/voice/stt", voice_op="stt", audio_seconds=4.0, latency_ms=800)
    _seed(db, endpoint="/voice/stt", voice_op="stt", audio_seconds=2.5, latency_ms=600)
    _seed(db, endpoint="/voice/stt", voice_op="stt", status_code=503, latency_ms=50)
    _seed(db, endpoint="/voice/tts", voice_op="tts", latency_ms=1200)
    _seed(db, endpoint="/ask")  # a non-voice row -- must be excluded

    voice = db.summarize()["voice"]

    assert voice["stt_requests"] == 3
    assert voice["stt_errors"] == 1
    assert voice["tts_requests"] == 1
    assert voice["tts_errors"] == 0
    assert voice["total_audio_seconds"] == 6.5


def test_summarize_voice_block_is_zeroed_when_no_voice_traffic(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")
    _seed(db)

    voice = db.summarize()["voice"]

    assert voice["stt_requests"] == 0
    assert voice["tts_requests"] == 0
    assert voice["total_audio_seconds"] == 0
    assert voice["sessions"] == 0


def test_summarize_voice_session_aggregates(tmp_path):
    db = AnalyticsDatabase(db_path=tmp_path / "a.db")

    db.record_voice_session(user_id="u1", turns=4, interruptions=1, session_ms=40000, ttfa_ms_p50=1200)
    db.record_voice_session(user_id="u1", turns=2, interruptions=0, session_ms=15000, ttfa_ms_p50=1600)

    voice = db.summarize()["voice"]

    assert voice["sessions"] == 2
    assert voice["turns"] == 6
    assert voice["avg_turns_per_session"] == 3.0
    assert voice["total_interruptions"] == 1
    assert voice["time_to_first_audio_ms_p50"] in (1200, 1600)


def test_admin_metrics_route_forbidden_for_non_admin():
    # Session default identity (conftest) is role "user" -- require_admin
    # runs for real and rejects it.
    response = client.get("/admin/metrics")

    assert response.status_code == 403


def test_admin_metrics_route_returns_summary_for_admin(as_admin):
    response = client.get("/admin/metrics?since_hours=1")

    assert response.status_code == 200

    body = response.json()
    assert "total_requests" in body
    assert "latency_ms" in body
    assert body["since_hours"] == 1


def test_admin_metrics_route_clamps_since_hours(as_admin):
    response = client.get("/admin/metrics?since_hours=999999")

    assert response.status_code == 200
    assert response.json()["since_hours"] == 24 * 30
