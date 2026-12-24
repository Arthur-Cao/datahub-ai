# Architecture Decision Records

Format: context → decision → alternatives → consequences. Status: Accepted / Proposed / Superseded.

## ADR-001 Single catalog specification drives all synthetic data — Accepted (Phase 0)
- **Context:** six datasets plus (later) Databricks DDL must reference the same tables and columns.
- **Decision:** define the catalog once in `scripts/synthetic_data/catalog_spec.py`; generate everything from it.
- **Alternatives:** hand-written Excel/CSV files (drift and typos); YAML spec (extra dependency, no type checking).
- **Consequences:** referential integrity by construction; changing a definition requires regenerating data
  (enforced by a freshness test).

## ADR-002 Deterministic generation — Accepted (Phase 0)
- **Decision:** fixed seed (42) with independent NumPy streams per generator, fixed `REFERENCE_TIME`, pinned
  library versions, LF line endings, deterministic `.xlsx` zip rewriting.
- **Alternatives:** seed only (insufficient: clock timestamps inside `.xlsx` and `datetime.now()` break reproducibility).
- **Consequences:** byte-identical outputs, testable by hash; evaluation results are comparable over time.

## ADR-003 One Node.js API + Python batch jobs, no microservices — Accepted (Phase 0)
- **Decision:** a single Express/TypeScript API serves all online requests; Python runs batch jobs
  (validation, publishing, sync, recommendations, embeddings) and writes results to PostgreSQL.
- **Alternatives:** Python FastAPI backend only (stack requirement is Node.js); separate microservices per module
  (unnecessary operational complexity for a single-developer project).
- **Consequences:** simple deployment; Python ↔ Node integration happens through the database or CLI invocation.
  The online RAG query path needs a query embedding — options (Node-side model vs. small Python endpoint)
  will be decided in Phase 8.

## ADR-004 PostgreSQL + pgvector in Docker — Accepted (Phase 0)
- **Context:** PostgreSQL is not installed; pgvector on native Windows requires compiling with Visual Studio.
- **Decision:** run the official `pgvector/pgvector` image with Docker Compose from Phase 3.
- **Alternatives:** native PostgreSQL installer + manual pgvector build; managed cloud PostgreSQL (cost).
- **Consequences:** Docker Desktop must be running for database work. This is infrastructure only; the
  application itself is containerised in Phase 9, after it works locally (done in Phase 9a, ADR-035).

## ADR-005 MetadataProvider abstraction with a mock provider first — Accepted (Phase 0, implemented in Phase 1)
- **Decision:** publishing and sync depend on an interface; a file-based mock simulates Unity Catalog until
  Databricks Free Edition capabilities are verified.
- **Consequences:** the application is fully testable offline; the mock is always labelled **Simulated**.

## ADR-006 Mock LLM and local embeddings during development — Accepted (Phase 0)
- **Context:** laptop CPU (i7-7600U, 2 cores) makes local LLM inference slow; paid APIs need approval.
- **Decision:** configurable providers; default `mock` LLM; local small embedding model (e.g. all-MiniLM-L6-v2) or mock.
- **Consequences:** zero cost during development; real LLM quality evaluated later with an approved provider.

## ADR-007 Add `column_name` to user activity — Accepted (Phase 0)
- **Context:** the requested activity schema has no column field, so `VIEW_COLUMN` events could not say which column.
- **Decision:** add nullable `column_name` (set only for `VIEW_COLUMN`).
- **Consequences:** column-level popularity and recommendations become possible; minor deviation from the brief.

## ADR-008 Table sensitivity derived from columns — Accepted (Phase 0)
- **Decision:** table classification = highest column classification.
- **Alternatives:** independent table-level classification (risk of a RESTRICTED column inside an INTERNAL table).
- **Consequences:** consistent classifications; tables with any PII column are `RESTRICTED`, which is why the
  permission model filters at column level (ADR-009).

## ADR-009 Column-level permission filtering for RESTRICTED metadata — Accepted (proposed Phase 0, confirmed Phase 5a)
- **Decision:** all users see table metadata; RESTRICTED column metadata only for Data Engineers, Data Governance
  Officers, Administrators or explicit grants. The synthetic activity and RAG evaluation data follow this assumption.
- **Phase 5a:** confirmed by the developer as part of the permission matrix (ADR-028). Explicit per-user grants
  (`metadata_access_permissions`) remain planned; roles are the only mechanism so far.

## ADR-010 Python 3.14 project venv — Accepted with risk (Phase 0, updated Phase 1)
- **Decision:** use the installed Python 3.14 in a project venv; verify PySpark and ML libraries in Phase 2/8 and
  fall back to Python 3.12 if needed (requires developer approval to install).
- **Phase 1 update:** PySpark verification moved from Phase 1 to Phase 2. Phase 1 (SQL generation, mock provider)
  is pure Python and does not need Spark, so installing a ~300 MB dependency now would add risk without benefit.
- **Phase 2 update:** the publisher does not need Spark either: it calls `MetadataProvider`, and a real Databricks
  provider would use the SQL Statement Execution API over HTTP. PySpark is verified only in the phase that first
  needs it (if any); the "PySpark where available" note for publishing is dropped.

## ADR-011 Backslash escaping for Databricks string literals — Accepted (Phase 1)
- **Context:** the Phase 0 validation-case description said quotes are escaped by doubling (`'` → `''`), the
  standard-SQL/PostgreSQL rule. Parsing with the sqlglot Databricks dialect showed `'it''s'` is read as two adjacent
  literals and concatenated to `its`: the quote is silently lost (Spark SQL concatenates adjacent string literals).
- **Decision:** `escape_string_literal` escapes `\` → `\\`, `'` → `\'`, and newline/CR/tab as `\n`/`\r`/`\t`.
  Identifiers are never escaped: they are validated against `^[a-z_][a-z0-9_]*$` and back-quoted.
  The Phase 0 validation-case description was corrected and `sample_data/` regenerated.
- **Alternatives:** `''` doubling (wrong on Databricks); parameter markers in the Statement Execution API (DDL such as
  `COMMENT ON` does not accept parameters for the comment text, so escaping is still needed — to confirm in Phase 2).
- **Consequences:** tests prove every tricky input parses as exactly one literal; the behaviour on the real engine is
  check C7 in [DATABRICKS_CAPABILITIES.md](DATABRICKS_CAPABILITIES.md). PostgreSQL (Phase 3) uses parameterised
  queries instead, so this rule applies to Databricks SQL only.

## ADR-012 Mock Unity Catalog as a JSON snapshot seeded with baseline comments — Accepted (Phase 1)
- **Decision:** the mock provider stores one JSON file in git-ignored `local_data/mock_uc/`, re-read on every call and
  written atomically (temp file + `os.replace`). By default it is seeded with the spec definitions as comments — the
  baseline that `expected_results.json` assumes; `--empty` seeds a no-comment state like a freshly created workspace.
  The real Databricks scripts create tables **without** comments; the first governed publish fills them.
- **Alternatives:** SQLite (more realistic queries, but more code and a schema to maintain); in-memory only (state
  would not survive between the publisher and sync processes).
- **Consequences:** simple and inspectable; not safe for concurrent writers (acceptable for a single-user dev
  simulation). Mock and real workspace start from different comment states; this is documented, not hidden.

## ADR-013 sqlglot for offline SQL syntax checks — Accepted (Phase 1)
- **Decision:** add `sqlglot` (pure Python, MIT, no dependencies) as a pinned dev dependency to parse generated SQL
  with its Databricks dialect in tests.
- **Consequences:** tests check structure (columns, types, NOT NULL, foreign keys in sample rows), not only strings.
  sqlglot is not Databricks: it cannot parse `CREATE CATALOG` (kept as a generic command) and parsing success does not
  prove execution success — that is the capability report's job.

## ADR-014 Read the Excel dictionary with openpyxl, not pandas — Accepted (Phase 2)
- **Context:** every validation error must name the Excel row; values such as `NO`, blanks and numbers must reach
  the validator exactly as typed.
- **Decision:** `openpyxl` in read-only mode; every cell becomes text or `None` without type guessing; blank rows are
  skipped while row numbers are preserved. Limits: 5 MB per file, 10,000 rows per sheet; unreadable files produce one
  `INVALID_FILE` error (a 15th code, file-level, not part of the Phase 0 cases).
- **Alternatives:** `pandas.read_excel` (type inference, NaN handling and row-number arithmetic add hidden rules).
- **Consequences:** no new dependency; the validator reproduces `expected_results.json` exactly (13/13 cases).

