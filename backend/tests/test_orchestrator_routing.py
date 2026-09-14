"""
End-to-end pipeline-selection tests through the real API/orchestrator.
No mocking of RAG or the LLM, per project rule. Verifies that the
intent classifier + pipeline selection actually route each kind of
message the way Stage 2 specifies: greetings/casual/high-confidence
calculations skip retrieval and generation entirely; real questions,
follow-ups, and comparisons go through full retrieval.

Every chat created here is deleted in teardown.
"""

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


def test_greeting_pipeline_skips_retrieval_and_generation(cleanup_chats):
    response = client.post("/ask", json={"question": "Hi", "history": []})

    assert response.status_code == 200
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert body["sources"] == []
    assert body["verification"]["status"] == "SUPPORTED"
    assert body["confidence"] == "HIGH"


def test_casual_conversation_pipeline_skips_retrieval(cleanup_chats):
    response = client.post("/ask", json={"question": "how are you?", "history": []})

    assert response.status_code == 200
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert body["sources"] == []
    assert body["confidence"] == "HIGH"


def test_high_confidence_calculation_skips_rag(cleanup_chats):
    """"What is 15% of 240?" is essentially just the calculation -- fast path, no retrieval, no generation LLM call."""

    response = client.post("/ask", json={"question": "What is 15% of 240?", "history": []})

    assert response.status_code == 200
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert "36" in body["answer"]
    assert len(body["sources"]) == 1
    assert body["sources"][0]["document"] == "Calculator"


def test_ambiguous_calculation_still_gets_full_evidence(cleanup_chats):
    """
    A calculation-looking substring buried in a longer question (a
    program name, not arithmetic) must not take the fast path -- it
    still needs real retrieval to answer correctly.
    """

    response = client.post(
        "/ask", json={"question": "Is the CSEN 3+2 program still offered?", "history": []}
    )

    assert response.status_code == 200
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    # More than just a bare calculator result -- real evidence was retrieved.
    assert not (len(body["sources"]) == 1 and body["sources"][0]["document"] == "Calculator")


def test_knowledge_question_retrieves_real_sources(cleanup_chats):
    response = client.post(
        "/ask", json={"question": "What is the grading breakdown for Math 301?", "history": []}
    )

    assert response.status_code == 200
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert len(body["sources"]) > 0


def test_follow_up_resolves_reference_before_retrieval(cleanup_chats):
    r1 = client.post("/ask", json={"question": "Tell me about Math 301.", "history": []})
    chat_id = r1.json()["chat_id"]
    cleanup_chats.append(chat_id)

    r2 = client.post(
        "/ask", json={"chat_id": chat_id, "question": "What about the grading?", "history": []}
    )

    assert r2.status_code == 200
    body = r2.json()

    assert len(body["sources"]) > 0
    assert any("MATH301" in s["document"] for s in body["sources"])


def test_comparison_question_retrieves_and_answers(cleanup_chats):
    response = client.post(
        "/ask",
        json={
            "question": "Compare the grading breakdown for Math 301 and the remarking regulations.",
            "history": [],
        },
    )

    assert response.status_code == 200
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert len(body["answer"]) > 0
    assert len(body["sources"]) > 0


def test_procedural_question_answers_without_crashing(cleanup_chats):
    response = client.post(
        "/ask", json={"question": "How do I request a remark?", "history": []}
    )

    assert response.status_code == 200
    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert len(body["answer"]) > 0


def test_exact_named_events_fire_with_a_consistent_request_id(cleanup_chats):
    """
    Every log event for one /ask call must carry the same request_id,
    and the canonical event names must actually fire -- this is what
    makes a request traceable end-to-end through the orchestrator.

    Attaches a handler directly to the orchestrator's own logger rather
    than using pytest's caplog: the app deliberately sets
    propagate=False on the "guc_friend" logger (so its output doesn't
    get double-handled by any host framework's root handlers), which
    also means caplog's default root-attached handler never sees these
    records.
    """

    import logging
    import re

    records = []

    class _Collector(logging.Handler):
        def emit(self, record):
            records.append(record)

    target_logger = logging.getLogger("guc_friend.orchestrator")
    handler = _Collector()
    previous_level = target_logger.level

    target_logger.addHandler(handler)
    target_logger.setLevel(logging.INFO)

    try:
        response = client.post(
            "/ask", json={"question": "What is the grading breakdown for Math 301?", "history": []}
        )
    finally:
        target_logger.removeHandler(handler)
        target_logger.setLevel(previous_level)

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    event_names = {record.getMessage() for record in records}

    for expected_event in [
        "request_received",
        "intent_detected",
        "pipeline_selected",
        "context_resolved",
        "retrieval_started",
        "retrieval_completed",
        "generation_started",
        "generation_completed",
        "request_completed",
    ]:
        assert expected_event in event_names, f"missing log event: {expected_event}"

    request_ids = set()

    for record in records:
        extra_fields = getattr(record, "extra_fields", "")
        match = re.search(r"request_id=([^\s\]]+)", extra_fields)

        if match:
            request_ids.add(match.group(1))

    assert len(request_ids) == 1
    assert "None" not in request_ids
