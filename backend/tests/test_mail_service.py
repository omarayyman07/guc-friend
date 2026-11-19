"""MailService: ingest -> chunk -> embed -> per-user search. Real local embedding model, temp db, no network."""

from datetime import datetime, timezone

import pytest

from app.ingestion.embeddings import EmbeddingModel
from app.mail.database import MailDatabase
from app.mail.models import IngestBatch, IngestEmail, IngestAttachment
from app.mail.service import MailService


@pytest.fixture(scope="module")
def embedding_model():
    return EmbeddingModel()


@pytest.fixture
def service(tmp_path, embedding_model):
    return MailService(embedding_model, database=MailDatabase(db_path=tmp_path / "mail.db"))


def _email(external_id, subject, body, attachments=None):
    return IngestEmail(
        external_id=external_id,
        subject=subject,
        sender_name="Dr. Hany",
        sender_email="hany@guc.edu.eg",
        received_at=datetime(2026, 11, 3, 9, 30, tzinfo=timezone.utc),
        body_text=body,
        attachments=attachments or [],
    )


QUIZ_EMAIL = _email(
    "ews-quiz",
    "CSEN 401 Quiz 2 rescheduled",
    "Dear students, Quiz 2 for CSEN 401 is moved to Sunday 9 November at 10:00 in room C7.301.",
)


def test_ingest_then_search_finds_relevant_email(service):
    result = service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    assert result == {"accepted": 1, "duplicates": 0}

    context = service.search("user-a", "When is the CSEN 401 quiz 2?")

    assert "C7.301" in context.context_text
    assert context.citations == [
        {
            "type": "email",
            "document": "CSEN 401 Quiz 2 rescheduled",
            "sender": "Dr. Hany",
            "received_at": "2026-11-03T09:30:00+00:00",
            "page": None,
        }
    ]


def test_duplicate_ingest_counts_as_duplicate(service):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    assert service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL])) == {"accepted": 0, "duplicates": 1}


def test_attachment_text_is_searchable_and_labelled(service):
    email = _email(
        "ews-att", "Lab manual", "Please find the lab manual attached.",
        attachments=[IngestAttachment(filename="lab3.pdf", text="Lab 3 requires an Arduino Uno and a breadboard.")],
    )
    service.ingest("user-a", IngestBatch(emails=[email]))
    context = service.search("user-a", "What hardware do I need for lab 3?")
    assert "Arduino" in context.context_text
    assert "lab3.pdf" in context.context_text


def test_irrelevant_query_returns_empty(service):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    context = service.search("user-a", "What is the recipe for chocolate cake?")
    assert context.context_text == ""
    assert context.citations == []


@pytest.mark.parametrize(
    "question",
    ["What are the attendance rules?", "Tell me about MATH 301", "What is the remarking fee?"],
)
def test_unrelated_university_question_excludes_email(service, question):
    # bge-small scores these 0.50-0.65 against the quiz email (all GUC text
    # looks alike to it), so a pure similarity floor would cite it wrongly.
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    assert service.search("user-a", question).citations == []


def test_different_course_code_does_not_match(service):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    assert service.search("user-a", "When is the CSEN 301 quiz?").citations == []


@pytest.mark.parametrize("question", ["where is my quiz?", "did my professor email about the quiz?"])
def test_loosely_worded_relevant_question_still_matches(service, question):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    assert service.search("user-a", question).citations


def test_ingest_header_only_email(service):
    email = _email("ews-empty", "Office hours cancelled tomorrow", "")
    assert service.ingest("user-a", IngestBatch(emails=[email]))["accepted"] == 1
    context = service.search("user-a", "Are office hours cancelled tomorrow?")
    assert context.citations and context.citations[0]["document"] == "Office hours cancelled tomorrow"


def test_search_is_user_scoped(service):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    context = service.search("user-b", "When is the CSEN 401 quiz 2?")
    assert context.context_text == "" and context.citations == []


def test_delete_all_clears_cache(service):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    assert service.search("user-a", "When is the CSEN 401 quiz 2?").citations
    assert service.delete_all("user-a")["deleted_messages"] == 1
    assert service.search("user-a", "When is the CSEN 401 quiz 2?").citations == []
    assert service.status("user-a")["message_count"] == 0


def test_context_respects_char_budget(service):
    long_body = "CSEN 401 quiz details. " * 400
    emails = [_email(f"ews-{i}", f"CSEN 401 quiz note {i}", long_body) for i in range(6)]
    service.ingest("user-a", IngestBatch(emails=emails))
    context = service.search("user-a", "CSEN 401 quiz details")
    assert len(context.context_text) <= 3000


def test_is_allowed_empty_list_means_off(service, monkeypatch):
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", set())
    assert service.is_allowed("owner@example.com") is False
    monkeypatch.setattr("app.mail.service.MAIL_SYNC_ALLOWED_EMAILS", {"owner@example.com"})
    assert service.is_allowed("Owner@Example.com") is True
    assert service.is_allowed("someone@example.com") is False


def test_mail_search_fills_hits_with_scores(service):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    context = service.search("user-a", "When is the CSEN 401 quiz 2?")
    assert context.hits
    top = context.hits[0]
    assert top.source == "email" and 0 < top.score <= 1
    assert "C7.301" in top.text
    assert top.citation["document"] == "CSEN 401 Quiz 2 rescheduled"
    assert top.label.startswith("Email")


def test_mail_search_accepts_precomputed_vector(service, embedding_model):
    service.ingest("user-a", IngestBatch(emails=[QUIZ_EMAIL]))
    vector = embedding_model.embed_query("When is the CSEN 401 quiz 2?")

    class NoQuery:
        def embed_query(self, query):
            raise AssertionError("embed_query must not be called when a vector is given")

    service._embedding_model = NoQuery()
    context = service.search("user-a", "When is the CSEN 401 quiz 2?", query_vector=vector)
    assert "C7.301" in context.context_text
