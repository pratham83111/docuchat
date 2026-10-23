"""Ingestion job queue on Postgres.

Every function runs in one transaction and keeps no session state, so it is safe behind a
transaction-mode pooler (Neon): the row lock from FOR UPDATE SKIP LOCKED ends with the commit.
"""
from dataclasses import dataclass

from .store import pool

FAILED_COPY = "Could not process this PDF."


class LeaseLost(Exception):
    """The job was reclaimed or finished by someone else; this worker's result is discarded."""


@dataclass(frozen=True)
class Job:
    id: int
    document_id: str
    storage_key: str
    attempts: int


def create_queued_document(doc_id: str, name: str, owner_id: str, storage_key: str,
                           page_count: int) -> None:
    with pool().connection() as conn:
        conn.execute(
            "INSERT INTO documents (id, name, owner_id, status, storage_key, page_count) "
            "VALUES (%s, %s, %s, 'queued', %s, %s)",
            (doc_id, name, owner_id, storage_key, page_count),
        )
        conn.execute("INSERT INTO ingest_jobs (document_id) VALUES (%s)", (doc_id,))


def claim_next_job(lease_seconds: int = 600, max_attempts: int = 3) -> Job | None:
    """Claim the oldest due job, or a running one whose lease expired (a crashed worker)."""
    with pool().connection() as conn:
        # a worker that dies never reaches fail_job: fail jobs whose lease expired with no attempts left
        exhausted = conn.execute(
            """UPDATE ingest_jobs SET status = 'failed', last_error = 'lease expired', locked_at = NULL
               WHERE status = 'running' AND locked_at < now() - make_interval(secs => %s::float8)
                 AND attempts >= %s
               RETURNING document_id""",
            (lease_seconds, max_attempts),
        ).fetchall()
        if exhausted:
            conn.execute(
                "UPDATE documents SET status = 'failed', error = %s WHERE id = ANY(%s)",
                (FAILED_COPY, [r[0] for r in exhausted]),
            )
        row = conn.execute(
            """UPDATE ingest_jobs SET status = 'running', locked_at = now(), attempts = attempts + 1
               WHERE id = (SELECT id FROM ingest_jobs
                           WHERE (status = 'queued' AND run_after <= now())
                              OR (status = 'running'
                                  AND locked_at < now() - make_interval(secs => %s::float8))
                           ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
               RETURNING id, document_id, attempts""",
            (lease_seconds,),
        ).fetchone()
        if row is None:
            return None
        doc = conn.execute(
            "UPDATE documents SET status = 'processing' WHERE id = %s RETURNING storage_key",
            (row[1],),
        ).fetchone()
    return Job(id=row[0], document_id=row[1], storage_key=doc[0], attempts=row[2])


def complete_job(job: Job, chunks: list[tuple[int, str, list[float]]]) -> None:
    with pool().connection() as conn:
        _fence(conn.execute(
            "UPDATE ingest_jobs SET status = 'done', locked_at = NULL "
            "WHERE id = %s AND status = 'running' AND attempts = %s",
            (job.id, job.attempts),
        ))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc_id, page, text, embedding) VALUES (%s, %s, %s, %s)",
                [(job.document_id, page, text, emb) for page, text, emb in chunks],
            )
        conn.execute(
            "UPDATE documents SET status = 'ready', error = NULL WHERE id = %s", (job.document_id,))


def fail_job(job: Job, error: str, *, permanent: bool = False, max_attempts: int = 3,
             retry_delay_seconds: int = 30) -> bool:
    """Record a failed attempt. True when the document is now terminally failed, False when requeued."""
    with pool().connection() as conn:
        if permanent or job.attempts >= max_attempts:
            _fence(conn.execute(
                "UPDATE ingest_jobs SET status = 'failed', last_error = %s, locked_at = NULL "
                "WHERE id = %s AND status = 'running' AND attempts = %s",
                (error, job.id, job.attempts),
            ))
            conn.execute(
                "UPDATE documents SET status = 'failed', error = %s WHERE id = %s",
                (error if permanent else FAILED_COPY, job.document_id),
            )
            return True
        else:
            _fence(conn.execute(
                "UPDATE ingest_jobs SET status = 'queued', last_error = %s, locked_at = NULL, "
                "run_after = now() + make_interval(secs => %s::float8) "
                "WHERE id = %s AND status = 'running' AND attempts = %s",
                (error, retry_delay_seconds * job.attempts, job.id, job.attempts),
            ))
            conn.execute("UPDATE documents SET status = 'queued' WHERE id = %s", (job.document_id,))
            return False


def _fence(cur) -> None:
    # raising inside the connection block rolls the whole transaction back
    if cur.rowcount != 1:
        raise LeaseLost
