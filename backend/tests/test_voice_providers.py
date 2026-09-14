"""
Provider-abstraction contract tests (mock providers + factory). No
network. The Groq providers themselves are exercised in
test_voice_groq_live.py, gated on a real key.
"""

import pytest

from app import config
from app.voice.factory import build_stt_provider, build_tts_provider
from app.voice.models import VoiceError
from app.voice.providers.base import DisabledProvider
from app.voice.providers.groq_tts import dominant_language
from app.voice.providers.mock import MockSTT, MockTTS, _TRANSCRIPT_MARKER


def test_mock_stt_returns_default_transcript():
    result = MockSTT().transcribe(b"\x00\x01\x02", "audio/webm")

    assert "MATH 301" in result.transcript
    assert result.duration_seconds is not None


def test_mock_stt_is_driveable_by_a_marker_payload():
    payload = _TRANSCRIPT_MARKER + "What about the second one?".encode("utf-8")

    result = MockSTT().transcribe(payload, "audio/webm")

    assert result.transcript == "What about the second one?"


def test_mock_stt_rejects_empty_audio():
    with pytest.raises(VoiceError) as exc:
        MockSTT().transcribe(b"", "audio/webm")

    assert exc.value.status_code == 400


def test_mock_tts_returns_a_valid_wav_container():
    result = MockTTS().synthesize("hello world")

    assert result.media_type == "audio/wav"
    assert result.audio.startswith(b"RIFF")
    assert b"WAVE" in result.audio[:16]


def test_mock_tts_rejects_empty_text():
    with pytest.raises(VoiceError):
        MockTTS().synthesize("   ")


def test_dominant_language_detection():
    assert dominant_language("What are the MATH 301 attendance rules?") == "en"
    assert dominant_language("ما هي سياسة الحضور لمادة الرياضيات؟") == "ar"
    # Mostly English with one Arabic word stays English.
    assert dominant_language("The Arabic word for attendance is الحضور.") == "en"


def test_factory_selects_mock_when_configured(monkeypatch):
    monkeypatch.setattr(config, "STT_PROVIDER", "mock")
    monkeypatch.setattr(config, "TTS_PROVIDER", "mock")

    assert isinstance(build_stt_provider(), MockSTT)
    assert isinstance(build_tts_provider(), MockTTS)


def test_factory_returns_disabled_provider_when_capability_off(monkeypatch):
    monkeypatch.setattr(config, "STT_ENABLED", False)
    monkeypatch.setattr(config, "TTS_ENABLED", False)

    stt = build_stt_provider()
    tts = build_tts_provider()

    assert isinstance(stt, DisabledProvider)
    assert isinstance(tts, DisabledProvider)

    with pytest.raises(VoiceError):
        stt.transcribe(b"x", "audio/webm")
    with pytest.raises(VoiceError):
        tts.synthesize("x")


def test_factory_groq_without_a_client_is_disabled(monkeypatch):
    monkeypatch.setattr(config, "STT_PROVIDER", "groq")
    monkeypatch.setattr(config, "TTS_PROVIDER", "groq")

    # No groq_client passed -> cannot build a real provider -> disabled,
    # never a crash.
    assert isinstance(build_stt_provider(groq_client=None), DisabledProvider)
    assert isinstance(build_tts_provider(groq_client=None), DisabledProvider)
