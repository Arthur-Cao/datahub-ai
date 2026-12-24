# Architecture

> Status labels: **[Implemented]**, **[Simulated]**, **[Planned]**. After Phase 9: synthetic data generators,
> the Databricks SQL generator, the `MetadataProvider` interface, the dictionary validator, the PostgreSQL schema
> (migrations), governed definitions, the UC structure sync, reconciliation, the catalog REST API and React UI, sign-in
> with role-based permissions, the change-request approval workflow, the publish job queue, behaviour tracking, batch
> recommendations (rules + item-item CF; semantic stage evaluated, not served), the RAG assistant (permission-filtered
> pgvector retrieval, extractive answers; mock or local MiniLM embeddings), Docker Compose packaging, Playwright E2E
> tests and a CI workflow (green on GitHub since 2026-12-24) are implemented. The only Unity Catalog provider is the
> **[Simulated]** mock and the default answerer is a **[Simulated]** extractive mock; an optional local LLM (Ollama) can
> rewrite an answer on request, under a validated citation contract (Phase 8c, ADR-038). Nothing has been executed against
> a real Databricks workspace yet (see [DATABRICKS_CAPABILITIES.md](DATABRICKS_CAPABILITIES.md)).

**Two sources of truth, by kind of metadata (ADR-018):**

| Metadata | Master | Written by | Analogy |
|---|---|---|---|
| Business definitions: business name, definition, domain, owner, sensitivity | **DataHub** (PostgreSQL `*_definitions`) | UI change requests with approval (Phase 5); dictionary import as bootstrap | Terraform configuration (desired state) |
| Structure: catalogs, schemas, tables, columns, types | **Unity Catalog** | Whoever creates tables in Databricks | Real infrastructure (actual state) |
| UC comments | Neither: a **publish target** | DataHub publish jobs only (ADR-030) | `terraform apply` output |

## 1. System context

```mermaid
flowchart LR
  subgraph Governance["Metadata governance flow"]
    BU[Business User] -->|upload / UI| XLS[Data dictionary .xlsx]
    XLS --> VAL[Python validation]
    VAL --> WF[Approval workflow<br/>UI: implemented 5b<br/>upload: planned]
    WF -->|APPROVED| DEF[(Governed definitions<br/>master, PostgreSQL)]
    WF -->|same transaction| JOBS[(metadata_publish_jobs<br/>outbox)]
    JOBS --> PUB[publish-approved batch job<br/>SKIP LOCKED · retry · COMMENT ON]
  end

  subgraph UC["Unity Catalog (authoritative for structure)"]
    MP{{MetadataProvider}}
    MOCK[Mock UC provider<br/>local JSON snapshot]
    DBX[Databricks provider<br/>planned]
    MP --- MOCK
    MP -.- DBX
  end

  PUB -->|comments = publish target| MP
  MP -->|structure + current comments| SYNC[Sync pipeline<br/>watermark · hash diff · soft delete · guard]
  SYNC --> PG[(PostgreSQL + pgvector<br/>uc_* tables)]
  DEF --- REC0[Reconciliation views<br/>IN_SYNC · PENDING_PUBLISH · NOT_PUBLISHED<br/>DRIFTED · UNDOCUMENTED · ORPHANED]
  PG --- REC0

  subgraph App["Application"]
    FE[React + Vite + TS] <--> API[Node.js / Express REST API]
    API <--> PG
  end

  FE -->|events · identity from session| API
  API -->|user_activity<br/>recent · popular| PG
  PG --> REC[Python recommendation batch job<br/>rule + item CF hybrid · semantic evaluated, not served]
  REC -->|recommendation_results| PG
  PG --> EMB[Python rag index<br/>chunks · mock or local MiniLM embedding · incremental]
  EMB -->|metadata_chunks · pgvector HNSW| PG
  API --> RAG[RAG assistant<br/>permission filter in SQL → extractive answer<br/>optional local LLM summary]
  RAG <--> PG
```

## 2. Component responsibilities

