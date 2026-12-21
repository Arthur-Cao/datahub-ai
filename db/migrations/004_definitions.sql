-- 004: governed definitions (desired state) -- the master copy of business metadata (ADR-018).
-- Written only by DataHub: a data dictionary upload or UI input. The sync pipeline never writes here.
-- Keyed by full name rather than a foreign key to uc_*, because a definition may outlive its UC object
-- (it is then reported as ORPHANED instead of being lost).

CREATE TABLE definition_import_runs (
    run_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_name     TEXT        NOT NULL,
    source        TEXT        NOT NULL CHECK (source IN ('BASELINE_IMPORT', 'UPLOAD', 'UI')),
    status        TEXT        NOT NULL CHECK (status IN ('SUCCEEDED', 'REJECTED')),
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    counts        JSONB       NOT NULL DEFAULT '{}'::jsonb,
    error_count   INTEGER     NOT NULL DEFAULT 0
);

CREATE TABLE table_definitions (
    definition_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name           TEXT        NOT NULL UNIQUE,     -- catalog.schema.table
    catalog_name        TEXT        NOT NULL,
    schema_name         TEXT        NOT NULL,
    table_name          TEXT        NOT NULL,
    business_name       TEXT        NOT NULL,
    business_definition TEXT        NOT NULL,
    data_domain         TEXT        NOT NULL,
    data_owner          TEXT        NOT NULL,
    sensitivity         TEXT        NOT NULL CHECK (sensitivity IN ('PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')),
    source              TEXT        NOT NULL CHECK (source IN ('BASELINE_IMPORT', 'UPLOAD', 'UI')),
    version             INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_import_run_id  BIGINT REFERENCES definition_import_runs (run_id)
);

CREATE TABLE column_definitions (
    definition_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name           TEXT        NOT NULL UNIQUE,     -- catalog.schema.table.column
    catalog_name        TEXT        NOT NULL,
    schema_name         TEXT        NOT NULL,
    table_name          TEXT        NOT NULL,
    column_name         TEXT        NOT NULL,
    business_name       TEXT        NOT NULL,
    business_definition TEXT        NOT NULL,
    sensitivity         TEXT        NOT NULL CHECK (sensitivity IN ('PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'RESTRICTED')),
    source              TEXT        NOT NULL CHECK (source IN ('BASELINE_IMPORT', 'UPLOAD', 'UI')),
    version             INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_import_run_id  BIGINT REFERENCES definition_import_runs (run_id)
);
