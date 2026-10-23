"""Tests for the ingestion job queue.

The database tests need TEST_DATABASE_URL (pgvector); without it they skip, and CI runs them with
REQUIRE_DB_TESTS=1. The migration tests at the top need no database.
"""
import threading

import pytest

from app import jobs, migrate, store
from app.config import settings
from app.jobs import Job

CHUNKS = [(1, "first chunk", [0.1] * 384), (2, "second chunk", [0.2] * 384)]


def test_ingest_jobs_migration_is_newest_and_loads():
    versions = [m.version for m in migrate.load_migrations()]
    assert versions[-1] == "0005_ingest_jobs"
    sql = migrate.load_migrations()[-1].sql
    assert "CREATE TABLE IF NOT EXISTS ingest_jobs" in sql
    assert "ADD COLUMN IF NOT EXISTS storage_key" in sql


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


def _row(sql: str, params: tuple = ()):
    with store.pool().connection() as conn:
        return conn.execute(sql, params).fetchone()


def _doc_status(doc_id: str) -> tuple:
    return _row("SELECT status, error FROM documents WHERE id = %s", (doc_id,))


def _job(doc_id: str) -> tuple:
    return _row(
        "SELECT status, attempts, last_error, run_after > now() FROM ingest_jobs WHERE document_id = %s",
        (doc_id,),
    )


def test_create_queued_document_creates_document_and_job(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "u1/d1.pdf", 7)

    assert _row("SELECT name, owner_id, status, storage_key, page_count, is_sample "
                "FROM documents WHERE id = 'd1'") == ("A.pdf", "u1", "queued", "u1/d1.pdf", 7, False)
    assert _job("d1")[:2] == ("queued", 0)


