-- 008: catalog_search v2, after measuring v1 on 50,000 objects (ADR-025).
-- Findings with v1: `count(*) OVER ()` materialised every matching row and spilled to disk; deep pages needed an
-- external sort; definition matches were re-checked twice with ILIKE because the permission rule sat inside the OR.
-- v2 changes:
--   * pre-lowered search columns, so the API uses LIKE (byte comparison) instead of ILIKE;
--   * `search_name` combines object and business name: one trigram index instead of two;
--   * `search_definition_public` excludes RESTRICTED column definitions, so a business user's search condition is
--     exactly the indexed condition (no second filter pass); `search_definition_all` serves privileged viewers;
--   * a btree index on the result order (object_type DESC, full_name) for browsing and deep pages.
-- The API also stops using a window count (see api/src/queries/catalog.ts).

DROP MATERIALIZED VIEW catalog_search;

CREATE MATERIALIZED VIEW catalog_search AS
WITH entries AS (
    SELECT
        'TABLE'::text AS object_type, t.full_name, t.catalog_name, t.schema_name, t.table_name,
        NULL::text AS column_name, t.table_name AS object_name, t.table_type, NULL::text AS data_type,
        NULL::integer AS ordinal_position, t.business_name, t.business_definition, t.uc_comment,
        t.data_domain, t.data_owner, t.sensitivity, t.sync_status, t.definition_version, t.uc_last_altered
    FROM catalog_table_entries t
    UNION ALL
    SELECT
        'COLUMN'::text, c.full_name, c.catalog_name, c.schema_name, c.table_name,
        c.column_name, c.column_name, NULL::text, c.data_type,
        c.ordinal_position, c.business_name, c.business_definition, c.uc_comment,
        td.data_domain, td.data_owner, c.sensitivity, c.sync_status, c.definition_version, NULL::timestamptz
    FROM catalog_column_entries c
    LEFT JOIN table_definitions td
           ON td.full_name = c.catalog_name || '.' || c.schema_name || '.' || c.table_name
)
SELECT
    e.*,
    lower(e.object_name || ' ' || coalesce(e.business_name, ''))           AS search_name,
    lower(e.business_definition)                                           AS search_definition_all,
    CASE WHEN e.object_type = 'COLUMN' AND e.sensitivity = 'RESTRICTED' THEN NULL
         ELSE lower(e.business_definition) END                             AS search_definition_public
FROM entries e;

CREATE UNIQUE INDEX catalog_search_full_name_uidx ON catalog_search (full_name);
CREATE INDEX catalog_search_order_idx      ON catalog_search (object_type DESC, full_name);
CREATE INDEX catalog_search_name_trgm      ON catalog_search USING gin (search_name gin_trgm_ops);
CREATE INDEX catalog_search_def_public_trgm ON catalog_search USING gin (search_definition_public gin_trgm_ops);
CREATE INDEX catalog_search_def_all_trgm   ON catalog_search USING gin (search_definition_all gin_trgm_ops);
CREATE INDEX catalog_search_filters_idx    ON catalog_search (object_type, data_domain, schema_name, sensitivity, sync_status);
CREATE INDEX catalog_search_table_idx      ON catalog_search (catalog_name, schema_name, table_name, ordinal_position);

-- Dropping the view dropped its grant (migration 007).
GRANT SELECT ON catalog_search TO datahub_readonly;
