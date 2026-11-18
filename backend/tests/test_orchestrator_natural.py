"""
Natural-assistant behaviour (2026-11-18 design): real replies to small
talk, no refusal before generation, verification labels but never
replaces. The model is a stand-in here (no Groq) so these run offline;
retrieval, routing, persistence and the HTTP layer are the real ones.
"""

import pytest
from fastapi.testclient import TestClient

import app.ai.orchestrator as orchestrator_module
from app.ai.orchestrator import CASUAL_RESPONSE, GREETING_RESPONSE, NO_EVIDENCE_GUIDANCE, SMALL_TALK_GUIDANCE
from app.ai.verification.models import RecommendedAction
from app.main import app, orchestrator

client = TestClient(app)


class FakeLLM:
    def __init__(self, answer="Hey! Happy to help with anything.", fail=False):
        self.answer = answer
        self.fail = fail
        self.calls = []
        self.client = None

    def generate_answer(self, question, context, history=None, extra_instructions=None):
        self.calls.append({"question": question, "context": context, "extra": extra_instructions or ""})
        if self.fail:
            raise RuntimeError("groq down")
        return self.answer


@pytest.fixture
def fake_llm(monkeypatch):
    llm = FakeLLM()

    def fake_stream(provider, question, context, history=None, extra_instructions=None):
        provider.calls.append({"question": question, "context": context, "extra": extra_instructions or ""})
        if provider.fail:
            raise RuntimeError("groq down")
        for word in provider.answer.split(" "):
            yield word + " "

    monkeypatch.setattr(orchestrator, "llm", llm)
    monkeypatch.setattr(orchestrator_module, "stream_answer", fake_stream)
    chats = []
    yield llm, chats
    for chat_id in chats:
        client.delete(f"/chats/{chat_id}")