def test_claim_returns_oldest_job_and_marks_processing(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    jobs.create_queued_document("d2", "B.pdf", "u1", "k2", 1)

    job = jobs.claim_next_job()

    assert job == Job(id=job.id, document_id="d1", storage_key="k1", attempts=1)
    assert _doc_status("d1")[0] == "processing"
    assert _doc_status("d2")[0] == "queued"
    assert _job("d1")[:2] == ("running", 1)


def test_claim_returns_none_when_nothing_is_due(db):
    assert jobs.claim_next_job() is None
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    with store.pool().connection() as conn:
        conn.execute("UPDATE ingest_jobs SET run_after = now() + interval '1 hour'")
    assert jobs.claim_next_job() is None


def test_concurrent_claims_never_share_a_job(db):
    for i in range(5):
        jobs.create_queued_document(f"d{i}", "A.pdf", "u1", f"k{i}", 1)
    claimed: list[Job | None] = []
    barrier = threading.Barrier(5)

    def work():
        barrier.wait()
        claimed.append(jobs.claim_next_job())

    threads = [threading.Thread(target=work) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert all(j is not None for j in claimed)
    assert len({j.id for j in claimed}) == 5


def test_claim_reclaims_expired_lease(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    assert jobs.claim_next_job() is not None
    assert jobs.claim_next_job() is None  # lease still fresh
    with store.pool().connection() as conn:
        conn.execute("UPDATE ingest_jobs SET locked_at = now() - interval '20 minutes'")

    job = jobs.claim_next_job()

    assert job is not None and job.attempts == 2


def test_complete_job_stores_chunks_and_marks_ready(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 2)
    job = jobs.claim_next_job()
    with store.pool().connection() as conn:
        conn.execute("UPDATE documents SET error = 'old' WHERE id = 'd1'")

    jobs.complete_job(job, CHUNKS)

    assert _row("SELECT count(*) FROM chunks WHERE doc_id = 'd1'") == (2,)
    assert _doc_status("d1") == ("ready", None)
    assert _job("d1")[0] == "done"


def test_fail_job_retries_then_fails_permanently(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    for attempt in (1, 2):
        with store.pool().connection() as conn:
            conn.execute("UPDATE ingest_jobs SET run_after = now()")
        job = jobs.claim_next_job()
        assert job.attempts == attempt
        assert jobs.fail_job(job, "boom") is False
        assert _job("d1") == ("queued", attempt, "boom", True)
        assert _doc_status("d1")[0] == "queued"

    with store.pool().connection() as conn:
        conn.execute("UPDATE ingest_jobs SET run_after = now()")
    job = jobs.claim_next_job()
    assert jobs.fail_job(job, "boom") is True

    assert _job("d1")[0] == "failed"
    assert _doc_status("d1") == ("failed", "Could not process this PDF.")


def test_permanent_failure_keeps_given_message(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    job = jobs.claim_next_job()

    assert jobs.fail_job(job, "This PDF has no text.", permanent=True) is True

    assert _job("d1")[0] == "failed"
    assert _doc_status("d1") == ("failed", "This PDF has no text.")


def test_count_owned_documents_excludes_failed(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    jobs.create_queued_document("d2", "B.pdf", "u1", "k2", 1)
    assert store.count_owned_documents("u1") == 2

    jobs.fail_job(jobs.claim_next_job(), "x", permanent=True)

    assert store.count_owned_documents("u1") == 1


def test_list_documents_includes_status_and_error(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    jobs.fail_job(jobs.claim_next_job(), "Bad PDF.", permanent=True)
    store.add_document("s1", "Sample.pdf", CHUNKS, is_sample=True)

    docs = {d["id"]: d for d in store.list_documents("u1")}

    assert docs["d1"] == {"id": "d1", "name": "A.pdf", "is_sample": False,
                          "status": "failed", "error": "Bad PDF."}
    assert docs["s1"]["status"] == "ready" and docs["s1"]["error"] is None


def test_document_statuses_only_returns_visible_documents(db):
    jobs.create_queued_document("mine", "A.pdf", "u1", "k1", 1)
    jobs.create_queued_document("theirs", "B.pdf", "u2", "k2", 1)
    store.add_document("s1", "Sample.pdf", CHUNKS, is_sample=True)

    result = store.document_statuses("u1", ["mine", "theirs", "s1", "missing"])

    assert result == {"mine": "queued", "s1": "ready"}


def _expire(attempts: int) -> None:
    with store.pool().connection() as conn:
        conn.execute("UPDATE ingest_jobs SET status = 'running', attempts = %s, "
                     "locked_at = now() - interval '20 minutes'", (attempts,))


def test_exhausted_expired_lease_fails_job_and_document(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    jobs.claim_next_job()
    _expire(3)

    assert jobs.claim_next_job() is None

    assert _job("d1")[0] == "failed"
    assert _doc_status("d1") == ("failed", "Could not process this PDF.")


def test_expired_lease_with_attempts_left_is_still_reclaimed(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    jobs.claim_next_job()
    _expire(2)

    job = jobs.claim_next_job()

    assert job is not None and job.attempts == 3


def test_complete_job_with_stale_lease_raises_and_writes_nothing(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    stale = jobs.claim_next_job()
    _expire(1)
    assert jobs.claim_next_job().attempts == 2  # worker B reclaimed it

    with pytest.raises(jobs.LeaseLost):
        jobs.complete_job(stale, CHUNKS)

    assert _row("SELECT count(*) FROM chunks WHERE doc_id = 'd1'") == (0,)
    assert _doc_status("d1")[0] == "processing"
    assert _job("d1")[:2] == ("running", 2)


def test_complete_job_on_done_job_raises(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    job = jobs.claim_next_job()
    jobs.complete_job(job, CHUNKS)

    with pytest.raises(jobs.LeaseLost):
        jobs.complete_job(job, CHUNKS)

    assert _row("SELECT count(*) FROM chunks WHERE doc_id = 'd1'") == (2,)


def test_fail_job_on_done_job_raises_and_changes_nothing(db):
    jobs.create_queued_document("d1", "A.pdf", "u1", "k1", 1)
    job = jobs.claim_next_job()
    jobs.complete_job(job, CHUNKS)

    for permanent in (False, True):
        with pytest.raises(jobs.LeaseLost):
            jobs.fail_job(job, "late", permanent=permanent)

    assert _job("d1")[0] == "done"
    assert _doc_status("d1") == ("ready", None)
