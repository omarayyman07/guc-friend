"""
Real Groq Whisper + PlayAI TTS. Skipped unless GROQ_API_KEY is set, and
tolerant of PlayAI's one-time terms-acceptance requirement (a fresh
account gets an error until the model terms are accepted once in the
Groq console -- treated here as an expected external condition, not a
test failure).

Not part of the deterministic suite count.
"""

import pytest

from app.config import GROQ_API_KEY
from app.llm.provider import LLMProvider
from app.voice.models import VoiceError
from app.voice.providers.groq_stt import GroqWhisperSTT
from app.voice.providers.groq_tts import GroqPlayAITTS

pytestmark = pytest.mark.skipif(not GROQ_API_KEY, reason="no GROQ_API_KEY -- live voice test skipped")


@pytest.fixture(scope="module")
def groq_client():
    return LLMProvider().client


@pytest.fixture(scope="module")
def tts(groq_client):
    from app import config

    return GroqPlayAITTS(
        groq_client=groq_client,
        model_en=config.TTS_MODEL,
        model_ar=config.TTS_MODEL_ARABIC,
        voice_en=config.TTS_VOICE,
        voice_ar=config.TTS_VOICE_ARABIC,
        response_format="wav",
    )


@pytest.fixture(scope="module")
def stt(groq_client):
    return GroqWhisperSTT(groq_client=groq_client, model="whisper-large-v3")


def _speak_or_skip(tts, text, language="auto"):
    try:
        return tts.synthesize(text, language)
    except VoiceError as error:
        pytest.skip(f"PlayAI TTS unavailable (likely terms not accepted): {error}")


def test_tts_english_returns_audio(tts):
    from app import config

    result = _speak_or_skip(tts, "The MATH 301 attendance limit is twenty five percent.")

    assert len(result.audio) > 1000
    assert result.model == config.TTS_MODEL


def test_tts_arabic_routes_to_the_arabic_model(tts):
    from app import config

    result = _speak_or_skip(tts, "الحد الأقصى للغياب هو خمسة وعشرون بالمئة.")

    assert result.model == config.TTS_MODEL_ARABIC
    assert len(result.audio) > 1000


def test_whisper_round_trips_a_course_code(tts, stt):
    """Synthesize 'MATH 301', transcribe it back, and confirm '301' survives."""

    spoken = _speak_or_skip(tts, "The course is MATH 301.")

    result = stt.transcribe(spoken.audio, "audio/wav")

    assert isinstance(result.transcript, str)
    assert "301" in result.transcript
    assert result.duration_seconds and result.duration_seconds > 0


def test_whisper_detects_arabic(tts, stt):
    spoken = _speak_or_skip(tts, "ما هي سياسة الحضور؟", language="ar")

    result = stt.transcribe(spoken.audio, "audio/wav")

    assert isinstance(result.transcript, str)
    # Whisper reports the language it detected; Arabic audio -> "arabic"/"ar".
    assert (result.language or "").lower() in ("arabic", "ar")
