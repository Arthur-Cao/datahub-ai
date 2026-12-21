-- 003: Unity Catalog structure (actual state), written ONLY by the sync pipeline.
-- UC is authoritative for which objects exist and their technical properties.
-- `uc_comment` is what is currently published in UC; it is a publish *target*, never a source of
-- definitions (ADR-018). Rows are soft-deleted (`is_deleted`) and restored if the object reappears.
-- `content_hash` (SHA-256 of the synced fields) lets a sync write only rows that really changed.

CREATE TABLE uc_schemas (
    schema_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    catalog_name   TEXT        NOT NULL,
    schema_name    TEXT        NOT NULL,
    is_deleted     BOOLEAN     NOT NULL DEFAULT FALSE,
    deleted_at     TIMESTAMPTZ,
    first_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_changed_run_id BIGINT REFERENCES metadata_sync_runs (run_id),
    UNIQUE (catalog_name, schema_name)
);

CREATE TABLE uc_tables (
    table_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    schema_id      BIGINT      NOT NULL REFERENCES uc_schemas (schema_id),
    table_name     TEXT        NOT NULL,
    full_name      TEXT        NOT NULL UNIQUE,          -- catalog.schema.table (validated identifiers)
    table_type     TEXT        NOT NULL,
    uc_comment     TEXT,
    uc_last_altered TIMESTAMPTZ NOT NULL,
    content_hash   CHAR(64)    NOT NULL,
    is_deleted     BOOLEAN     NOT NULL DEFAULT FALSE,
    deleted_at     TIMESTAMPTZ,
    first_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_changed_run_id BIGINT REFERENCES metadata_sync_runs (run_id),
    UNIQUE (schema_id, table_name)
);

CREATE TABLE uc_columns (
    column_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    table_id       BIGINT      NOT NULL REFERENCES uc_tables (table_id),
    column_name    TEXT        NOT NULL,
    full_name      TEXT        NOT NULL UNIQUE,          -- catalog.schema.table.column
    ordinal_position INTEGER   NOT NULL,
    data_type      TEXT        NOT NULL,
    is_nullable    BOOLEAN     NOT NULL,
    uc_comment     TEXT,
    content_hash   CHAR(64)    NOT NULL,
    is_deleted     BOOLEAN     NOT NULL DEFAULT FALSE,
    deleted_at     TIMESTAMPTZ,
    first_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_changed_run_id BIGINT REFERENCES metadata_sync_runs (run_id),
    UNIQUE (table_id, column_name)
);
