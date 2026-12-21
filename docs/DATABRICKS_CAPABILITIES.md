# Databricks Free Edition — Capability Report

> **Status: Unverified.** Nothing in this document has been tested against a real workspace yet.
> The application currently uses the **[Simulated]** mock Unity Catalog provider only.
> Checks are run **manually by the developer** in their own personal Databricks Free Edition workspace
> (never an employer workspace). This project never connects to Databricks automatically, and no
> token or host name is ever committed: credentials go only in the git-ignored `.env`.

## Why this report exists

Phase 2 (publishing) and Phase 3 (sync) can target either the mock provider or a real workspace.
Before writing a `databricks` provider we need facts, not assumptions, about what Free Edition allows.
Each check below has a pass criterion; record the actual result, the date and any error message.

## Checklist

| # | Capability | How to check | Pass criterion | Result | Date |
|---|---|---|---|---|---|
| C1 | SQL warehouse available | *SQL Warehouses* page; run `SELECT current_version();` in the SQL editor | A serverless/starter warehouse runs queries | Unverified | |
| C2 | Create a catalog | Run `databricks/sql/01_create_catalog_schemas.sql` | `ecommerce_dev` and 6 schemas exist | Unverified | |
| C3 | Create Delta tables | Run `databricks/sql/02_create_tables.sql` | 16 tables created | Unverified | |
| C4 | Insert sample rows | Run `databricks/sql/03_sample_rows.sql` | 3 rows per table | Unverified | |
| C5 | Structure matches spec | Run `databricks/sql/99_verify.sql` | Counts equal the expected values in the file | Unverified | |
| C6 | `COMMENT ON` permitted | See [C6 query](#c6-comment-on-and-escaping) | Comments visible in `information_schema` | Unverified | |
| C7 | String escaping behaviour | See [C6 query](#c6-comment-on-and-escaping) | `\'` keeps the quote; `''` loses it | Unverified | |
| C8 | Personal access token (PAT) | *Settings → Developer → Access tokens* | A PAT can be created | Unverified | |
| C9 | SQL Statement Execution API reachable from the laptop | See [C9](#c9-api-reachability) | HTTP 200 with a result | Unverified | |
| C10 | `information_schema` exposes `last_altered` and `comment` | `DESCRIBE TABLE ecommerce_dev.information_schema.tables` | Both columns exist | Unverified | |

### Fallback for C2 (catalog creation not allowed)

If `CREATE CATALOG` fails, create the schemas in the workspace's default catalog instead. No code changes
are needed — regenerate the SQL with another catalog name:

```powershell
.\.venv\Scripts\python -m scripts.databricks.generate_sql --catalog workspace --output-dir local_data/sql_workspace
```

`local_data/` is git-ignored, so the committed `databricks/sql/` (for `ecommerce_dev`) stays unchanged.
Set `UC_CATALOG_NAME=workspace` in `.env` for later phases. Note that the synthetic datasets reference
`ecommerce_dev`; a different catalog name would need a mapping in Phase 2.

### C6 COMMENT ON and escaping

Run in the SQL editor **after** C3. It changes one comment on one fictional table, then removes it again.

```sql
-- The exact statement forms the publisher generates (datahub_ai/metadata/comment_sql.py):
COMMENT ON TABLE `ecommerce_dev`.`sales`.`customer_order` IS 'capability check: it\'s ok';
ALTER TABLE `ecommerce_dev`.`sales`.`customer_order` ALTER COLUMN `order_amount` COMMENT 'capability check: PO\\2026';

-- Optional: newer runtimes also accept this form (not used by the publisher)
-- COMMENT ON COLUMN `ecommerce_dev`.`sales`.`customer_order`.`order_amount` IS 'x';

SELECT comment FROM `ecommerce_dev`.`information_schema`.`tables`
WHERE table_schema = 'sales' AND table_name = 'customer_order';
-- expected: capability check: it's ok

SELECT comment FROM `ecommerce_dev`.`information_schema`.`columns`
WHERE table_schema = 'sales' AND table_name = 'customer_order' AND column_name = 'order_amount';
-- expected: capability check: PO\2026

SELECT 'it\'s' AS backslash_escaped, 'it''s' AS doubled_quote;
-- expected (C7): backslash_escaped = it's ; doubled_quote = its  (quote lost)

-- Clean up: restore "no comment"
COMMENT ON TABLE `ecommerce_dev`.`sales`.`customer_order` IS NULL;
ALTER TABLE `ecommerce_dev`.`sales`.`customer_order` ALTER COLUMN `order_amount` COMMENT '';
```

C7 matters for security and correctness: the publisher escapes with backslashes
(`datahub_ai/metadata/identifiers.py`). The expectation that `''` loses the quote comes from the
sqlglot Databricks dialect and Spark SQL's adjacent-literal concatenation; this check confirms it on the real engine.

### C9 API reachability

Only if C8 passes. Put the values in `.env` (never in a committed file or in chat):
`DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `DATABRICKS_WAREHOUSE_ID`. Then, from PowerShell:

```powershell
# Loads .env into the current session only, then calls the read-only statement API once.
Get-Content .env | Where-Object { $_ -match '^(DATABRICKS_\w+)=(.*)$' } | ForEach-Object { Set-Item "env:$($Matches[1])" $Matches[2] }
$body = @{ warehouse_id = $env:DATABRICKS_WAREHOUSE_ID; statement = "SELECT 1 AS ok"; wait_timeout = "30s" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$env:DATABRICKS_HOST/api/2.0/sql/statements" `
  -Headers @{ Authorization = "Bearer $env:DATABRICKS_TOKEN" } -ContentType "application/json" -Body $body |
  Select-Object statement_id, @{ n = "state"; e = { $_.status.state } }
```

Pass: `state` is `SUCCEEDED`. Do not paste the token anywhere else.

## Results log

_No checks run yet._ After running them, record results in the checklist table and summarise here:
what works, what does not, and the decision for the `databricks` provider (ADR to be written).