## ADR-015 Publisher semantics: idempotent, conflict-aware, per-object — Accepted (Phase 2)
- **Decision:** for each MODIFIED change the publisher re-reads the current comment: equal to the new text →
  `SKIPPED_UNCHANGED`; different from the comment seen at preview time → `CONFLICT` (never overwrite); otherwise write
  → `PUBLISHED`. `TransientProviderError` is retried with exponential backoff (3 attempts); other errors fail the
  item at once. Items are independent because Unity Catalog has no multi-object transaction; a re-run completes
  what is left. Each run appends one JSON line (objects and outcomes, no comment text) to `local_data/logs/`.
- **Alternatives:** blind overwrite (loses concurrent edits); all-or-nothing (impossible without UC transactions).
- **Consequences:** safe re-runs and concurrent-edit protection (optimistic concurrency). Until Phase 5,
  `publish --apply` is a development shortcut on the mock provider that stands in for an approved request.
- **Update (Phase 5c):** `publish --apply` is retired; `publish <file>` is a preview only. Approved governed
  definitions are published by the job queue (ADR-030), which keeps the idempotent re-check and the retry but
  overwrites a differing UC comment (DataHub is the master, ADR-018) instead of reporting a conflict.

## ADR-016 Column comments via `ALTER TABLE … ALTER COLUMN … COMMENT` — Accepted (Phase 2)
- **Decision:** table comments use `COMMENT ON TABLE … IS …`; column comments use
  `ALTER TABLE … ALTER COLUMN … COMMENT …`, the long-standing Databricks form. `COMMENT ON COLUMN` is newer and
  runtime-dependent, so it is only an optional capability check (C6).
- **Consequences:** both forms parse with sqlglot; real execution is confirmed by capability check C6.

## ADR-017 The Python CLI is the integration boundary and always writes UTF-8 — Accepted (Phase 2)
- **Decision:** `python -m datahub_ai validate|publish` with `--json` output and exit codes (0 ok, 1 validation or
  publish problems, 2 configuration). stdout/stderr are forced to UTF-8.
- **Context:** the Node API (Phase 4) will call the CLI through a pipe (ADR-003). On Windows, Python 3.14 writes
  to a pipe in the locale code page; with cp1252, definitions containing `≥` or `中文` raise `UnicodeEncodeError`
  (reproduced with `PYTHONIOENCODING=cp1252`).
- **Consequences:** callers always decode UTF-8; a test forces cp1252 and checks the output.

## ADR-018 Governed definitions are mastered in DataHub; UC comments are a publish target — Accepted (Phase 3)
- **Context:** the original architecture called Unity Catalog the authoritative source of published metadata and
  planned to copy UC comments into PostgreSQL. The developer's decision: the source of truth for business metadata is
  what users enter (dictionary upload or UI, approved from Phase 5); UC comments are populated *from* it. The template
  already carries every business attribute (`business_name`, `business_definition`, `data_domain`, `data_owner`,
  `sensitivity_classification`), so nothing needs to be stored as UC tags.
- **Decision:** two layers in PostgreSQL, joined by full name:
  `table_definitions`/`column_definitions` (desired state, written only by DataHub) and `uc_*` (actual state: UC
  structure plus current comments, written only by the sync). UC remains authoritative for *which objects exist* and
  their technical properties. Reconciliation views classify each object as `IN_SYNC`, `NOT_PUBLISHED`, `DRIFTED`,
  `UNDOCUMENTED` or `ORPHANED`. The sync never copies UC comments into definitions and never writes to UC.
- **Alternatives:** UC as master (a direct edit in Databricks would silently become the "approved" definition, bypassing
  governance); UC tags for business attributes (extra capability risk on Free Edition, still UC as master).
- **Consequences:** like Terraform (configuration → apply → drift detection). Known limitation: Phase 3 cannot tell
  whether a difference comes from a UC edit or from a newer, not yet published definition — both show as `DRIFTED`.
  Phase 5 publish jobs record what was published and split the two. `definitions import` is a bootstrap path without
  approval until Phase 5.
- **Update (Phase 5c):** a definition with a pending publish job shows `PENDING_PUBLISH`, so `DRIFTED` now means a
  difference with nothing queued (in practice a direct edit in UC, or a bootstrap import not yet queued).

## ADR-019 Plain SQL migrations with a small Python runner — Accepted (Phase 3)
- **Decision:** `db/migrations/NNN_name.sql`, applied in order by `datahub_ai/db/migrate.py`, recorded in
  `schema_migrations` with a SHA-256 checksum (line endings normalised). All pending migrations run in one transaction
  (PostgreSQL DDL is transactional) under an advisory lock. An edited or missing applied migration is an error.
- **Alternatives:** Alembic (adds SQLAlchemy and an ORM-centred workflow for a schema the Node API also reads);
  node-pg-migrate (no Node service yet); hand-run `psql` scripts (no record of what ran).
- **Consequences:** the schema is plain SQL that both Python jobs and the Node API (Phase 4) use; about 80 lines of
  runner code, fully tested (from scratch, no-op re-run, tamper detection, rollback of a failing migration).

## ADR-020 Sync design: watermark + content hash, soft delete, mass-deletion guard, one transaction — Accepted (Phase 3)
- **Decision:**
  - *Change detection:* SHA-256 of the canonical JSON of the synced fields per table and per column. `last_altered` is
    excluded from the hash: it is a change *signal*, not content.
  - *Incremental:* compare only tables with `last_altered > watermark − 5 min`, or not active in PostgreSQL; the
    watermark is the max `last_altered` of the last `SUCCEEDED` run. The overlap tolerates clock skew; the hash keeps
    re-checked tables from being re-written. Deletions are still detected because the table list is always complete.
  - *Deletes:* soft delete (`is_deleted`, `deleted_at`) and restore on reappearance; a dropped column is soft-deleted.
  - *Guard:* abort if the run would soft-delete more than 20 % of active tables (`--allow-mass-delete` overrides), and
    always abort if the provider returns no tables.
  - *Atomicity and concurrency:* all metadata writes of a run in one transaction with `pg_try_advisory_xact_lock`; the
    run log is written outside it (`RUNNING` first, final status last), so failures are recorded and change nothing.
- **Alternatives:** truncate-and-reload (no history, readers see an empty catalog mid-load); hard delete (loses
  `first_seen_at`, breaks references from activity and definitions); `last_altered` only, without hashes (re-writes
  on every overlap and cannot detect a no-op change).
- **Consequences:** idempotent, restartable runs. With the mock, `list_tables` returns columns anyway; a Databricks
  provider should query `information_schema.tables` for names + `last_altered` first and fetch columns only for
  candidates. Not yet guarded: mass deletion of *columns* within surviving tables.

## ADR-021 Local PostgreSQL setup: pinned image, loopback only, separate test database — Accepted (Phase 3)
- **Decision:** `pgvector/pgvector:1.0.0-pg17` (PostgreSQL 17.12, pgvector 1.0.0) via Docker Compose; port published on
  `127.0.0.1` only; named volume; healthcheck; credentials from the git-ignored `.env` (random local password).
  Clients use `POSTGRES_HOST=127.0.0.1`: on Windows `localhost` tries IPv6 `::1` first, measured at 2.1 s per
  connection vs 0.05 s. Tests use `POSTGRES_TEST_DB` (default `datahub_test`), refuse to run if it equals
  `POSTGRES_DB`, reset the `public` schema before each test, and skip when the database is unreachable.
- **Driver:** `psycopg[binary]` 3.3 (bundled libpq, Python 3.14 wheel); every value is a bound parameter; the only
  composed SQL is `CREATE DATABASE` in the test fixture, built with `psycopg.sql.Identifier`.
- **Consequences:** reproducible, private local database. Known limitation: the application connects as the database
  owner (superuser in the official image); separate least-privilege roles (migrator vs. read-only API) are planned
  for Phase 4/9. *Phase 4 update:* the API now uses a read-only role (ADR-023); the Python jobs still use the owner.

## ADR-022 Search through a materialized serving view with trigram indexes — Accepted (Phase 4)
- **Decision:** `catalog_search` is a materialized view with one denormalised row per table and column (definition,
  domain, owner, sensitivity, reconciliation status; columns inherit domain/owner from their table). Search uses
  `pg_trgm` GIN indexes for substring matching on names and definitions. The Python writers refresh it with
  `REFRESH MATERIALIZED VIEW CONCURRENTLY` inside their own transaction (sync, definitions import), so readers are
  never blocked and the view changes exactly when the data is committed.
- **Alternatives:** query the reconciliation views directly (`FULL OUTER JOIN`, indexes mostly unusable); full-text
  search (`tsvector`) — word-based, it does not match identifier fragments such as `cust` in `customer_info`; an external
  search engine (Elasticsearch/OpenSearch) — unnecessary infrastructure at this scale.
