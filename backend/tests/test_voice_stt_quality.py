"""Whisper prompt building (conversation context) and the noise/artefact filter. No network."""

from fastapi.testclient import TestClient

import app.main as app_main
from app.main import app
from app.voice.models import STTResult
from app.voice.providers.mock import MockTTS
from app.voice.service import VoiceService
from app.voice.stt_quality import build_whisper_prompt, clean_transcript

client = TestClient(app)


def test_prompt_without_context_is_vocabulary():
    prompt = build_whisper_prompt(None)
    assert prompt.startswith("GUC")
    assert "MATH 301" in prompt


def test_prompt_includes_context_and_course_codes():
    prompt = build_whisper_prompt("We discussed CSEN 401 and Dr. Hany's quiz")
    assert "CSEN 401" in prompt
    assert "Hany" in prompt
    assert prompt.startswith("GUC")


def test_prompt_is_bounded():
    prompt = build_whisper_prompt("word " * 1000 + "ELCT 401")
    assert len(prompt) <= 800
    assert "ELCT 401" in prompt  # course codes survive trimming


def test_artefact_transcripts_are_dropped():
    for text in [" .", "Thank you.", "Thanks for watching!", "you", "", "...", "Bye."]:
        assert clean_transcript(text, []) == "", text


def test_real_short_answers_are_kept():
    for text in ["Yes.", "No", "okay", "شكرا", "What is MATH 301?"]:
        assert clean_transcript(text, []) == text.strip(), text


def test_long_sentence_containing_thank_you_is_kept():
    text = "Thank you, and what is the attendance rule for MATH 301?"
    assert clean_transcript(text, []) == text


def test_low_confidence_noise_segments_are_dropped():
    segments = [
        {"text": " hmm", "no_speech_prob": 0.9, "avg_logprob": -1.5},
        {"text": " What is MATH 301?", "no_speech_prob": 0.01, "avg_logprob": -0.2},
    ]
    assert clean_transcript(" hmm What is MATH 301?", segments) == "What is MATH 301?"


def test_confident_segments_are_kept_even_if_short():
    segments = [{"text": " No.", "no_speech_prob": 0.2, "avg_logprob": -0.3}]
    assert clean_transcript(" No.", segments) == "No."


class _RecordingSTT:
    name = "recording"

    def __init__(self, transcript="What is CSEN 401?", segments=None):
        self.prompts = []
        self._transcript = transcript
        self._segments = segments or []

    def transcribe(self, audio, content_type, language=None, prompt=None):
        self.prompts.append(prompt)
        return STTResult(transcript=self._transcript, language="en", duration_seconds=1.0, segments=self._segments)


def _with_stt(stt):
    original = app_main.voice_service
    app_main.voice_service = VoiceService(stt_provider=stt, tts_provider=MockTTS())
    return original


def test_stt_route_passes_decoded_context_header():
    stt = _RecordingSTT()
    original = _with_stt(stt)
    try:
        response = client.post(
            "/voice/stt",
            content=b"x" * 2000,
            headers={"Content-Type": "audio/wav", "X-STT-Context": "We%20discussed%20CSEN%20401%20with%20Dr.%20Hany"},
        )
        assert response.status_code == 200
        assert "CSEN 401" in stt.prompts[0]
        assert "Hany" in stt.prompts[0]
    finally:
        app_main.voice_service = original


def test_stt_route_without_context_still_sends_vocabulary():
    stt = _RecordingSTT()
    original = _with_stt(stt)
    try:
        client.post("/voice/stt", content=b"x" * 2000, headers={"Content-Type": "audio/wav"})
        assert stt.prompts[0].startswith("GUC")
    finally:
        app_main.voice_service = original


def test_stt_route_returns_empty_for_noise_artefact():
    stt = _RecordingSTT(transcript="Thank you.")
    original = _with_stt(stt)
    try:
        body = client.post("/voice/stt", content=b"x" * 2000, headers={"Content-Type": "audio/wav"}).json()
        assert body["transcript"] == ""
        assert body["normalized"] == ""
    finally:
        app_main.voice_service = original
