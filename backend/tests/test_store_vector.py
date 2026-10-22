import random

import psycopg

from app import migrate, store
from app.config import settings


def test_filtered_vector_search_returns_all_rows_of_small_doc(clean_db, monkeypatch):
    migrate.apply_migrations(clean_db)
    # Leave the HNSW index as the planner's only path, so this test exercises the case where
    # filtering on doc_id after an approximate index scan used to drop rows.
    with psycopg.connect(clean_db, autocommit=True) as conn:
        conn.execute("DROP INDEX chunks_doc_idx")
    separator = "&" if "?" in clean_db else "?"
    monkeypatch.setattr(settings, "database_url",
                        f"{clean_db}{separator}options=-c%20enable_seqscan%3Doff")
    monkeypatch.setattr(store, "_pool", None)

    rng = random.Random(0)

    def vector():
        return [rng.uniform(-1, 1) for _ in range(384)]

    try:
        with store.pool().connection() as conn:
            conn.execute("INSERT INTO documents (id, name) VALUES ('big', 'big.pdf'), ('small', 'small.pdf')")
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks (doc_id, page, text, embedding) VALUES (%s, %s, %s, %s)",
                    [("big", 1, f"b{i}", vector()) for i in range(2000)]
                    + [("small", 1, f"s{i}", vector()) for i in range(3)],
                )
            conn.execute("ANALYZE chunks")
            indexes = {r[0] for r in conn.execute(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'chunks'")}
        assert "chunks_embedding_hnsw_idx" in indexes

        rows = store.vector_search(vector(), ["small"], 20)

        assert len(rows) == 3
        assert {r["doc_id"] for r in rows} == {"small"}
    finally:
        store.pool().close()
        monkeypatch.setattr(store, "_pool", None)
