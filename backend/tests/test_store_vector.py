import contextlib
import random
from types import SimpleNamespace

import psycopg

from app import migrate, store
from app.config import settings


def test_vector_search_enables_iterative_scan_in_its_own_transaction(monkeypatch):
    # A session-level SET does not survive a transaction-mode pooler, so the setting must be
    # applied with SET LOCAL inside the same transaction as the search.
    executed: list[str] = []

    class FakeConnection:
        def execute(self, sql, params=None):
            executed.append(" ".join(sql.split()))
            return SimpleNamespace(fetchall=lambda: [])

    @contextlib.contextmanager
    def connection():
        yield FakeConnection()

    monkeypatch.setattr(store, "pool", lambda: SimpleNamespace(connection=connection))

    store.vector_search([0.0] * 384, ["doc"], 5)

    assert executed[0] == "SET LOCAL hnsw.iterative_scan = strict_order"
    assert executed[1].startswith("SELECT")


SEARCH_SQL = """SELECT c.id FROM chunks c
                WHERE c.doc_id = ANY(%s)
                ORDER BY c.embedding <=> %s::vector LIMIT 20"""


def test_filtered_vector_search_returns_all_rows_of_small_doc(clean_db, monkeypatch):
    migrate.apply_migrations(clean_db)
    # Leave the HNSW index as the planner's only reasonable path (no doc_id index, no seq scan,
    # no sort), so the test exercises filtering after an approximate index scan.
    with psycopg.connect(clean_db, autocommit=True) as conn:
        conn.execute("DROP INDEX chunks_doc_idx")
    separator = "&" if "?" in clean_db else "?"
    monkeypatch.setattr(
        settings, "database_url",
        f"{clean_db}{separator}options=-c%20enable_seqscan%3Doff%20-c%20enable_sort%3Doff")
    monkeypatch.setattr(store, "_pool", None)

    rng = random.Random(0)
    query = [rng.uniform(-1, 1) for _ in range(384)]

    def near(base, scale):
        return [x * scale + rng.uniform(-0.05, 0.05) for x in base]

    # Every "big" row is closer to the query than any "small" row, so the first candidates an
    # HNSW scan returns are all "big"; without iterative scan the doc_id filter leaves nothing.
    big = [("big", 1, f"b{i}", near(query, 1.0)) for i in range(2000)]
    small = [("small", 1, f"s{i}", near(query, -1.0)) for i in range(3)]

    try:
        with store.pool().connection() as conn:
            conn.execute("INSERT INTO documents (id, name) VALUES ('big', 'big.pdf'), ('small', 'small.pdf')")
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks (doc_id, page, text, embedding) VALUES (%s, %s, %s, %s)",
                    big + small,
                )
            conn.execute("ANALYZE chunks")

        with store.pool().connection() as conn:
            plan = "\n".join(r[0] for r in conn.execute(f"EXPLAIN {SEARCH_SQL}", (["small"], query)))
            conn.execute("SET LOCAL hnsw.iterative_scan = off")
            without_fix = conn.execute(SEARCH_SQL, (["small"], query)).fetchall()
        assert "chunks_embedding_hnsw_idx" in plan
        assert len(without_fix) < 3  # control: proves this setup really loses rows

        rows = store.vector_search(query, ["small"], 20)

        assert len(rows) == 3
        assert {r["doc_id"] for r in rows} == {"small"}
    finally:
        if store._pool is not None:
            store._pool.close()
        monkeypatch.setattr(store, "_pool", None)