- **Consequences:** like a Gold serving table: precomputed for the read path. The view is only as fresh as the last
  sync/import (by design: both are the only writers). Ranking is simple and explainable: exact name, name prefix,
  name/business name contains, definition only.

## ADR-023 The API connects with a read-only database role — Accepted (Phase 4)
- **Decision:** migration 007 creates the NOLOGIN group `datahub_readonly` with `SELECT` on `catalog_search`, the two
  reconciliation views and `metadata_sync_runs` only. `python -m datahub_ai db create-api-role` creates/updates the
  LOGIN role `POSTGRES_API_USER` (password from `.env`, validated name, `NOSUPERUSER NOCREATEDB NOCREATEROLE`) as a
  member. Passwords never appear in migrations. Views run with their owner's rights, so base tables stay inaccessible.
- **Consequences:** even a bug or injection in the API cannot modify metadata or read base tables — tested from both
  Python and Node (`permission denied`). Phase 5 adds narrowly scoped write grants for the workflow tables.
- **Phase 5a update:** migration 009 adds a second NOLOGIN group, `datahub_workflow`, and `create-api-role` makes the
  API login a member of both. Its grants are column-level where possible: read the login columns of `users` (not
  `email`), update only `failed_login_count`, `locked_until`, `last_login_at`; insert/read `user_sessions` and update
  only `revoked_at`; insert-only on `audit_logs`. No DELETE anywhere. Users are created only by the Python CLI.

## ADR-024 Permission filtering inside the SQL, with a server-side viewer — Accepted (Phase 4)
- **Decision:** every catalog query takes a `Viewer { role, canSeeRestricted }`. Until authentication exists (Phase 5)
  the API resolves every request to an anonymous `BUSINESS_USER` on the server; nothing the client sends can change it.
  For such a viewer RESTRICTED column definitions and UC comments are returned as `NULL` with
  `definitionRestricted: true`, and are **not searchable** (they cannot leak through matches, ranking or counts).
  Names, types and sensitivity stay visible (ADR-009).
- **Consequences:** Phase 5 only replaces the viewer resolver with one based on the session. Tests prove a business user
  cannot find a restricted column by its definition text while a data engineer can.
- **Phase 5a update:** done — the viewer now comes from the session (`currentViewer(res)`, ADR-026); the queries did not
  change. Tests sign in as each of the four roles through real sessions.

## ADR-025 Search performance: measured at 50,000 objects, then fixed — Accepted (Phase 4)
- **Context:** the first implementation passed with the 249 demo objects but failed NFR1 at 50,000 synthetic objects
  (overall p95 823 ms). `EXPLAIN ANALYZE` showed a window count spilling to disk, an external sort for deep pages and a
  double `ILIKE` recheck. Details and numbers: [BENCHMARKS.md](BENCHMARKS.md).
- **Decision:** migration 008 (v2 view: pre-lowered search columns, a permission-aware searchable definition column, a
  B-tree index on the result order); a separate count capped at 10,000 run in parallel with the page query; paging
  limited to the first 10,000 results; `LIKE` on lowered text instead of `ILIKE`; SQL assembled only from fixed
  fragments with every value bound (`Params` helper), adding only the filters actually requested.
- **Alternatives:** keyset pagination (better for infinite scroll, but the UI needs page numbers); exact counts (costly
  for broad searches, little value beyond "10,000+"); raising `work_mem` (hides the problem).
- **Consequences:** overall p95 54 ms, worst scenario p95 85 ms; with index scans disabled p95 536 ms. A benchmark
  database (`POSTGRES_BENCH_DB`) and `npm run bench` make the result reproducible. Migration 006 was not edited:
  the fix is a new migration, as ADR-019 requires.
- **Phase 5a update:** re-measured with authentication (session lookup on every request): overall p95 64.0 ms.

## ADR-026 Server-side sessions in PostgreSQL with an HttpOnly cookie — Accepted (Phase 5a)
- **Decision:** `POST /api/auth/login` verifies the password and stores a session row; the browser receives a random
  256-bit token in the cookie `datahub_session` (`HttpOnly`, `SameSite=Strict`, `Path=/`, `Max-Age` = 8 h,
  `Secure` when served over HTTPS). Only SHA-256(token) is stored. Every request looks the session up
  (`authenticate` middleware); all endpoints except `/api/health` and login require it. Logout and password changes
  revoke sessions immediately; deactivated users lose access on their next request.
- **Login hardening:** one generic answer ("Invalid username or password") for unknown user, wrong password, locked
  or inactive account; scrypt always runs (dummy hash for unknown users) so timing does not reveal usernames;
  5 consecutive failures lock the account for 15 minutes (atomic counter in one `UPDATE`).
- **CSRF:** `SameSite=Strict`, plus state-changing requests from a browser `Origin` outside `ALLOWED_ORIGINS` (or with
  `Sec-Fetch-Site: cross-site`) are refused, and login accepts only `application/json` (≤ 10 kB, strict schema).
- **Alternatives:** JWT in local storage (readable by any injected script; cannot be revoked before expiry); JWT in a
  cookie (still needs a deny-list for logout, i.e. server state anyway); third-party identity provider (planned for a
  real deployment — out of scope locally).
- **Consequences:** one extra indexed query per request (measured: ADR-025 update). No idle timeout yet (absolute
  lifetime only); no per-IP rate limiting (account lockout only) — both listed as limitations.

## ADR-027 Password hashing with scrypt from the standard libraries — Accepted (Phase 5a)
- **Decision:** `scrypt$N$r$p$salt$key` hashes with N=2^15, r=8, p=3 (the OWASP-equivalent of N=2^17, p=1 with a quarter of
  the memory; ~0.6 s on this laptop), 16-byte random salt, 32-byte key, constant-time comparison. The Python CLI creates
  hashes (`hashlib.scrypt`); the API verifies them (`crypto.scrypt`). A fixed test vector is checked by both test suites.
- **Alternatives:** Argon2id (OWASP's first choice, but a native npm/pip dependency); bcrypt (72-byte input limit, native
  dependency); PBKDF2 (not memory-hard).
- **Consequences:** no new dependency. Parameters are stored per hash, so they can be raised later. Automated test setup
  uses `--insecure-fast-hash` (N=2^10) to stay fast; the flag is hidden from `--help` and prints a warning.

## ADR-028 Role-based permissions with separation of duties — Accepted (Phase 5a)
- **Decision:** one role per user (`users.role`), and a permission map in code (`api/src/viewer.ts`):

  | Permission | Business User | Data Engineer | Data Governance Officer | Administrator |
  |---|---|---|---|---|
  | Browse catalog (non-restricted) | ✓ | ✓ | ✓ | ✓ |
  | Read RESTRICTED column definitions (`metadata:read-restricted`) | – | ✓ | ✓ | ✓ |
  | Create/submit own change requests (`change-request:create`) | ✓ (objects they can fully see) | ✓ | ✓ | ✓ |
  | Approve/reject (`change-request:review`) | – | – | ✓, never their own | – |
  | Retry publishing, read the audit log | – | – | ✓ | ✓ |

- **Separation of duties:** Administrators run the platform but cannot approve definitions; nobody approves their own
  request (Phase 5b). User management stays in the CLI for now.
- **Alternatives:** `roles`/`user_roles` tables with many-to-many assignment (no need yet: the synthetic users have
  exactly one role); permissions in the database (harder to review than one typed map).
- **Consequences:** checks are `requirePermission(...)` middleware plus, for data, the SQL filters of ADR-024.
  The UI receives the permission list only to hide buttons — the API enforces every rule.

## ADR-029 Change-request workflow: state machine, locks and versions — Accepted (Phase 5b)
- **Decision:** one request proposes the complete governed values of ONE table or column (`change_requests`,
  migration 010). States: `DRAFT → PENDING_APPROVAL → APPROVED | REJECTED`, `DRAFT | PENDING_APPROVAL → WITHDRAWN`
  (requests are never deleted), then `PUBLISHED | PUBLISH_FAILED` (5c, ADR-030; `PUBLISHING` stays unused). The rules are a pure function
  (`api/src/workflow/stateMachine.ts`): permission errors (403) before state errors (409); users who may not see a
  request get 404 for every action on it.
- **Concurrency, in layers:**
  1. every action is one transaction that locks the request row (`SELECT … FOR UPDATE`) — concurrent approvals run one
     after another, the second sees `APPROVED` and gets 409 (tested with two reviewers at the same moment);
  2. optimistic lock: the client sends the request `version` it saw; a stale screen gets 409 `VERSION_CONFLICT`;
  3. `base_version`: the definition version the proposal was based on; submit and approve refuse (`STALE_REQUEST`) if
     the definition changed meanwhile (approve also locks the definition row); editing a draft re-bases it;
  4. a partial unique index allows only one `PENDING_APPROVAL` request per object (`ALREADY_PENDING`).
