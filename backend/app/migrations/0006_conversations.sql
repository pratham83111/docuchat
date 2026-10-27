-- Saved chat history. A conversation belongs to a user (Better Auth user id) and is visible
-- only to that owner; its messages go with it.
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    title TEXT NOT NULL,
    doc_ids TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_owner_idx ON conversations (owner_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS messages (
    id BIGSERIAL PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    sources JSONB,
    model JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_conversation_idx ON messages (conversation_id, id);

-- Called when a guest signs in: their documents, question counts and conversations move to the
-- account. Same body as in 0003, plus the conversations update.
CREATE OR REPLACE FUNCTION transfer_guest_data(from_user TEXT, to_user TEXT) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF from_user IS NULL OR to_user IS NULL OR from_user = to_user THEN
        RETURN;
    END IF;

    UPDATE documents SET owner_id = to_user
    WHERE owner_id = from_user AND NOT is_sample;

    INSERT INTO usage_daily AS u (user_id, day, questions)
    SELECT to_user, g.day, g.questions FROM usage_daily g WHERE g.user_id = from_user
    ON CONFLICT (user_id, day) DO UPDATE SET questions = u.questions + EXCLUDED.questions;

    DELETE FROM usage_daily WHERE user_id = from_user;

    UPDATE conversations SET owner_id = to_user WHERE owner_id = from_user;
END;
$$;
