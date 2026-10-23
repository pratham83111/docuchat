"""Upload, status and chat-gating API tests. Offline: storage is in memory, the database is faked."""
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app import jobs, main, store
from app.auth import AuthUser, current_user
from app.config import settings
from app.storage import MemoryStorage, StorageError

USER = AuthUser(id="user-1", is_anonymous=False)


def make_pdf(pages: int = 1, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    if password:
        writer.encrypt(password)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(store, "init_schema", lambda: None)
    monkeypatch.setattr(store, "count_owned_documents", lambda owner_id: 0)
    main.limiter.reset()
    main.app.dependency_overrides[current_user] = lambda: USER
    with TestClient(main.app) as test_client:
        yield test_client
    main.app.dependency_overrides.clear()
    main.limiter.reset()


@pytest.fixture
def storage(monkeypatch):
    memory = MemoryStorage()
    monkeypatch.setattr(main, "get_storage", lambda: memory)
    return memory


@pytest.fixture
def created(monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "create_queued_document", lambda *args: calls.append(args))
    return calls


def post(client, data: bytes, name: str = "a.pdf"):
    return client.post("/upload", files={"file": (name, data, "application/pdf")})


def test_upload_returns_202_queued_and_stores_original(client, storage, created):
    data = make_pdf(2)

    response = post(client, data)

    assert response.status_code == 202
    body = response.json()
    assert body["name"] == "a.pdf" and body["status"] == "queued"
    key = f"documents/user-1/{body['id']}.pdf"
    assert storage.objects == {key: data}
    assert created == [(body["id"], "a.pdf", "user-1", key, 2)]


def test_upload_rejects_non_pdf_bytes(client, storage, created):
    response = post(client, b"hello world")

    assert response.status_code == 400
    assert response.json()["detail"] == "This file is not a PDF."
    assert storage.objects == {} and created == []


def test_upload_rejects_encrypted_pdf(client, storage, created):
    response = post(client, make_pdf(1, password="secret"))

    assert response.status_code == 400
    assert response.json()["detail"] == "Password-protected PDFs are not supported."
    assert storage.objects == {} and created == []


def test_upload_rejects_too_many_pages(client, storage, created):
    response = post(client, make_pdf(101))

    assert response.status_code == 400
    assert response.json()["detail"] == "This PDF has more than 100 pages. The limit is 100."
    assert storage.objects == {} and created == []


def test_upload_stops_reading_past_limit(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)

    class FakeFile:
        total = 0

        async def read(self, size=-1):
            self.total += size
            return b"x" * size

    import asyncio
    from fastapi import HTTPException

    fake = FakeFile()
    with pytest.raises(HTTPException) as e:
        asyncio.run(main.read_limited(fake, 1024 * 1024))
    assert e.value.status_code == 413
    assert e.value.detail == "File larger than 1 MB"
    assert fake.total <= 2 * 1024 * 1024


def test_upload_returns_413_for_large_body(client, storage, created, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)

    response = post(client, b"%PDF-" + b"x" * (11 * 1024 * 1024))

    assert response.status_code == 413
    assert storage.objects == {} and created == []


def test_upload_returns_503_without_storage(client, created, monkeypatch):
    monkeypatch.setattr(main, "get_storage", lambda: None)

    response = post(client, make_pdf())

    assert response.status_code == 503
    assert response.json()["detail"] == "File storage is not configured."
    assert created == []


def test_upload_returns_503_when_storage_put_fails(client, created, monkeypatch):
    class Broken(MemoryStorage):
        def put(self, key, data, content_type):
            raise StorageError("https://secret-endpoint.example failed")

    monkeypatch.setattr(main, "get_storage", lambda: Broken())

    response = post(client, make_pdf())

    assert response.status_code == 503
    assert response.json()["detail"] == "File storage is unavailable."
    assert "secret-endpoint" not in response.text
    assert created == []


def test_upload_removes_stored_file_when_db_insert_fails(client, storage, monkeypatch):
    class DbDown(Exception):
        pass

    def boom(*args):
        raise DbDown("insert failed")

    monkeypatch.setattr(jobs, "create_queued_document", boom)

    with pytest.raises(DbDown):
        post(client, make_pdf())

    assert storage.objects == {}


def test_failed_cleanup_does_not_mask_db_error(client, monkeypatch):
    class DbDown(Exception):
        pass

    class NoDelete(MemoryStorage):
        def delete(self, key):
            raise StorageError("cleanup failed")

    monkeypatch.setattr(main, "get_storage", lambda: NoDelete())

    def boom(*args):
        raise DbDown("insert failed")

    monkeypatch.setattr(jobs, "create_queued_document", boom)

    with pytest.raises(DbDown):
        post(client, make_pdf())


def test_chat_returns_409_for_documents_not_ready(client, monkeypatch):
    monkeypatch.setattr(store, "visible_document_ids", lambda uid, ids: set(ids))
    monkeypatch.setattr(store, "document_statuses", lambda uid, ids: {"a": "ready", "b": "processing"})
    recorded = []
    monkeypatch.setattr(store, "record_question", lambda *a: recorded.append(a) or 1)

    response = client.post("/chat", json={"question": "hi", "doc_ids": ["a", "b"]})

    assert response.status_code == 409
    assert response.json()["detail"] == "Some of the selected documents are not ready yet."
    assert recorded == []


def test_docs_list_includes_status(client, monkeypatch):
    rows = [{"id": "a", "name": "a.pdf", "status": "failed", "error": "No text"}]
    monkeypatch.setattr(store, "list_documents", lambda uid: rows)

    assert client.get("/docs-list").json() == rows
