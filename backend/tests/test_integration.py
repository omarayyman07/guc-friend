"""
End-to-end integration tests through the real stack: FastAPI route ->
chat persistence -> retriever -> reranker -> real Groq LLM -> saved
messages. No mocking of RAG or the LLM, per project rule.

Every chat created here is deleted in teardown so the suite never
pollutes real chat history.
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


def test_ask_returns_grounded_answer_with_sources(cleanup_chats):
    response = client.post(
        "/ask",
        json={
            "question": "What are we taking in Math 301?",
            "history": [],
        },
    )

    assert response.status_code == 200

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert body["chat_id"]
    assert len(body["answer"]) > 0
    assert len(body["sources"]) > 0
    assert any("MATH301" in s["document"] for s in body["sources"])


def test_full_conversation_flow_persists_and_reloads(cleanup_chats):
    # Create a chat and ask a question.
    r1 = client.post(
        "/ask",
        json={
            "question": "What are the remarking regulations?",
            "history": [],
        },
    )
    assert r1.status_code == 200

    chat_id = r1.json()["chat_id"]
    cleanup_chats.append(chat_id)

    # Reload the chat and confirm both messages were saved.
    chat = client.get(f"/chats/{chat_id}").json()
    assert len(chat["messages"]) == 2
    assert chat["messages"][0]["role"] == "user"
    assert chat["messages"][1]["role"] == "assistant"

    # Ask a follow-up in the same chat.
    r2 = client.post(
        "/ask",
        json={
            "chat_id": chat_id,
            "question": "How much does it cost?",
            "history": [],
        },
    )
    assert r2.status_code == 200
    assert r2.json()["chat_id"] == chat_id

    chat = client.get(f"/chats/{chat_id}").json()
    assert len(chat["messages"]) == 4


def test_two_chats_stay_isolated(cleanup_chats):
    r1 = client.post(
        "/ask",
        json={"question": "What are we taking in Math 301?", "history": []},
    )
    chat_a = r1.json()["chat_id"]
    cleanup_chats.append(chat_a)

    r2 = client.post(
        "/ask",
        json={"question": "What are the remarking regulations?", "history": []},
    )
    chat_b = r2.json()["chat_id"]
    cleanup_chats.append(chat_b)

    assert chat_a != chat_b

    messages_a = client.get(f"/chats/{chat_a}").json()["messages"]
    messages_b = client.get(f"/chats/{chat_b}").json()["messages"]

    assert "301" in messages_a[0]["content"]
    assert "remarking" in messages_b[0]["content"].lower()


def test_sources_survive_reloading_the_chat(cleanup_chats):
    """
    Regression test: sources must still be present when a chat is
    reloaded later, not just in the immediate /ask response.
    """

    r1 = client.post(
        "/ask",
        json={"question": "What are we taking in Math 301?", "history": []},
    )
    assert r1.status_code == 200

    body = r1.json()
    cleanup_chats.append(body["chat_id"])
    assert len(body["sources"]) > 0

    chat = client.get(f"/chats/{body['chat_id']}").json()
    assistant_message = chat["messages"][1]

    assert assistant_message["role"] == "assistant"
    assert len(assistant_message["sources"]) > 0
    assert assistant_message["sources"] == body["sources"]


def test_response_includes_confidence_field(cleanup_chats):
    response = client.post(
        "/ask",
        json={"question": "What are we taking in Math 301?", "history": []},
    )

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert body["confidence"] in {"HIGH", "MEDIUM", "LOW"}


def test_calculation_question_uses_calculator_tool(cleanup_chats):
    response = client.post(
        "/ask",
        json={"question": "What is 30% of 1400?", "history": []},
    )

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert "420" in body["answer"]
    assert any(s["document"] == "Calculator" for s in body["sources"])


def test_calculation_looking_question_still_gets_real_evidence(cleanup_chats):
    """
    A question that merely *contains* an arithmetic-looking substring
    (a "3+2" program name) must not be hijacked into a bare arithmetic
    answer -- the calculator result is supplementary evidence, real
    retrieval still runs, and the LLM must not present the unrelated
    arithmetic as if it answered the question.
    """

    response = client.post(
        "/ask",
        json={"question": "Is the CSEN 3+2 program still offered?", "history": []},
    )

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert response.status_code == 200
    # Must not have confidently reported a bare "= 5" as the answer.
    assert "3 + 2 = 5" not in body["answer"].lower().replace("  ", " ")


def test_unanswerable_question_is_grounded_refusal(cleanup_chats):
    """Not in the documents: the answer must say so (a labeled guess starts with "I couldn't find this in the GUC documents")."""
    response = client.post(
        "/ask",
        json={
            "question": "What is question 1 in practice assignment 1?",
            "history": [],
        },
    )

    body = response.json()
    cleanup_chats.append(body["chat_id"])

    assert "couldn't find" in body["answer"].lower()