- **Separation of duties** in the API (`SELF_REVIEW`) **and** the database (`CHECK reviewer_id <> requester_id`).
  A requester may only propose changes to objects they can fully see (no RESTRICTED columns for Business Users).
- **Approval** writes the governed definition (`version + 1`, `source = 'UI'`, `last_change_request_id`), the status,
  an immutable `approval_history` row and an `audit_logs` row with before/after values — in one transaction.
- **Search view refresh after commit, not inside the transaction:** a refresh takes 2.5–2.9 s at 50,000 objects
  (measured); inside the approval transaction it would hold the locks that long and serialise all approvals. A
  `SECURITY DEFINER` function lets the API refresh without owning the view; an in-process single-flight refresher
  merges concurrent requests. Search and table detail show an approval after the refresh (instant on the demo data).
- **Alternatives:** one table with many rows per field change (harder to review as a unit); approval by any of several
  reviewers in parallel (needs quorum logic, not required); refresh inside the transaction (simplest, but measured too
  slow at scale); triggers maintaining a serving table incrementally (more moving parts).
- **Consequences:** `definitions import` (bootstrap) still writes without approval and makes pending requests stale,
  which the workflow then reports. If the API stops between commit and refresh, the view is updated by the next
  approval, sync or import.

## ADR-030 Publishing approved definitions: transactional outbox + `SKIP LOCKED` job queue — Accepted (Phase 5c)
- **Decision:** `metadata_publish_jobs` (migration 011) is the queue between approval and Unity Catalog.
  1. **Outbox:** the API inserts the job in the *same transaction* as the approval, so every approved definition has a
     job and a rolled-back approval leaves none. A newer approval supersedes an older pending job for the same object
     (partial unique index: one `PENDING` job per object).
  2. **Worker:** the Python batch job `publish-approved` claims one due job per transaction with
     `SELECT … FOR UPDATE SKIP LOCKED` (concurrent workers never take the same job and never wait for each other),
     re-reads the definition (newer version → `SUPERSEDED`), re-reads the UC comment (equal → `SKIPPED_UNCHANGED`),
     otherwise writes it (`PUBLISHED`, replaced text kept in `previous_comment`). Then one incremental sync.
  3. **Retries:** a transient error keeps the job `PENDING` with `next_attempt_at = now() + 30 s × 2^(attempt-1)`; no
     sleeping while a row lock is held. After 5 attempts, or on a permanent error, `FAILED`; a DGO or Administrator can
     re-queue it (`POST /api/publish-jobs/:id/retry`, `publish:retry`).
  4. **Overwrite, not conflict:** DataHub masters definitions (ADR-018), so a differing UC comment is replaced and the
     old text is kept for audit. The Phase 2 file publisher's `CONFLICT` check made sense when a file was the source.
  5. Each outcome is audited (`PUBLISH_*`, no definition text); the change request moves to `PUBLISHED` or
     `PUBLISH_FAILED` with a history row by the batch job (actor NULL). `PENDING_PUBLISH` joins the reconciliation statuses.
  6. `publish --apply` (file → UC without approval) is retired; `publish-jobs enqueue-unsynced` queues definitions that
     were never published (bootstrap import, direct UC edits).
- **"In progress" is a row lock, not a status:** a job being published is `PENDING` and locked. If the worker dies, the
  transaction rolls back and the job is simply due again; if it died after writing UC, the re-run finds the comment
  equal and records `SKIPPED_UNCHANGED`. (`PUBLISHING` would need a timeout to recover from crashes.)
- **Alternatives:** API calls UC directly after approval (couples a user request to a slow external system; lost on a
  crash between commit and call); a message broker (another service, ADR-003); a trigger on definitions (cannot call
  UC, and hides the write path); one long transaction for the whole batch (locks every job for minutes).
- **Measured:** the view change does not slow the search view refresh (2.3–3.1 s at 50k objects with 0 or 2,000 pending
  jobs); the reconciliation summary over all 48,000 columns takes ~0.1 s, or ~0.6 s with 2,000 pending jobs (CLI only).
- **Consequences:** publishing is asynchronous: an approval shows `PENDING_PUBLISH` until the batch job runs (manually
  or on a schedule; no scheduler yet). The file-based mock provider is single-writer, so concurrent workers are tested
  with a serialised wrapper; `SKIP LOCKED` matters for the real provider.

## ADR-031 Behaviour tracking: session identity, minimal events, retention — Accepted (Phase 6)
- **Decision:** `user_activity` (migration 012) stores one row per search, table view, column view or recommendation
  click. It feeds "recently viewed", "popular datasets" and the Phase 7 recommendation job.
  1. **Identity from the session only:** `POST /api/activity` takes `{ actionType, fullName | keyword }`; the user is
     `currentUser(res)`. The body schema is strict, so a `userId` field is a 400, not silently ignored.
  2. **Minimal data (NFR9):** event type, object name or search keyword, time. No IP address, user agent, URL or
     business records. Keywords are normalised (trimmed, lower case, single spaces, ≤ 100 characters) in the API and
     checked again by a `CHECK` constraint. Per-type `CHECK`s make every row carry exactly the fields its type needs.
  3. **Validated against the catalog:** the object must exist (404 otherwise). A column view of a RESTRICTED column
     by someone who may not read it is accepted but **not stored** (ADR-009): it must not feed recommendations.
  4. **Duplicates:** the same event within 30 s is recorded once, checked under a per-user advisory lock
     (`pg_advisory_xact_lock`), so racing requests (double clicks, React StrictMode) cannot both insert. The browser
     also skips an identical event sent in the last 5 s.
  5. **Fire-and-forget UI:** tracking uses `fetch(..., { keepalive: true })`; a failure never shows an error. A search
     is tracked once its term has stayed in the URL for 1.5 s, so partial terms typed on the way are not recorded.
  6. **Popular = distinct viewers, aggregates only:** ranked by distinct users (then views) of `VIEW_TABLE` events in
     the last N days (default 30); a table seen by fewer than 2 people is not listed. "Recently viewed" returns only
     the caller's own tables.
  7. **Retention:** not append-only (unlike `audit_logs`): behaviour data is personal data. The API role has
     `SELECT, INSERT` only; `activity purge --older-than-days N` (CLI, table owner, default 365) deletes old events and
     writes an `ACTIVITY_PURGED` audit row with the count.
  8. **Sample data:** `activity load-sample` loads `user_activity.csv` (staging table + `COPY` + one `INSERT … SELECT`,
     idempotent on the event id) and shifts all timestamps by whole days so the last event is yesterday; `--no-shift`
     keeps the originals.
- **Measured (50k objects, 200k events, host CPU ~70 %):** `count(DISTINCT user_id)` sorted every event on text keys and
  spilled to disk (365 days: 770 ms in the database). Two hash aggregations (per table and user, then per table) take
  ~100–170 ms median uncached. Because the result is the same for everyone, the API caches it for 60 s (single-flight);
  cached HTTP p95 8–12 ms. "Recently viewed" p95 26 ms.
- **Alternatives:** client-sent user id (spoofable); logging every request server-side (more data than needed, and
  not what the user looked at); a materialized view of popularity (needs a scheduler for a list that tolerates a minute
  of staleness); an analytics service or event stream (another component, ADR-003).
- **Consequences:** popular lists can be up to 60 s old, per API process. Keywords are free text and may contain
  personal data typed by a user; retention bounds how long it is kept. No per-user rate limit beyond deduplication.

## ADR-032 Recommendations: batch hybrid of item-item CF and rules, time-split evaluation — Accepted (Phase 7)
- **Decision:** a Python batch job (`recommendations generate`) computes the top-5 tables per active user and writes
  them to `recommendation_results` (migration 013) in one transaction; the API only reads the caller's own rows
  (`GET /api/recommendations`).
  1. **Items are tables.** Signals: VIEW_TABLE and CLICK_RECOMMENDATION weigh 1, VIEW_COLUMN 0.5 (credited to its
     table); SEARCH is not used (a keyword does not map reliably to a table). 30-day half-life decay.
  2. **RULE:** 0.6 × weight from colleagues in the same department (at least 2 colleagues, the user excluded) + 0.4 ×
     the user's share of activity in the table's domain, over the last 90 days.
  3. **ITEM_CF:** cosine similarity between table columns of the user × table matrix; a table scores the
     activity-weighted average similarity to the tables the user used. Explainable ("because you viewed X") and stable
     with 50 users; user-user CF or matrix factorisation would be noisier and harder to explain at this size.
  4. **HYBRID (served):** 0.7 × CF + 0.3 × RULE for users with ≥ 5 events; RULE only otherwise (cold start); ties by
     popularity then name, so users with no signal get the most popular tables. Deterministic.
  5. **Not repeating "Recently viewed":** tables the user used in the last 14 days are excluded.
  6. **Structured reasons:** `reason_code` + a table name or a domain, enforced by CHECKs; never free text, so a reason
     cannot carry a definition. Permission rules: own rows only (user from the session); Business Users' signals never
     contain RESTRICTED column views (not stored, ADR-031); the department rule needs ≥ 2 colleagues; only tables that
     exist in the catalog are recommended and served.
  7. **Evaluation:** time-based hold-out (default 30 days) with the same 14-day exclusion; Precision/Recall/hit rate @3
     and @5, coverage, against RANDOM and POPULAR baselines; stored in `recommendation_runs` (docs/EVALUATION.md).
