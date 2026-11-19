"""
GUC sources in the answer pipeline: CMS/portal/website evidence joins email
under one budget. The model is a stand-in (no Groq); retrieval, routing,
persistence and the HTTP layer are the real ones.
"""

import pytest
from fastapi.testclient import TestClient

import app.ai.orchestrator as orchestrator_module
from app.config import MAIL_CONTEXT_MAX_CHARS
from app.guc_sources.database import GucSourcesDatabase
from app.guc_sources.parsers import PortalItem
from app.guc_sources.service import GucSourcesService
from app.guc_sources.site_index import SiteIndex
from app.main import app, orchestrator
from app.personal_evidence import PERSONAL_BLOCK_HEADER
from tests.conftest import TEST_USER_ID

client = TestClient(app)

QUIZ = PortalItem(
    kind="notification", title="Quiz 7 [Group: Winter 2026 - CSEN 502 - 5MET3 (Lecture)]",
    text="Notification System: Quiz 7 [Group: Winter 2026 - CSEN 502 - 5MET3 (Lecture)]\nFrom: Haytham Osman Ismail\n"
         "Date: 2026-11-18\nDear all, Quiz 7 is going to take place towards the end of the lecture on Monday, "
         "November 23. The quiz covers PDA design.",
    item_date="2026-11-18", course_code="CSEN 502",
)


class FakeLLM:
    def __init__(self):
        self.calls = []
        self.client = None

    def generate_answer(self, question, context, history=None, extra_instructions=None):
        self.calls.append({"question": question, "context": context, "extra": extra_instructions or ""})
        return "Quiz 7 is on Monday, November 23, and covers PDA design."


@pytest.fixture
def setup(monkeypatch, tmp_path):
    llm = FakeLLM()
    monkeypatch.setattr(orchestrator, "llm", llm)
    service = GucSourcesService(orchestrator.retriever.embedding_model,
                                database=GucSourcesDatabase(db_path=tmp_path / "guc.db"),
                                site_index=SiteIndex(tmp_path / "none.db"))
    monkeypatch.setattr(orchestrator, "guc_service", service)
    monkeypatch.setattr(orchestrator.tool_registry.get("guc_search"), "guc_service", service)
    chats = []
    yield llm, service, chats
    for chat_id in chats:
        client.delete(f"/chats/{chat_id}")


def ask(question, chats):
    body = client.post("/ask", json={"question": question, "history": []}).json()
    chats.append(body["chat_id"])
    return body


def test_greeting_never_calls_guc_search(setup, caplog):
    _, _, chats = setup
    caplog.set_level("INFO")
    ask("Hi", chats)
    assert "guc_search" not in caplog.text


def test_knowledge_question_uses_portal_notification(setup):
    llm, service, chats = setup
    service.save_portal(TEST_USER_ID, [QUIZ])
    service.mark_connected(TEST_USER_ID, "done")
    body = ask("When is quiz 7 in theory of computation?", chats)
    prompt = llm.calls[-1]["extra"]
    assert PERSONAL_BLOCK_HEADER in prompt
    assert "November 23" in prompt
    assert any(source.get("type") == "portal" for source in body["sources"])


def test_question_embedded_once_for_personal_search(setup, monkeypatch):
    _, service, _ = setup
    service.save_portal(TEST_USER_ID, [QUIZ])
    real = orchestrator.retriever.embedding_model

    class Counting:
        queries = 0

        def embed_documents(self, texts):
            return real.embed_documents(texts)

        def embed_query(self, query):
            Counting.queries += 1
            return real.embed_query(query)

    counting = Counting()
    monkeypatch.setattr(orchestrator.retriever, "embedding_model", counting)
    monkeypatch.setattr(orchestrator.mail_service, "_embedding_model", counting)
    monkeypatch.setattr(service, "_embedding_model", counting)
    context = orchestrator._retrieve_personal(TEST_USER_ID, "When is quiz 7 in theory of computation?", {})
    assert Counting.queries == 1
    assert "November 23" in context.context_text


def test_personal_block_respects_shared_budget(setup):
    llm, service, chats = setup
    items = [
        PortalItem(kind="notification", title=f"Quiz 7 update {i} [CSEN 502]", item_date="2026-11-18",
                   course_code="CSEN 502",
                   text=f"Quiz 7 theory of computation CSEN 502 update {i}: " + "PDA design details. " * 45)
        for i in range(10)
    ]
    service.save_portal(TEST_USER_ID, items)
    context = orchestrator._retrieve_personal(TEST_USER_ID, "When is quiz 7 in theory of computation?", {})
    assert context.context_text
    assert len(context.context_text) <= MAIL_CONTEXT_MAX_CHARS


def test_other_user_never_gets_owner_portal_data(setup):
    _, service, _ = setup
    service.save_portal("someone-else", [QUIZ])
    context = orchestrator._retrieve_personal(TEST_USER_ID, "When is quiz 7 in theory of computation?", {})
    assert "November 23" not in context.context_text


def test_no_mail_no_guc_adds_no_personal_block(setup):
    llm, _, chats = setup
    body = ask("When is quiz 7 in theory of computation?", chats)
    assert PERSONAL_BLOCK_HEADER not in llm.calls[-1]["extra"]
    assert not any(source.get("type") in ("portal", "cms", "website", "email") for source in body["sources"])


def _docs(*sizes):
    return [{"text": "x" * size, "rerank_score": 1 - i / 10} for i, size in enumerate(sizes)]


def test_make_room_drops_lowest_ranked_documents():
    from app.ai.orchestrator import _make_room_for_personal

    documents = _docs(1000, 1000, 1000, 1000, 1000)
    kept = _make_room_for_personal(documents, personal_chars=2500, min_keep=3)
    assert kept == documents[:3]  # 5000 -> at most 2500 chars of documents, never below 3 chunks


def test_make_room_keeps_everything_without_personal_evidence():
    from app.ai.orchestrator import _make_room_for_personal

    documents = _docs(1000, 1000, 1000, 1000)
    assert _make_room_for_personal(documents, personal_chars=0) == documents


def test_make_room_never_goes_below_min_keep():
    from app.ai.orchestrator import _make_room_for_personal

    documents = _docs(1000, 1000, 1000, 1000)
    assert len(_make_room_for_personal(documents, personal_chars=3000, min_keep=3)) == 3


def test_merge_reports_only_new_source_chars():
    from app.personal_evidence import SourceHit, merge_personal_evidence

    email = SourceHit(score=0.9, label="Email", text="e" * 500, source="email",
                      citation={"type": "email", "document": "A", "page": None})
    portal = SourceHit(score=0.8, label="Portal", text="p" * 700, source="portal",
                       citation={"type": "portal", "document": "B", "page": None})
    assert merge_personal_evidence([[email]], 3000).non_email_chars == 0
    assert 700 <= merge_personal_evidence([[email], [portal]], 3000).non_email_chars < 800
