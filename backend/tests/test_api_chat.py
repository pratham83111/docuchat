"""API tests for /chat answering: model fallback, failures, the event stream and saved turns.

Offline: the store, retrieval, generation and conversations are faked."""
import json

import groq
import httpx
import pytest
from psycopg.errors import UniqueViolation
from fastapi.testclient import TestClient

from app import conversations, main, store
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
    # a new chat by default: no saved chats yet, saving is a no-op unless a test records it
    monkeypatch.setattr(conversations, "count_conversations", lambda owner_id: 0)
    monkeypatch.setattr(conversations, "get_conversation", fail)
    monkeypatch.setattr(conversations, "save_turn", lambda *args, **kwargs: None)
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

    def stream_answer(question, sources, *, history=""):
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

    def stream_answer(question, sources, *, history=""):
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
    monkeypatch.setattr(main, "stream_answer", lambda question, sources, history="": (
        ModelChoice("model-x", fallback), iter(["Hel", "lo"])))

    response = client.post("/chat", json=BODY)

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert [name for name, _ in events] == [
        "conversation", "sources", "model", "token", "token", "done"]
    assert events[1][1] == [{"n": 1, "doc_name": "Mine.pdf", "page": 2, "text": "t"}]
    assert events[2][1] == {"name": "model-x", "fallback": fallback}
    assert [data for name, data in events if name == "token"] == ["Hel", "lo"]


def test_chat_midstream_failure_sends_error_event_and_done(client, monkeypatch):
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [SOURCE])

    def tokens():
        yield "partial"
        raise RuntimeError("secret detail that must not reach the client")

    monkeypatch.setattr(main, "stream_answer", lambda question, sources, history="": (
        ModelChoice("model-x", False), tokens()))

    response = client.post("/chat", json=BODY)

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert [name for name, _ in events] == [
        "conversation", "sources", "model", "token", "error", "done"]
    assert events[4][1] == "The answer stopped unexpectedly. Please try again."
    assert "secret detail" not in response.text


def test_chat_with_no_sources_makes_no_model_call(client, monkeypatch):
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [])
    monkeypatch.setattr(main, "stream_answer", fail)

    response = client.post("/chat", json=BODY)

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert events[0][0] == "conversation"
    assert events[1:] == [
        ("sources", []),
        ("token", "I could not find anything relevant in the selected documents."),
        ("done", ""),
    ]


# --- saved conversations and follow-up questions ---

GUEST = AuthUser(id="guest-1", is_anonymous=True)
SOURCE_ITEM = {"n": 1, "doc_name": "Mine.pdf", "page": 2, "text": "t"}


def saved_conversation(turns: int, doc_ids=("mine",)) -> dict:
    messages = []
    for i in range(turns):
        messages.append({"role": "user", "content": f"earlier question {i}", "sources": None,
                         "model": None})
        messages.append({"role": "assistant", "content": f"earlier answer {i}", "sources": [],
                         "model": {"name": "model-x", "fallback": False}})
    return {"id": "c1", "title": "Earlier chat", "doc_ids": list(doc_ids), "messages": messages}


@pytest.fixture
def saved(monkeypatch):
    """Records every save_turn call as (owner_id, conversation_id, kwargs)."""
    calls = []

    def save_turn(owner_id, conversation_id, **kwargs):
        calls.append((owner_id, conversation_id, kwargs))

    monkeypatch.setattr(conversations, "save_turn", save_turn)
    return calls


def answering(monkeypatch, tokens=("Hel", "lo"), sources=(SOURCE,)):
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: list(sources))
    monkeypatch.setattr(main, "stream_answer", lambda question, chunks, history="": (
        ModelChoice("model-x", False), iter(tokens)))


def test_chat_creates_a_conversation_and_emits_conversation_event_first(client, monkeypatch, saved):
    answering(monkeypatch)
    question = "  What   is\nthe rent " + "x" * 80

    response = client.post("/chat", json={"question": question, "doc_ids": ["mine"]})

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert [name for name, _ in events] == [
        "conversation", "sources", "model", "token", "token", "done"]
    payload = events[0][1]
    assert set(payload) == {"id", "title", "new"}
    assert payload["new"] is True
    assert payload["title"] == ("What is the rent " + "x" * 80)[:60]
    assert len(payload["title"]) == 60
    assert len(payload["id"]) == 32 and int(payload["id"], 16) >= 0
    assert saved[0][1] == payload["id"]
    assert saved[0][2]["is_new"] is True
    assert saved[0][2]["title"] == payload["title"]


def test_each_new_chat_gets_a_fresh_server_id(client, monkeypatch, saved):
    answering(monkeypatch)

    first = parse_sse(client.post("/chat", json=BODY).text)[0][1]
    second = parse_sse(client.post("/chat", json=BODY).text)[0][1]

    assert first["id"] != second["id"]


