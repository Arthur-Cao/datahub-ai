-- 006: catalog search serving view (ADR-022).
-- One row per table and per column, denormalised for the API: like a Gold serving table, precomputed from the
-- reconciliation views and refreshed by the Python jobs (sync, definitions import) at the end of their transaction.
-- Trigram (pg_trgm) GIN indexes make `ILIKE '%term%'` searches on names and definitions index-assisted, which also
-- matches identifier fragments such as `cust` in `customer_info` (full-text search would not).
-- Columns inherit domain and owner from their table's governed definition.
-- Permission filtering (RESTRICTED column definitions) is applied by the API query, not here.

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE MATERIALIZED VIEW catalog_search AS
SELECT
    'TABLE'::text           AS object_type,
    t.full_name,
    t.catalog_name,
    t.schema_name,
    t.table_name,
    NULL::text              AS column_name,
    t.table_name            AS object_name,
    t.table_type,
    NULL::text              AS data_type,
    NULL::integer           AS ordinal_position,
    t.business_name,
    t.business_definition,
    t.uc_comment,
    t.data_domain,
    t.data_owner,
    t.sensitivity,
    t.sync_status,
    t.definition_version,
    t.uc_last_altered
FROM catalog_table_entries t
UNION ALL
SELECT
    'COLUMN'::text,
    c.full_name,
    c.catalog_name,
    c.schema_name,
    c.table_name,
    c.column_name,
    c.column_name,
    NULL::text,
    c.data_type,
    c.ordinal_position,
    c.business_name,
    c.business_definition,
    c.uc_comment,
    td.data_domain,
    td.data_owner,
    c.sensitivity,
    c.sync_status,
    c.definition_version,
    NULL::timestamptz
FROM catalog_column_entries c
LEFT JOIN table_definitions td
       ON td.full_name = c.catalog_name || '.' || c.schema_name || '.' || c.table_name;

-- Unique key: required by REFRESH MATERIALIZED VIEW CONCURRENTLY (readers are not blocked during a refresh).
CREATE UNIQUE INDEX catalog_search_full_name_uidx ON catalog_search (full_name);

-- Search: substring / fuzzy matching on names and definitions.
CREATE INDEX catalog_search_object_name_trgm   ON catalog_search USING gin (object_name gin_trgm_ops);
CREATE INDEX catalog_search_business_name_trgm ON catalog_search USING gin (business_name gin_trgm_ops);
CREATE INDEX catalog_search_definition_trgm    ON catalog_search USING gin (business_definition gin_trgm_ops);

-- Filters and table detail.
CREATE INDEX catalog_search_filters_idx ON catalog_search (object_type, data_domain, schema_name, sensitivity, sync_status);
CREATE INDEX catalog_search_table_idx   ON catalog_search (catalog_name, schema_name, table_name, ordinal_position);
