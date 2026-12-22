# Interview Preparation

Answers describe what is **actually implemented**; planned features are labelled as such.

## Project introduction (30 seconds)

DataHub AI is a personal portfolio project: a metadata management and data governance platform inspired by
Microsoft Purview. Business definitions are mastered in DataHub and published to Databricks Unity Catalog as
comments; Unity Catalog stays authoritative for the table structure, which is synced into PostgreSQL and reconciled
against the governed definitions to detect drift. A read-only Node.js API and a React UI serve catalog search.
It will add an approval workflow, personalised dataset recommendations and a RAG-based metadata assistant. All data
is synthetic. *(Status: Phases 0–3 complete; Phase 4 in review — read-only search API (p95 54 ms at 50,000 objects)
and catalog UI. Unity Catalog is still simulated by a local file-based provider; no real Databricks integration yet.)*

## Phase 0 questions

**Q1. Why generate synthetic data from a single specification module?**
Six datasets — the data dictionary, users, activity, approval requests, validation cases and RAG questions — all
reference the same 16 tables and 233 columns. Generating them from one `catalog_spec.py` guarantees referential
integrity by construction, the same way a metadata-driven pipeline uses one config to drive many jobs. Tests verify
every reference resolves against the spec.

**Q2. How did you make the synthetic data reproducible?**
A fixed seed alone is not enough. I used independent NumPy random streams per generator, a fixed reference time
instead of the system clock, pinned library versions, LF line endings, and rewrote the Excel zip archives with
fixed timestamps. A pytest test generates the data twice and compares SHA-256 hashes; another fails if the committed
data is stale.

**Q3. How did you make user behaviour realistic enough for collaborative filtering?**
Events are generated from a behavioural model: department-to-domain affinities, global table popularity, per-user
preferences drawn from a Dirichlet distribution around the department profile, and session patterns
(search → view table → view columns). Tests verify that Finance users' share of finance-table events is more than
twice the overall share and that users in the same department overlap more than users in different departments.

**Q4. How will you test the metadata validator before it exists?**
I created the test cases first: 13 Excel files (4 valid, 9 invalid) plus `expected_results.json` that specifies,
for every file, the exact error code, sheet, Excel row and field — or the expected change type for valid rows. The
Phase 2 validator must reproduce this file. It covers non-existent objects, duplicates (including case/whitespace
variants), missing definitions, invalid types, empty values, single quotes, SQL-like text and Unicode.

**Q5. How do you plan to evaluate the RAG assistant?**
A 60-question dataset with six categories — exact keyword, semantic, cross-domain, ambiguous, no-answer and
restricted — each with expected tables/columns, reference definitions, the asking role and the expected behaviour
(answer, ask for clarification, say no answer, or refuse restricted metadata). This allows measuring retrieval
recall, citation accuracy, hallucination on unanswerable questions and permission leakage. *(Evaluation itself is planned for Phase 8.)*

## Phase 1 questions

**Q6. Why put Unity Catalog access behind an interface?**
Publishing and sync depend on `MetadataProvider` (list objects, get a table with columns, set table/column
comments), not on Databricks. The only implementation today is a file-based mock — clearly labelled *simulated* —
so the whole pipeline is testable offline and free. A real provider can be added later without changing callers.
It is the same idea as reading through `spark.read.format(...)` instead of hard-coding a storage location.