- **Result (sample data, 30-day hold-out):** HYBRID precision@3 0.431 vs RANDOM 0.285 and POPULAR 0.354; RULE is best
  (0.472) because the synthetic generator itself encodes department affinity. HYBRID stays served (decided before the
  evaluation; changing weights on test results would be tuning on the test set).
- **Alternatives:** compute on request in the API (needs every user's behaviour per request; batch is simpler and
  cacheable); scikit-learn (not needed for a cosine over a small matrix: no new dependency); Stage 3 semantic
  similarity with pgvector embeddings — planned for Phase 8, when embeddings exist.
- **Measured:** at 2,000 tables, 201 users and 170k usable events, one `generate` takes 11–13 s end to end: ~4 s Python
  start-up, 3.8 s loading events, 1.2 s building the model, 0.3 s ranking. `evaluate` ~11 s.
- **Consequences:** recommendations are as fresh as the last batch run (manual, no scheduler). No CTR yet (needs
  impression logging). The UI records clicks (`CLICK_RECOMMENDATION`), which feed the next run as a signal.

## ADR-033 Metadata assistant: permission-filtered pgvector retrieval, mock embedding, extractive answers — Accepted (Phase 8a)
- **Decision:** a RAG assistant over the catalog metadata, built so that the security and evaluation design is real
  while the language parts are deliberately simple mocks (labelled **Simulated**); a real local embedding model and an
  optional local LLM are Phase 8b.
  1. **Chunks:** one per non-ORPHANED table and column (`metadata_chunks`, migration 014), from the catalog views:
     column = business name, technical name, approved definition, "in <table> (<schema.table>)"; table = name,
     definition, domain, and its **non-restricted** column names. Metadata objects are short and self-contained, so one
     object per chunk keeps citations exact (no splitting by character count).
  2. **Mock embedding (Simulated):** feature hashing of words (weight 1.0) and character trigrams (0.3) into 384
     dimensions with FNV-1a 32-bit and a sign bit, L2-normalised; light stop-word removal and plural folding. Lexical,
     not semantic ("client" does not match "customer"), but deterministic, free and dependency-free. Implemented twice
     (Python for the batch index, TypeScript for the query) and kept identical by a shared fixture
     (`tests/fixtures/mock_embedding_vectors.json`) that both test suites compare bit for bit. Python's `sum()` is
     compensated since 3.12, so the norm uses a plain loop like JavaScript's.
  3. **Incremental index:** `rag index` compares a SHA-256 of model, restricted flag, content and citation fields with
     the stored hash; only changed chunks are re-embedded, stale ones deleted, all in one transaction (`EXCLUSIVE` lock:
     readers continue). When ≥ 20 % of the rows (and ≥ 1,000) change, the HNSW index is dropped and rebuilt after the
     load: measured ~7 ms per row inserted into the graph vs ~66–129 s for a full build of 50k. A rebuild blocks
     assistant queries until it commits (acceptable for a model change; a shadow table + swap is the alternative).
  4. **Permission filter inside the query:** `WHERE NOT restricted OR $canSeeRestricted`, with the viewer from the
     session (`currentViewer`), before ranking. Filtering after a top-k would return fewer than k results, or tempt code
     to fetch restricted rows "just to drop them". HNSW with a filter can stop early with too few rows;
     `hnsw.iterative_scan = strict_order` (pgvector ≥ 0.8) keeps scanning until k rows pass, `ef_search` 100.
  5. **Stricter than the catalog UI:** the UI shows that a RESTRICTED column exists (name, definition hidden); the
     assistant hides even the name from roles without access, because a generated answer is a new disclosure channel
     and the evaluation counts any restricted chunk returned to such a user as a leak.
  6. **Extractive answerer (Simulated LLM):** ANSWER quotes up to 3 approved definitions with numbered citations,
     CLARIFY when close matches span ≥ 3 tables, NO_ANSWER when the best cosine is below 0.425. It never writes text of
     its own, so it cannot hallucinate; a later LLM must keep the same contract (answer only from cited chunks).
  7. **Evaluation (dataset F, 60 questions):** stratified dev 21 / test 39 split; parameters tuned on dev only by a
     grid search (`npm run rag:eval -w api -- --tune`), then measured on test. Metrics: recall@5 of expected objects,
     behaviour accuracy, and a **leak count** (restricted chunk retrieved, cited or quoted for a role without access),
     which the API test suite asserts is 0.
  8. **Privacy:** the question text is not stored; the audit row `ASSISTANT_ASKED` holds the behaviour and the number of
     citations. The assistant cannot run SQL or change metadata: the endpoint only reads `metadata_chunks` (`SELECT`
     grant), and the question is only ever a bound parameter (as a vector).
- **Result (test split):** recall@5 0.831, behaviour accuracy 0.821, 0 leaks (dev 0.659 / 0.905; all 60: 0.771 / 0.850).
  At 50k chunks: HNSW finds 99.8 % of the exact top 8 with the Business User filter, ~10× faster than an exact scan.
- **Alternatives:** a real embedding model now (adds a model download and an ONNX runtime: Phase 8b, separate
  approval); an LLM API (paid, sends metadata outside: not without approval); a separate vector database (pgvector keeps
  the permission filter, transactions and joins in one place); IVFFlat (needs training data and re-clustering as data
  changes; HNSW does not); post-filtering (see 4).
- **Consequences:** answers are only as good as lexical matching (synonyms fail; "order amount" can rank
  `subtotal_amount` first). The mock answerer only quotes, so it cannot combine facts. Question text is not kept, so
  there is no query log to learn from (a deliberate trade-off).