| Component | Language | Responsibility | Runs as |
|---|---|---|---|
| Synthetic data generators **[Implemented]** | Python | Deterministic fictional datasets from one catalog spec | CLI |
| Databricks SQL generator **[Implemented]** · execution **[Not yet run]** | Python → SQL | `scripts/databricks/generate_sql.py` writes `databricks/sql/` from the spec: catalog, schemas, Delta tables (no comments), sample rows, verification queries | CLI; scripts run manually in Databricks |
| Identifier/escaping helpers **[Implemented]** | Python | `datahub_ai/metadata/identifiers.py`: allow-list validation, backtick quoting, backslash escaping of string literals | Library |
| `MetadataProvider` **[Implemented]** | Python | `datahub_ai/metadata/provider.py`: list catalogs/schemas/tables, get table with columns, set table/column comment | Library |
| Mock UC provider **[Simulated]** | Python | `datahub_ai/metadata/mock_provider.py`: JSON snapshot in `local_data/mock_uc/`, atomic writes, `last_altered` tracking; seeded by `scripts/metadata/init_mock_uc.py` | Library |
| Databricks provider **[Planned]** | Python | Same interface over the SQL Statement Execution API, after the capability checks pass | Library |
| Ingestion/validation **[Implemented]** | Python (openpyxl) | `datahub_ai/ingestion/`: read the Excel dictionary with Excel row numbers, validate (14 error codes), compute the MODIFIED/UNCHANGED change preview via `MetadataProvider` | Library + CLI (`python -m datahub_ai validate`), later called by the API |
| Publish jobs **[Implemented, Phase 5c]** on the **[Simulated]** provider | Python | `datahub_ai/publishing/jobs.py`: claim due jobs with `FOR UPDATE SKIP LOCKED`, skip superseded versions and unchanged comments, write the approved text (keeping the replaced comment), back off on transient errors, mark the change request PUBLISHED / PUBLISH_FAILED, audit; then an incremental sync (ADR-030) | `python -m datahub_ai publish-approved`; `publish-jobs enqueue-unsynced` |
| Dictionary preview **[Implemented]** | Python | `datahub_ai/publishing/publisher.py`: what a data dictionary would change in UC, with the equivalent Databricks SQL (dry run only; `--apply` retired in 5c) | `python -m datahub_ai publish <file>` |
| PostgreSQL schema **[Implemented]** | SQL | `db/migrations/NNN_*.sql` applied by `datahub_ai/db/migrate.py` (checksums, one transaction, advisory lock); PostgreSQL 17 + pgvector 1.0.0 in Docker | `python -m datahub_ai db migrate` |
| Governed definitions **[Implemented]** | Python | `datahub_ai/definitions/`: master copy of business metadata, versioned per object; import = validate then upsert in one transaction (bootstrap); UI changes arrive only through approved change requests **[Implemented, Phase 5b]** | `python -m datahub_ai definitions import` (bootstrap) |
| Sync pipeline **[Implemented]** on the **[Simulated]** provider | Python | `datahub_ai/sync/`: UC **structure** → `uc_*` tables; full + incremental (watermark with overlap), SHA-256 content hashes, soft delete/restore, mass-deletion guard, run log; never writes definitions or UC | `python -m datahub_ai sync` |
| Reconciliation **[Implemented]** | SQL views + Python | `catalog_table_entries` / `catalog_column_entries` compare definitions with UC comments | `python -m datahub_ai reconcile` |
| Sample change requests **[Implemented, Phase 5b]** | Python | `datahub_ai/workflow/`: load the open (DRAFT/PENDING_APPROVAL) sample requests, based on the current definitions; rule-breaking rows are skipped and reported | `python -m datahub_ai change-requests load-sample` |
| HR hierarchy **[Implemented, Phase 10a; data Simulated]** | Python | `datahub_ai/hr/`: validate and load `hr_employees.csv` (one root, no cycles, known managers), replaced in one transaction, audited; the API resolves each requester's head of department from it (ADR-040) | `python -m datahub_ai hr load` |
| E-mail sender **[Implemented, Phase 10b; delivery Simulated]** | Python | `datahub_ai/notifications/`: claim queued e-mails (`SKIP LOCKED`), send with `smtplib` to the local Mailpit only, retry with backoff, audit; template without definition text (ADR-041) | `python -m datahub_ai emails send` |
| User accounts **[Implemented, Phase 5a]** | Python | `datahub_ai/auth/`: scrypt password hashes (ADR-027), load the synthetic users, set passwords (clears lockout, revokes sessions); every change audited | `python -m datahub_ai users load / set-password` |
| REST API — catalog **[Implemented, Phase 4a]**; auth **[Implemented, Phase 5a]**; workflow **[Implemented, Phase 5b]**; publish queue **[Implemented, Phase 5c]**; activity **[Implemented, Phase 6]**; recommendations **[Implemented, Phase 7]**; assistant **[Implemented, Phase 8a — mock embeddings and answerer: Simulated]** | TypeScript (Express 5, `pg`, zod, helmet, cookie-parser) | `api/`: `POST /api/auth/login`, `/api/auth/logout`, `GET /api/auth/me`; `GET /api/catalog/overview`, `/api/search`, `/api/tables/:fullName`, `/api/sync-runs`; `GET/POST /api/change-requests`, `GET/PATCH /api/change-requests/:id`, `POST …/:id/submit|withdraw|approve|reject`, `GET /api/notifications` (HOD and review queue counts, decisions on the user's own requests, ADR-039/040/042), `POST /api/notifications/decisions/seen`, list scopes `mine|hod|review|all`, `GET /api/audit-logs`, `GET /api/publish-jobs`, `POST /api/publish-jobs/:id/retry`; `POST /api/activity`, `GET /api/activity/recent`, `/api/activity/popular`, `GET /api/recommendations`, `POST /api/assistant/ask` (sign-in required); public `GET /api/health`. Workflow state machine and transactions (ADR-029). Server-side sessions (ADR-026), role permissions (ADR-028), viewer from the session with the permission filter in SQL (ADR-024); least-privilege DB role (ADR-023); binds 127.0.0.1 | Node.js service (`npm run dev:api`) |
| Frontend — catalog **[Implemented, Phase 4b]**; sign-in **[Implemented, Phase 5a]**; change requests and approvals **[Implemented, Phase 5b]**; behaviour tracking **[Implemented, Phase 6]**; recommendations **[Implemented, Phase 7]**; assistant page **[Implemented, Phase 8a]**; upload **[Planned]** | TypeScript (React 19, React Router, TanStack Query, Tailwind 4, Vite 8) | `web/`: login page (safe return path), user menu and sign-out, redirect to login when a session expires; propose-change form, my requests / review queue, request detail with field diff, approve/reject/withdraw and history (5b); publish status on the request and a Publishing page with retry for DGO/Admin (5c); fire-and-forget tracking of searches, table and column views, "Recently viewed" and "Popular datasets" panels on the catalog start page (6); "Recommended for you" with reasons, clicks tracked (7); Assistant page: question, answer, linked sources, "Simulated" label (8a); catalog search with filters and pagination (state in the URL), table detail (approved definition vs UC comment, columns, restricted notes), governance overview (status counts, sync runs, failed-sync warning) | SPA; dev server on 127.0.0.1:5173 proxies `/api` to the API |
| Recommendation engine **[Implemented, Phase 7]**; semantic stage **[Implemented, Phase 8b — evaluated, not served]** | Python (pandas, NumPy) | `datahub_ai/recommendations/`: user × table weights with decay, RULE (department ≥ 2 colleagues, domain share), item-item cosine CF, HYBRID with cold-start fallback, 14-day exclusion, structured reasons; time-split evaluation against RANDOM/POPULAR; writes `recommendation_results` / `recommendation_runs` (ADR-032); SEMANTIC / HYBRID_SEM from table-chunk embeddings, weight chosen on a validation window (ADR-034) | `python -m datahub_ai recommendations generate`; `recommendations evaluate` |
| Metadata assistant (RAG) **[Implemented, Phase 8a]**; local embedding model **[Implemented, Phase 8b, opt-in]**; mock embedding (default) and answerer are **[Simulated]**; local LLM summary **[Implemented, Phase 8c, opt-in]** | Python (batch index, onnxruntime) + TypeScript (query path, onnxruntime-node) | `datahub_ai/rag/`: one chunk per table and column, mock feature-hashing embedding (384 dims), incremental index by content hash, HNSW rebuild for large changes; `api/src/assistant/`: the same embedder in TypeScript (shared test fixture), permission-filtered pgvector search with iterative scan, extractive answerer (ANSWER / CLARIFY / NO_ANSWER) with citations, evaluation on dataset F (ADR-033); `EMBEDDING_PROVIDER=local`: all-MiniLM-L6-v2 (ONNX, pinned and checksum-verified files) in both runtimes, model guard (503 when the index has another model) (ADR-034); `LLM_PROVIDER=ollama`: `llm.ts` prompt from the cited chunks only, output validator, fail-closed fallback, local-URL check (ADR-038) | `python -m datahub_ai rag model download`; `rag index`; `POST /api/assistant/ask`; `POST /api/assistant/summarize`; `npm run rag:eval -w api`; `npm run llm:eval -w api` |

**Packaging (Phase 9a, ADR-035):** `docker compose --profile app up` runs the same split in containers — `postgres`;
a one-off `init` (jobs image: migrations, API role, sample data into an empty database, sync, RAG index); `app` (the
compiled API serving the built UI on one origin, port 127.0.0.1:8080, `datahub_api` login only); `jobs` on demand
(`docker compose run --rm jobs <command>`). Development keeps `npm run dev` with only PostgreSQL in Docker.

**Why one API and batch Python jobs (not microservices):** the online path only needs to *read* precomputed
results quickly; heavy computation (validation, sync, model training, embeddings) is batch work — the same
split a Data Engineer knows from "Databricks jobs write tables, BI tools read them". See DECISIONS.md (ADR-003).

## 3. Key data flows

### 3.1 Governance: dictionary → approval → definitions → publish → sync → reconcile
1. A user proposes a change in the UI **[Implemented, 5b]** (Excel upload into requests **[Planned]**).
2. The proposal becomes a change request (`DRAFT`). On submit the API looks up the requester's head of department
   (HOD) in `hr_employees` and stores it on the request: `PENDING_HOD_APPROVAL` **[Implemented, 10a; HR data
   Simulated]**. The same transaction queues an e-mail to the HOD in `email_outbox`; `emails send` delivers it to the
   local mail catcher **[Implemented, 10b; delivery Simulated]** (ADR-041). The HOD approves (→ `PENDING_APPROVAL`) or
   rejects (ADR-040).
3. A Data Governance Officer other than the requester and the HOD approves or rejects (row lock, optimistic version check,
   `base_version` staleness check — ADR-029) **[Implemented, 5b]**. The requester sees each decision on the start page
   until they dismiss it (derived; only a read cursor is stored) **[Implemented, 10c]** (ADR-042).
4. Approval writes the **governed definitions** (master) and a **publish job** in the same transaction (outbox)
   **[Implemented, 5b/5c]**; the object shows `PENDING_PUBLISH`. `definitions import` still writes definitions directly
   (bootstrap, no approval); `publish-jobs enqueue-unsynced` queues them.
5. The `publish-approved` batch job writes the approved text to UC (`SKIP LOCKED`, backoff, `FAILED` after 5 attempts,
   retry by a DGO/Admin) and moves the request to `PUBLISHED` / `PUBLISH_FAILED` **[Implemented, 5c, Simulated UC]**.
6. The sync pipeline re-reads UC **structure and current comments**; the reconciliation views then show, per object,
   whether UC matches the governed definition. A direct edit in Databricks shows as `DRIFTED`; it is never copied
   back into the definitions — the fix is to publish again.

Change-request states (`api/src/workflow/stateMachine.ts`, publishing outcomes from `datahub_ai/publishing/jobs.py`):

```mermaid
stateDiagram-v2
  [*] --> DRAFT: requester creates
  DRAFT --> DRAFT: edit (requester)
  DRAFT --> PENDING_HOD_APPROVAL: submit (requester)<br/>HOD from the HR hierarchy, stored
  DRAFT --> PENDING_APPROVAL: submit at the top of the organisation
  DRAFT --> WITHDRAWN: withdraw (requester)
  PENDING_HOD_APPROVAL --> PENDING_APPROVAL: approve (the assigned HOD)
  PENDING_HOD_APPROVAL --> REJECTED: reject (HOD, comment required)
  PENDING_HOD_APPROVAL --> WITHDRAWN: withdraw (requester)
  PENDING_APPROVAL --> WITHDRAWN: withdraw (requester)
  PENDING_APPROVAL --> APPROVED: approve (DGO, not the requester or the HOD)<br/>definition + publish job, one transaction
  PENDING_APPROVAL --> REJECTED: reject (DGO, comment required)
  APPROVED --> PUBLISHED: publish-approved job
  APPROVED --> PUBLISH_FAILED: 5 failed attempts
  PUBLISH_FAILED --> PUBLISHED: retry by DGO/Admin
  REJECTED --> [*]
  WITHDRAWN --> [*]
  PUBLISHED --> [*]
```

### 3.2 Behaviour → recommendations
Frontend events → API (identity from session) → `user_activity` **[Implemented, 6]** → batch recommendation job →
`recommendation_results` → API → UI **[Implemented, 7]**; semantic similarity **[Implemented, 8b — evaluated, not served]**.

1. The UI sends `POST /api/activity` with `{ actionType, fullName | keyword }` and `keepalive`; failures are ignored.
   Table and column views are sent when the table page loads; a search once its term has been stable for 1.5 s.
2. The API takes the user from the session, validates the body (strict zod), checks the object exists, drops a
   RESTRICTED column view by someone who may not read it, and inserts unless the same event was recorded in the last
   30 s (per-user advisory lock). `204` in every accepted case (ADR-031).
3. `GET /api/activity/recent` returns the caller's own recently viewed tables; `GET /api/activity/popular` returns
   tables ranked by distinct viewers in the last N days (≥ 2 viewers), cached 60 s in the API.
4. Sample behaviour (`activity load-sample`) and retention (`activity purge`) are Python CLI jobs.
5. `recommendations generate` reads behaviour, users and existing tables, scores HYBRID (0.7 item CF + 0.3 rules; rules
   only for users with < 5 events), excludes tables used in the last 14 days, and replaces the served top-5 per user in
   one transaction. `GET /api/recommendations` returns the caller's own rows joined with the catalog; a click in the UI
   is tracked as `CLICK_RECOMMENDATION` and feeds the next run (ADR-032).
6. `recommendations evaluate` measures the strategies on a time-based hold-out (docs/EVALUATION.md).

### 3.3 RAG assistant (Phase 8a, ADR-033)
1. `rag index` (Python batch) builds one chunk per non-ORPHANED table and column from the catalog views: name, business
   name, approved definition, table context; a table chunk lists only its **non-restricted** column names. Each chunk
   carries `restricted` (column sensitivity RESTRICTED). Only chunks whose content hash changed are re-embedded; objects
   gone from UC are deleted; when ≥ 20 % of the rows change, the HNSW index is rebuilt instead of updated.
2. `POST /api/assistant/ask` (session required): the question is embedded with the TypeScript twin of the embedder →
   pgvector cosine search with `WHERE NOT restricted OR <viewer may see restricted>` **inside the query** (HNSW iterative
   scan keeps the top-k full after filtering) → top 8 chunks.
3. The extractive answerer returns ANSWER (quotes up to 3 approved definitions with numbered citations), CLARIFY (close
   matches in ≥ 3 tables) or NO_ANSWER (best score below the threshold). No LLM in 8a; nothing is generated, so nothing
   can be invented. Audit row `ASSISTANT_ASKED` with the behaviour and citation count only, never the question.
4. Phase 8b: with `EMBEDDING_PROVIDER=local` both sides use all-MiniLM-L6-v2 (Python `onnxruntime` for chunks, Node.js
   `onnxruntime-node` for questions; shared fixture with a tolerance). The model name is stored per chunk; the API
   refuses (503) to search an index built with a different model (ADR-034).
5. Phase 8c (opt-in, `LLM_PROVIDER=ollama`): "Write a summary" calls `POST /api/assistant/summarize` with the same
   question. The API repeats steps 2–3 from the session; only for ANSWER it sends the cited chunks (numbered,
   delimited, markup stripped) to Ollama on this machine. `validateOutput` checks citations, links, length, sentence
   content and that every identifier comes from a source the sentence cites; on any failure, timeout or BUSY the
   response has `generation.text = null` and the UI keeps the extractive answer. Audit `ASSISTANT_SUMMARIZED` has
   status, model and timing only (ADR-038).

```mermaid
sequenceDiagram
  actor U as User (browser)
  participant A as Express API
  participant E as Embedder (mock or ONNX)
  participant P as PostgreSQL + pgvector
  U->>A: POST /api/assistant/ask {question} + session cookie
  A->>P: session lookup → viewer (role → canSeeRestricted)
  A->>E: embed(question)
  E-->>A: 384-dim unit vector
  A->>P: SELECT … WHERE embedding_model = $model<br/>AND (NOT restricted OR $canSeeRestricted)<br/>ORDER BY embedding <=> $vector LIMIT 8 (HNSW, iterative scan)
  P-->>A: top 8 authorised chunks
  A->>A: extractive answerer: ANSWER / CLARIFY / NO_ANSWER + citations
  A->>P: audit ASSISTANT_ASKED (behaviour and citation count — never the question)
  A-->>U: answer, citations, embedding label
```

## 4. Database design

Main tables and relationships (views, run logs and indexes omitted; full list in 4.1–4.9):

```mermaid
erDiagram
  uc_schemas ||--o{ uc_tables : contains
  uc_tables ||--o{ uc_columns : contains
  table_definitions |o--o| uc_tables : "reconciled by full_name"
  column_definitions |o--o| uc_columns : "reconciled by full_name"
  users ||--o{ user_sessions : has
  users ||--o{ change_requests : requests
  users |o--o{ change_requests : reviews
  users |o--o{ change_requests : "approves as HOD"
  users |o--o| hr_employees : "HR record"
  hr_employees |o--o{ hr_employees : "reports to"
  change_requests ||--o{ approval_history : "state changes"
  change_requests |o--o{ metadata_publish_jobs : "outbox job"
  change_requests ||--o{ email_outbox : "HOD e-mail"
  change_requests |o--o{ table_definitions : "last approved change"
  change_requests |o--o{ column_definitions : "last approved change"
  users ||--o{ user_activity : generates
  recommendation_runs ||--o{ recommendation_results : produces
  users ||--o{ recommendation_results : receives
  users |o--o{ audit_logs : "actor (NULL = batch job)"
  metadata_chunks }o--|| uc_tables : "chunk per table or column"
```

### 4.1 Implemented in Phase 3 (`db/migrations/001`–`005`)

| Object | Written by | Purpose / key points |
|---|---|---|
| `schema_migrations` | migration runner | Applied version, name, SHA-256 checksum |
| `metadata_sync_runs` | sync | One row per run (`RUNNING` → `SUCCEEDED`/`FAILED`/`ABORTED`), counts (JSONB), `watermark_before/after`, message |
| `uc_schemas`, `uc_tables`, `uc_columns` | sync only | UC **structure** (actual state): technical properties, current `uc_comment`, `content_hash`, `uc_last_altered`, `is_deleted`/`deleted_at`, `first_seen_at`, `last_changed_at`, `last_changed_run_id`. Unique natural keys (`full_name`); FK chain column → table → schema |
| `table_definitions`, `column_definitions` | definitions import (bootstrap), approval (5b) | **Governed definitions** (master): business name, definition, domain, owner (tables), sensitivity (CHECK constraint), `source` (`BASELINE_IMPORT`/`UPLOAD`/`UI`), `version` |
| `definition_import_runs` | definitions import | Each import (`SUCCEEDED`/`REJECTED`), counts, error count |
| `catalog_table_entries`, `catalog_column_entries` (views) | — | `FULL OUTER JOIN` of UC structure and definitions on `full_name`, with `sync_status` |

Definitions are joined to UC objects by **name, not by foreign key**: a definition must survive its UC object
disappearing (it is then `ORPHANED`), and the two sides are written by different processes.

### 4.2 Added in Phase 4 (`006`–`008`)

| Object | Purpose / key points |
|---|---|
| `catalog_search` (materialized view, v2 in `008`) | One row per table/column for the API: definitions, domain/owner (inherited by columns), sensitivity, `sync_status`, pre-lowered `search_name`, `search_definition_all`, `search_definition_public` (NULL for RESTRICTED columns). Refreshed `CONCURRENTLY` by sync and definitions import inside their transactions (ADR-022) |
| Indexes on `catalog_search` | Unique `full_name` (needed for concurrent refresh); `pg_trgm` GIN on the three search columns; B-tree on the result order `(object_type DESC, full_name)`; filter and table-detail B-trees (ADR-025) |
| `datahub_readonly` role (`007`) | NOLOGIN group with `SELECT` on `catalog_search`, the reconciliation views and `metadata_sync_runs`; the API's login role is a member (ADR-023) |

### 4.3 Added in Phase 5a (`009`)

| Object | Purpose / key points |
|---|---|
| `users` | One row per person: username, department, one role (CHECK), scrypt `password_hash` (never the password), `is_active`, `failed_login_count`, `locked_until`, `last_login_at`. Written by the Python CLI; the API may only update the lockout/last-login columns |
| `user_sessions` | Server-side sessions: SHA-256 of the cookie token (unique), user, `expires_at`, `revoked_at` |
| `audit_logs` | Append-only trail (actor, action, entity, JSONB details); triggers reject UPDATE, DELETE and TRUNCATE, even by the owner |
| `datahub_workflow` role | NOLOGIN group with column-level write grants for the API (ADR-023 update); no DELETE anywhere |

### 4.4 Added in Phase 5b (`010`)

| Object | Purpose / key points |
|---|---|
| `change_requests` | One proposal for one table/column: `base_version`, `current_values` and `proposed_values` (JSONB), status, requester, reviewer, `version` (optimistic lock), `external_ref` (sample data). CHECKs: no self-review, reviewed states have a reviewer, submitted states have `submitted_at`. Partial unique index: one `PENDING_APPROVAL` per object |
| `approval_history` | Immutable state transitions (trigger rejects UPDATE/DELETE/TRUNCATE) |
| `*_definitions.last_change_request_id` | Which approved request last changed a definition |
| `refresh_catalog_search()` | `SECURITY DEFINER` function so the API can refresh the view without owning it (ADR-029) |

### 4.5 Added in Phase 5c (`011`)

| Object | Purpose / key points |
|---|---|
| `metadata_publish_jobs` | One job per approved definition version: status (`PENDING`/`PUBLISHED`/`SKIPPED_UNCHANGED`/`SUPERSEDED`/`FAILED`), `attempts`, `next_attempt_at` (backoff), `last_error`, `previous_comment` (replaced UC text), link to the change request. Partial unique index: one `PENDING` job per object; partial queue index on `next_attempt_at` (ADR-030) |
| Reconciliation views (replaced in place) | New status `PENDING_PUBLISH`: the definition differs from UC but a job is queued |

### 4.6 Added in Phase 6 (`012`)

| Object | Purpose / key points |
|---|---|
| `user_activity` | One behaviour event: user (FK), `action_type` (`SEARCH`/`VIEW_TABLE`/`VIEW_COLUMN`/`CLICK_RECOMMENDATION`), catalog/schema/table/column names, normalised `search_keyword`, `occurred_at`, `source` (`UI`/`SAMPLE`), `external_ref` (sample event id, unique). Per-type CHECKs; indexes `(user_id, occurred_at DESC)` and `(action_type, occurred_at)`. API: `SELECT, INSERT` only; deletions only by `activity purge` (ADR-031) |

### 4.7 Added in Phase 7 (`013`)

| Object | Purpose / key points |
|---|---|
| `recommendation_runs` | One row per batch run: `GENERATE` or `EVALUATE`, `as_of`, parameters and metrics (JSONB) |
| `recommendation_results` | Top-K tables per user from the latest `GENERATE` run (replaced in one transaction): rank, table, score, strategy, `reason_code` + `reason_table` / `reason_domain` (CHECKs keep them consistent). API: `SELECT` only, own rows (ADR-032) |

### 4.8 Added in Phase 8a (`014`)

| Object | Purpose / key points |
|---|---|
| `metadata_chunks` | One row per table/column chunk: `object_type`, `full_name` (unique together), `table_full_name`, business name and definition (for citations), `restricted` (CHECK: tables never restricted), `content`, `content_hash`, `embedding_model`, `embedding vector(384)`; HNSW index (`vector_cosine_ops`). API: `SELECT` only (ADR-033) |

### 4.9 Added in Phase 8b (`015`)

| Object | Purpose / key points |
|---|---|
| `recommendation_results` (constraints) | Strategy `SEMANTIC` and reason `SIMILAR_CONTENT` (with its source table) allowed; the reason-table CHECK now covers both similarity reasons (ADR-034) |

### 4.10 Added in Phase 10a (`016`)

| Object | Purpose / key points |
|---|---|
| `hr_employees` | HR hierarchy snapshot (simulated): employee, optional portal `user_id`, `reports_to`, `is_department_head`. API: SELECT only |
| `change_requests` (HOD columns) | `hod_user_id`, `hod_routing` (`DEPARTMENT_HEAD`/`NEXT_HEAD_UP`/`TOP_OF_ORGANISATION`), `hod_approved_at`, `hod_comment`; status `PENDING_HOD_APPROVAL`. CHECKs: HOD ≠ requester, final approver ≠ HOD, stage consistency. One open request per object across both pending states; partial index for the HOD queue (ADR-040) |

### 4.11 Added in Phase 10b (`017`)

| Object | Purpose / key points |
|---|---|
| `email_outbox` | Queued e-mails: kind, change request, recipient user id, status (`PENDING`/`SENDING`/`SENT`/`FAILED`/`SKIPPED`), attempts, backoff, lease (`claimed_at`). No address or body stored. One per request and kind. API: SELECT, INSERT only (ADR-041) |

### 4.12 Added in Phase 10c (`018`)

| Object | Purpose / key points |
|---|---|
| `users.decisions_seen_at` | Read cursor of decision notifications: decisions on the user's own requests with a later `reviewed_at` are shown. Moved forward only, never past now. API: column-level SELECT, UPDATE (ADR-042) |

### 4.13 Planned (later phases)

| Table | Purpose |
|---|---|
| `metadata_access_permissions` | Explicit per-user grants beyond the role (ADR-009) |

Tables are created by the migration of the phase that first needs them (no empty tables for future phases).

## 5. Authentication and permission model (confirmed in Phase 5a)

- Every endpoint except `/api/health` and login requires a signed-in user. Identity comes only from the server-side
  session (ADR-026); no header, parameter or body field can change it.
- Table-level metadata is visible to all authenticated users.
- Column metadata classified `RESTRICTED` (PII such as mobile number, email, date of birth, card last four
  digits) is visible only to Data Engineers, Data Governance Officers and Administrators (explicit grants planned).
- Search, recommendations and RAG retrieval apply the same filter **in the database query**, before ranking.
- Actions follow the role permission matrix with separation of duties (ADR-028): only Data Governance Officers
  approve, never their own requests.

## 6. Synthetic data

See [SYNTHETIC_DATA.md](SYNTHETIC_DATA.md).

## 7. Deployment, tests and CI (Phase 9)

Docker Compose (ADR-035): `docker compose up` = PostgreSQL only (development); `--profile app` adds the rest.

```mermaid
flowchart LR
  B[Browser] -->|http://127.0.0.1:8080| APP
  subgraph Compose["docker compose --profile app (all ports on 127.0.0.1)"]
    PGc[(postgres<br/>pgvector image · named volume)]
    INIT[init · jobs image<br/>migrate · API role · sample data if empty<br/>sync · rag index] -->|owner login| PGc
    APP[app · Node image, non-root<br/>API + built UI, same origin] -->|datahub_api login only| PGc
    JOBS[jobs · on demand<br/>docker compose run --rm jobs …] -->|owner login| PGc
    MAIL[mailpit · local mail catcher<br/>SMTP 1025 · UI 8025 · no relay]
    JOBS -->|emails send · SMTP| MAIL
  end
  INIT -.->|completed successfully| APP
  LD[(local_data/<br/>simulated UC)] --- INIT
  LD --- JOBS
  M[(models/ read-only<br/>optional MiniLM)] --- APP
```

Test layers: pytest (Python jobs and the database), Vitest + supertest (API against a real PostgreSQL), Vitest +
Testing Library (pages with a mocked API), Playwright (10 browser journeys against the production build, ADR-036).

```mermaid
flowchart LR
  PUSH[push / pull request] --> T & D
  subgraph T["job tests (one runner, sequential)"]
    direction TB
    S[(pgvector + Mailpit services)] --- T1[typecheck] --> T2[pytest] --> T3[API tests] --> T4[web tests] --> T5[npm audit] --> T6[Playwright E2E]
  end
  subgraph D["job docker"]
    D1[compose build + up --wait] --> D2[smoke: health · deep link · sign-in · 401] --> D3[down -v]
  end
```

The CI workflow (ADR-037) runs on every push to `main` on GitHub; it has been green since 2026-12-24.