**Q7. How do you prevent SQL injection when publishing business definitions to Unity Catalog?**
Two layers. Object names are validated against an allow-list regex and back-quoted; anything else is rejected, not
cleaned. Definition text is escaped into a single string literal with Databricks rules (backslash-escape `\` and `'`).
Tests feed injection attempts such as `'; DROP TABLE ...; --` and assert that the statement parses as exactly one
literal. The provider never executes user-supplied SQL.

**Q8. Tell me about a bug you caught before it reached production.**
The original spec said to escape quotes by doubling them, the PostgreSQL rule. When I tested the escaping with a
Databricks SQL parser, `'it''s'` came back as two concatenated literals — the quote would have been silently dropped
from every published definition containing an apostrophe. I switched to backslash escaping, added a test that
documents the pitfall, recorded it as an ADR, and added a manual check to confirm it on the real engine.

**Q9. How did you test DDL without a Databricks workspace?**
The SQL is generated from the catalog spec. Tests regenerate it and compare bytes with the committed files
(freshness), then parse it with sqlglot's Databricks dialect to check every column name, type and NOT NULL flag
against the spec, and that every foreign key in the sample rows resolves. I am explicit that parsing is not
execution: the capability report lists the checks that must be run in a real workspace.

**Q10. How does the mock provider stay consistent if the process crashes mid-write?**
It writes the whole snapshot to a temporary file and swaps it in with `os.replace`, which is atomic, so readers see
the old or the new version, never a partial file. A test simulates a failing rename and checks that the original
file is unchanged and the temporary file is cleaned up. It also updates `last_altered` on every change, which the
Phase 3 incremental sync will use for change detection.

## Phase 2 questions

**Q11. How does the data dictionary validator work, and how do you know it is correct?**
It reads the Excel file with openpyxl (not pandas, to keep raw values and Excel row numbers), then checks each row
in a fixed order: required fields, identifier format, allowed values and data types, duplicates, existence in Unity
Catalog through the provider, and declared versus actual type. Correctness is defined by 13 test files and an
expected-results manifest written before the code; the validator reproduces every expected error (sheet, row,
field, code) and every change type exactly.

**Q12. What happens if the publisher fails halfway through?**
Each object is published independently and gets its own status, because Unity Catalog has no multi-object
transaction. The publisher is idempotent — it re-reads the current comment and skips objects that already have the
new text — so the fix is to simply re-run it. A test simulates an outage on one object, then re-runs: the missing
object is published and the rest are skipped.

**Q13. How do you avoid overwriting someone else's change?**
Optimistic concurrency. The change preview stores the comment it saw; immediately before writing, the publisher
compares it with the current comment. If someone changed it in between, the item is marked CONFLICT and left
untouched, and the user must re-validate. No locks are needed for this.

**Q14. How do you handle transient failures such as a Databricks warehouse starting up?**
Only errors classified as transient are retried, up to three attempts with exponential backoff. Permanent errors,
such as a missing column or a permission error, fail immediately. The sleep function is injected, so the tests verify
the exact delays (0.5 s, 1 s) without waiting.

**Q15. How will the Node.js backend use the Python validator?**
Through a CLI contract: `python -m datahub_ai validate|publish --json`, with documented exit codes. A real bug was
found here before integration: on Windows, Python writes to a pipe in the system code page, so non-ASCII definitions
could crash it. The CLI now forces UTF-8 output, and a test runs it with a forced cp1252 encoding.

## Phase 3 questions

**Q16. Where is the source of truth for metadata — Unity Catalog or your application?**
It depends on the kind of metadata. Business definitions (name, definition, domain, owner, sensitivity) are mastered
in DataHub, because they must go through governance; Unity Catalog comments are only a publish target. Unity Catalog
is authoritative for structure — which tables and columns exist and their types — because DataHub does not create
tables. I changed the design to this at the start of Phase 3: if UC were the master, a direct edit in Databricks would
silently become the "approved" definition. It works like Terraform: desired state, apply, drift detection.

**Q17. How does the incremental sync work, and why do you need both a watermark and a hash?**
The watermark is the latest `last_altered` from the last successful run; only tables altered after it (minus a
five-minute overlap for clock skew) are compared. The SHA-256 content hash decides whether a row is actually written.
The watermark makes it cheap; the hash makes it idempotent — re-checking a table in the overlap window writes nothing.
`last_altered` is not part of the hash, because it signals a change rather than being content.

**Q18. How do you protect the catalog from a bad sync, e.g. the source returning nothing?**
Three layers. Deletes are soft (`is_deleted`), so an object that reappears is restored with its history. A guard
aborts the run if it would soft-delete more than 20 % of the active tables, and always if the provider returns zero
tables; an explicit flag allows a genuine large cleanup. And the whole run is one transaction, so an aborted or failed
run leaves PostgreSQL unchanged, while the run log — written outside that transaction — still records what happened.

**Q19. What happens if two sync jobs start at the same time?**
The sync takes a PostgreSQL transaction-level advisory lock with `pg_try_advisory_xact_lock`. The second run does
not wait; it is recorded as ABORTED with "another sync run is in progress". The lock is released automatically at
commit or rollback, so a crashed process cannot leave it stuck. Migrations use the same mechanism, but they wait.

**Q20. How do you manage database schema changes?**
Plain SQL migration files numbered `001`, `002`, … applied by an 80-line runner that records each version and a
checksum. All pending migrations run in one transaction — PostgreSQL DDL is transactional — so a broken migration
leaves nothing behind; a test proves that. Editing a migration that was already applied is detected by the checksum
and rejected: the rule is to add a new migration. Tests run against a separate test database, never the app database.

## Phase 4 questions

**Q21. How did you meet the search latency requirement, and how do you know?**
I did not trust the 249-object demo data: I built a separate benchmark database with 50,000 synthetic objects and a
script that measures end-to-end HTTP latency of the real API. The first version failed — p95 823 ms. `EXPLAIN ANALYZE`
showed three causes: a `count(*) OVER ()` spilling to disk, a 15 MB disk sort for deep pages and a doubled `ILIKE`
recheck. I fixed each in a new migration and in the query: a capped count in parallel, a B-tree on the sort order,
pre-lowered columns with `LIKE`. Result: p95 54 ms, and 536 ms with index scans disabled, which shows the indexes matter.

**Q22. Why a materialized view with trigram indexes rather than Elasticsearch?**
At this scale PostgreSQL is enough and avoids a second system to run and keep in sync. The view is a denormalised
serving table refreshed by the same jobs that change the data, inside their transactions. Trigram indexes support
substring matching, which identifier searches need (`cust` → `customer_info`); full-text search would not.

**Q23. How do you stop restricted metadata from leaking through search?**
The rule is applied in the SQL, before ranking, counting and pagination: for a business user, restricted column
definitions are returned as NULL and are not even searchable — the search uses a column that excludes them. Otherwise
someone could discover the content by searching for a word and seeing a hit. The viewer is decided on the server; a test
sends a fake role header and proves it is ignored.

**Q24. What does least privilege look like in your API?**
The API connects as a login role that belongs to a read-only group with `SELECT` on four views and nothing else; it
cannot read base tables, write, or refresh the view. The role is created from `.env` by a CLI command, so no password
lives in a migration. Tests from both Python and Node assert that writes fail with "permission denied".

**Q25. How is the frontend structured, and how did you test it?**
React with React Router and TanStack Query. The URL holds the search state, so results are shareable and the back button
works; queries are cached by their parameters and the previous page stays visible while the next loads. The dev server
proxies `/api`, so there is no CORS. Tests render whole pages with a mocked API and interact like a user (type, select,
click), checking the URL, the request parameters and what is shown — including restricted notes and error states.

## Design decisions to be able to explain
See [DECISIONS.md](DECISIONS.md): single spec (ADR-001), determinism (ADR-002), one API + batch jobs (ADR-003),
PostgreSQL in Docker (ADR-004), provider abstraction (ADR-005), mock LLM (ADR-006), Databricks escaping (ADR-011),
mock UC snapshot (ADR-012), sqlglot syntax checks (ADR-013), openpyxl reader (ADR-014), publisher semantics
(ADR-015), column comment syntax (ADR-016), CLI as integration boundary with UTF-8 output (ADR-017), definitions
mastered in DataHub (ADR-018), SQL migrations (ADR-019), sync design (ADR-020), local PostgreSQL setup (ADR-021),
search serving view (ADR-022), read-only API role (ADR-023), permission filtering in SQL (ADR-024), measured search
performance (ADR-025).

## Engineering challenges and lessons learned
- *Hidden non-determinism:* `.xlsx` files contain timestamps — reproducibility must be tested by hash, not assumed.
- *Tests catch real bugs early:* a timestamp test found sessions spilling past the reference time on the last day.
- *SQL dialects differ:* `''` escaping is correct in PostgreSQL but silently drops the quote in Databricks (ADR-011).
- *Encodings at process boundaries:* a cp1252 pipe would crash on `中文`; found by testing before the integration existed.
- *Measure before optimising:* the first database test run took 4.5 minutes. Timing one connection showed `localhost`
  cost 2.1 s on Windows (IPv6 `::1` tried first, but the container listens on IPv4 only) versus 0.05 s for
  `127.0.0.1`; one config change brought the suite down to under a minute.
- *Small test data hides performance problems:* search passed easily on 249 objects and failed at 50,000; a benchmark
  database plus `EXPLAIN ANALYZE` turned a vague "it's slow" into three concrete fixes.
