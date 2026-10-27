"""Database tests for saved conversations and their messages.

They need TEST_DATABASE_URL (pgvector); without it they skip, and CI runs them with REQUIRE_DB_TESTS=1.
"""
import pytest

from app import conversations, migrate, store
from app.config import settings

SOURCES = [{"doc_id": "d1", "doc_name": "A.pdf", "page": 3, "text": "quoted text", "score": 0.5}]
MODEL = {"name": "openai/gpt-oss-120b", "fallback": False}


def test_conversations_migration_keeps_the_guest_merge_body():
    """0006 replaces transfer_guest_data: the 0003 body must survive verbatim (no database)."""
    by_version = {m.version: m for m in migrate.load_migrations()}
    old, new = by_version["0003_ownership_and_usage"].sql, by_version["0006_conversations"].sql
    start = old.index("CREATE OR REPLACE FUNCTION transfer_guest_data")
    end = old.index("DELETE FROM usage_daily WHERE user_id = from_user;")
    assert old[start:end] in new
    assert "UPDATE conversations SET owner_id = to_user WHERE owner_id = from_user;" in new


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


def _turn(owner: str, conv_id: str, *, is_new: bool, question: str = "q", answer: str = "a",
          title: str = "Title", doc_ids: list[str] | None = None,
          sources: list[dict] | None = None, model: dict | None = None) -> None:
    conversations.save_turn(
        owner, conv_id, is_new=is_new, title=title, doc_ids=doc_ids or ["d1"],
        question=question, answer=answer, sources=sources or [], model=model,
    )


def test_save_turn_creates_conversation_and_two_messages_in_order(db):
    _turn("u1", "c1", is_new=True, title="First chat", doc_ids=["d1", "d2"],
          question="What is it?", answer="It is a test.")

    conv = conversations.get_conversation("u1", "c1")
    assert conv["id"] == "c1"
    assert conv["title"] == "First chat"
    assert conv["doc_ids"] == ["d1", "d2"]
    assert [(m["role"], m["content"]) for m in conv["messages"]] == [
        ("user", "What is it?"), ("assistant", "It is a test.")]
    assert conversations.count_conversations("u1") == 1


def test_save_turn_appends_to_existing_and_updates_doc_ids_and_order(db):
    _turn("u1", "c1", is_new=True, title="Chat", doc_ids=["d1"], question="q1", answer="a1")
    with store.pool().connection() as conn:
        conn.execute("UPDATE conversations SET updated_at = now() - interval '1 hour' WHERE id = 'c1'")
    before = _count("SELECT extract(epoch FROM updated_at)::bigint FROM conversations WHERE id = 'c1'")

    _turn("u1", "c1", is_new=False, title="ignored", doc_ids=["d2", "d3"], question="q2", answer="a2")

    conv = conversations.get_conversation("u1", "c1")
    assert conv["title"] == "Chat"  # the title is set once, at creation
    assert conv["doc_ids"] == ["d2", "d3"]
    assert [(m["role"], m["content"]) for m in conv["messages"]] == [
        ("user", "q1"), ("assistant", "a1"), ("user", "q2"), ("assistant", "a2")]
    after = _count("SELECT extract(epoch FROM updated_at)::bigint FROM conversations WHERE id = 'c1'")
    assert after > before
    assert conversations.count_conversations("u1") == 1


def test_save_turn_refuses_someone_elses_conversation(db):
    _turn("owner", "c1", is_new=True, doc_ids=["d1"], question="q1", answer="a1")

    with pytest.raises(LookupError):
        _turn("intruder", "c1", is_new=False, doc_ids=["evil"], question="q2", answer="a2")
    with pytest.raises(LookupError):
        _turn("intruder", "missing", is_new=False, question="q3", answer="a3")

    assert _count("SELECT count(*) FROM messages") == 2
    assert _count("SELECT count(*) FROM conversations") == 1
    assert conversations.get_conversation("owner", "c1")["doc_ids"] == ["d1"]
    assert conversations.count_conversations("intruder") == 0


def test_get_conversation_returns_none_for_other_owner_and_unknown_id(db):
    _turn("u1", "c1", is_new=True)

    assert conversations.get_conversation("u2", "c1") is None
    assert conversations.get_conversation("u1", "unknown") is None
    assert conversations.get_conversation("u1", "c1") is not None


def test_list_conversations_is_scoped_to_owner_and_newest_first(db):
    _turn("u1", "old", is_new=True, title="Old", doc_ids=["d1"])
    _turn("u1", "new", is_new=True, title="New", doc_ids=["d2"])
    _turn("u2", "theirs", is_new=True, title="Theirs")
    with store.pool().connection() as conn:
        conn.execute("UPDATE conversations SET updated_at = now() - interval '2 hours' WHERE id = 'old'")
        conn.execute("UPDATE conversations SET updated_at = now() - interval '1 hour' WHERE id = 'new'")

    listed = conversations.list_conversations("u1")
    assert [c["id"] for c in listed] == ["new", "old"]
    assert listed[0]["title"] == "New"
    assert listed[0]["doc_ids"] == ["d2"]
    assert isinstance(listed[0]["updated_at"], str)
    assert set(listed[0]) == {"id", "title", "updated_at", "doc_ids"}
    assert [c["id"] for c in conversations.list_conversations("u1", limit=1)] == ["new"]
    assert [c["id"] for c in conversations.list_conversations("u2")] == ["theirs"]
    assert conversations.list_conversations("nobody") == []
    assert conversations.count_conversations("u1") == 2
    assert conversations.count_conversations("u2") == 1


def test_rename_and_delete_only_work_for_the_owner(db):
    _turn("u1", "c1", is_new=True, title="Original")

    assert conversations.rename_conversation("u2", "c1", "Hijacked") is False
    assert conversations.delete_conversation("u2", "c1") is False
    assert conversations.rename_conversation("u1", "missing", "x") is False
    assert conversations.delete_conversation("u1", "missing") is False
    assert conversations.get_conversation("u1", "c1")["title"] == "Original"
    assert _count("SELECT count(*) FROM messages WHERE conversation_id = 'c1'") == 2

    assert conversations.rename_conversation("u1", "c1", "Renamed") is True
    assert conversations.get_conversation("u1", "c1")["title"] == "Renamed"
    assert conversations.delete_conversation("u1", "c1") is True
    assert conversations.get_conversation("u1", "c1") is None


def test_delete_conversation_cascades_messages(db):
    _turn("u1", "c1", is_new=True)
    _turn("u1", "c1", is_new=False)
    _turn("u1", "keep", is_new=True)
    assert _count("SELECT count(*) FROM messages WHERE conversation_id = 'c1'") == 4

    assert conversations.delete_conversation("u1", "c1") is True

    assert _count("SELECT count(*) FROM messages WHERE conversation_id = 'c1'") == 0
    assert _count("SELECT count(*) FROM messages WHERE conversation_id = 'keep'") == 2


def test_sources_and_model_round_trip_as_json(db):
    _turn("u1", "c1", is_new=True, sources=SOURCES, model=MODEL)
    _turn("u1", "c1", is_new=False, sources=[], model=None)

    messages = conversations.get_conversation("u1", "c1")["messages"]
    assert messages[0] == {"role": "user", "content": "q", "sources": None, "model": None}
    assert messages[1] == {"role": "assistant", "content": "a", "sources": SOURCES, "model": MODEL}
    assert messages[3]["sources"] == []
    assert messages[3]["model"] is None
