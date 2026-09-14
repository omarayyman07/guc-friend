"""
Phase 9 integration tests -- the deterministic reference resolver wired
into the real orchestrator/API, not just its own unit tests. Real stack
(TestClient, real Chroma/embedding/Groq), no mocking, per project rule.

Covers: a confidently-resolved reference actually reaching retrieval with
the expected resolved content; the clarification short-circuit correctly
skipping retrieval/generation entirely; the pre-existing implicit-follow-up
LLM tier still working (regression); and the new observability fields
(reference_type, reference_confidence_bucket, topic_transition,
resolution_source) appearing on a consistent request_id.

Every chat created here is deleted in teardown.
"""

import logging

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


class _LogCollector:
    """
    Attaches directly to the orchestrator's own logger (see
    test_orchestrator_routing.py's identical rationale: "guc_friend" sets
    propagate=False, so caplog's root-attached handler never sees these).
    """

    def __init__(self):
        self.records = []
        self._handler = None
        self._logger = logging.getLogger("guc_friend.orchestrator")
        self._previous_level = self._logger.level

    def __enter__(self):
        class _Handler(logging.Handler):
            def emit(_self, record):
                self.records.append(record)

        self._handler = _Handler()
        self._logger.addHandler(self._handler)
        self._logger.setLevel(logging.INFO)
        return self

    def __exit__(self, *exc):
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(self._previous_level)

    def extra_fields_for(self, event_name):
        for record in self.records:
            if record.getMessage() == event_name:
                return getattr(record, "extra_fields", "")
        return None


def test_pronoun_reference_resolves_deterministically_and_reaches_retrieval(cleanup_chats):
    """
    "it" after a single established course entity should resolve without
    any LLM rewrite call -- confirmed both by the retrieved sources
    actually being about that course, and by resolution_source=deterministic
    in the log.
    """

    r1 = client.post("/ask", json={"question": "Tell me about MATH 301.", "history": []})
    assert r1.status_code == 200
    chat_id = r1.json()["chat_id"]
    cleanup_chats.append(chat_id)

    with _LogCollector() as logs:
        r2 = client.post(
            "/ask", json={"chat_id": chat_id, "question": "What about it?", "history": []}
        )

    assert r2.status_code == 200
    body = r2.json()

    assert len(body["sources"]) > 0
    assert any("MATH301" in s["document"] for s in body["sources"])

    context_fields = logs.extra_fields_for("context_resolved")
    assert context_fields is not None
    assert "resolution_source=deterministic" in context_fields
    assert "reference_type=pronoun" in context_fields


def test_ambiguous_pronoun_short_circuits_to_clarification_without_retrieval(cleanup_chats):
    """
    Two course entities introduced in the same turn, then a bare "it"
    with no comparative signal to break the tie -- a genuine ambiguity,
    per the resolver's own unit tests. The orchestrator must ask for
    clarification instead of guessing, and must skip retrieval/generation
    entirely (no retrieval_started event at all).
    """

    r1 = client.post(
        "/ask",
        json={"question": "Tell me about MATH 301 and CSEN 202.", "history": []},
    )
    assert r1.status_code == 200
    chat_id = r1.json()["chat_id"]
    cleanup_chats.append(chat_id)

    with _LogCollector() as logs:
        r2 = client.post(
            "/ask", json={"chat_id": chat_id, "question": "What about it?", "history": []}
        )

    assert r2.status_code == 200
    body = r2.json()

    assert body["sources"] == []

    event_names = {record.getMessage() for record in logs.records}
    assert "retrieval_started" not in event_names
    assert "generation_started" not in event_names

    completed_fields = logs.extra_fields_for("request_completed")
    assert completed_fields is not None
    assert "needs_clarification=True" in completed_fields


def test_implicit_follow_up_without_a_reference_word_still_works(cleanup_chats):
    """
    Regression guard: a follow-up with no pronoun/ordinal/relational word
    at all ("the grading" -- no explicit reference token) has no
    deterministic pattern to match, so it must still fall through to the
    existing, unchanged LLM QueryRewriter tier exactly as before Phase 9.
    """

    r1 = client.post("/ask", json={"question": "Tell me about MATH 301.", "history": []})
    chat_id = r1.json()["chat_id"]
    cleanup_chats.append(chat_id)

    with _LogCollector() as logs:
        r2 = client.post(
            "/ask", json={"chat_id": chat_id, "question": "What about the grading?", "history": []}
        )

    assert r2.status_code == 200
    body = r2.json()

    assert len(body["sources"]) > 0
    assert any("MATH301" in s["document"] for s in body["sources"])

    context_fields = logs.extra_fields_for("context_resolved")
    assert context_fields is not None
    assert "resolution_source=llm" in context_fields


def test_consistent_request_id_across_dialogue_and_orchestration_events(cleanup_chats):
    """
    The new Phase 9 observability fields (reference_type,
    reference_confidence_bucket, topic_transition, resolution_source)
    must appear on the same request_id as every other event for the
    request -- traceable end-to-end, same guarantee Phase 2 established.
    """

    import re

    r1 = client.post("/ask", json={"question": "Tell me about MATH 301.", "history": []})
    chat_id = r1.json()["chat_id"]
    cleanup_chats.append(chat_id)

    with _LogCollector() as logs:
        r2 = client.post(
            "/ask", json={"chat_id": chat_id, "question": "What about it?", "history": []}
        )

    assert r2.status_code == 200

    request_ids = set()
    for record in logs.records:
        match = re.search(r"request_id=([^\s\]]+)", getattr(record, "extra_fields", ""))
        if match:
            request_ids.add(match.group(1))

    assert len(request_ids) == 1
    assert "None" not in request_ids

    context_fields = logs.extra_fields_for("context_resolved")
    assert "topic_transition=" in context_fields
    assert "reference_confidence_bucket=" in context_fields
