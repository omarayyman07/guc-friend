"""
POST /voice/telemetry -- one summary row per interactive voice session.
No audio, no transcript. Auth + validation + rate limiting + the row
actually written.
"""

import app.main as app_main
from fastapi.testclient import TestClient

from app.core.rate_limit import get_rate_limiter
from tests.test_rate_limiting import _DenyAfterN

client = TestClient(app_main.app)

_GOOD = {
    "turns": 4,
    "interruptions": 1,
    "stt_ms_p50": 620.0,
    "ttfa_ms_p50": 1400.0,
    "turn_ms_p50": 5200.0,
    "session_ms": 48000.0,
}


def test_telemetry_records_a_session_and_shows_up_in_metrics():
    before = app_main.analytics_database.summarize(since_hours=1)["voice"]["sessions"]

    response = client.post("/voice/telemetry", json=_GOOD)
    assert response.status_code == 200
    assert response.json() == {"status": "recorded"}

    after = app_main.analytics_database.summarize(since_hours=1)["voice"]
    assert after["sessions"] == before + 1
    assert after["total_interruptions"] >= 1
    assert after["turns"] >= 4


def test_telemetry_rejects_out_of_range_values():
    bad = {**_GOOD, "turns": -1}
    assert client.post("/voice/telemetry", json=bad).status_code == 422

    bad = {**_GOOD, "session_ms": 999999999999}
    assert client.post("/voice/telemetry", json=bad).status_code == 422


def test_telemetry_allows_missing_optional_latencies():
    minimal = {"turns": 0, "interruptions": 0, "session_ms": 1200.0}
    assert client.post("/voice/telemetry", json=minimal).status_code == 200


def test_telemetry_requires_auth():
    from app.auth.dependencies import get_current_user
    from tests.conftest import _override_get_current_user

    app_main.app.dependency_overrides.pop(get_current_user, None)
    try:
        assert client.post("/voice/telemetry", json=_GOOD).status_code == 401
    finally:
        app_main.app.dependency_overrides[get_current_user] = _override_get_current_user


def test_telemetry_is_rate_limited():
    fake = _DenyAfterN(allow=1)
    app_main.app.dependency_overrides[get_rate_limiter] = lambda: fake
    try:
        assert client.post("/voice/telemetry", json=_GOOD).status_code == 200
        assert client.post("/voice/telemetry", json=_GOOD).status_code == 429
    finally:
        app_main.app.dependency_overrides.pop(get_rate_limiter, None)


def test_voice_config_now_includes_turn_detection_tuning():
    body = client.get("/voice/config").json()

    for key in ("silence_ms", "min_speech_ms", "max_turn_seconds", "max_session_turns"):
        assert key in body
        assert isinstance(body[key], int)
