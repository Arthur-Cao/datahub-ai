-- 018: tell a requester that their change request was decided (Phase 10c, ADR-042).
--
-- The notifications stay derived from change_requests (ADR-039): "your request was approved/rejected" is any of the
-- user's own requests whose reviewed_at is later than decisions_seen_at. Only this read cursor is stored -- like a
-- consumer offset or a sync watermark: it records how far the user has read, not copies of the messages.
-- NULL means "nothing dismissed yet". The API moves it forward only (GREATEST), never past now().

ALTER TABLE users ADD COLUMN decisions_seen_at TIMESTAMPTZ;

-- The API reads and moves the signed-in user's cursor; no other column of users becomes writable.
GRANT SELECT (decisions_seen_at), UPDATE (decisions_seen_at) ON users TO datahub_workflow;