def test_chat_saves_turn_after_stream_with_sources_and_model(client, monkeypatch, saved):
    answering(monkeypatch)

    response = client.post("/chat", json=BODY)

    assert response.status_code == 200
    assert len(saved) == 1
    owner_id, conversation_id, kwargs = saved[0]
    assert owner_id == "member-1"
    assert kwargs == {
        "is_new": True,
        "title": "hi?",
        "doc_ids": ["mine"],
        "question": "hi?",
        "answer": "Hello",
        "sources": [SOURCE_ITEM],
        "model": {"name": "model-x", "fallback": False},
    }


def test_chat_into_existing_conversation_saves_into_it(client, monkeypatch, saved):
    answering(monkeypatch)
    monkeypatch.setattr(main, "rewrite_question", lambda question, turns: question)
    monkeypatch.setattr(conversations, "get_conversation",
                        lambda owner_id, conversation_id: saved_conversation(1))

    response = client.post("/chat", json={**BODY, "conversation_id": "c1"})

    events = parse_sse(response.text)
    assert events[0] == ("conversation", {"id": "c1", "title": "Earlier chat", "new": False})
    assert saved[0][1] == "c1"
    assert saved[0][2]["is_new"] is False
    assert saved[0][2]["title"] == "Earlier chat"


def test_failed_answer_saves_nothing_and_creates_no_conversation(client, monkeypatch, saved):
    refunded = []
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(store, "refund_question", lambda user_id, day: refunded.append(user_id))
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [SOURCE])

    def unavailable(question, chunks, history=""):
        raise ModelsUnavailable("no model")

    monkeypatch.setattr(main, "stream_answer", unavailable)
    assert client.post("/chat", json=BODY).status_code == 503

    def broken(question, chunks, history=""):
        raise RuntimeError("server fault")

    monkeypatch.setattr(main, "stream_answer", broken)
    with TestClient(main.app, raise_server_exceptions=False) as lenient:
        assert lenient.post("/chat", json=BODY).status_code == 500

    def tokens():
        yield "partial"
        raise RuntimeError("stream broke")

    monkeypatch.setattr(main, "stream_answer", lambda question, chunks, history="": (
        ModelChoice("model-x", False), tokens()))
    response = client.post("/chat", json=BODY)
    assert [name for name, _ in parse_sse(response.text)][-2:] == ["error", "done"]

    assert saved == []
    assert refunded == ["member-1", "member-1"]


def test_aborted_stream_saves_nothing(client, monkeypatch, saved):
    answering(monkeypatch)
    # call the route directly so the stream can be closed half way, like a client going away
    monkeypatch.setattr(main.limiter, "enabled", False)
    monkeypatch.setattr(main, "StreamingResponse", lambda content, media_type: content)

    stream = main.chat(None, main.ChatRequest(**BODY), MEMBER)
    names = [next(stream).split("\n")[0] for _ in range(4)]
    stream.close()

    assert names == ["event: conversation", "event: sources", "event: model", "event: token"]
    assert saved == []


def test_chat_into_foreign_conversation_returns_404_before_anything_is_counted(
        client, monkeypatch, saved):
    looked_up = []

    def get_conversation(owner_id, conversation_id):
        looked_up.append((owner_id, conversation_id))
        return None

    monkeypatch.setattr(conversations, "get_conversation", get_conversation)
    monkeypatch.setattr(conversations, "count_conversations", fail)
    monkeypatch.setattr(store, "record_question", fail)
    monkeypatch.setattr(main, "retrieve", fail)
    monkeypatch.setattr(main, "stream_answer", fail)

    foreign = client.post("/chat", json={**BODY, "conversation_id": "someone-elses"})
    missing = client.post("/chat", json={**BODY, "conversation_id": "nope"})

    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json() == {"detail": "Conversation not found"}
    assert looked_up == [("member-1", "someone-elses"), ("member-1", "nope")]
    assert saved == []


