"""API tests for ownership and quotas. Offline: the store, retrieval and generation are faked."""
import pytest
from fastapi.testclient import TestClient

from app import conversations, jobs, main, store
from app.auth import AuthUser, current_user
from app.generate import ModelChoice
from app.storage import MemoryStorage

GUEST = AuthUser(id="guest-1", is_anonymous=True)
MEMBER = AuthUser(id="member-1", is_anonymous=False)


@pytest.fixture
def client(monkeypatch):
    # startup must not touch a database
    monkeypatch.setattr(store, "init_schema", lambda: None)
    # chats start new and saving is a no-op: no database
    monkeypatch.setattr(conversations, "count_conversations", lambda owner_id: 0)
    monkeypatch.setattr(conversations, "save_turn", lambda *args, **kwargs: None)
    main.limiter.reset()
    with TestClient(main.app) as test_client:
        yield test_client
    main.app.dependency_overrides.clear()
    main.limiter.reset()


def login(user: AuthUser) -> None:
    main.app.dependency_overrides[current_user] = lambda: user


def fail(*args, **kwargs):
    raise AssertionError("must not be called")


def test_docs_list_requires_auth(client, monkeypatch):
    monkeypatch.setattr(store, "list_documents", fail)

    response = client.get("/docs-list")

    assert response.status_code == 401


def test_docs_list_scoped_to_user(client, monkeypatch):
    calls = []

    def list_documents(owner_id):
        calls.append(owner_id)
        return [{"id": "s1", "name": "Sample.pdf", "is_sample": True},
                {"id": "d1", "name": "Mine.pdf", "is_sample": False}]

    monkeypatch.setattr(store, "list_documents", list_documents)
    login(GUEST)

    response = client.get("/docs-list")

    assert response.status_code == 200
    assert calls == ["guest-1"]
    assert [d["id"] for d in response.json()] == ["s1", "d1"]


def test_chat_rejects_foreign_doc_id(client, monkeypatch):
    monkeypatch.setattr(store, "visible_document_ids", lambda owner_id, doc_ids: {"mine"})
    monkeypatch.setattr(store, "record_question", fail)
    monkeypatch.setattr(main, "retrieve", fail)
    monkeypatch.setattr(main, "stream_answer", fail)
    login(GUEST)

    response = client.post("/chat", json={"question": "hi?", "doc_ids": ["mine", "theirs"]})

    assert response.status_code == 404
    assert response.json()["detail"] == "Document not found"


def test_chat_question_quota_returns_429(client, monkeypatch):
    monkeypatch.setattr(store, "visible_document_ids", lambda owner_id, doc_ids: set(doc_ids))
    monkeypatch.setattr(store, "document_statuses", lambda owner_id, doc_ids: {d: "ready" for d in doc_ids})
    recorded = []

    def record_question(user_id, day):
        recorded.append((user_id, day))
        return 21

    monkeypatch.setattr(store, "record_question", record_question)
    monkeypatch.setattr(main, "retrieve", fail)
    monkeypatch.setattr(main, "stream_answer", fail)
    login(GUEST)

    response = client.post("/chat", json={"question": "hi?", "doc_ids": ["mine"]})

    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "quota_questions"
    assert body["limit"] == 20
    assert body["detail"] == (
        "You have used today's 20 questions. Sign in for a higher limit, or come back tomorrow.")
    assert [user_id for user_id, _ in recorded] == ["guest-1"]


def test_chat_within_quota_streams_answer(client, monkeypatch):
    monkeypatch.setattr(store, "visible_document_ids", lambda owner_id, doc_ids: set(doc_ids))
    monkeypatch.setattr(store, "document_statuses", lambda owner_id, doc_ids: {d: "ready" for d in doc_ids})
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 100)
    source = {"id": 1, "doc_id": "mine", "doc_name": "Mine.pdf", "page": 1, "text": "t"}
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [source])
    monkeypatch.setattr(main, "stream_answer", lambda question, sources, history="": (
        ModelChoice("model-x", False), iter(["Hello"])))
    login(MEMBER)

    response = client.post("/chat", json={"question": "hi?", "doc_ids": ["mine"]})

    assert response.status_code == 200
    assert "Hello" in response.text


def test_upload_document_quota_returns_429(client, monkeypatch):
    monkeypatch.setattr(store, "count_owned_documents", lambda owner_id: 3)
    monkeypatch.setattr(jobs, "create_queued_document", fail)
    monkeypatch.setattr(main, "get_storage", fail)
    login(GUEST)

    response = client.post("/upload", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")})

    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "quota_documents"
    assert body["limit"] == 3
    assert body["detail"] == "You have reached the guest limit of 3 documents. Sign in to upload more."


def test_upload_sets_owner(client, monkeypatch):
    monkeypatch.setattr(store, "count_owned_documents", lambda owner_id: 19)
    monkeypatch.setattr(main, "inspect_pdf", lambda data, max_pages: 1)
    monkeypatch.setattr(main, "get_storage", lambda: MemoryStorage())
    created = []
    monkeypatch.setattr(jobs, "create_queued_document", lambda *args: created.append(args))
    login(MEMBER)

    response = client.post("/upload", files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")})

    assert response.status_code == 202
    assert [(c[1], c[2]) for c in created] == [("a.pdf", "member-1")]


def test_member_quota_sentences_do_not_ask_to_sign_in():
    from app.quotas import documents_message, limits_for, questions_message

    limits = limits_for(MEMBER)
    assert (limits.max_documents, limits.daily_questions) == (20, 100)
    assert (limits_for(GUEST).max_documents, limits_for(GUEST).daily_questions) == (3, 20)
    assert "Sign in" not in documents_message(MEMBER, 20)
    assert "Sign in" not in questions_message(MEMBER, 100)


def test_chat_burst_limit_is_per_user(client, monkeypatch):
    from fastapi import Request

    monkeypatch.setattr(store, "visible_document_ids", lambda owner_id, doc_ids: set(doc_ids))
    monkeypatch.setattr(store, "document_statuses", lambda owner_id, doc_ids: {d: "ready" for d in doc_ids})
    monkeypatch.setattr(store, "record_question", lambda user_id, day: 1)
    monkeypatch.setattr(main, "retrieve", lambda question, doc_ids: [])

    def fake_current_user(request: Request) -> AuthUser:
        # like current_user: the id comes from the token and is stored for the rate limiter
        user_id = request.headers["X-Test-User"]
        request.state.user_id = user_id
        return AuthUser(id=user_id, is_anonymous=False)

    main.app.dependency_overrides[current_user] = fake_current_user
    body = {"question": "hi?", "doc_ids": ["d"]}

    statuses = [client.post("/chat", json=body, headers={"X-Test-User": "a"}).status_code
                for _ in range(11)]
    other = client.post("/chat", json=body, headers={"X-Test-User": "b"}).status_code

    assert statuses == [200] * 10 + [429]
    assert other == 200
