-- 012: user behaviour tracking (Phase 6, ADR-031).
--
-- user_activity  One row per tracked event: a search, a table view, a column view or a recommendation click.
--                It is the input of the Phase 7 recommendation job and of the "recently viewed" and "popular
--                datasets" endpoints. Minimal data (NFR9): who (from the session, never from the client), what kind
--                of event, which catalog object or which search keyword, and when. No IP address, user agent,
--                page URL or business records.
--
-- Unlike audit_logs this table is NOT append-only: behaviour data is personal data with a retention period, so
-- `activity purge` (Python CLI, table owner) deletes old events. The API may only read and insert.

CREATE TABLE user_activity (
    activity_id     BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         TEXT        NOT NULL REFERENCES users (user_id),
    action_type     TEXT        NOT NULL CHECK (action_type IN ('SEARCH', 'VIEW_TABLE', 'VIEW_COLUMN',
                                                                'CLICK_RECOMMENDATION')),
    catalog_name    TEXT,
    schema_name     TEXT,
    table_name      TEXT,
    column_name     TEXT,                                    -- VIEW_COLUMN only (ADR-007)
    -- Normalised: trimmed, lower case, single spaces, 1..100 characters.
    search_keyword  TEXT        CHECK (search_keyword IS NULL OR (
                                    char_length(search_keyword) BETWEEN 1 AND 100
                                    AND search_keyword = lower(search_keyword)
                                    AND search_keyword = btrim(search_keyword)
                                    AND search_keyword !~ '\s\s')),
    occurred_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    source          TEXT        NOT NULL DEFAULT 'UI' CHECK (source IN ('UI', 'SAMPLE')),
    external_ref    TEXT        UNIQUE,                      -- sample event id (E000001): idempotent loading
    CHECK ((source = 'SAMPLE') = (external_ref IS NOT NULL)),
    -- Each event type carries exactly the fields it needs.
    CHECK (CASE action_type
        WHEN 'SEARCH' THEN search_keyword IS NOT NULL
             AND catalog_name IS NULL AND schema_name IS NULL AND table_name IS NULL AND column_name IS NULL
        WHEN 'VIEW_COLUMN' THEN search_keyword IS NULL
             AND catalog_name IS NOT NULL AND schema_name IS NOT NULL AND table_name IS NOT NULL
             AND column_name IS NOT NULL
        ELSE search_keyword IS NULL                          -- VIEW_TABLE, CLICK_RECOMMENDATION
             AND catalog_name IS NOT NULL AND schema_name IS NOT NULL AND table_name IS NOT NULL
             AND column_name IS NULL
    END)
);

-- "Recently viewed" (one user's newest events) and the 30-second duplicate check.
CREATE INDEX user_activity_user_idx ON user_activity (user_id, occurred_at DESC);
-- "Popular datasets": all users' events of one type in a time window.
CREATE INDEX user_activity_type_time_idx ON user_activity (action_type, occurred_at);

-- The API records events and reads them back; it cannot change or delete them.
GRANT SELECT, INSERT ON user_activity TO datahub_workflow;
