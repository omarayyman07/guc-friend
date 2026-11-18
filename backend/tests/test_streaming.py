import json

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _parse_events(lines):
    events = []
    current_event = None

    for line in lines:
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            events.append((current_event, json.loads(line[5:].strip())))

    return events


def test_stream_greeting_short_circuit():
    """Cheap (one small LLM reply, no retrieval) -- exercises the streaming wire format."""

    chat_id = None

    with client.stream(
        "POST",
        "/ask/stream",
        json={"question": "hi", "history": []},
    ) as response:

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")

        events = _parse_events(response.iter_lines())

    event_types = [event for event, _ in events]

    assert event_types[0] == "start"
    assert "token" in event_types
    assert event_types[-1] == "done"

    chat_id = events[0][1]["chat_id"]
    done_data = events[-1][1]

    assert done_data["chat_id"] == chat_id
    assert done_data["message_id"] is not None
    # Since 2026-11-18 the greeting is a real (streamed) model reply; the
    # canned "Hello! I'm GUC Friend..." is only the fallback.
    assert done_data["answer"].strip()
    assert done_data["sources"] == []

    client.delete(f"/chats/{chat_id}")


def test_stream_real_question_produces_sources_and_persists():
    """Full real pipeline through streaming -- no mocking, per project rule."""

    with client.stream(
        "POST",
        "/ask/stream",
        json={"question": "What are we taking in Math 301?", "history": []},
    ) as response:

        assert response.status_code == 200
        events = _parse_events(response.iter_lines())

    chat_id = events[0][1]["chat_id"]
    done_data = events[-1][1]

    token_events = [data["delta"] for event, data in events if event == "token"]
    streamed_answer = "".join(token_events)

    assert len(token_events) > 1  # actually streamed in pieces, not one blob
    assert streamed_answer == done_data["answer"]
    assert len(done_data["sources"]) > 0
    assert done_data["verification"] is not None

    chat = client.get(f"/chats/{chat_id}").json()
    assert chat["messages"][1]["content"] == streamed_answer
    assert chat["messages"][1]["sources"] == done_data["sources"]

    client.delete(f"/chats/{chat_id}")


def test_stream_empty_question_returns_400():
    response = client.post(
        "/ask/stream",
        json={"question": "   ", "history": []},
    )

    assert response.status_code == 400


def test_stream_nonexistent_chat_returns_404():
    response = client.post(
        "/ask/stream",
        json={"chat_id": "does-not-exist", "question": "hi", "history": []},
    )

    assert response.status_code == 404
