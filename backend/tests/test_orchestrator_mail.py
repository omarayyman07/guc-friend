"""
Mail in the answer pipeline, through the real API/orchestrator (no RAG/LLM mocking).

Pipeline mechanics are asserted through logs, so they hold even when the
Groq quota is exhausted; the one assertion that needs a generated answer
skips on a quota/generation failure instead of passing silently.
"""

import logging
import re
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai.orchestrator import GENERATION_FAILURE_ANSWER
from app.mail.models import IngestBatch, IngestEmail
from app.main import app, mail_service
from tests.conftest import TEST_USER_ID

client = TestClient(app)

QUIZ_EMAIL = IngestEmail(
    external_id="ews-orch-quiz",
    subject="CSEN 401 Quiz 2 rescheduled",
    sender_name="Dr. Hany",
    sender_email="hany@guc.edu.eg",
    received_at=datetime(2026, 11, 3, 9, 30, tzinfo=timezone.utc),
    body_text="Dear students, Quiz 2 for CSEN 401 is moved to Sunday 9 November at 10:00 in room C7.301.",
)


@pytest.fixture
def seeded():
    """Seeds the quiz email for the session test user; always removes it and created chats."""

    mail_service.ingest(TEST_USER_ID, IngestBatch(emails=[QUIZ_EMAIL]))
    chat_ids = []
    other_users = []

    yield chat_ids, other_users

    mail_service.delete_all(TEST_USER_ID)
    for user_id in other_users:
        mail_service.delete_all(user_id)
    for chat_id in chat_ids:
        client.delete(f"/chats/{chat_id}")


class _Collector(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def logs():
    collectors = {}
    for name in ("guc_friend.tools", "guc_friend.mail"):
        target = logging.getLogger(name)
        handler = _Collector()
        collectors[name] = (target, handler, target.level)
        target.addHandler(handler)
        target.setLevel(logging.INFO)

    yield {name: entry[1].records for name, entry in collectors.items()}

    for target, handler, level in collectors.values():
        target.removeHandler(handler)
        target.setLevel(level)


def _field(record, key):
    match = re.search(rf"{key}=([^\s\]]+)", getattr(record, "extra_fields", ""))
    return match.group(1) if match else None


def _tools_started(records):
    return [_field(r, "tool_name") for r in records if r.getMessage() == "tool_started"]


def test_greeting_never_calls_mail_search(seeded, logs):
    chat_ids, _ = seeded
    response = client.post("/ask", json={"question": "Hi", "history": []})
    chat_ids.append(response.json()["chat_id"])
    assert "mail_search" not in _tools_started(logs["guc_friend.tools"])


def test_knowledge_question_includes_email_citation(seeded, logs):
    chat_ids, _ = seeded
    response = client.post(
        "/ask", json={"question": "Where and when is the CSEN 401 quiz 2 now?", "history": []}
    )
    body = response.json()
    chat_ids.append(body["chat_id"])

    assert "mail_search" in _tools_started(logs["guc_friend.tools"])
    searches = [r for r in logs["guc_friend.mail"] if r.getMessage() == "mail_search_completed"]
    assert searches and _field(searches[-1], "messages") == "1"

    if body["answer"] == GENERATION_FAILURE_ANSWER:
        pytest.skip("Groq generation failed (quota?) -- pipeline mechanics verified above")

    email_sources = [s for s in body["sources"] if s.get("type") == "email"]
    assert email_sources and email_sources[0]["document"] == "CSEN 401 Quiz 2 rescheduled"


def test_other_user_never_gets_owner_email(seeded, logs):
    chat_ids, other_users = seeded
    # The quiz email belongs to someone else; the session test user has none of theirs.
    mail_service.delete_all(TEST_USER_ID)
    owner = f"other-owner-{uuid.uuid4().hex[:8]}"
    other_users.append(owner)
    mail_service.ingest(owner, IngestBatch(emails=[QUIZ_EMAIL]))

    response = client.post(
        "/ask", json={"question": "Where and when is the CSEN 401 quiz 2 now?", "history": []}
    )
    body = response.json()
    chat_ids.append(body["chat_id"])

    searches = [r for r in logs["guc_friend.mail"] if r.getMessage() == "mail_search_completed"]
    assert all(_field(r, "messages") == "0" for r in searches)
    assert not [s for s in body["sources"] if s.get("type") == "email"]
    assert "C7.301" not in body["answer"]
