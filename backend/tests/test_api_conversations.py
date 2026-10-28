"""Conversation routes. Offline: the conversations module is faked with recorders."""
import pytest
from fastapi.testclient import TestClient

from app import conversations, main, store
from app.auth import AuthUser, current_user

USER = AuthUser(id="user-1", is_anonymous=False)
OTHER_OWNER = "user-2"

DETAIL = {
    "id": "c1",
    "title": "About rent",
    "doc_ids": ["d1"],
    "messages": [
        {"role": "user", "content": "What is the rent?", "sources": None, "model": None},
        {"role": "assistant", "content": "It is 500.",
         "sources": [{"n": 1, "doc_name": "lease.pdf", "page": 2, "text": "Rent: 500"}],
         "model": {"name": "m1", "fallback": False}},
    ],
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(store, "init_schema", lambda: None)
    main.limiter.reset()
    main.app.dependency_overrides[current_user] = lambda: USER
    with TestClient(main.app) as test_client:
        yield test_client
    main.app.dependency_overrides.clear()
    main.limiter.reset()


@pytest.fixture
def fake(monkeypatch):
    """Only ("user-1", "c1") exists; every other owner or id behaves as missing."""
    state = {"listed": [], "renamed": [], "deleted": []}

    def list_conversations(owner_id, limit=200):
        state["listed"].append(owner_id)
        if owner_id != "user-1":
            return []
        return [{"id": "c1", "title": "About rent", "updated_at": "2026-01-01T00:00:00+00:00",
                 "doc_ids": ["d1"]}]

    def get_conversation(owner_id, conversation_id):
        return DETAIL if (owner_id, conversation_id) == ("user-1", "c1") else None

    def rename_conversation(owner_id, conversation_id, title):
        state["renamed"].append((owner_id, conversation_id, title))
        return (owner_id, conversation_id) == ("user-1", "c1")

    def delete_conversation(owner_id, conversation_id):
        state["deleted"].append((owner_id, conversation_id))
        return (owner_id, conversation_id) == ("user-1", "c1")

    monkeypatch.setattr(conversations, "list_conversations", list_conversations)
    monkeypatch.setattr(conversations, "get_conversation", get_conversation)
    monkeypatch.setattr(conversations, "rename_conversation", rename_conversation)
    monkeypatch.setattr(conversations, "delete_conversation", delete_conversation)
    return state


def test_conversation_routes_require_auth(monkeypatch):
    monkeypatch.setattr(store, "init_schema", lambda: None)
    main.app.dependency_overrides.clear()
    main.limiter.reset()
    with TestClient(main.app) as test_client:
        assert test_client.get("/conversations").status_code == 401
        assert test_client.get("/conversations/c1").status_code == 401
        assert test_client.patch("/conversations/c1", json={"title": "x"}).status_code == 401
        assert test_client.delete("/conversations/c1").status_code == 401


def test_list_returns_only_the_users_conversations(client, fake):
    response = client.get("/conversations")

    assert response.status_code == 200
    assert [c["id"] for c in response.json()] == ["c1"]
    assert fake["listed"] == ["user-1"]


def test_get_returns_messages_with_sources_and_model(client, fake):
    response = client.get("/conversations/c1")

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "About rent"
    assert body["messages"][1]["sources"][0]["doc_name"] == "lease.pdf"
    assert body["messages"][1]["model"] == {"name": "m1", "fallback": False}


def test_other_users_conversation_is_404_on_every_route(client, fake):
    main.app.dependency_overrides[current_user] = lambda: AuthUser(id=OTHER_OWNER, is_anonymous=False)

    responses = {
        "get": (client.get("/conversations/c1"), client.get("/conversations/nope")),
        "patch": (client.patch("/conversations/c1", json={"title": "Mine now"}),
                  client.patch("/conversations/nope", json={"title": "Mine now"})),
        "delete": (client.delete("/conversations/c1"), client.delete("/conversations/nope")),
    }

    for foreign, unknown in responses.values():
        assert foreign.status_code == 404
        assert unknown.status_code == 404
        assert foreign.json() == unknown.json() == {"detail": "Conversation not found"}


def test_rename_trims_and_validates_title(client, fake):
    assert client.patch("/conversations/c1", json={"title": "   "}).status_code == 422
    assert client.patch("/conversations/c1", json={"title": ""}).status_code == 422
    assert client.patch("/conversations/c1", json={"title": "x" * 81}).status_code == 422
    assert client.patch("/conversations/c1", json={}).status_code == 422
    assert fake["renamed"] == []

    response = client.patch("/conversations/c1", json={"title": "  " + "x" * 80 + "  "})

    assert response.status_code == 204
    assert fake["renamed"] == [("user-1", "c1", "x" * 80)]


def test_delete_returns_204_without_body(client, fake):
    response = client.delete("/conversations/c1")

    assert response.status_code == 204
    assert response.content == b""
    assert fake["deleted"] == [("user-1", "c1")]