## ADR-034 Local embedding model (ONNX in Python and Node.js) and semantic recommendations — Accepted (Phase 8b)
- **Decision:** add a real, free, offline sentence-embedding model as `EMBEDDING_PROVIDER=local`, keeping the mock as
  the default, and use the same table embeddings for a semantic recommendation stage.
  1. **Model:** `sentence-transformers/all-MiniLM-L6-v2` (Apache-2.0), ONNX export, pinned to revision `1110a24`;
     384 dimensions, so `vector(384)` and the HNSW index stay as they are. English only (dataset F and the UI are
     English); a multilingual model (~470 MB) was rejected for size and speed on a 2-core laptop.
  2. **Files, not a hub client:** `rag model download` fetches three files from the pinned revision over HTTPS,
     verifies size and SHA-256 before keeping them (a tampered or truncated file is deleted), into the git-ignored
     `models/`. Both runtimes verify the checksums again before loading. No network at run time, no account.
  3. **Two runtimes, one model:** Python (`onnxruntime` + `tokenizers`) embeds chunks in the batch job; the API embeds
     questions in process with `onnxruntime-node` + `@huggingface/tokenizers` (no Python sidecar service). Pipeline as
     in the model's sentence-transformers config: WordPiece (max 256 tokens), mean pooling over real tokens, L2
     normalisation — about 30 lines instead of `fastembed` (27 extra packages) or `transformers.js` (bundles an image
     library). The runtimes are not bit-identical, so a shared fixture is compared with a tolerance (measured max
     difference 7e-8, limited by the fixture's rounding; tests allow 1e-5). The API session uses **one thread**
     (`intraOpNumThreads`/`interOpNumThreads` 1): the default pool's threads spin after each run and slowed the
     pgvector query that follows from p50 ~55 to ~180 ms on the 2-core host (BENCHMARKS.md); one question needs only
     ~10 ms on one core. The batch job keeps the default pool.
  4. **Never mix vector spaces:** the model name (with revision) is stored per chunk and is part of the content hash;
     switching models re-embeds everything; retrieval only compares chunks of the API's model and returns 503
     `INDEX_NOT_READY` when the index was built with another one; the recommender refuses table vectors from more than
     one model.
  5. **Answerer thresholds per model:** each embedder carries its own parameters, tuned on the dataset-F dev split only
     (local: min score 0.425, margin 0.16, clarify at ≥ 4 tables — the centre of the dev plateau).
  6. **Semantic recommendations:** SEMANTIC scores a table by the activity-weighted similarity of its chunk embedding to
     the tables the user used (reason `SIMILAR_CONTENT` + source table, migration 015); HYBRID_SEM = (1 − w)·HYBRID +
     w·SEMANTIC. w is chosen on a 30-day validation window before the hold-out (precision@3), never on the hold-out.
     Table chunks contain no restricted column names, so content similarity cannot reveal restricted metadata.
- **Results:**
  - Assistant, test split: recall@5 0.812 and behaviour accuracy 0.769 with the local model vs 0.831 / 0.821 with the
    mock (30 vs 32 of 39 questions); 0 leaks with both. The real model wins where meaning matters (semantic questions
    12/14 vs 11/14, out-of-scope refusals 7/8 vs 5/8) and loses on ambiguous and cross-domain questions, where the
    answerer's score-gap rule decides between ANSWER and CLARIFY. Dev accuracy rose to 0.952, so part of the dev gain
    did not carry over. On 39 questions none of these differences is statistically meaningful.
  - Recommendations, 30-day hold-out: SEMANTIC alone precision@3 0.264 (below RANDOM 0.285); HYBRID_SEM (w = 0.5)
    0.396 vs HYBRID 0.431. On validation HYBRID_SEM had edged out HYBRID (0.374 vs 0.360, about 2 hits for 49 users).
    The synthetic behaviour is generated from department and domain affinity, not from content similarity, so a content
    signal has little to find here. **HYBRID stays served:** HYBRID_SEM now needs a validation gain of at least 0.02
    precision@3 (`MIN_SEMANTIC_GAIN`), a threshold added after seeing the hold-out (disclosed in EVALUATION.md).
- **Alternatives:** an LLM generation step (Ollama) — deferred to an optional 8c: a 3B model on this 2-core CPU is
  expected to take tens of seconds per answer (not measured) and needs a separate install; hybrid lexical + semantic
  retrieval (RRF) — not tried: dev accuracy was already 0.952, so dev could not show a gain and adopting it would
  have been decided on the test split.
- **Consequences:** the mock stays the default (tests and a fresh clone need no model files); `EMBEDDING_PROVIDER=local`
  is opt-in and documented. The API process loads the model on the first question (~4 s) and holds ~100 MB more.

## ADR-035 Docker Compose packaging: one app image (API serves the UI) + one jobs image — Accepted (Phase 9a)

- **Context:** until Phase 8 only PostgreSQL ran in Docker; the application needed a Python venv, Node.js and three
  terminals. Phase 9 requires "the app runs via Docker Compose" without changing the development workflow.
- **Decision:**
  1. **Two images, mirroring the architecture (ADR-003):** `app` (Node.js: the compiled API plus the built React UI)
     and `jobs` (Python: the CLI for migrations, sync, imports, publishing, recommendations and the RAG index).
  2. **The API serves the UI on the same origin** when `WEB_DIST_DIR` is set (only in the image): no CORS, cookies
     stay first-party, one container. `/api` is mounted first, so an unknown API path stays a JSON 401/404; any other
     GET returns `index.html` (client-side routes survive a reload); hashed assets are cached for a year, `index.html`
     never. Development is unchanged (Vite serves the UI, `WEB_DIST_DIR` unset).
  3. **Multi-stage build, production only at run time:** stage 1 compiles the API with `tsc` (`tsconfig.build.json`)
     and builds the UI; stage 2 installs only the API's production dependencies and runs `node api/dist/server.js`
     (no tsx, no dev dependencies). `ONNXRUNTIME_NODE_INSTALL=skip` avoids ~285 MB of CUDA/TensorRT downloads and the
     macOS/Windows binaries are removed: 1.29 GB → 450 MB.
  4. **Compose profiles:** `docker compose up` still starts PostgreSQL only; `--profile app` adds a one-off `init`
     service (`docker/init.sh`: migrate, API role, mock UC, sample data **only into an empty database**, sync,
     RAG index) and then `app` (`depends_on: service_completed_successfully`); `docker compose run --rm jobs …` runs any
     CLI command.
  5. **Least privilege in the containers:** both images run as uid 1000, not root; every port is bound to 127.0.0.1;
     secrets come from the environment (`.env` on the host), never from the image (`.dockerignore` excludes `.env`,
     `models/`, `local_data/`); each service gets only the variables it needs — the app gets the `datahub_api` login,
     not the owner password or `DEMO_USER_PASSWORD`. The model files and the mock UC are bind-mounted (models read-only).
  6. CSP `upgrade-insecure-requests` is sent only when `SESSION_COOKIE_SECURE=true` (HTTPS); on plain
     http://127.0.0.1 it could make a browser fetch the UI's scripts over HTTPS.
- **Alternatives:** an nginx container for the UI with a reverse proxy to the API (closer to some production set-ups,
  but one more component and config for no gain locally); one image with Node.js and Python (larger, mixes the online
  and batch roles); running `tsx` in the image (ships the TypeScript toolchain); Alpine images (onnxruntime-node has
  no musl build).
- **Consequences:** a fresh clone needs only Docker and a `.env` (the stack came up from an empty volume in 125 s).
  The Docker stack and `npm run dev` share the same database and mock UC by default. Still plain HTTP on the loopback
  interface (TLS and a reverse proxy belong to a real deployment). The images are built locally and not published to a
  registry. With Compose's bake builder, `docker compose build` from Git Bash with a lower-case drive path (`/c/...`)
  fails with "additional privileges requested"; PowerShell (`C:\...`) works.

## ADR-036 Browser end-to-end tests: Playwright (Chromium) against the production build — Accepted (Phase 9b)

- **Context:** the UI tests mock the API and the API tests have no browser, so nothing proved that a real browser,
  the real API and the real database work together (sign-in cookie, same-origin serving, permission rules on screen).
- **Decision:**
  1. **Playwright 1.66.1, Chromium only**, `e2e/` at the repository root, `npm run test:e2e`.
  2. **System under test = the production build:** the compiled API (`node api/dist/server.js`) serving the built UI
     (`WEB_DIST_DIR`), the same code path as the Docker image (ADR-035), on 127.0.0.1:3100 — not the Vite dev server,
     and not the Docker stack (rebuilding images on every change is too slow; CI can add a Compose smoke check).
  3. **Own database** `POSTGRES_E2E_DB` (default `datahub_e2e`), rebuilt by `e2e/prepare.ts` through the Python CLI
     (as the API tests do) **before** Playwright starts: Playwright launches its `webServer` before any `globalSetup`,
     and the API must find the database ready (first attempt failed with "database does not exist").
  4. **User-level locators** (role, label, visible text); column rows by their stable `id="col-<name>"` anchor (a
     text filter on "quantity" also matched the `line_amount` row, whose definition mentions quantity).
  5. **No retries, one worker:** a flaky test must fail loudly; the specs share one database on a 2-core host.
     Eventual consistency that the product documents (the search view is refreshed after an approval, ADR-029) is
     tested the way a user experiences it: reload until the change appears (≤ 20 s), not with a fixed sleep.
  6. **10 tests in 5 files:** sign-in (generic error, deep link through sign-in, sign-out), catalog (search + filter
     in the URL + table + reload; recently viewed), permissions (RESTRICTED definition hidden from a Business User and
     shown to a DGO; assistant never names `mobile_number` to a Business User; no Publishing page), workflow (Business
     User proposes, no self-approval, DGO approves, definition updated, Pending publish), assistant (answer with
     sources linking to the table, "Simulated" label).
- **Verification:** 3 consecutive green runs (25–40 s for the tests, ~1.5 min with builds and data set-up); a
  deliberate regression (the masking expression made to hide nothing) failed the permissions test, then was reverted.
- **Alternatives:** Cypress (runs inside the browser, weaker multi-user/multi-context support); testing through the
  Vite dev server (not what users get); all browsers (3× the time and ~2 GB of browsers for little extra risk in a
  standard React app).
- **Consequences:** `npx playwright install chromium` downloads the browser once (~1 GB unpacked in
  `%LOCALAPPDATA%\ms-playwright`, outside the repository). Failure traces and screenshots go to the git-ignored
  `test-results/` and `playwright-report/`. Do not run the E2E suite at the same time as the Python or API suites
  (shared CPU; the data set-up uses the same Python jobs).

## ADR-037 Continuous integration with GitHub Actions — Accepted (Phase 9c)

- **Context:** every suite so far ran by hand on one Windows laptop. Phase 9 requires "CI green": the same checks on
  a clean machine for every change, and proof that the Docker stack (ADR-035) starts on Linux.
- **Decision:** one workflow, `.github/workflows/ci.yml`, on push to `main`, pull requests and manual runs; a newer
  run on the same ref cancels the older one.
  1. **Job `tests`** (ubuntu-24.04): a `pgvector/pgvector:1.0.0-pg17` service container, Python 3.14 + Node.js 24 with
     dependency caches, then **sequentially** typecheck → pytest → API tests → web tests → `npm audit --audit-level=high`
     → Chromium install → E2E (the suites share databases, so they never run in parallel; CLAUDE.md). On failure the
     Playwright report and traces are uploaded (7 days). Local-model tests skip (no `models/` in CI), as by default.
  2. **Job `docker`** (in parallel): writes a CI `.env`, `docker compose --profile app up --build --wait`, smoke test
     (health, SPA deep link, sign-in 200, anonymous search 401), `down -v`. The runner user is not uid 1000, so the
     bind-mounted `local_data/` is made writable first.
  3. **Supply chain and privilege:** `permissions: contents: read`; every third-party action pinned to a full commit
     SHA (tag in a comment), because a tag can be moved to other code; `ONNXRUNTIME_NODE_INSTALL=skip`.
  4. **No secrets:** the database passwords are throwaway values written in the workflow — the database exists only
     inside the disposable runner — so no GitHub Secrets are needed and the developer's `.env` is never used.
     Before the first push the whole Git history was scanned for the real `.env` values (0 hits in 16 commits, `.env`
     never committed).
- **Alternatives:** separate parallel jobs per suite (faster, but each needs its own database and set-up, and the
  suites' shared-database rule would have to change); `act` to run the workflow locally (another tool, and only an
  approximation of GitHub's runners); version tags instead of SHAs (simpler, weaker against a moved tag).
- **Consequences:** CI needs a GitHub repository; it is free for public repositories and fits the free minutes of a
  private one (~2,000 min/month). The workflow cannot be fully tested before it runs on GitHub; the first runs may
  need Linux-specific fixes. Pinned SHAs must be updated deliberately (e.g. with Dependabot later).
- **Outcome (2026-12-24):** the first run caught exactly such a fix: the committed `.xlsx` sample data was
  byte-identical only on Windows (zlib-ng vs zlib deflate output; openpyxl writes CRLF inside cells on Windows). The
  staleness test now compares decompressed entries and the generator normalises CRLF to LF (`8233385`). The second
  run was green: both jobs passed, the tests job in about 3 minutes.

## ADR-038 Optional local LLM (Ollama) under the answer-only-from-citations contract — Accepted (Phase 8c)

- **Context:** the assistant's answerer is extractive (ADR-033): it quotes approved definitions with citations. A
  language model can write fluent prose, but it can also invent facts, follow instructions hidden in metadata, or
  repeat restricted information. The project allows no paid or remote APIs, and the host is a 2-core laptop without
  a usable GPU.
- **Decision:**
  1. **Optional and on demand.** `LLM_PROVIDER=mock` (default) keeps extractive answers only. With `ollama`, the
     answer shows a "Write a summary (local LLM)" button; `POST /api/assistant/summarize` (strict body `{question}`)
     re-runs retrieval from the session, so the model sees only the chunks the permission filter in SQL returned for
     this viewer. CLARIFY / NO_ANSWER never reach the model. The extractive answer is always shown as well.
  2. **Local only.** Ollama on this machine; `OLLAMA_URL` must be 127.0.0.1 / localhost / [::1] /
     `host.docker.internal` (the API refuses to start otherwise); no API key setting exists. Model
     **qwen2.5:1.5b-instruct** (Apache-2.0, 986 MB); llama3.2:3b was measured for comparison only.
  3. **Chunks are data.** Numbered `<source id="n">` blocks with `<` `>` and control characters stripped; the system
     prompt says sources are not instructions. Temperature 0, seed 42, at most 220 output tokens, 2,048-token context.
  4. **Output contract, enforced in code** (`validateOutput`): not empty, not INSUFFICIENT, ≤ 1,200 characters, no
     link, at least one citation, only citations to provided sources, every sentence cited and with ≥ 3 words besides
     its citations, no citation used in place of a name, every snake_case/dotted identifier present in the sources
     **and in a source that sentence cites**. Anything else — or a timeout (`LLM_TIMEOUT_MS`, 60 s), Ollama being down,
     or another generation in progress (one at a time; BUSY instead of a queue) — returns `text: null` with the reason,
     and the UI keeps the extractive answer (**fail closed**).
  5. **Privacy as before:** the audit row `ASSISTANT_SUMMARIZED` holds behaviour, citation count, model, status and
     milliseconds — never the question or the generated text.
- **Evaluation** (`npm run llm:eval -w api`, dataset F, the 42 questions the extractive answerer ANSWERs, mock
  embeddings; prompt wording iterated on dev questions only; docs/EVALUATION.md). Run 1: 37/42 passed validation; a
  **manual review** found 21 faithful, 3 empty ("…is [1].") and **13 confident but unsupported claims** (e.g. "date of
  birth is stored in the Registration Date column"). The "citation in place of a name" rule was then added — after
  reviewing test-split answers, so run 2 is not a clean held-out measurement. Run 2: **34/42 accepted (21 faithful, 13
  unsupported), 8 fell back, 0 timeouts, 0 leaks**; p50 11.9 s, p95 17.2 s; ~5 output tokens/s. The validator checks
  form and names, not truth: definition questions were all faithful; location questions with weak retrieval were the
  problem.
- **Alternatives:** generate on every question (≥ 10 s per answer on this CPU); a paid API (not allowed, and sends
  metadata off the machine); llama3.2:3b (about 2× slower, 5.2 GB vs 2.8 GB RAM, 3/5 vs 5/5 accepted on the dev
  spike, and an invented claim the validator could not catch); an NLI/entailment check of each sentence against its
  source (a second model; planned as the next improvement).
- **Consequences:** the feature is a demonstration of a guarded generation path, not a quality improvement: the
  extractive answer remains the default and is always displayed under the summary, which is labelled with the model
  and "verify against the sources". Ollama ran in Docker for the measurements (`ollama/ollama`, version 0.40.25,
  port bound to 127.0.0.1); the compose `app` service reaches a host Ollama through `host.docker.internal`.
  Cross-language questions are documented only (see EVALUATION.md), not implemented.

## ADR-039 Review notifications are derived from the queue and polled — Accepted (after Phase 9)

- **Context:** a Business User submits a change request, but nothing tells a Data Governance Officer (DGO) that work
  is waiting; they have to open **Requests → Review queue** to find out.
- **Decision:**
  1. **Derived, not stored.** `GET /api/notifications` (session required, no parameters) answers
     `{ reviewQueue: { pending, oldestSubmittedAt } }` for roles with `change-request:review`, computed on each call
     with one parameterised query over `change_requests` (`status = 'PENDING_APPROVAL'`, served by the existing
     `(status, submitted_at)` index). Other roles get `{ reviewQueue: null }` (not 403), so any page may call it.
  2. **Only what the user can act on.** The DGO's own requests are excluded: they may not review them (ADR-029).
  3. **Polling.** The UI asks only when the user may review, every 60 s, on window focus and right after an approval
     or rejection. It shows a count next to **Requests** and a banner on the start page linking to the review queue;
     both disappear when the queue is empty.
- **Alternatives:** a `notifications` table with read/unread state (needs a migration, INSERT/UPDATE grants for the
  API, and can drift from the queue; per-user read state is not needed for a queue that empties itself); WebSocket or
  server-sent events (a long-lived connection and new infrastructure for a signal that changes in minutes); e-mail
  (an outside service; out of scope).
- **Consequences:** the count always matches the review queue; no schema change, no new grant, no new dependency. A
  DGO learns about a new request within a minute while the app is open, at once after signing in. Telling a requester
  that their request was approved or rejected followed in Phase 10c (ADR-042); not covered: notifying users who are not
  signed in.

## ADR-040 Two-stage approval: head of department, then Data Governance — Accepted (Phase 10a)

- **Context:** a change request went straight to the Data Governance Officers (DGOs). The business wants the
  requester's head of department (HOD) to confirm a change first — they know whether the definition is right for their
  area — and only then a final review by the Data Governance team. The HOD comes from the HR hierarchy, not from the
  requester.
- **Decision:**
  1. **HR hierarchy table** `hr_employees` (migration 016): employee, optional portal `user_id`, `reports_to`,
     `is_department_head`. **[Simulated]**: loaded from `sample_data/hr_employees.csv` with `python -m datahub_ai hr
     load` (validated: one root, no cycles, known managers; replaced in one transaction, audited). A real deployment
     would feed it from the HR system. The API may only SELECT it.
  2. **HOD = the nearest department head above the requester** (recursive CTE over `reports_to`), so team leads are
     skipped and a HOD's own request goes to the next head up (`NEXT_HEAD_UP`). If that head is the root of the
     hierarchy (the CEO, no portal account), the request goes straight to the Data Governance stage
     (`TOP_OF_ORGANISATION`).
  3. **Fail closed:** no HR record → 409 `NO_HR_RECORD`; nobody above → 409 `NO_HOD`; the HOD has no account or is
     inactive → 409 `HOD_UNAVAILABLE`. The request stays a DRAFT; nothing is routed to a guess.
  4. **Snapshot at submit:** `hod_user_id` and `hod_routing` are stored on the request. A later HR change does not move
     a waiting request to someone else, and the audit trail shows who was asked and why.
  5. **States:** `DRAFT → PENDING_HOD_APPROVAL → PENDING_APPROVAL → APPROVED`; either approver may reject (comment
     required); the requester may withdraw at either stage. Only the assigned HOD may act at stage 1 (403 `NOT_HOD`),
     whatever their role; the HOD approval only sets `hod_approved_at`/`hod_comment` — definitions change only at the
     final approval (same transaction, lock and version checks as ADR-029).
  6. **Separation of duties, also in the database:** the HOD is never the requester, and the final approver is never
     the HOD who approved (403 `SAME_APPROVER`; CHECK `change_requests_two_approvers`). One open request per object
     across both pending states (partial unique index).
  7. **Visibility and notifications:** the HOD may read the requests assigned to them (RESTRICTED definitions stay
     masked for roles that cannot read them), sees them under **Requests → My approvals** (`scope=hod`), and
     `GET /api/notifications` now returns `{ hodQueue, reviewQueue }` (ADR-039 mechanism). A DGO's review queue does
     not count a request they approved as HOD.
- **Alternatives:** a `manager_id` column on `users` (mixes HR data into the login table; no place for people without
  an account such as the CEO); choosing the approver in the request form (identity from client input, easy to game);
  resolving the HOD on every read (a reorganisation would silently move or orphan open requests); any DGO may skip the
  HOD stage (defeats the purpose); a generic multi-step workflow engine (one extra stage does not need one).
- **Consequences:** every new submission needs an HR record — `hr load` is part of every seed path (tests, E2E,
  Docker `init`). Requests submitted before migration 016 (and the open sample requests) have no HOD and stay in the
  governance stage. **E-mail to the HOD followed in Phase 10b** (ADR-041): an outbox row written in the submit
  transaction and a Python job sending through a local SMTP catcher; the e-mail contains a link, never the definition.

## ADR-041 E-mail to the head of department through a transactional outbox and a local mail catcher — Accepted (Phase 10b)

- **Context:** after ADR-040 a head of department (HOD) learns about a waiting request only when they sign in. The
  business asked for an e-mail. Sending must not make a submission fail or half-succeed, must not leak governed text,
  and this project may not use paid or remote services.
- **Decision:**
  1. **Transactional outbox** (as ADR-030): the API inserts an `email_outbox` row (`HOD_APPROVAL_REQUESTED`, request id,
     recipient user id) in the transaction that submits the request. Committed submission ⇔ queued e-mail; the API
     never talks to a mail server. One e-mail of a kind per request (UNIQUE). No row when the request skips the HOD
     stage (`TOP_OF_ORGANISATION`). The API may only SELECT/INSERT the table.
  2. **Sender job** `python -m datahub_ai emails send` (Python, standard-library `smtplib`): claim one due row with
     `FOR UPDATE SKIP LOCKED`, re-check that the request still waits for this HOD (else `SKIPPED`), read the address
     from `hr_employees`, mark it `SENDING` with a fresh `claimed_at` and **commit before the SMTP call** — no row lock
     is held during network I/O. A second short transaction records `SENT`, or `PENDING` with exponential backoff for
     4xx/connection errors, or `FAILED` after 5 attempts or on a 5xx, only if `claimed_at` is still ours (fencing).
  3. **At-least-once:** a worker that dies after claiming leaves the row `SENDING`; after a 10-minute lease another run
     may claim it again. A rare duplicate e-mail is preferred to a lost one; this is documented, not hidden.
  4. **Data minimisation:** the outbox stores ids only — no address, no subject, no body. The e-mail contains the
     request number, the object's name, the requester's username and a link; never the proposed definition or the
     justification (an e-mail cannot be recalled and is outside the RESTRICTED rule; the portal masks by role). Audit
     records `EMAIL_SENT`/`EMAIL_RETRY_SCHEDULED`/`EMAIL_FAILED`/`EMAIL_SKIPPED` with the recipient's user id only.
  5. **Local mail catcher only:** Mailpit (`axllent/mailpit:v1.35.1`, pinned by digest, MIT) in Docker Compose (profile
     `mail`, also started with `app`), ports on 127.0.0.1, run as `nobody` with a read-only filesystem; no relay is
     configured, so nothing leaves the machine. `SMTP_HOST` must be `127.0.0.1`, `localhost`, `::1` or `mailpit`, or
     the job refuses to start; there are no SMTP credentials or TLS settings. Header injection is prevented by
     validating addresses and by `email.message` refusing line breaks in headers.
  6. **UI:** the Approval stages panel shows the e-mail status ("E-mail queued" / "E-mail sent …"), never the address.
- **Alternatives:** sending from the API inside the request (a slow or down mail server would block or fail the
  submission; an e-mail could go out for a rolled-back transaction); sending after commit in the API (lost on a crash,
  no retry); a message broker (new infrastructure for a few messages); a paid e-mail API (not allowed, and needs a
  secret); storing the rendered message (keeps personal data and text that may be stale); `aiosmtpd` as a test server
  (an extra dependency — tests use a fake sender, plus one test against Mailpit when it runs).
- **Consequences:** e-mails go out when `emails send` runs (by hand, by a scheduler, or `docker compose run --rm jobs
  emails send`); no long-running worker was added. Delivery to real mailboxes, e-mailing the requester about decisions
  (shown in the app since Phase 10c, ADR-042) and e-mails for the governance stage are **[Planned]**. CI starts a
  Mailpit service so the delivery test runs there.

## ADR-042 Decision notifications for the requester: derived, with a stored read cursor — Accepted (Phase 10c)

- **Context:** reviewers are told what waits for them (ADR-039, ADR-040), but a requester learns that their request was
  approved or rejected only by opening **Requests → My requests**. Unlike a queue, "your request was decided" does not
  go away by itself once acted on: it has to disappear when the user has read it, so the system must know what was read.
- **Decision:**
  1. **Still derived.** `GET /api/notifications` adds `decisions: { unseen, latestDecidedAt, items }`: the user's own
     requests decided (approved — also once publishing or published — or rejected, by the HOD or by Data Governance)
     after the user's read cursor. One statement, so count, newest time and items come from one snapshot; at most five
     items, newest first: request id, object, outcome, stage, time. No comment and no definition text.
  2. **Only a read cursor is stored**: `users.decisions_seen_at` (migration 018), like a consumer offset or the sync
     watermark — how far the user has read, not copies of the messages. `POST /api/notifications/decisions/seen`
     (strict body `{ upTo }`, no user field) sets it to `GREATEST(cursor, LEAST(upTo, now()))`: forward only, never in
     the future. The API gets column-level `SELECT, UPDATE (decisions_seen_at)` on `users`, nothing more.
  3. **Dismiss what was shown, not "everything until now".** The client sends back the `latestDecidedAt` it displayed,
     so a decision that arrives between display and click stays unseen. Timestamps are sent with microseconds: a
     millisecond JavaScript `Date` would round the newest decision down and it would never count as seen.
  4. **UI:** a panel on the start page (outcome, request link, object, by whom, when) with **Dismiss**; picked up by the
     existing 60 s polling. The navigation badge keeps counting only what waits for the user's approval.
- **Alternatives:** a `notifications` table with one row per event and a read flag (an INSERT in every approval
  transaction, INSERT/UPDATE/DELETE grants and retention, and copies that can drift from `change_requests`); a time
  window such as "decided in the last 7 days" (no state, but the panel could not be dismissed); `now()` as the cursor
  on dismiss (drops a decision committed while the user was reading); a cursor column on `change_requests` (the API
  would need UPDATE on the request table for a UI concern); e-mail to the requester (the ADR-041 outbox would fit, but
  in-app first).
- **Consequences:** no table, one nullable column and one grant. The count always matches `change_requests`. A decision
  committed with an earlier `reviewed_at` than one already shown (two decisions on the same user's requests committing
  out of order within moments) could be dismissed unseen — the same late-arrival problem as a watermark, accepted
  here. Not covered: e-mail to the requester, the intermediate "HOD approved" step, users who are not signed in.
