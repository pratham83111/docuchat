"""Database tests for document ownership, question counting and the guest merge.

They need TEST_DATABASE_URL (pgvector); without it they skip, and CI runs them with REQUIRE_DB_TESTS=1.
"""
import threading
from datetime import date

import psycopg
import pytest
from psycopg_pool import ConnectionPool

from app import conversations, migrate, store
from app.config import settings

TODAY = date(2026, 10, 22)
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


def test_legacy_docs_without_owner_are_invisible(db):
    store.add_document("legacy", "Legacy.pdf", CHUNK)  # uploaded before accounts: no owner
    store.add_document("mine", "Mine.pdf", CHUNK, owner_id="u1")

    assert [d["id"] for d in store.list_documents("u1")] == ["mine"]
    assert store.visible_document_ids("u1", ["legacy", "mine"]) == {"mine"}
    assert store.count_owned_documents("u1") == 1


def test_samples_visible_to_everyone(db):
    store.add_document("sample", "Sample.pdf", CHUNK, is_sample=True)
    store.add_document("a-doc", "A.pdf", CHUNK, owner_id="a")
    store.add_document("b-doc", "B.pdf", CHUNK, owner_id="b")

    assert [d["id"] for d in store.list_documents("a")] == ["sample", "a-doc"]
    assert [d["id"] for d in store.list_documents("b")] == ["sample", "b-doc"]
    assert store.visible_document_ids("a", ["sample", "a-doc", "b-doc"]) == {"sample", "a-doc"}
    assert store.visible_document_ids("b", ["sample", "a-doc", "b-doc"]) == {"sample", "b-doc"}
    # samples do not count against anyone's document quota
    assert store.count_owned_documents("a") == 1


def test_record_question_is_atomic_under_concurrency(db, monkeypatch):
    threads = 20
    # one connection per thread, so the increments really run concurrently
    big_pool = ConnectionPool(db, min_size=threads, max_size=threads, open=True)
    big_pool.wait()
    monkeypatch.setattr(store, "_pool", big_pool)  # closed by the db fixture
    barrier = threading.Barrier(threads)
    results: list[int] = []
    errors: list[BaseException] = []
    lock = threading.Lock()

    def worker():
        try:
            barrier.wait(timeout=30)
            count = store.record_question("u1", TODAY)
            with lock:
                results.append(count)
        except BaseException as exc:  # surface failures from the thread in the test
            with lock:
                errors.append(exc)

    workers = [threading.Thread(target=worker) for _ in range(threads)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(timeout=60)

    assert errors == []
    assert sorted(results) == list(range(1, threads + 1))
    with psycopg.connect(db) as conn:
        stored = conn.execute(
            "SELECT questions FROM usage_daily WHERE user_id = 'u1' AND day = %s", (TODAY,)
        ).fetchone()
    assert stored == (threads,)


def test_refund_question_never_goes_below_zero(db):
    store.record_question("u1", TODAY)
    store.record_question("u1", TODAY)
    store.record_question("u2", TODAY)

    counts = []
    for _ in range(3):
        store.refund_question("u1", TODAY)
        with psycopg.connect(db) as conn:
            counts.append(conn.execute(
                "SELECT questions FROM usage_daily WHERE user_id = 'u1' AND day = %s", (TODAY,)
            ).fetchone()[0])

    assert counts == [1, 0, 0]
    # a refund for a day with no row creates nothing, and other users are untouched
    store.refund_question("u3", TODAY)
    with psycopg.connect(db) as conn:
        usage = conn.execute(
            "SELECT user_id, questions FROM usage_daily ORDER BY user_id").fetchall()
    assert usage == [("u1", 0), ("u2", 1)]
    # the next question after refunds counts from zero again
    assert store.record_question("u1", TODAY) == 1


def test_transfer_guest_data_moves_docs_and_merges_usage(db):
    store.add_document("g1", "G1.pdf", CHUNK, owner_id="guest")
    store.add_document("g2", "G2.pdf", CHUNK, owner_id="guest")
    store.add_document("t1", "T1.pdf", CHUNK, owner_id="target")
    store.add_document("other", "Other.pdf", CHUNK, owner_id="someone-else")
    # owned by the guest only to prove the function leaves samples alone
    store.add_document("sample", "Sample.pdf", CHUNK, is_sample=True, owner_id="guest")
    for _ in range(3):
        store.record_question("guest", TODAY)
    for _ in range(4):
        store.record_question("target", TODAY)

    with psycopg.connect(db) as conn:
        conn.execute("SELECT transfer_guest_data(%s, %s)", ("guest", "target"))
        conn.commit()

    assert store.count_owned_documents("target") == 3
    assert store.count_owned_documents("guest") == 0
    with psycopg.connect(db) as conn:
        usage = conn.execute(
            "SELECT user_id, day, questions FROM usage_daily ORDER BY user_id").fetchall()
        owners = dict(conn.execute(
            "SELECT id, owner_id FROM documents WHERE id IN ('sample', 'other')").fetchall())
        sample_flag = conn.execute(
            "SELECT is_sample FROM documents WHERE id = 'sample'").fetchone()
    assert usage == [("target", TODAY, 7)]
    assert owners == {"sample": "guest", "other": "someone-else"}
    assert sample_flag == (True,)


def _chat(owner: str, conv_id: str) -> None:
    conversations.save_turn(owner, conv_id, is_new=True, title=conv_id, doc_ids=[],
                            question="q", answer="a", sources=[], model=None)


def test_transfer_guest_data_moves_conversations(db):
    _chat("guest", "g-chat-1")
    _chat("guest", "g-chat-2")
    _chat("target", "t-chat")
    _chat("third", "x-chat")
    store.add_document("g1", "G1.pdf", CHUNK, owner_id="guest")
    store.add_document("t1", "T1.pdf", CHUNK, owner_id="target")
    store.add_document("sample", "Sample.pdf", CHUNK, is_sample=True, owner_id="guest")
    for _ in range(2):
        store.record_question("guest", TODAY)
    store.record_question("target", TODAY)

    with psycopg.connect(db) as conn:
        conn.execute("SELECT transfer_guest_data(%s, %s)", ("guest", "target"))
        conn.commit()

    assert conversations.count_conversations("target") == 3
    assert conversations.count_conversations("guest") == 0
    assert conversations.count_conversations("third") == 1
    assert {c["id"] for c in conversations.list_conversations("target")} == {
        "g-chat-1", "g-chat-2", "t-chat"}
    assert len(conversations.get_conversation("target", "g-chat-1")["messages"]) == 2
    # documents and usage behave exactly as before
    assert store.count_owned_documents("target") == 2
    assert store.count_owned_documents("guest") == 0
    with psycopg.connect(db) as conn:
        usage = conn.execute(
            "SELECT user_id, day, questions FROM usage_daily ORDER BY user_id").fetchall()
        sample_owner = conn.execute(
            "SELECT owner_id FROM documents WHERE id = 'sample'").fetchone()
    assert usage == [("target", TODAY, 3)]
    assert sample_owner == ("guest",)
