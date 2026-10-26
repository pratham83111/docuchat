"""Database tests for deleting a user's own document.

They need TEST_DATABASE_URL (pgvector); without it they skip, and CI runs them with REQUIRE_DB_TESTS=1.
"""
import pytest

from app import jobs, migrate, store
from app.config import settings

CHUNK = [(1, "some text", [0.1] * 384)]


@pytest.fixture
def db(clean_db, monkeypatch):
    """A migrated test database with `store` pointed at it; the pool is closed afterwards."""
    migrate.apply_migrations(clean_db)
    monkeypatch.setattr(settings, "database_url", clean_db)
    monkeypatch.setattr(store, "_pool", None)
    try:
        yield clean_db
    finally:
        if store._pool is not None:
            store._pool.close()
        monkeypatch.setattr(store, "_pool", None)


def _count(sql: str, params: tuple = ()) -> int:
    with store.pool().connection() as conn:
        return conn.execute(sql, params).fetchone()[0]


def _set_status(doc_id: str, status: str) -> None:
    with store.pool().connection() as conn:
        conn.execute("UPDATE documents SET status = %s WHERE id = %s", (status, doc_id))


def _queued(doc_id: str, owner: str = "u1") -> None:
    jobs.create_queued_document(doc_id, f"{doc_id}.pdf", owner, f"documents/{owner}/{doc_id}.pdf", 1)


def _ready_with_chunks(doc_id: str, owner: str = "u1") -> None:
    _queued(doc_id, owner)
    with store.pool().connection() as conn:
        conn.execute("UPDATE documents SET status = 'ready' WHERE id = %s", (doc_id,))
        conn.execute(
            "INSERT INTO chunks (doc_id, page, text, embedding) VALUES (%s, 1, 'text', %s)",
            (doc_id, CHUNK[0][2]),
        )


def test_delete_owned_document_removes_chunks_and_jobs(db):
    _ready_with_chunks("d1")

    assert store.delete_owned_document("u1", "d1") == (True, "documents/u1/d1.pdf")

    assert _count("SELECT count(*) FROM documents WHERE id = 'd1'") == 0
    assert _count("SELECT count(*) FROM chunks WHERE doc_id = 'd1'") == 0
    assert _count("SELECT count(*) FROM ingest_jobs WHERE document_id = 'd1'") == 0


def test_delete_refuses_documents_that_are_not_ready_or_failed(db):
    _queued("q1")
    _queued("p1")
    _set_status("p1", "processing")

    assert store.delete_owned_document("u1", "q1") == (False, None)
    assert store.delete_owned_document("u1", "p1") == (False, None)

    assert _count("SELECT count(*) FROM documents WHERE id IN ('q1', 'p1')") == 2
    assert _count("SELECT count(*) FROM ingest_jobs WHERE document_id IN ('q1', 'p1')") == 2


def test_delete_never_touches_other_users_or_samples(db):
    _ready_with_chunks("theirs", owner="u2")
    store.add_document("sample", "Sample.pdf", CHUNK, is_sample=True)

    assert store.delete_owned_document("u1", "theirs") == (False, None)
    assert store.delete_owned_document("u1", "sample") == (False, None)

    assert _count("SELECT count(*) FROM documents WHERE id IN ('theirs', 'sample')") == 2
    assert _count("SELECT count(*) FROM chunks WHERE doc_id IN ('theirs', 'sample')") == 2


def test_get_visible_document_shows_samples_and_own_documents_only(db):
    _ready_with_chunks("mine")
    _ready_with_chunks("theirs", owner="u2")
    store.add_document("sample", "Sample.pdf", CHUNK, is_sample=True)

    assert store.get_visible_document("u1", "mine") == {
        "id": "mine", "status": "ready", "is_sample": False, "storage_key": "documents/u1/mine.pdf"}
    assert store.get_visible_document("u1", "sample")["is_sample"] is True
    assert store.get_visible_document("u1", "theirs") is None
    assert store.get_visible_document("u1", "missing") is None


def test_delete_frees_document_quota(db):
    _ready_with_chunks("a")
    _ready_with_chunks("b")
    _queued("c")
    _set_status("c", "failed")
    assert store.count_owned_documents("u1") == 2

    assert store.delete_owned_document("u1", "a")[0] is True
    assert store.count_owned_documents("u1") == 1

    assert store.delete_owned_document("u1", "c")[0] is True  # a failed document can go too
    assert _count("SELECT count(*) FROM documents WHERE id = 'c'") == 0
