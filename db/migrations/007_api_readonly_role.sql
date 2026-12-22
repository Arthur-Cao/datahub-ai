-- 007: least-privilege access for the Node.js API (ADR-023).
-- `datahub_readonly` is a NOLOGIN group role that can only read the serving objects the API needs. The API's own
-- LOGIN role (POSTGRES_API_USER, password from .env) is created by `python -m datahub_ai db create-api-role` and
-- made a member of this group -- passwords never appear in migrations.
-- Views run with their owner's privileges, so the API needs no access to the underlying base tables.
-- Roles are cluster-wide; the DO block makes this migration safe in every database of the cluster.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'datahub_readonly') THEN
        CREATE ROLE datahub_readonly NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO datahub_readonly;
GRANT SELECT ON catalog_search, catalog_table_entries, catalog_column_entries, metadata_sync_runs
    TO datahub_readonly;
