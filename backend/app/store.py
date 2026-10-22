import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from .config import settings

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    is_sample BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS chunks (
    id BIGSERIAL PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page INT NOT NULL,
    text TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
CREATE INDEX IF NOT EXISTS chunks_doc_idx ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING gin(tsv);
"""

_pool: ConnectionPool | None = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            settings.database_url,
            min_size=1,
            max_size=5,
            configure=register_vector,
            # serverless Postgres suspends idle databases; drop dead connections instead of failing
            check=ConnectionPool.check_connection,
            open=True,
        )
    return _pool


def init_schema() -> None:
    # vector type must exist before register_vector runs on new connections
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        conn.execute(SCHEMA)


def add_document(doc_id: str, name: str, chunks: list[tuple[int, str, list[float]]],
                 is_sample: bool = False) -> None:
    with pool().connection() as conn:
        conn.execute(
            "INSERT INTO documents (id, name, is_sample) VALUES (%s, %s, %s)",
            (doc_id, name, is_sample),
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc_id, page, text, embedding) VALUES (%s, %s, %s, %s)",
                [(doc_id, page, text, emb) for page, text, emb in chunks],
            )


def list_documents() -> list[dict]:
    with pool().connection() as conn:
        rows = conn.execute(
            "SELECT id, name, is_sample FROM documents ORDER BY is_sample DESC, created_at DESC"
        ).fetchall()
    return [{"id": r[0], "name": r[1], "is_sample": r[2]} for r in rows]


def vector_search(embedding: list[float], doc_ids: list[str], limit: int) -> list[dict]:
    with pool().connection() as conn:
        rows = conn.execute(
            """SELECT c.id, c.doc_id, d.name, c.page, c.text
               FROM chunks c JOIN documents d ON d.id = c.doc_id
               WHERE c.doc_id = ANY(%s)
               ORDER BY c.embedding <=> %s::vector LIMIT %s""",
            (doc_ids, embedding, limit),
        ).fetchall()
    return [_row(r) for r in rows]


def keyword_search(query: str, doc_ids: list[str], limit: int) -> list[dict]:
    with pool().connection() as conn:
        rows = conn.execute(
            """SELECT c.id, c.doc_id, d.name, c.page, c.text
               FROM chunks c JOIN documents d ON d.id = c.doc_id
               WHERE c.doc_id = ANY(%s) AND c.tsv @@ websearch_to_tsquery('english', %s)
               ORDER BY ts_rank(c.tsv, websearch_to_tsquery('english', %s)) DESC LIMIT %s""",
            (doc_ids, query, query, limit),
        ).fetchall()
    return [_row(r) for r in rows]


def _row(r) -> dict:
    return {"id": r[0], "doc_id": r[1], "doc_name": r[2], "page": r[3], "text": r[4]}


def existing_document_ids() -> set[str]:
    with pool().connection() as conn:
        rows = conn.execute("SELECT id FROM documents").fetchall()
    return {r[0] for r in rows}


def delete_sample_document(doc_id: str) -> None:
    with pool().connection() as conn:
        conn.execute("DELETE FROM documents WHERE id = %s AND is_sample", (doc_id,))


def replace_sample_document(doc_id: str, name: str,
                            chunks: list[tuple[int, str, list[float]]]) -> None:
    """Delete any existing sample row with this id and insert the new one in one transaction."""
    with pool().connection() as conn:
        conn.execute("DELETE FROM documents WHERE id = %s AND is_sample", (doc_id,))
        conn.execute(
            "INSERT INTO documents (id, name, is_sample) VALUES (%s, %s, TRUE)", (doc_id, name))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc_id, page, text, embedding) VALUES (%s, %s, %s, %s)",
                [(doc_id, page, text, emb) for page, text, emb in chunks],
            )
