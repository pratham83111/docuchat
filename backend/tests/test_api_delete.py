"""DELETE /documents/{doc_id} API tests. Offline: the store is faked and storage is in memory."""
import pytest
from fastapi.testclient import TestClient

from app import main, store
from app.auth import AuthUser, current_user
from app.storage import MemoryStorage, StorageError

USER = AuthUser(id="user-1", is_anonymous=False)
KEY = "documents/user-1/d1.pdf"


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
def storage(monkeypatch):
    memory = MemoryStorage()
    memory.put(KEY, b"%PDF-1.4", "application/pdf")
    monkeypatch.setattr(main, "get_storage", lambda: memory)
    return memory


@pytest.fixture
def fake_store(monkeypatch):
    """Fakes: `visible` is what get_visible_document returns, `result` what the delete returns."""
    state = {"visible": None, "result": (True, KEY), "deleted": []}
    monkeypatch.setattr(store, "get_visible_document", lambda owner_id, doc_id: state["visible"])

    def delete(owner_id, doc_id):
        state["deleted"].append((owner_id, doc_id))
        return state["result"]

    monkeypatch.setattr(store, "delete_owned_document", delete)
    return state


def doc(status="ready", is_sample=False, key=KEY):
    return {"id": "d1", "status": status, "is_sample": is_sample, "storage_key": key}


def test_delete_requires_auth(monkeypatch):
    monkeypatch.setattr(store, "init_schema", lambda: None)
    main.app.dependency_overrides.clear()
    main.limiter.reset()
    with TestClient(main.app) as test_client:
        assert test_client.delete("/documents/d1").status_code == 401


def test_delete_unknown_or_foreign_document_returns_404(client, storage, fake_store):
    response = client.delete("/documents/d1")

    assert response.status_code == 404
    assert response.json()["detail"] == "Document not found"
    assert fake_store["deleted"] == []
    assert KEY in storage.objects


def test_delete_sample_returns_403(client, storage, fake_store):
    fake_store["visible"] = doc(is_sample=True, key=None)

    response = client.delete("/documents/d1")

    assert response.status_code == 403
    assert response.json()["detail"] == "Sample documents cannot be removed."
    assert fake_store["deleted"] == []


@pytest.mark.parametrize("status", ["queued", "processing"])
def test_delete_processing_document_returns_409(client, storage, fake_store, status):
    fake_store["visible"] = doc(status=status)

    response = client.delete("/documents/d1")

    assert response.status_code == 409
    assert response.json()["detail"] == "This document is still being processed. Try again in a moment."
    assert fake_store["deleted"] == []
    assert KEY in storage.objects


def test_delete_removes_stored_original_and_returns_204(client, storage, fake_store):
    fake_store["visible"] = doc()

    response = client.delete("/documents/d1")

    assert response.status_code == 204
    assert fake_store["deleted"] == [("user-1", "d1")]
    assert KEY not in storage.objects


def test_delete_succeeds_when_storage_delete_fails(client, fake_store, monkeypatch):
    class Failing(MemoryStorage):
        def delete(self, key):
            raise StorageError("boom")

    monkeypatch.setattr(main, "get_storage", lambda: Failing())
    fake_store["visible"] = doc()

    assert client.delete("/documents/d1").status_code == 204


def test_delete_conflict_when_state_changes_between_check_and_delete(client, storage, fake_store):
    fake_store["visible"] = doc()
    fake_store["result"] = (False, None)

    response = client.delete("/documents/d1")

    assert response.status_code == 409
    assert response.json()["detail"] == "This document is still being processed. Try again in a moment."
    assert KEY in storage.objects
