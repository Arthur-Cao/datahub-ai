-- 013: dataset recommendations (Phase 7, ADR-032).
--
-- recommendation_runs     One row per batch run: GENERATE (new recommendations for every active user) or EVALUATE
--                         (offline time-split evaluation; metrics only). Written by the Python job in one transaction.
-- recommendation_results  The top-K tables per user from the latest GENERATE run (older results are replaced in the
--                         same transaction, so the API never sees a half-written set). The reason is structured
--                         (a code plus a table name or a domain), never free text, so it cannot carry definitions.
--
-- The API reads only the signed-in user's rows (enforced in its query); it cannot write either table.

CREATE TABLE recommendation_runs (
    run_id      BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind        TEXT        NOT NULL CHECK (kind IN ('GENERATE', 'EVALUATE')),
    as_of       TIMESTAMPTZ NOT NULL,                     -- behaviour up to this time was used
    params      JSONB       NOT NULL DEFAULT '{}'::jsonb,
    metrics     JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE recommendation_results (
    run_id        BIGINT           NOT NULL REFERENCES recommendation_runs (run_id),
    user_id       TEXT             NOT NULL REFERENCES users (user_id),
    rank          SMALLINT         NOT NULL CHECK (rank BETWEEN 1 AND 20),
    catalog_name  TEXT             NOT NULL,
    schema_name   TEXT             NOT NULL,
    table_name    TEXT             NOT NULL,
    score         DOUBLE PRECISION NOT NULL CHECK (score >= 0),
    strategy      TEXT             NOT NULL CHECK (strategy IN ('ITEM_CF', 'RULE', 'POPULAR')),
    reason_code   TEXT             NOT NULL CHECK (reason_code IN ('SIMILAR_TO_VIEWED', 'POPULAR_IN_DEPARTMENT',
                                                                   'POPULAR_IN_DOMAIN', 'POPULAR_OVERALL')),
    reason_table  TEXT,                                    -- SIMILAR_TO_VIEWED: the viewed table (full name)
    reason_domain TEXT,                                    -- POPULAR_IN_DOMAIN: the domain
    PRIMARY KEY (run_id, user_id, rank),
    UNIQUE (run_id, user_id, catalog_name, schema_name, table_name),
    CHECK ((reason_code = 'SIMILAR_TO_VIEWED') = (reason_table IS NOT NULL)),
    CHECK ((reason_code = 'POPULAR_IN_DOMAIN') = (reason_domain IS NOT NULL))
);
CREATE INDEX recommendation_results_user_idx ON recommendation_results (user_id, run_id, rank);

GRANT SELECT ON recommendation_runs, recommendation_results TO datahub_workflow;
