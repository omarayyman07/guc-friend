"""
Section-29 end-to-end: a spoken question goes through the SAME pipeline
as a typed one. Mock STT/TTS (no Groq); the orchestrator itself is the
real thing. Generation may hit the Groq quota -- that's fine, the
assertions are on the pipeline events (deterministic, quota-independent)
and on the endpoints' own contracts, exactly as the Phase 9/10
integration tests do.
"""

import logging

import pytest
import app.main as app_main
from fastapi.testclient import TestClient

from app.voice.providers.mock import MockSTT, MockTTS, _TRANSCRIPT_MARKER
from app.voice.service import VoiceService

client = TestClient(app_main.app)


@pytest.fixture
def mock_voice():
    original = app_main.voice_service
    app_main.voice_service = VoiceService(stt_provider=MockSTT(), tts_provider=MockTTS())
    yield
    app_main.voice_service = original


@pytest.fixture
def cleanup_chats():
    chat_ids = []
    yield chat_ids
    for chat_id in chat_ids:
        client.delete(f"/chats/{chat_id}")


class _OrchestratorLogs:
    def __init__(self):
        self.records = []
        self._logger = logging.getLogger("guc_friend.orchestrator")
        self._previous_level = self._logger.level

    def __enter__(self):
        outer = self

        class _Handler(logging.Handler):
            def emit(self, record):
                outer.records.append(record)

        self._handler = _Handler()
        self._logger.addHandler(self._handler)
        self._logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *exc):
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(self._previous_level)

    def event_names(self):
        return {r.getMessage() for r in self.records}

    def fields_for(self, event):
        for r in self.records:
            if r.getMessage() == event:
                return getattr(r, "extra_fields", "")
        return None


def _transcribe(text: str) -> str:
    payload = _TRANSCRIPT_MARKER + text.encode("utf-8")
    response = client.post("/voice/stt", content=payload, headers={"Content-Type": "audio/webm"})
    assert response.status_code == 200
    return response.json()["normalized"]


def test_voice_question_flows_through_the_real_pipeline(mock_voice, cleanup_chats):
    # 1. audio -> STT -> transcript
    transcript = _transcribe("What are the MATH 301 attendance requirements?")
    assert transcript == "What are the MATH 301 attendance requirements?"

    # 2. that exact text -> the unchanged /ask route
    with _OrchestratorLogs() as logs:
        answer_response = client.post("/ask", json={"question": transcript, "history": []})

    assert answer_response.status_code == 200
    chat_id = answer_response.json()["chat_id"]
    cleanup_chats.append(chat_id)

    # 3. it went through real intent classification + retrieval, exactly
    #    like a typed question (generation may or may not have succeeded
    #    depending on quota -- not what this asserts).
    events = logs.event_names()
    assert "intent_detected" in events
    assert "retrieval_started" in events

    # 4. answer text -> TTS -> audio
    tts_response = client.post(
        "/voice/tts",
        json={"text": "You may miss no more than 25% of tutorials in MATH 301."},
    )
    assert tts_response.status_code == 200
    assert tts_response.headers["content-type"] == "audio/wav"
    assert tts_response.content.startswith(b"RIFF")


def test_voice_follow_up_uses_the_same_conversation_resolver(mock_voice, cleanup_chats):
    first = client.post(
        "/ask",
        json={"question": "Tell me about MATH 301 and CSEN 202.", "history": []},
    )
    assert first.status_code == 200
    chat_id = first.json()["chat_id"]
    cleanup_chats.append(chat_id)

    # A spoken follow-up with an ordinal reference -- must be resolved by
    # the SAME Phase 9 resolver a typed follow-up uses.
    transcript = _transcribe("What about the second one?")

    with _OrchestratorLogs() as logs:
        follow_up = client.post(
            "/ask", json={"chat_id": chat_id, "question": transcript, "history": []}
        )

    assert follow_up.status_code == 200

    context_fields = logs.fields_for("context_resolved")
    completed_fields = logs.fields_for("request_completed")

    # Either it resolved deterministically (ordinal -> the 2nd entity) or
    # it asked for clarification -- both are the real resolver doing its
    # job on the transcribed text, never a separate "voice" path.
    resolved_by_dialogue = context_fields is not None and "resolution_source" in context_fields
    asked_to_clarify = completed_fields is not None and "needs_clarification=True" in completed_fields

    assert resolved_by_dialogue or asked_to_clarify


def test_stt_endpoint_never_calls_the_orchestrator(mock_voice):
    """The /voice/stt call itself must produce zero pipeline events -- it only transcribes."""

    with _OrchestratorLogs() as logs:
        _transcribe("What are the MATH 301 attendance requirements?")

    assert logs.event_names() == set()
