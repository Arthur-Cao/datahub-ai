-- 005: reconciliation views -- governed definitions (desired) joined with UC (actual).
-- sync_status:
--   ORPHANED       a definition exists but the UC object does not (missing or soft-deleted)
--   UNDOCUMENTED   the UC object exists but has no governed definition
--   NOT_PUBLISHED  a definition exists but UC has no comment yet
--   IN_SYNC        the UC comment equals the governed definition
--   DRIFTED        the UC comment differs from the governed definition
-- Deleted UC objects without a definition are hidden. Phase 3 cannot tell whether a difference came
-- from a direct edit in UC or from a newer definition not yet published; Phase 5 publish jobs will.

CREATE VIEW catalog_table_entries AS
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
        WHEN t.uc_comment IS NULL OR t.uc_comment = '' THEN 'NOT_PUBLISHED'
        WHEN t.uc_comment = d.business_definition      THEN 'IN_SYNC'
        ELSE 'DRIFTED'
    END                                      AS sync_status
FROM uc_tables t
JOIN uc_schemas s ON s.schema_id = t.schema_id
FULL OUTER JOIN table_definitions d ON d.full_name = t.full_name
WHERE COALESCE(NOT t.is_deleted, FALSE) OR d.definition_id IS NOT NULL;

CREATE VIEW catalog_column_entries AS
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
        WHEN c.uc_comment IS NULL OR c.uc_comment = '' THEN 'NOT_PUBLISHED'
        WHEN c.uc_comment = d.business_definition      THEN 'IN_SYNC'
        ELSE 'DRIFTED'
    END                                      AS sync_status
FROM uc_columns c
JOIN uc_tables t  ON t.table_id = c.table_id
JOIN uc_schemas s ON s.schema_id = t.schema_id
FULL OUTER JOIN column_definitions d ON d.full_name = c.full_name
WHERE COALESCE(NOT c.is_deleted, FALSE) OR d.definition_id IS NOT NULL;
