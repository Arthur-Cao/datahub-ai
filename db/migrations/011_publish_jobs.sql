-- 011: publishing approved definitions to Unity Catalog (Phase 5c, ADR-030).
--
-- A publish job asks for ONE governed definition version to be written as the object's UC comment.
--   * Created by the API in the SAME transaction as the approval (transactional outbox), or by the
--     `publish-jobs enqueue-unsynced` CLI for definitions that were never published (bootstrap import).
--   * Processed by the Python `publish-approved` batch job, which claims jobs with FOR UPDATE SKIP LOCKED
--     (several workers never take the same job) and holds the row lock only while publishing that one job.
-- Statuses: PENDING -> PUBLISHED | SKIPPED_UNCHANGED | SUPERSEDED | FAILED; a transient error keeps the job PENDING
-- with a later next_attempt_at (exponential backoff); FAILED -> PENDING only by an explicit retry (DGO/Admin).
-- DataHub masters definitions (ADR-018): a differing UC comment is overwritten; the old text is kept here.

CREATE TABLE metadata_publish_jobs (
    job_id              BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    object_type         TEXT        NOT NULL CHECK (object_type IN ('TABLE', 'COLUMN')),
    full_name           TEXT        NOT NULL,
    definition_version  INTEGER     NOT NULL CHECK (definition_version >= 1),
    change_request_id   BIGINT      REFERENCES change_requests (request_id),   -- NULL: enqueued by the CLI
    status              TEXT        NOT NULL DEFAULT 'PENDING' CHECK (status IN (
                            'PENDING', 'PUBLISHED', 'SKIPPED_UNCHANGED', 'SUPERSEDED', 'FAILED')),
    attempts            INTEGER     NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    next_attempt_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error          TEXT,
    previous_comment    TEXT,                     -- the UC comment that publishing replaced (audit trail)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at         TIMESTAMPTZ,
    CONSTRAINT metadata_publish_jobs_finished CHECK ((status = 'PENDING') = (finished_at IS NULL))
);
-- At most one open job per object; also serves the worker's "is there a pending job?" lookups.
CREATE UNIQUE INDEX metadata_publish_jobs_one_pending_uidx
    ON metadata_publish_jobs (object_type, full_name) WHERE status = 'PENDING';
CREATE INDEX metadata_publish_jobs_queue_idx ON metadata_publish_jobs (next_attempt_at, job_id) WHERE status = 'PENDING';
CREATE INDEX metadata_publish_jobs_status_idx ON metadata_publish_jobs (status, job_id DESC);
CREATE INDEX metadata_publish_jobs_request_idx ON metadata_publish_jobs (change_request_id, job_id DESC);

-- Reconciliation gains PENDING_PUBLISH: an approved definition whose publish job has not run yet is not "drift".
-- Same output columns as migration 005, so the views are replaced in place and catalog_search keeps working.
CREATE OR REPLACE VIEW catalog_table_entries AS
SELECT
    COALESCE(t.full_name, d.full_name)       AS full_name,
    COALESCE(s.catalog_name, d.catalog_name) AS catalog_name,
    COALESCE(s.schema_name, d.schema_name)   AS schema_name,
    COALESCE(t.table_name, d.table_name)     AS table_name,
    t.table_id,
    d.definition_id,
    t.table_type,
    t.uc_comment,
    t.uc_last_altered,
    d.business_name,
    d.business_definition,
    d.data_domain,
    d.data_owner,
    d.sensitivity,
    d.version                                AS definition_version,
    CASE
        WHEN t.table_id IS NULL OR t.is_deleted        THEN 'ORPHANED'
        WHEN d.definition_id IS NULL                   THEN 'UNDOCUMENTED'
        WHEN t.uc_comment = d.business_definition      THEN 'IN_SYNC'
        WHEN EXISTS (SELECT 1 FROM metadata_publish_jobs j
                      WHERE j.object_type = 'TABLE' AND j.full_name = d.full_name AND j.status = 'PENDING')
                                                       THEN 'PENDING_PUBLISH'
        WHEN t.uc_comment IS NULL OR t.uc_comment = '' THEN 'NOT_PUBLISHED'
        ELSE 'DRIFTED'
    END                                      AS sync_status
FROM uc_tables t
JOIN uc_schemas s ON s.schema_id = t.schema_id
FULL OUTER JOIN table_definitions d ON d.full_name = t.full_name
WHERE COALESCE(NOT t.is_deleted, FALSE) OR d.definition_id IS NOT NULL;

CREATE OR REPLACE VIEW catalog_column_entries AS
SELECT
    COALESCE(c.full_name, d.full_name)       AS full_name,
    COALESCE(s.catalog_name, d.catalog_name) AS catalog_name,
    COALESCE(s.schema_name, d.schema_name)   AS schema_name,
    COALESCE(t.table_name, d.table_name)     AS table_name,
    COALESCE(c.column_name, d.column_name)   AS column_name,
    c.column_id,
    d.definition_id,
    c.ordinal_position,
    c.data_type,
    c.is_nullable,
    c.uc_comment,
    d.business_name,
    d.business_definition,
    d.sensitivity,
    d.version                                AS definition_version,
    CASE
        WHEN c.column_id IS NULL OR c.is_deleted       THEN 'ORPHANED'
        WHEN d.definition_id IS NULL                   THEN 'UNDOCUMENTED'
        WHEN c.uc_comment = d.business_definition      THEN 'IN_SYNC'
        WHEN EXISTS (SELECT 1 FROM metadata_publish_jobs j
                      WHERE j.object_type = 'COLUMN' AND j.full_name = d.full_name AND j.status = 'PENDING')
                                                       THEN 'PENDING_PUBLISH'
        WHEN c.uc_comment IS NULL OR c.uc_comment = '' THEN 'NOT_PUBLISHED'
        ELSE 'DRIFTED'
    END                                      AS sync_status
FROM uc_columns c
JOIN uc_tables t  ON t.table_id = c.table_id
JOIN uc_schemas s ON s.schema_id = t.schema_id
FULL OUTER JOIN column_definitions d ON d.full_name = c.full_name
WHERE COALESCE(NOT c.is_deleted, FALSE) OR d.definition_id IS NOT NULL;

-- Grants for the API (datahub_workflow): enqueue on approval, supersede older pending jobs, retry failed jobs.
-- The batch job runs as the schema owner. No DELETE.
GRANT SELECT, INSERT ON metadata_publish_jobs TO datahub_workflow;
GRANT UPDATE (status, attempts, next_attempt_at, updated_at, finished_at) ON metadata_publish_jobs TO datahub_workflow;
