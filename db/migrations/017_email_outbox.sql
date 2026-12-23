-- 017: e-mail outbox -- tell a head of department that a request waits for their approval (Phase 10b, ADR-041).
--
-- Transactional outbox (as ADR-030): the API inserts the row in the SAME transaction that submits the request, so an
-- e-mail is queued exactly when the submission commits. The Python `emails send` job delivers it:
--   PENDING --claim--> SENDING --SMTP accepted--> SENT
--                         \--transient error--> PENDING (later next_attempt_at)   \--5th failure--> FAILED
--   PENDING --request no longer waits for this HOD--> SKIPPED
-- The claim is committed BEFORE the SMTP call, so no row lock is held during network I/O. A worker that dies after
-- claiming leaves the row SENDING; it may be claimed again after a lease (claimed_at), so delivery is at-least-once.
--
-- Data minimisation: no address and no message body are stored. The address is read from hr_employees when sending;
-- the body is built from a fixed template (request number, object name, requester, link) -- never definition text.

CREATE TABLE email_outbox (
    email_id            BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind                TEXT        NOT NULL CHECK (kind IN ('HOD_APPROVAL_REQUESTED')),
    change_request_id   BIGINT      NOT NULL REFERENCES change_requests (request_id),
    recipient_user_id   TEXT        NOT NULL REFERENCES users (user_id),
    status              TEXT        NOT NULL DEFAULT 'PENDING'
                                    CHECK (status IN ('PENDING', 'SENDING', 'SENT', 'FAILED', 'SKIPPED')),
    attempts            INTEGER     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    claimed_at          TIMESTAMPTZ,
    last_error          TEXT        CHECK (length(last_error) <= 1000),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at         TIMESTAMPTZ,
    -- One e-mail of a kind per request: a retried submit or a second worker cannot queue a duplicate.
    CONSTRAINT email_outbox_one_per_request UNIQUE (change_request_id, kind),
    CONSTRAINT email_outbox_claimed CHECK (status <> 'SENDING' OR claimed_at IS NOT NULL),
    CONSTRAINT email_outbox_finished CHECK ((status IN ('SENT', 'FAILED', 'SKIPPED')) = (finished_at IS NOT NULL))
);
-- The sender's queue: due PENDING rows and expired SENDING leases.
CREATE INDEX email_outbox_queue_idx ON email_outbox (next_attempt_at, email_id) WHERE status IN ('PENDING', 'SENDING');

-- The API queues e-mails and shows their status; only the sender job (table owner) changes them. No UPDATE, no DELETE.
GRANT SELECT, INSERT ON email_outbox TO datahub_workflow;
