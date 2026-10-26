"""API tests for /chat answering: model fallback, failures and the event stream.

Offline: the store, retrieval and generation are faked."""
import json

import groq
import httpx
import pytest
from fastapi.testclient import TestClient

from app import main, store
from app.auth import AuthUser, current_user
from app.generate import ModelChoice, ModelsUnavailable

MEMBER = AuthUser(id="member-1", is_anonymous=False)
SOURCE = {"id": 1, "doc_id": "mine", "doc_name": "Mine.pdf", "page": 2, "text": "t"}
BODY = {"question": "hi?", "doc_ids": ["mine"]}


@pytest.fixture
def client(monkeypatch):
    # startup must not touch a database
    monkeypatch.setattr(store, "init_schema", lambda: None)
    monkeypatch.setattr(store, "visible_document_ids", lambda owner_id, doc_ids: set(doc_ids))
    monkeypatch.setattr(store, "document_statuses",
                        lambda owner_id, doc_ids: {d: "ready" for d in doc_ids})
    monkeypatch.setattr(store, "refund_question", fail, raising=False)
    main.limiter.reset()
    main.app.dependency_overrides[current_user] = lambda: MEMBER
    with TestClient(main.app) as test_client:
        yield test_client
    main.app.dependency_overrides.clear()
    main.limiter.reset()


def fail(*args, **kwargs):
    raise AssertionError("must not be called")


def parse_sse(text: str) -> list[tuple[str, object]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_chat_returns_503_and_refunds_when_all_models_fail(client, monkeypatch):
    recorded, refunded = [], []

    def record_question(user_id, day):
        recorded.append((user_id, day))
        return 1

    def stream_answer(question, sources):
        raise ModelsUnavailable("no model")

    monkeypatch.setattr(store, "record_question", record_question)
    monkeypatch.setattr(store, "refund_question", lambda user_id, day: refunded.append((user_id, day)))
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [SOURCE])
    monkeypatch.setattr(main, "stream_answer", stream_answer)

    response = client.post("/chat", json=BODY)

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "The answer service is busy right now. Please try again in a few minutes.")
    assert len(recorded) == 1
    assert refunded == recorded
    assert refunded[0][0] == "member-1"


def test_chat_refunds_when_model_fails_without_fallback(client, monkeypatch):
    recorded, refunded = [], []

    def record_question(user_id, day):
        recorded.append((user_id, day))
        return 1

    def stream_answer(question, sources):
        request = httpx.Request("POST", "https://example.test")
        raise groq.AuthenticationError(
            "bad key", response=httpx.Response(401, request=request), body=None)

    monkeypatch.setattr(store, "record_question", record_question)
    monkeypatch.setattr(store, "refund_question", lambda user_id, day: refunded.append((user_id, day)))
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [SOURCE])
    monkeypatch.setattr(main, "stream_answer", stream_answer)

    with TestClient(main.app, raise_server_exceptions=False) as lenient:
        response = lenient.post("/chat", json=BODY)

    assert response.status_code == 500
    assert len(recorded) == 1
    assert refunded == recorded
    assert refunded[0][0] == "member-1"


@pytest.mark.parametrize("fallback", [False, True])
def test_chat_sends_model_event_before_tokens(client, monkeypatch, fallback):
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [SOURCE])
    monkeypatch.setattr(main, "stream_answer", lambda question, sources: (
        ModelChoice("model-x", fallback), iter(["Hel", "lo"])))

    response = client.post("/chat", json=BODY)

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert [name for name, _ in events] == ["sources", "model", "token", "token", "done"]
    assert events[0][1] == [{"n": 1, "doc_name": "Mine.pdf", "page": 2, "text": "t"}]
    assert events[1][1] == {"name": "model-x", "fallback": fallback}
    assert [data for name, data in events if name == "token"] == ["Hel", "lo"]


def test_chat_midstream_failure_sends_error_event_and_done(client, monkeypatch):
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [SOURCE])

    def tokens():
        yield "partial"
        raise RuntimeError("secret detail that must not reach the client")

    monkeypatch.setattr(main, "stream_answer", lambda question, sources: (
        ModelChoice("model-x", False), tokens()))

    response = client.post("/chat", json=BODY)

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert [name for name, _ in events] == ["sources", "model", "token", "error", "done"]
    assert events[3][1] == "The answer stopped unexpectedly. Please try again."
    assert "secret detail" not in response.text


def test_chat_with_no_sources_makes_no_model_call(client, monkeypatch):
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [])
    monkeypatch.setattr(main, "stream_answer", fail)

    response = client.post("/chat", json=BODY)

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert events == [
        ("sources", []),
        ("token", "I could not find anything relevant in the selected documents."),
        ("done", ""),
    ]