@pytest.fixture
def no_retrieval_allowed(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("retrieval must not run for small talk")

    monkeypatch.setattr(orchestrator, "_gather_evidence", boom)


def _stream(question):
    events = []
    with client.stream("POST", "/ask/stream", json={"question": question, "history": []}) as response:
        event = None
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                import json
                events.append((event, json.loads(line[5:])))
    return events


def test_greeting_uses_llm_and_no_retrieval(fake_llm, no_retrieval_allowed):
    llm, chats = fake_llm
    body = client.post("/ask", json={"question": "Hi", "history": []}).json()
    chats.append(body["chat_id"])

    assert body["answer"] == "Hey! Happy to help with anything."
    assert body["sources"] == []
    assert SMALL_TALK_GUIDANCE in llm.calls[0]["extra"]
    assert llm.calls[0]["context"] == ""


def test_greeting_falls_back_to_canned_when_llm_fails(fake_llm, no_retrieval_allowed):
    llm, chats = fake_llm
    llm.fail = True
    body = client.post("/ask", json={"question": "Hi", "history": []}).json()
    chats.append(body["chat_id"])
    assert body["answer"] == GREETING_RESPONSE

    body = client.post("/ask", json={"question": "how are you?", "history": []}).json()
    chats.append(body["chat_id"])
    assert body["answer"] == CASUAL_RESPONSE


def test_streamed_greeting_uses_llm_and_falls_back(fake_llm, no_retrieval_allowed):
    llm, chats = fake_llm
    events = _stream("Hi")
    chats.append(events[0][1]["chat_id"])
    done = events[-1][1]
    assert done["answer"].strip() == "Hey! Happy to help with anything."
    assert [e for e, _ in events].count("token") > 1  # streamed word by word

    llm.fail = True
    events = _stream("Hi")
    chats.append(events[0][1]["chat_id"])
    assert events[-1][1]["answer"] == GREETING_RESPONSE


def test_no_documents_still_generates(fake_llm, monkeypatch):
    llm, chats = fake_llm
    llm.answer = "Recursion is when a function calls itself."
    monkeypatch.setattr(orchestrator, "_gather_evidence", lambda *a, **k: ([], 0, a[5]))

    body = client.post("/ask", json={"question": "Explain recursion simply", "history": []}).json()
    chats.append(body["chat_id"])

    assert body["answer"] == "Recursion is when a function calls itself."
    assert body["verification"] == {"status": "GENERAL", "overlap": 0.0}
    assert body["sources"] == []
    assert NO_EVIDENCE_GUIDANCE in llm.calls[0]["extra"]


def test_insufficient_evidence_still_generates_without_sources(fake_llm, monkeypatch):
    llm, chats = fake_llm
    llm.answer = "I couldn't find this in the GUC documents — my best guess: early January."
    weak = [{"text": "Unrelated cafeteria menu", "document": "menu.pdf", "page": 1, "rerank_score": 0.01, "chunk_id": "x"}]
    monkeypatch.setattr(orchestrator, "_gather_evidence", lambda *a, **k: (weak, 1, a[5]))

    events = _stream("When is the CSEN 401 final exam?")
    chats.append(events[0][1]["chat_id"])
    done = events[-1][1]

    assert done["answer"].startswith("I couldn't find this in the GUC documents")
    assert done["sources"] == []
    assert done["verification"]["status"] == "GENERAL"


def test_revise_does_not_regenerate_or_replace(fake_llm, monkeypatch):
    llm, chats = fake_llm
    llm.answer = "Tutorial attendance: you may miss up to 25% of sessions."
    strong = [{
        "text": "MATH 301 tutorial attendance: no more than 25% of tutorial sessions may be missed.",
        "document": "MATH301_Winter2025.pdf", "page": 2, "rerank_score": 0.9, "chunk_id": "c1",
    }]
    monkeypatch.setattr(orchestrator, "_gather_evidence", lambda *a, **k: (strong, 1, a[5]))

    real_verify = orchestrator.verification_service.verify

    def always_revise(**kwargs):
        result = real_verify(**kwargs)
        return result.model_copy(update={"recommended_action": RecommendedAction.REVISE, "passed": False})

    monkeypatch.setattr(orchestrator.verification_service, "verify", always_revise)

    body = client.post("/ask", json={"question": "What is the MATH 301 tutorial attendance rule?", "history": []}).json()
    chats.append(body["chat_id"])

    assert len(llm.calls) == 1
    assert body["answer"] == "Tutorial attendance: you may miss up to 25% of sessions."
    assert body["sources"]  # the real evidence is still cited


def test_answer_unrelated_to_retrieved_documents_is_reported_as_general(fake_llm, monkeypatch):
    llm, chats = fake_llm
    llm.answer = "Recursion is when a function calls itself until a base case stops it."
    unrelated = [{
        "text": "CSEN 403 grading: quizzes 10%, assignments 15%, midterm 25%, final exam 50%.",
        "document": "CSEN403 Course Page.md", "page": 1, "rerank_score": 0.9, "chunk_id": "c9",
    }]
    monkeypatch.setattr(orchestrator, "_gather_evidence", lambda *a, **k: (unrelated, 1, a[5]))

    events = _stream("Explain recursion simply")
    chats.append(events[0][1]["chat_id"])
    done = events[-1][1]

    assert done["verification"]["status"] == "GENERAL"
    assert done["sources"] == []


def _stream_with_mode(question, mode):
    import json
    events = []
    with client.stream("POST", "/ask/stream", json={"question": question, "history": [], "mode": mode}) as response:
        assert response.status_code == 200
        event = None
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                events.append((event, json.loads(line[5:])))
    return events


def test_voice_mode_adds_spoken_reply_guidance(fake_llm, monkeypatch):
    from app.ai.orchestrator import VOICE_REPLY_GUIDANCE

    llm, chats = fake_llm
    monkeypatch.setattr(orchestrator, "_gather_evidence", lambda *a, **k: ([], 0, a[5]))

    events = _stream_with_mode("Explain recursion simply", "voice")
    chats.append(events[0][1]["chat_id"])
    assert VOICE_REPLY_GUIDANCE in llm.calls[0]["extra"]

    events = _stream_with_mode("hi", "voice")
    chats.append(events[0][1]["chat_id"])
    assert VOICE_REPLY_GUIDANCE in llm.calls[1]["extra"]


def test_text_mode_has_no_voice_guidance(fake_llm, monkeypatch):
    from app.ai.orchestrator import VOICE_REPLY_GUIDANCE

    llm, chats = fake_llm
    monkeypatch.setattr(orchestrator, "_gather_evidence", lambda *a, **k: ([], 0, a[5]))

    events = _stream_with_mode("Explain recursion simply", "text")
    chats.append(events[0][1]["chat_id"])
    assert VOICE_REPLY_GUIDANCE not in llm.calls[0]["extra"]


def test_unknown_mode_is_rejected():
    response = client.post("/ask/stream", json={"question": "hi", "history": [], "mode": "shout"})
    assert response.status_code == 422
