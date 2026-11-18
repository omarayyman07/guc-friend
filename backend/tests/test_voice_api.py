"""
/voice/config, /voice/stt, /voice/tts against the real app with the
mock providers swapped in (no Groq). Auth is the session-wide test user
(conftest). Covers validation, limits, auth, rate limiting, and
provider failure -> clean HTTP error.
"""

import pytest
import app.main as app_main
from fastapi.testclient import TestClient

from app import config
from app.core.rate_limit import get_rate_limiter
from app.voice.models import VoiceError
from app.voice.providers.mock import MockSTT, MockTTS, _TRANSCRIPT_MARKER
from app.voice.service import VoiceService
from tests.test_rate_limiting import _DenyAfterN

client = TestClient(app_main.app)


@pytest.fixture
def mock_voice():
    """Swap the app's voice_service for one backed by the mock providers, restored afterward."""

    original = app_main.voice_service
    app_main.voice_service = VoiceService(stt_provider=MockSTT(), tts_provider=MockTTS())
    yield app_main.voice_service
    app_main.voice_service = original


class _BrokenSTT(MockSTT):
    def transcribe(self, audio, content_type, language=None, prompt=None):
        raise VoiceError("Could not transcribe the audio. Please try again.", status_code=503)


class _BrokenTTS(MockTTS):
    def synthesize(self, text, language="auto"):
        raise VoiceError("Could not generate audio for this answer.", status_code=503)


# -- /voice/config -----------------------------------------------------

def test_voice_config_reports_capabilities(mock_voice):
    response = client.get("/voice/config")

    assert response.status_code == 200
    body = response.json()
    assert body["stt_enabled"] is True
    assert body["tts_enabled"] is True
    assert "max_audio_seconds" in body


def test_voice_config_requires_auth():
    from app.auth.dependencies import get_current_user
    from tests.conftest import _override_get_current_user

    app_main.app.dependency_overrides.pop(get_current_user, None)
    try:
        response = client.get("/voice/config")
        assert response.status_code == 401
    finally:
        app_main.app.dependency_overrides[get_current_user] = _override_get_current_user


# -- /voice/stt ------------------------------------------------------

def test_stt_happy_path_returns_transcript_and_normalized(mock_voice):
    audio = _TRANSCRIPT_MARKER + "tell me about math three oh one".encode("utf-8")

    response = client.post("/voice/stt", content=audio, headers={"Content-Type": "audio/webm"})

    assert response.status_code == 200
    body = response.json()
    assert body["transcript"] == "tell me about math three oh one"
    assert body["normalized"] == "tell me about MATH 301"
    assert "duration_seconds" in body


def test_stt_rejects_empty_body(mock_voice):
    response = client.post("/voice/stt", content=b"", headers={"Content-Type": "audio/webm"})
    assert response.status_code == 400


def test_stt_rejects_oversized_audio(mock_voice, monkeypatch):
    monkeypatch.setattr(config, "STT_MAX_AUDIO_BYTES", 32)

    response = client.post("/voice/stt", content=b"x" * 64, headers={"Content-Type": "audio/webm"})

    assert response.status_code == 413
    assert "too large" in response.json()["error"]["message"].lower()


def test_stt_requires_auth():
    from app.auth.dependencies import get_current_user
    from tests.conftest import _override_get_current_user

    app_main.app.dependency_overrides.pop(get_current_user, None)
    try:
        response = client.post("/voice/stt", content=b"abc", headers={"Content-Type": "audio/webm"})
        assert response.status_code == 401
    finally:
        app_main.app.dependency_overrides[get_current_user] = _override_get_current_user


def test_stt_provider_failure_is_a_clean_503(mock_voice):
    app_main.voice_service = VoiceService(stt_provider=_BrokenSTT(), tts_provider=MockTTS())

    response = client.post("/voice/stt", content=b"abcdef", headers={"Content-Type": "audio/webm"})

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == 503
    # No provider/stack detail leaks.
    assert "groq" not in body["error"]["message"].lower()


def test_stt_rate_limited_after_the_cap(mock_voice):
    fake_limiter = _DenyAfterN(allow=1)
    app_main.app.dependency_overrides[get_rate_limiter] = lambda: fake_limiter

    try:
        first = client.post("/voice/stt", content=b"abcdef", headers={"Content-Type": "audio/webm"})
        second = client.post("/voice/stt", content=b"abcdef", headers={"Content-Type": "audio/webm"})

        assert first.status_code == 200
        assert second.status_code == 429
    finally:
        app_main.app.dependency_overrides.pop(get_rate_limiter, None)


# -- /voice/tts ------------------------------------------------------

def test_tts_happy_path_returns_wav_bytes(mock_voice):
    response = client.post("/voice/tts", json={"text": "You may miss no more than 25% of tutorials."})

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"RIFF")


def test_tts_rejects_empty_text(mock_voice):
    response = client.post("/voice/tts", json={"text": "   "})
    assert response.status_code in (400, 422)


def test_tts_rejects_text_over_the_char_cap(mock_voice, monkeypatch):
    monkeypatch.setattr(config, "TTS_MAX_CHARS", 20)

    response = client.post("/voice/tts", json={"text": "x" * 100})

    assert response.status_code == 400
    assert "too long" in response.json()["error"]["message"].lower()


def test_tts_provider_failure_is_a_clean_503_and_does_not_leak(mock_voice):
    app_main.voice_service = VoiceService(stt_provider=MockSTT(), tts_provider=_BrokenTTS())

    response = client.post("/voice/tts", json={"text": "hello"})

    assert response.status_code == 503
    assert "playai" not in response.json()["error"]["message"].lower()


def test_tts_requires_auth():
    from app.auth.dependencies import get_current_user
    from tests.conftest import _override_get_current_user

    app_main.app.dependency_overrides.pop(get_current_user, None)
    try:
        response = client.post("/voice/tts", json={"text": "hello"})
        assert response.status_code == 401
    finally:
        app_main.app.dependency_overrides[get_current_user] = _override_get_current_user
