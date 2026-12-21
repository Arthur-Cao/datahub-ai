-- 99 Verify the created structure (read-only)
-- GENERATED FILE - do not edit. Source: scripts/synthetic_data/catalog_spec.py
-- Regenerate: python -m scripts.databricks.generate_sql --output-dir databricks/sql
-- All names and data are fictional.
-- Compare each result with the expected value in the comment above the query.

-- Expected: 6 rows: customer=3, finance=3, inventory=2, logistics=3, product=2, sales=3
SELECT table_schema, COUNT(*) AS table_count
FROM `ecommerce_dev`.`information_schema`.`tables`
WHERE table_schema <> 'information_schema'
GROUP BY table_schema
ORDER BY table_schema;

-- Expected: column_count = 233
SELECT COUNT(*) AS column_count
FROM `ecommerce_dev`.`information_schema`.`columns`
WHERE table_schema <> 'information_schema';

-- Expected: 0 rows before the first governed publish (tables are created without comments)
SELECT table_schema, table_name, comment
FROM `ecommerce_dev`.`information_schema`.`tables`
WHERE table_schema <> 'information_schema' AND comment IS NOT NULL;
