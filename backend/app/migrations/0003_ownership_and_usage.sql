-- Documents belong to a user (Better Auth user id). Samples and uploads made before accounts
-- have no owner; a non-sample document without an owner is visible to nobody.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS owner_id TEXT;
CREATE INDEX IF NOT EXISTS documents_owner_idx ON documents(owner_id);

-- Questions asked per user per UTC day, for the daily question quota.
CREATE TABLE IF NOT EXISTS usage_daily (
    user_id TEXT NOT NULL,
    day DATE NOT NULL,
    questions INT NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day)
);

-- Called when a guest signs in: their documents and question counts move to the account.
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
END;
$$;
