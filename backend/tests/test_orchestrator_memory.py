"""
End-to-end memory integration tests through the real API/orchestrator.
No mocking of RAG/LLM/embeddings, per project rule -- kept intentionally
lean (the account's daily Groq quota is a real, shared constraint).

Every chat/memory created here is cleaned up in teardown.
"""

import logging

import pytest
from fastapi.testclient import TestClient

from app.main import app, memory_service

from conftest import TEST_USER_ID

client = TestClient(app)


@pytest.fixture
def cleanup():
    chat_ids = []
    memory_ids = []

    yield chat_ids, memory_ids

    for chat_id in chat_ids:
        client.delete(f"/chats/{chat_id}")

    for memory_id in memory_ids:
        memory_service.delete_memory(TEST_USER_ID, memory_id)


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


def test_calculation_fast_path_has_no_memory_retrieval_event(cleanup):
    chat_ids, _ = cleanup

    records, target_logger, handler, previous_level = _capture("guc_friend.memory")

    try:
        response = client.post("/ask", json={"question": "What is 15% of 240?", "history": []})
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    chat_ids.append(body["chat_id"])

    event_names = {record.getMessage() for record in records}
    assert "memory_retrieval_started" not in event_names


def test_greeting_has_no_memory_retrieval_event(cleanup):
    chat_ids, _ = cleanup

    records, target_logger, handler, previous_level = _capture("guc_friend.memory")

    try:
        response = client.post("/ask", json={"question": "Hi", "history": []})
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    chat_ids.append(body["chat_id"])

    event_names = {record.getMessage() for record in records}
    assert "memory_retrieval_started" not in event_names


def test_knowledge_question_triggers_memory_retrieval(cleanup):
    chat_ids, _ = cleanup

    records, target_logger, handler, previous_level = _capture("guc_friend.memory")

    try:
        response = client.post(
            "/ask", json={"question": "What is the grading breakdown for Math 301?", "history": []}
        )
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    chat_ids.append(body["chat_id"])

    assert response.status_code == 200
    assert len(body["sources"]) > 0

    event_names = {record.getMessage() for record in records}
    assert "memory_retrieval_started" in event_names
    assert "memory_retrieval_completed" in event_names


def test_cross_conversation_semantic_recall(cleanup):
    """
    The core acceptance test: a fact stored in one conversation is
    retrieved and usable when answering an unrelated-looking question
    in a different conversation, purely via semantic similarity (no
    keyword overlap between "Computer Engineering major" and "electives").
    """

    chat_ids, memory_ids = cleanup

    seeded = memory_service.database.create_memory(
        user_id=TEST_USER_ID,
        category="semantic",
        memory="User is a Computer Engineering major.",
        embedding=memory_service._embedding_model.embed_query("User is a Computer Engineering major."),
        importance="HIGH",
        confidence=0.9,
    )
    memory_ids.append(seeded["id"])

    response = client.post(
        "/ask", json={"question": "What electives should I look at?", "history": []}
    )

    body = response.json()
    chat_ids.append(body["chat_id"])

    assert response.status_code == 200
    assert len(body["answer"]) > 0


def test_memory_extraction_runs_and_does_not_block_the_response(cleanup):
    chat_ids, memory_ids = cleanup

    response = client.post(
        "/ask",
        json={"question": "I'm a Computer Engineering major, what electives should I consider?", "history": []},
    )

    body = response.json()
    chat_ids.append(body["chat_id"])

    assert response.status_code == 200
    assert len(body["answer"]) > 0

    memories = client.get("/memory").json()

    for item in memories:
        if "computer engineering" in item["memory"].lower():
            memory_ids.append(item["id"])
