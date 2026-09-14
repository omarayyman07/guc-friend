"""
End-to-end verification tests through the real API/orchestrator. No
mocking of RAG/LLM/embeddings, per project rule -- kept lean given the
account's daily Groq quota is a real, shared constraint. The bulk of
verification's own logic is covered quota-free in
test_verification_service.py; this file only confirms the orchestrator
wiring (pipeline-aware skipping, event sequence, request_id) on the
real stack.

Every chat created here is cleaned up in teardown.
"""

import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture
def cleanup_chats():
    chat_ids = []

    yield chat_ids

    for chat_id in chat_ids:
        client.delete(f"/chats/{chat_id}")


def _capture(logger_name):
    """Attaches a handler directly to the named logger (bypasses propagate=False -- see test_orchestrator_routing.py)."""

    records = []

    class _Collector(logging.Handler):
        def emit(self, record):
            records.append(record)

    target_logger = logging.getLogger(logger_name)
    handler = _Collector()
    previous_level = target_logger.level

    target_logger.addHandler(handler)
    target_logger.setLevel(logging.INFO)

    return records, target_logger, handler, previous_level


def _release(target_logger, handler, previous_level):
    target_logger.removeHandler(handler)
    target_logger.setLevel(previous_level)


def _extra_field(record, key):
    extra_fields = getattr(record, "extra_fields", "")
    match = re.search(rf"{key}=([^\s\]]+)", extra_fields)
    return match.group(1) if match else None


def test_greeting_skips_verification(cleanup_chats):
    records, target_logger, handler, previous_level = _capture("guc_friend.verification")

    try:
        response = client.post("/ask", json={"question": "Hi", "history": []})
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    event_names = {record.getMessage() for record in records}
    assert "verification_started" not in event_names


def test_calculation_fast_path_skips_verification(cleanup_chats):
    records, target_logger, handler, previous_level = _capture("guc_friend.verification")

    try:
        response = client.post("/ask", json={"question": "What is 15% of 240?", "history": []})
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert "36" in body["answer"]

    event_names = {record.getMessage() for record in records}
    assert "verification_started" not in event_names


def test_knowledge_question_runs_verification_with_consistent_request_id(cleanup_chats):
    records, target_logger, handler, previous_level = _capture("guc_friend.verification")

    try:
        response = client.post(
            "/ask", json={"question": "What is the grading breakdown for Math 301?", "history": []}
        )
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert response.status_code == 200
    assert body["verification"] is not None
    assert body["verification"]["status"] in {"SUPPORTED", "PARTIALLY_SUPPORTED", "UNSUPPORTED"}

    event_names = {record.getMessage() for record in records}
    assert "verification_started" in event_names
    assert "verification_completed" in event_names

    request_ids = {_extra_field(record, "request_id") for record in records}
    assert len(request_ids) == 1
    assert None not in request_ids


def test_response_model_shape_unchanged(cleanup_chats):
    """QuestionResponse must not leak internal verification fields (issues, unsupported_claims, recommended_action, etc.)."""

    response = client.post("/ask", json={"question": "What are the remarking regulations?", "history": []})
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert set(body.keys()) == {"chat_id", "message_id", "answer", "sources", "verification", "confidence"}
    assert set(body["verification"].keys()) <= {"status", "overlap"}
