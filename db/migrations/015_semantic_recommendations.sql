-- 015: semantic recommendations (Phase 8b, ADR-034).
--
-- A table can be recommended because its content (the embedding of its metadata chunk) is similar to tables the user
-- used: strategy SEMANTIC, reason SIMILAR_CONTENT + the source table.
-- The constraint names are the ones PostgreSQL generated for migration 013.

ALTER TABLE recommendation_results
    DROP CONSTRAINT recommendation_results_strategy_check,
    ADD CONSTRAINT recommendation_results_strategy_check
        CHECK (strategy IN ('ITEM_CF', 'SEMANTIC', 'RULE', 'POPULAR')),
    DROP CONSTRAINT recommendation_results_reason_code_check,
    ADD CONSTRAINT recommendation_results_reason_code_check
        CHECK (reason_code IN ('SIMILAR_TO_VIEWED', 'SIMILAR_CONTENT', 'POPULAR_IN_DEPARTMENT', 'POPULAR_IN_DOMAIN',
                               'POPULAR_OVERALL')),
    DROP CONSTRAINT recommendation_results_check,
    ADD CONSTRAINT recommendation_results_reason_table_check
        CHECK ((reason_code IN ('SIMILAR_TO_VIEWED', 'SIMILAR_CONTENT')) = (reason_table IS NOT NULL));
