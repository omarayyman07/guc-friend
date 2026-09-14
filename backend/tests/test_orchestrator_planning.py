"""
Phase 10 integration tests -- the bounded planner wired into the real
orchestrator/API, not just its own unit tests. Real stack (TestClient,
real Chroma/embedding, Groq only where unavoidable), no mocking, per
project rule.

Because the Groq daily quota has been repeatedly exhausted during this
project's own testing (documented in every prior phase's report), these
tests validate the planner's own mechanics primarily through captured
logs (planning_decision/plan_created/plan_completed events) rather than
solely through the final generated answer text -- the same "verify what
actually happened, not what you hoped happened" discipline established
in test_orchestrator_dialogue.py. A quota-caused generation failure
downstream of a correctly-functioning plan is a pre-existing, unrelated
condition, not a Phase 10 regression.

Every chat created here is deleted in teardown.
"""

import logging

import pytest
import uuid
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

    def __init__(self, logger_name):
        self.records = []
        self._handler = None
        self._logger = logging.getLogger(logger_name)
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

    def events(self):
        return [record.getMessage() for record in self.records]

    def extra_fields_for(self, event_name):
        for record in self.records:
            if record.getMessage() == event_name:
                return getattr(record, "extra_fields", "")
        return None


def test_simple_question_does_not_invoke_the_planner(cleanup_chats):
    with _LogCollector("guc_friend.planner") as logs:
        response = client.post(
            "/ask", json={"question": "What is the MATH 301 attendance policy?", "history": []}
        )

    assert response.status_code == 200
    cleanup_chats.append(response.json()["chat_id"])

    decision_fields = logs.extra_fields_for("planning_decision")
    assert decision_fields is not None
    assert "used=False" in decision_fields
    assert "plan_created" not in logs.events()


def test_multi_entity_conditional_question_builds_and_executes_a_multi_step_plan(cleanup_chats):
    """
    The brief's own worked example shape, using the two real course
    codes actually in the ingested corpus (MATH 301, CSEN 202) so
    retrieval has real evidence to find regardless of Groq's quota
    state -- planning and evidence-gathering never touch Groq at all.
    """

    with _LogCollector("guc_friend.planner") as planner_logs, _LogCollector("guc_friend.tools") as tool_logs:
        response = client.post(
            "/ask",
            json={
                "question": (
                    "Can I still graduate if I failed CSEN 202, withdrew from MATH 301, "
                    "and still need 6 credits?"
                ),
                "history": [],
            },
        )

    assert response.status_code == 200
    cleanup_chats.append(response.json()["chat_id"])

    decision_fields = planner_logs.extra_fields_for("planning_decision")
    assert decision_fields is not None
    assert "used=True" in decision_fields

    created_fields = planner_logs.extra_fields_for("plan_created")
    assert created_fields is not None
    assert "decomposition_source=deterministic" in created_fields

    assert "plan_completed" in planner_logs.events()

    knowledge_search_calls = sum(
        1
        for record in tool_logs.records
        if record.getMessage() == "tool_started" and "tool_name=knowledge_search" in getattr(record, "extra_fields", "")
    )
    # Multiple retrieval steps (CSEN 202, MATH 301, graduation credits)
    # -- more than the single call a non-planned request would make.
    assert knowledge_search_calls >= 2


def test_budget_exhaustion_terminates_safely_with_partial_evidence(cleanup_chats, monkeypatch):
    monkeypatch.setattr("app.ai.planning.executor.PLANNER_MAX_TOOL_CALLS", 1)

    with _LogCollector("guc_friend.planner") as logs:
        response = client.post(
            "/ask",
            json={
                "question": (
                    "Can I still graduate if I failed CSEN 202, withdrew from MATH 301, "
                    "and still need 6 credits?"
                ),
                "history": [],
            },
        )

    # A safe terminal state -- never a crash, never a hang -- regardless
    # of Groq's own quota state downstream.
    assert response.status_code == 200
    cleanup_chats.append(response.json()["chat_id"])

    completed_fields = logs.extra_fields_for("plan_completed")
    assert completed_fields is not None
    assert "termination_reason=budget_exhausted_tool_calls" in completed_fields


def test_planner_disabled_falls_back_to_the_single_shot_pipeline(cleanup_chats, monkeypatch):
    monkeypatch.setattr("app.ai.planning.decision.PLANNER_ENABLED", False)

    with _LogCollector("guc_friend.planner") as logs:
        response = client.post(
            "/ask",
            json={
                "question": (
                    "Can I still graduate if I failed CSEN 202, withdrew from MATH 301, "
                    "and still need 6 credits?"
                ),
                "history": [],
            },
        )

    assert response.status_code == 200
    cleanup_chats.append(response.json()["chat_id"])

    decision_fields = logs.extra_fields_for("planning_decision")
    assert "used=False" in decision_fields
    assert "reason=planner_disabled" in decision_fields


def _register_and_login() -> dict:
    email = f"pytest-planning-{uuid.uuid4().hex[:12]}@guc-friend.test"
    password = "correct-horse-battery"

    register_response = client.post("/auth/register", json={"email": email, "password": password})
    assert register_response.status_code == 201

    token = register_response.json()["access_token"]

    return {"headers": {"Authorization": f"Bearer {token}"}}


def test_planning_never_leaks_one_users_memory_to_another(real_auth):
    """
    Two real, distinct authenticated users. User A tells the assistant a
    fact; user B asks a planned, memory-referencing question about
    "what I told you" in a completely separate chat. Planning's own
    MEMORY step must only ever surface user B's own memories (here:
    none), never user A's -- Phase 7 isolation applies to planning
    exactly as it does to every other memory access path.
    """

    user_a = _register_and_login()
    user_b = _register_and_login()

    seed_response = client.post(
        "/ask",
        json={"question": "My major is Computer Engineering and I am in my third year.", "history": []},
        headers=user_a["headers"],
    )
    assert seed_response.status_code == 200
    chat_a = seed_response.json()["chat_id"]

    with _LogCollector("guc_friend.tools") as logs:
        response_b = client.post(
            "/ask",
            json={
                "question": (
                    "Based on what I told you before, can I graduate if I failed CSEN 202 "
                    "and withdrew from MATH 301?"
                ),
                "history": [],
            },
            headers=user_b["headers"],
        )

    assert response_b.status_code == 200
    chat_b = response_b.json()["chat_id"]

    memory_completed = [
        record for record in logs.records
        if record.getMessage() == "tool_completed" and "tool_name=memory_search" in getattr(record, "extra_fields", "")
    ]

    # The tool ran (planning's memory step executed for user B) but
    # found nothing -- user A's memory must never surface here.
    assert memory_completed, "expected the planner's memory step to have run for user B"

    body_b = response_b.json()
    assert "computer engineering" not in body_b["answer"].lower()
    assert "third year" not in body_b["answer"].lower()

    client.delete(f"/chats/{chat_a}", headers=user_a["headers"])
    client.delete(f"/chats/{chat_b}", headers=user_b["headers"])
