from datetime import date

from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from . import migrate
from .config import settings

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
    migrate.apply_migrations(settings.database_url)


def add_document(doc_id: str, name: str, chunks: list[tuple[int, str, list[float]]],
                 is_sample: bool = False, owner_id: str | None = None) -> None:
    with pool().connection() as conn:
        conn.execute(
            "INSERT INTO documents (id, name, is_sample, owner_id) VALUES (%s, %s, %s, %s)",
            (doc_id, name, is_sample, owner_id),
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc_id, page, text, embedding) VALUES (%s, %s, %s, %s)",
                [(doc_id, page, text, emb) for page, text, emb in chunks],
            )


# Visibility rule: samples are visible to everyone; any other document only to its owner.
# Documents with no owner that are not samples (uploads from before accounts) match nobody.
_VISIBLE = "(is_sample OR owner_id = %s)"


def list_documents(owner_id: str) -> list[dict]:
    """Samples first, then the owner's documents, newest first."""
    with pool().connection() as conn:
        rows = conn.execute(
            f"SELECT id, name, is_sample, status, error FROM documents WHERE {_VISIBLE} "
            "ORDER BY is_sample DESC, created_at DESC",
            (owner_id,),
        ).fetchall()
    return [{"id": r[0], "name": r[1], "is_sample": r[2], "status": r[3], "error": r[4]}
            for r in rows]


def visible_document_ids(owner_id: str, doc_ids: list[str]) -> set[str]:
    """The subset of doc_ids this user may read."""
    with pool().connection() as conn:
        rows = conn.execute(
            f"SELECT id FROM documents WHERE id = ANY(%s) AND {_VISIBLE}",
            (list(doc_ids), owner_id),
        ).fetchall()
    return {r[0] for r in rows}


def document_statuses(owner_id: str, doc_ids: list[str]) -> dict[str, str]:
    """Processing status of the documents in doc_ids that this user may see."""
    with pool().connection() as conn:
        rows = conn.execute(
            f"SELECT id, status FROM documents WHERE id = ANY(%s) AND {_VISIBLE}",
            (list(doc_ids), owner_id),
        ).fetchall()
    return {r[0]: r[1] for r in rows}


def count_owned_documents(owner_id: str) -> int:
    with pool().connection() as conn:
        row = conn.execute(
            "SELECT count(*) FROM documents "
            "WHERE owner_id = %s AND NOT is_sample AND status <> 'failed'", (owner_id,)
        ).fetchone()
    return row[0]


def record_question(user_id: str, day: date) -> int:
    """Count one question for this user and UTC day, atomically; returns the new count."""
    with pool().connection() as conn:
        row = conn.execute(
            """INSERT INTO usage_daily (user_id, day, questions) VALUES (%s, %s, 1)
               ON CONFLICT (user_id, day) DO UPDATE SET questions = usage_daily.questions + 1
               RETURNING questions""",
            (user_id, day),
        ).fetchone()
    return row[0]


def refund_question(user_id: str, day: date) -> None:
    """Give back one question for this user and UTC day (never below zero)."""
    with pool().connection() as conn:
        conn.execute(
            """UPDATE usage_daily SET questions = GREATEST(questions - 1, 0)
               WHERE user_id = %s AND day = %s""",
            (user_id, day),
        )


def vector_search(embedding: list[float], doc_ids: list[str], limit: int) -> list[dict]:
    with pool().connection() as conn:
        # Keep scanning the HNSW index until enough rows pass the doc_id filter (pgvector >= 0.8),
        # otherwise a small document in a large table can come back short. SET LOCAL scopes it to
        # this transaction, which is the only scope a transaction-mode pooler (Neon) preserves.
        conn.execute("SET LOCAL hnsw.iterative_scan = strict_order")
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


def get_visible_document(owner_id: str, doc_id: str) -> dict | None:
    """A sample or one of the owner's documents, or None (missing or someone else's)."""
    with pool().connection() as conn:
        row = conn.execute(
            f"SELECT id, status, is_sample, storage_key FROM documents WHERE id = %s AND {_VISIBLE}",
            (doc_id, owner_id),
        ).fetchone()
    if row is None:
        return None
    return {"id": row[0], "status": row[1], "is_sample": row[2], "storage_key": row[3]}


def delete_owned_document(owner_id: str, doc_id: str) -> tuple[bool, str | None]:
    """Delete one of the owner's finished documents (chunks and jobs cascade).

    Returns (True, storage_key) on success and (False, None) when nothing matched: the document is
    missing, not the owner's, a sample, or still queued or processing.
    """
    with pool().connection() as conn:
        row = conn.execute(
            "DELETE FROM documents WHERE id = %s AND owner_id = %s AND NOT is_sample "
            "AND status IN ('ready', 'failed') RETURNING storage_key",
            (doc_id, owner_id),
        ).fetchone()
    return (False, None) if row is None else (True, row[0])
