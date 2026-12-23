-- 016: two-stage approval -- head of department (HOD), then Data Governance (Phase 10a, ADR-040).
--
--   DRAFT --submit--> PENDING_HOD_APPROVAL --HOD approves--> PENDING_APPROVAL --DGO approves--> APPROVED
--                            \--HOD rejects--> REJECTED              \--DGO rejects--> REJECTED
-- The HOD is resolved from the HR hierarchy when the request is submitted and stored on the request (a snapshot):
-- later HR changes do not move a request to another approver. A requester at the top of the organisation (whose
-- nearest head above is the root of the hierarchy) goes straight to PENDING_APPROVAL (hod_routing
-- TOP_OF_ORGANISATION). Requests submitted before this migration keep hod_user_id NULL (no HOD stage).

-- HR hierarchy, a snapshot of the HR system (simulated: loaded by `python -m datahub_ai hr load`). Employees without
-- a portal account have no user_id (e.g. the CEO).
CREATE TABLE hr_employees (
    employee_id         TEXT        PRIMARY KEY CHECK (employee_id ~ '^E[0-9]{3,}$'),
    user_id             TEXT        UNIQUE REFERENCES users (user_id),
    full_name           TEXT        NOT NULL CHECK (length(full_name) BETWEEN 1 AND 200),
    email               TEXT        NOT NULL CHECK (length(email) <= 320),
    department          TEXT        NOT NULL,
    job_title           TEXT        NOT NULL,
    reports_to          TEXT        REFERENCES hr_employees (employee_id) DEFERRABLE INITIALLY DEFERRED,
    is_department_head  BOOLEAN     NOT NULL DEFAULT false,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT hr_employees_not_own_manager CHECK (reports_to IS NULL OR reports_to <> employee_id)
);
CREATE INDEX hr_employees_reports_to_idx ON hr_employees (reports_to);

ALTER TABLE change_requests
    ADD COLUMN hod_user_id     TEXT        REFERENCES users (user_id),   -- the HOD who must approve first
    ADD COLUMN hod_routing     TEXT        CHECK (hod_routing IN ('DEPARTMENT_HEAD', 'NEXT_HEAD_UP', 'TOP_OF_ORGANISATION')),
    ADD COLUMN hod_approved_at TIMESTAMPTZ,
    ADD COLUMN hod_comment     TEXT        CHECK (length(hod_comment) <= 2000);

ALTER TABLE change_requests DROP CONSTRAINT change_requests_status_check;
ALTER TABLE change_requests ADD CONSTRAINT change_requests_status_check CHECK (status IN (
    'DRAFT', 'PENDING_HOD_APPROVAL', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'WITHDRAWN',
    'PUBLISHING', 'PUBLISHED', 'PUBLISH_FAILED'));

ALTER TABLE change_requests
    -- Separation of duties: the HOD is never the requester, and the final approver is never the HOD who approved.
    ADD CONSTRAINT change_requests_hod_not_requester CHECK (hod_user_id IS NULL OR hod_user_id <> requester_id),
    ADD CONSTRAINT change_requests_two_approvers CHECK (
        hod_approved_at IS NULL OR reviewer_id IS NULL OR reviewer_id <> hod_user_id),
    -- A request waiting for its HOD has one; once past the HOD stage, a request with a HOD has their approval.
    ADD CONSTRAINT change_requests_hod_stage CHECK (
        (status <> 'PENDING_HOD_APPROVAL' OR (hod_user_id IS NOT NULL AND hod_approved_at IS NULL))
        AND (hod_user_id IS NULL OR hod_approved_at IS NOT NULL
             OR status IN ('DRAFT', 'PENDING_HOD_APPROVAL', 'REJECTED', 'WITHDRAWN'))
        AND (hod_approved_at IS NULL OR hod_user_id IS NOT NULL));

-- At most one request per object waiting at either stage (replaces the index of migration 010).
DROP INDEX change_requests_one_pending_uidx;
CREATE UNIQUE INDEX change_requests_one_pending_uidx ON change_requests (full_name)
    WHERE status IN ('PENDING_HOD_APPROVAL', 'PENDING_APPROVAL');
-- A HOD's queue and notification count.
CREATE INDEX change_requests_hod_queue_idx ON change_requests (hod_user_id, submitted_at)
    WHERE status = 'PENDING_HOD_APPROVAL';

-- Grants for the API (datahub_workflow): read the hierarchy, write only the HOD columns. HR data changes only
-- through the CLI (table owner).
GRANT SELECT ON hr_employees TO datahub_workflow;
GRANT UPDATE (hod_user_id, hod_routing, hod_approved_at, hod_comment) ON change_requests TO datahub_workflow;
