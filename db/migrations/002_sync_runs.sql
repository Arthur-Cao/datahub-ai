-- 002: sync run log.
-- One row per sync run, including failed and aborted runs. `watermark_after` of the latest
-- SUCCEEDED run is where the next incremental sync starts (like a streaming checkpoint).
CREATE TABLE metadata_sync_runs (
    run_id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    mode             TEXT        NOT NULL CHECK (mode IN ('FULL', 'INCREMENTAL')),
    provider         TEXT        NOT NULL,              -- 'mock' ([Simulated]) or, later, 'databricks'
    status           TEXT        NOT NULL CHECK (status IN ('RUNNING', 'SUCCEEDED', 'FAILED', 'ABORTED')),
    started_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at      TIMESTAMPTZ,
    watermark_before TIMESTAMPTZ,                       -- max UC last_altered already synced
    watermark_after  TIMESTAMPTZ,                       -- max UC last_altered after this run
    counts           JSONB       NOT NULL DEFAULT '{}'::jsonb,
    message          TEXT                               -- reason for FAILED / ABORTED, or a note
);

CREATE INDEX metadata_sync_runs_status_idx ON metadata_sync_runs (status, run_id DESC);
