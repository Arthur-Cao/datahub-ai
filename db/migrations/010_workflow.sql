-- 010: change requests and approval (Phase 5b, ADR-029).
--
-- A change request proposes new governed values for ONE table or column. Lifecycle:
--   DRAFT -> PENDING_APPROVAL -> APPROVED | REJECTED          (requester submits, a Data Governance Officer reviews)
--   DRAFT | PENDING_APPROVAL -> WITHDRAWN                     (requester; requests are never deleted)
--   APPROVED -> PUBLISHING -> PUBLISHED | PUBLISH_FAILED      (publishing job, Phase 5c)
-- Concurrency: `version` is an optimistic lock on the request; `base_version` is the definition version the proposal
-- was based on -- approval fails if the definition changed meanwhile. At most one request per object may be pending.

CREATE TABLE change_requests (
    request_id       BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    object_type      TEXT        NOT NULL CHECK (object_type IN ('TABLE', 'COLUMN')),
    full_name        TEXT        NOT NULL,
    base_version     INTEGER,                         -- NULL: the object had no governed definition yet
    current_values   JSONB       NOT NULL,            -- governed values when the request was created/edited
    proposed_values  JSONB       NOT NULL,            -- the complete proposed set of governed values
    justification    TEXT        CHECK (length(justification) <= 2000),
    status           TEXT        NOT NULL DEFAULT 'DRAFT' CHECK (status IN (
                         'DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'WITHDRAWN',
                         'PUBLISHING', 'PUBLISHED', 'PUBLISH_FAILED')),
    requester_id     TEXT        NOT NULL REFERENCES users (user_id),
    reviewer_id      TEXT        REFERENCES users (user_id),
    review_comment   TEXT        CHECK (length(review_comment) <= 2000),
    external_ref     TEXT        UNIQUE,              -- e.g. CR-0002 when loaded from the sample data
    version          INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    submitted_at     TIMESTAMPTZ,
    reviewed_at      TIMESTAMPTZ,
    -- Separation of duties, enforced by the database as well as the API (ADR-028).
    CONSTRAINT change_requests_no_self_review CHECK (reviewer_id IS NULL OR reviewer_id <> requester_id),
    CONSTRAINT change_requests_reviewed CHECK (
        status NOT IN ('APPROVED', 'REJECTED', 'PUBLISHING', 'PUBLISHED', 'PUBLISH_FAILED')
        OR (reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL)),
    CONSTRAINT change_requests_submitted CHECK (status IN ('DRAFT', 'WITHDRAWN') OR submitted_at IS NOT NULL)
);
-- At most one request per object waiting for review: two reviewers can never approve conflicting proposals.
CREATE UNIQUE INDEX change_requests_one_pending_uidx ON change_requests (full_name) WHERE status = 'PENDING_APPROVAL';
CREATE INDEX change_requests_status_idx ON change_requests (status, submitted_at);
CREATE INDEX change_requests_requester_idx ON change_requests (requester_id, created_at DESC);

-- Immutable record of every state transition (the request's timeline).
CREATE TABLE approval_history (
    history_id     BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id     BIGINT      NOT NULL REFERENCES change_requests (request_id),
    from_status    TEXT,                               -- NULL when the request is created
    to_status      TEXT        NOT NULL,
    actor_user_id  TEXT        REFERENCES users (user_id),   -- NULL: a batch job
    comment        TEXT,
    occurred_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX approval_history_request_idx ON approval_history (request_id, history_id);

CREATE FUNCTION reject_modification() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only (% rejected)', TG_TABLE_NAME, TG_OP USING ERRCODE = 'insufficient_privilege';
END
$$;
CREATE TRIGGER approval_history_no_update_delete BEFORE UPDATE OR DELETE ON approval_history
    FOR EACH ROW EXECUTE FUNCTION reject_modification();
CREATE TRIGGER approval_history_no_truncate BEFORE TRUNCATE ON approval_history
    FOR EACH STATEMENT EXECUTE FUNCTION reject_modification();

-- Which approved request last changed a definition (requester and reviewer are on the request).
ALTER TABLE table_definitions  ADD COLUMN last_change_request_id BIGINT REFERENCES change_requests (request_id);
ALTER TABLE column_definitions ADD COLUMN last_change_request_id BIGINT REFERENCES change_requests (request_id);

-- The API may refresh the search view after an approval without owning it: a SECURITY DEFINER function with a fixed
-- search_path runs exactly this one statement with the owner's rights.
CREATE FUNCTION refresh_catalog_search() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    REFRESH MATERIALIZED VIEW CONCURRENTLY catalog_search;
$$;
REVOKE ALL ON FUNCTION refresh_catalog_search() FROM PUBLIC;

-- Grants for the API (datahub_workflow, ADR-023): no DELETE; definitions only through the approval columns.
GRANT EXECUTE ON FUNCTION refresh_catalog_search() TO datahub_workflow;
GRANT SELECT, INSERT ON change_requests TO datahub_workflow;
GRANT UPDATE (base_version, current_values, proposed_values, justification, status, reviewer_id, review_comment,
              version, updated_at, submitted_at, reviewed_at) ON change_requests TO datahub_workflow;
GRANT SELECT, INSERT ON approval_history TO datahub_workflow;
GRANT SELECT ON audit_logs TO datahub_workflow;
GRANT SELECT (user_id, username, department, role) ON users TO datahub_workflow;
GRANT SELECT, INSERT ON table_definitions, column_definitions TO datahub_workflow;
GRANT UPDATE (business_name, business_definition, data_domain, data_owner, sensitivity, source, version, updated_at,
              last_change_request_id) ON table_definitions TO datahub_workflow;
GRANT UPDATE (business_name, business_definition, sensitivity, source, version, updated_at, last_change_request_id)
    ON column_definitions TO datahub_workflow;
