"""Saved conversations and their messages.

A conversation is visible only to its owner: one that belongs to someone else behaves exactly like
one that does not exist. Every query is scoped by owner_id and uses parameters only.
"""
from psycopg.types.json import Jsonb

from . import store


def count_conversations(owner_id: str) -> int:
    with store.pool().connection() as conn:
        row = conn.execute(
            "SELECT count(*) FROM conversations WHERE owner_id = %s", (owner_id,)
        ).fetchone()
    return row[0]


def list_conversations(owner_id: str, limit: int = 200) -> list[dict]:
    """The owner's conversations, most recently updated first."""
    with store.pool().connection() as conn:
        rows = conn.execute(
            "SELECT id, title, updated_at, doc_ids FROM conversations WHERE owner_id = %s "
            "ORDER BY updated_at DESC, id DESC LIMIT %s",
            (owner_id, limit),
        ).fetchall()
    return [{"id": r[0], "title": r[1], "updated_at": r[2].isoformat(), "doc_ids": list(r[3])}
            for r in rows]


def get_conversation(owner_id: str, conversation_id: str) -> dict | None:
    """One of the owner's conversations with its messages in order, or None (missing or not owned)."""
    with store.pool().connection() as conn:
        row = conn.execute(
            "SELECT id, title, doc_ids FROM conversations WHERE id = %s AND owner_id = %s",
            (conversation_id, owner_id),
        ).fetchone()
        if row is None:
            return None
        messages = conn.execute(
            "SELECT role, content, sources, model FROM messages WHERE conversation_id = %s "
            "ORDER BY id",
            (conversation_id,),
        ).fetchall()
    return {
        "id": row[0],
        "title": row[1],
        "doc_ids": list(row[2]),
        "messages": [{"role": m[0], "content": m[1], "sources": m[2], "model": m[3]}
                     for m in messages],
    }


def save_turn(owner_id: str, conversation_id: str, *, is_new: bool, title: str,
              doc_ids: list[str], question: str, answer: str, sources: list[dict],
              model: dict | None) -> None:
    """Store one question and its answer in a single transaction.

    A new conversation is created with this title and doc_ids; an existing one must belong to
    owner_id (else LookupError, and nothing is written) and gets the new doc_ids and updated_at.
    """
    with store.pool().connection() as conn:
        if is_new:
            conn.execute(
                "INSERT INTO conversations (id, owner_id, title, doc_ids) VALUES (%s, %s, %s, %s)",
                (conversation_id, owner_id, title, list(doc_ids)),
            )
        else:
            row = conn.execute(
                "UPDATE conversations SET doc_ids = %s, updated_at = now() "
                "WHERE id = %s AND owner_id = %s RETURNING id",
                (list(doc_ids), conversation_id, owner_id),
            ).fetchone()
            if row is None:
                # leaving the block with an exception rolls the transaction back
                raise LookupError("conversation not found")
        conn.execute(
            "INSERT INTO messages (conversation_id, role, content) VALUES (%s, 'user', %s)",
            (conversation_id, question),
        )
        conn.execute(
            "INSERT INTO messages (conversation_id, role, content, sources, model) "
            "VALUES (%s, 'assistant', %s, %s, %s)",
            (conversation_id, answer, Jsonb(sources),
             None if model is None else Jsonb(model)),
        )


def rename_conversation(owner_id: str, conversation_id: str, title: str) -> bool:
    with store.pool().connection() as conn:
        row = conn.execute(
            "UPDATE conversations SET title = %s WHERE id = %s AND owner_id = %s RETURNING id",
            (title, conversation_id, owner_id),
        ).fetchone()
    return row is not None


def delete_conversation(owner_id: str, conversation_id: str) -> bool:
    """Delete one of the owner's conversations; its messages cascade."""
    with store.pool().connection() as conn:
        row = conn.execute(
            "DELETE FROM conversations WHERE id = %s AND owner_id = %s RETURNING id",
            (conversation_id, owner_id),
        ).fetchone()
    return row is not None