def test_chat_checks_documents_before_the_conversation(client, monkeypatch):
    monkeypatch.setattr(store, "visible_document_ids", lambda owner_id, doc_ids: set())
    monkeypatch.setattr(store, "record_question", fail)

    response = client.post("/chat", json={**BODY, "conversation_id": "c1"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Document not found"}


def test_chat_rejects_a_too_long_conversation_id(client, monkeypatch):
    monkeypatch.setattr(store, "record_question", fail)

    response = client.post("/chat", json={**BODY, "conversation_id": "c" * 65})

    assert response.status_code == 422


def test_chat_into_full_conversation_returns_409(client, monkeypatch, saved):
    monkeypatch.setattr(conversations, "get_conversation",
                        lambda owner_id, conversation_id: saved_conversation(20))
    monkeypatch.setattr(conversations, "count_conversations", fail)
    monkeypatch.setattr(store, "record_question", fail)
    monkeypatch.setattr(main, "retrieve", fail)

    response = client.post("/chat", json={**BODY, "conversation_id": "c1"})

    assert response.status_code == 409
    assert response.json() == {"detail": "This chat is full. Start a new chat."}
    assert saved == []


@pytest.mark.parametrize("user,limit", [(MEMBER, 100), (GUEST, 10)], ids=["member", "guest"])
def test_new_chat_limit_returns_429_with_code(client, monkeypatch, user, limit):
    main.app.dependency_overrides[current_user] = lambda: user
    monkeypatch.setattr(conversations, "count_conversations", lambda owner_id: limit)
    monkeypatch.setattr(store, "record_question", fail)
    monkeypatch.setattr(main, "retrieve", fail)

    response = client.post("/chat", json=BODY)

    assert response.status_code == 429
    assert response.json() == {
        "detail": f"You have reached the limit of {limit} chats. Delete one to start another.",
        "code": "quota_conversations",
        "limit": limit,
    }


def test_existing_chat_is_not_blocked_by_the_new_chat_limit(client, monkeypatch, saved):
    answering(monkeypatch)
    monkeypatch.setattr(main, "rewrite_question", lambda question, turns: question)
    monkeypatch.setattr(conversations, "count_conversations", fail)
    monkeypatch.setattr(conversations, "get_conversation",
                        lambda owner_id, conversation_id: saved_conversation(1))

    response = client.post("/chat", json={**BODY, "conversation_id": "c1"})

    assert response.status_code == 200
    assert len(saved) == 1


def test_followup_retrieves_with_the_rewritten_query_but_only_the_requested_documents(
        client, monkeypatch, saved):
    rewrites, retrievals, answers = [], [], []
    conversation = saved_conversation(2, doc_ids=("other-doc",))
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(conversations, "get_conversation",
                        lambda owner_id, conversation_id: conversation)

    def rewrite_question(question, turns):
        rewrites.append((question, turns))
        return "standalone query"

    def retrieve(question, doc_ids):
        retrievals.append((question, doc_ids))
        return [SOURCE]

    def stream_answer(question, chunks, history=""):
        answers.append((question, history))
        return ModelChoice("model-x", False), iter(["ok"])

    monkeypatch.setattr(main, "rewrite_question", rewrite_question)
    monkeypatch.setattr(main, "retrieve", retrieve)
    monkeypatch.setattr(main, "stream_answer", stream_answer)

    response = client.post("/chat", json={"question": "and then?", "doc_ids": ["mine"],
                                          "conversation_id": "c1"})

    assert response.status_code == 200
    assert rewrites == [("and then?", conversation["messages"])]
    assert retrievals == [("standalone query", ["mine"])]
    question, history = answers[0]
    assert question == "and then?"
    assert history.startswith("<history>") and "earlier answer 1" in history
    assert saved[0][2]["question"] == "and then?"
    assert saved[0][2]["doc_ids"] == ["mine"]


def test_new_chat_does_not_rewrite_and_has_no_history(client, monkeypatch, saved):
    answers = []
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "rewrite_question", fail)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [SOURCE])

    def stream_answer(question, chunks, history=""):
        answers.append(history)
        return ModelChoice("model-x", False), iter(["ok"])

    monkeypatch.setattr(main, "stream_answer", stream_answer)

    assert client.post("/chat", json=BODY).status_code == 200
    assert answers == [""]


def test_no_sources_turn_is_saved_without_model(client, monkeypatch, saved):
    answering(monkeypatch, sources=())
    monkeypatch.setattr(main, "stream_answer", fail)

    response = client.post("/chat", json=BODY)

    events = parse_sse(response.text)
    assert [name for name, _ in events] == ["conversation", "sources", "token", "done"]
    assert len(saved) == 1
    kwargs = saved[0][2]
    assert kwargs["answer"] == "I could not find anything relevant in the selected documents."
    assert kwargs["sources"] == []
    assert kwargs["model"] is None


@pytest.mark.parametrize("error", [
    LookupError("conversation not found"),
    UniqueViolation("duplicate key"),
    RuntimeError("database is down"),
], ids=["lookup", "unique", "other"])
def test_save_failure_after_streaming_sends_error_event_and_keeps_the_answer(
        client, monkeypatch, caplog, error):
    answering(monkeypatch)

    def save_turn(*args, **kwargs):
        raise error

    monkeypatch.setattr(conversations, "save_turn", save_turn)
    question = "secret question text"

    with caplog.at_level("DEBUG"):
        response = client.post("/chat", json={"question": question, "doc_ids": ["mine"]})

    assert response.status_code == 200
    events = parse_sse(response.text)
    assert [name for name, _ in events] == [
        "conversation", "sources", "model", "token", "token", "error", "done"]
    assert [data for name, data in events if name == "token"] == ["Hel", "lo"]
    assert events[5][1] == "The answer could not be saved to your history."
    assert question not in caplog.text
    assert "Hello" not in caplog.text
    assert type(error).__name__ in caplog.text


@pytest.mark.parametrize("question", ["   ", "\n\t "])
def test_chat_rejects_a_blank_question_before_anything_is_counted(client, monkeypatch, question):
    monkeypatch.setattr(store, "record_question", fail)

    response = client.post("/chat", json={**BODY, "question": question})

    assert response.status_code == 422


def test_chat_refunds_when_retrieval_fails(client, monkeypatch):
    refunds = []
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(store, "refund_question", lambda user_id, day: refunds.append(day))
    monkeypatch.setattr(main, "retrieve", fail)

    with pytest.raises(AssertionError):
        client.post("/chat", json=BODY)

    assert len(refunds) == 1
