"""
End-to-end tool-routing tests through the real API/orchestrator. No
mocking of RAG/LLM/embeddings, per project rule -- kept lean given the
account's daily Groq quota is a real, shared constraint. Verifies that
Phase 4's registry integration didn't change Phase 2/3 routing
behavior, just made it observable via uniform tool_started/completed
events.

Every chat/memory created here is cleaned up in teardown.
"""

import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.ai.tools.models import ToolRequest
from app.main import app, memory_service, orchestrator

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
    """Attaches a handler directly to the named logger (bypasses propagate=False)."""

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
    """
    The logging adapter (app/observability/logging.py) flattens
    extra={...} into one "extra_fields" string attribute (e.g.
    "[request_id=... tool_name=calculator]"), not individual LogRecord
    attributes -- so field values are pulled out with a small regex,
    the same pattern used in test_orchestrator_routing.py.
    """

    extra_fields = getattr(record, "extra_fields", "")
    match = re.search(rf"{key}=([^\s\]]+)", extra_fields)

    return match.group(1) if match else None


def _tool_names(records):
    return [_extra_field(record, "tool_name") for record in records if record.getMessage() == "tool_started"]


def test_greeting_invokes_no_tools(cleanup):
    chat_ids, _ = cleanup

    records, target_logger, handler, previous_level = _capture("guc_friend.tools")
    try:
        response = client.post("/ask", json={"question": "Hi", "history": []})
    finally:
        _release(target_logger, handler, previous_level)

    chat_ids.append(response.json()["chat_id"])

    assert _tool_names(records) == []


def test_calculation_invokes_only_the_calculator(cleanup):
    chat_ids, _ = cleanup

    records, target_logger, handler, previous_level = _capture("guc_friend.tools")
    try:
        response = client.post("/ask", json={"question": "What is 15% of 240?", "history": []})
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    chat_ids.append(body["chat_id"])

    assert "36" in body["answer"]
    assert _tool_names(records) == ["calculator"]


def test_knowledge_question_invokes_knowledge_search(cleanup):
    chat_ids, _ = cleanup

    records, target_logger, handler, previous_level = _capture("guc_friend.tools")
    try:
        response = client.post(
            "/ask", json={"question": "What is the grading breakdown for Math 301?", "history": []}
        )
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    chat_ids.append(body["chat_id"])

    assert len(body["sources"]) > 0
    assert "knowledge_search" in _tool_names(records)


def test_multi_tool_sequence_and_consistent_request_id(cleanup):
    """
    Seeds a memory directly (no Groq cost), then asks a real knowledge
    question -- exercising the existing "memory + RAG together" flow
    from Phase 3, now observable as two distinct tool_started/completed
    pairs sharing one request_id.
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

    records, target_logger, handler, previous_level = _capture("guc_friend.tools")
    try:
        response = client.post(
            "/ask", json={"question": "What is the grading breakdown for Math 301?", "history": []}
        )
    finally:
        _release(target_logger, handler, previous_level)

    body = response.json()
    chat_ids.append(body["chat_id"])

    tool_names = _tool_names(records)
    assert "knowledge_search" in tool_names
    assert "memory_search" in tool_names

    request_ids = {_extra_field(record, "request_id") for record in records}
    assert len(request_ids) == 1
    assert None not in request_ids


def test_unregistered_tool_name_rejected_on_the_real_wired_up_registry():
    """
    Security check against the actual production registry (not an
    isolated test double) -- confirms the allowlist holds on the real
    object the API uses, not just in unit tests.
    """

    result = orchestrator.tool_registry.execute(
        ToolRequest(tool_name="shell_exec", arguments={"command": "rm -rf /"})
    )

    assert result.success is False
    assert "Unknown tool" in result.error
