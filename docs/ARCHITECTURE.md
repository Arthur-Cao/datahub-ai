# Architecture

> Status labels: **[Implemented]**, **[Simulated]**, **[Planned]**. After Phase 5a: synthetic data generators,
> the Databricks SQL generator, the `MetadataProvider` interface, the dictionary validator, the publisher, the
> PostgreSQL schema (migrations), governed definitions, the UC structure sync, reconciliation, the catalog REST API,
> the React catalog UI, and sign-in with role-based permissions are implemented; the approval workflow is next (5b);
> the only provider is the **[Simulated]** mock. Nothing has been executed against a real Databricks workspace yet
> (see [DATABRICKS_CAPABILITIES.md](DATABRICKS_CAPABILITIES.md)).

**Two sources of truth, by kind of metadata (ADR-018):**

| Metadata | Master | Written by | Analogy |
|---|---|---|---|
| Business definitions: business name, definition, domain, owner, sensitivity | **DataHub** (PostgreSQL `*_definitions`) | Dictionary upload / UI (approval from Phase 5) | Terraform configuration (desired state) |
| Structure: catalogs, schemas, tables, columns, types | **Unity Catalog** | Whoever creates tables in Databricks | Real infrastructure (actual state) |
| UC comments | Neither: a **publish target** | DataHub publisher only | `terraform apply` output |

## 1. System context

```mermaid
flowchart LR
  subgraph Governance["Metadata governance flow"]
    BU[Business User] -->|upload / UI| XLS[Data dictionary .xlsx]
    XLS --> VAL[Python validation]
    VAL --> WF[Approval workflow<br/>planned, Phase 5]
    WF -->|APPROVED| DEF[(Governed definitions<br/>master, PostgreSQL)]
    DEF --> PUB[Publishing pipeline<br/>COMMENT ON TABLE/COLUMN]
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
  DEF --- REC0[Reconciliation views<br/>IN_SYNC · NOT_PUBLISHED · DRIFTED<br/>UNDOCUMENTED · ORPHANED]
  PG --- REC0

  subgraph App["Application"]
    FE[React + Vite + TS] <--> API[Node.js / Express REST API]
    API <--> PG
  end

  FE -->|events| API
  API -->|user_activity| PG
  PG --> REC[Python recommendation engine<br/>rule → CF → semantic]
  REC -->|recommendation_results| PG
  PG --> EMB[Chunking + embedding]
  EMB -->|metadata_embeddings| PG
  API --> RAG[RAG assistant<br/>permission-aware retrieval → LLM]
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
| Publishing pipeline **[Implemented]** on the **[Simulated]** provider | Python | `datahub_ai/publishing/`: re-check current comment, skip unchanged (idempotent), detect conflicts, retry transient errors, JSON-lines run log; renders the equivalent Databricks SQL. Approval gate **[Planned, Phase 5]** | Library + CLI (`python -m datahub_ai publish [--apply]`) |
| PostgreSQL schema **[Implemented]** | SQL | `db/migrations/NNN_*.sql` applied by `datahub_ai/db/migrate.py` (checksums, one transaction, advisory lock); PostgreSQL 17 + pgvector 1.0.0 in Docker | `python -m datahub_ai db migrate` |
| Governed definitions **[Implemented]** | Python | `datahub_ai/definitions/`: master copy of business metadata, versioned per object; import = validate then upsert in one transaction. Approval **[Planned, Phase 5]** | `python -m datahub_ai definitions import` (bootstrap) |
| Sync pipeline **[Implemented]** on the **[Simulated]** provider | Python | `datahub_ai/sync/`: UC **structure** → `uc_*` tables; full + incremental (watermark with overlap), SHA-256 content hashes, soft delete/restore, mass-deletion guard, run log; never writes definitions or UC | `python -m datahub_ai sync` |
| Reconciliation **[Implemented]** | SQL views + Python | `catalog_table_entries` / `catalog_column_entries` compare definitions with UC comments | `python -m datahub_ai reconcile` |
| User accounts **[Implemented, Phase 5a]** | Python | `datahub_ai/auth/`: scrypt password hashes (ADR-027), load the synthetic users, set passwords (clears lockout, revokes sessions); every change audited | `python -m datahub_ai users load / set-password` |
| REST API — catalog **[Implemented, Phase 4a]**; auth **[Implemented, Phase 5a]**; workflow, activity, recommendations, assistant **[Planned]** | TypeScript (Express 5, `pg`, zod, helmet, cookie-parser) | `api/`: `POST /api/auth/login`, `/api/auth/logout`, `GET /api/auth/me`; `GET /api/catalog/overview`, `/api/search`, `/api/tables/:fullName`, `/api/sync-runs` (sign-in required); public `GET /api/health`. Server-side sessions (ADR-026), role permissions (ADR-028), viewer from the session with the permission filter in SQL (ADR-024); least-privilege DB role (ADR-023); binds 127.0.0.1 | Node.js service (`npm run dev:api`) |
| Frontend — catalog **[Implemented, Phase 4b]**; sign-in **[Implemented, Phase 5a]**; upload, approvals, assistant **[Planned]** | TypeScript (React 19, React Router, TanStack Query, Tailwind 4, Vite 8) | `web/`: login page (safe return path), user menu and sign-out, redirect to login when a session expires; catalog search with filters and pagination (state in the URL), table detail (approved definition vs UC comment, columns, restricted notes), governance overview (status counts, sync runs, failed-sync warning) | SPA; dev server on 127.0.0.1:5173 proxies `/api` to the API |
| Recommendation engine **[Planned, Phase 7]** | Python (Pandas/NumPy/scikit-learn) | Compute recommendations, write `recommendation_results` | Batch job |
| Embedding + RAG **[Planned, Phase 8]** | Python (batch embeddings) + TypeScript (query path) | Build chunks, embed, store in pgvector, retrieve, generate answers | Batch + API |

**Why one API and batch Python jobs (not microservices):** the online path only needs to *read* precomputed
results quickly; heavy computation (validation, sync, model training, embeddings) is batch work — the same
split a Data Engineer knows from "Databricks jobs write tables, BI tools read them". See DECISIONS.md (ADR-003).

## 3. Key data flows

### 3.1 Governance: dictionary → approval → definitions → publish → sync → reconcile
1. A user uploads an Excel dictionary (or edits in the UI). Validation produces errors or a change preview.
2. Valid changes become change requests (`DRAFT`), submitted as `PENDING_APPROVAL` **[Planned, Phase 5]**.
3. A Data Governance Officer approves or rejects (row-level lock / optimistic version check).
4. Approval writes the **governed definitions** (master) and queues publishing → `PUBLISHING` → `PUBLISHED` or
   `PUBLISH_FAILED` (retryable). In Phase 3 `definitions import` writes definitions directly (bootstrap, no approval).
5. The sync pipeline re-reads UC **structure and current comments**; the reconciliation views then show, per object,
   whether UC matches the governed definition. A direct edit in Databricks shows as `DRIFTED`; it is never copied
   back into the definitions — the fix is to publish again.

### 3.2 Behaviour → recommendations
Frontend events → API (identity from session) → `user_activity` → batch recommendation job → `recommendation_results` → API → UI.

### 3.3 RAG assistant
Metadata in PostgreSQL → documents per table/column → chunks → embeddings in `metadata_embeddings` (pgvector).
Question → embed → vector search **filtered by the user's permissions** → top-k chunks → LLM prompt with
citations → answer, or "insufficient information".

## 4. Database design

### 4.1 Implemented in Phase 3 (`db/migrations/001`–`005`)

| Object | Written by | Purpose / key points |
|---|---|---|
| `schema_migrations` | migration runner | Applied version, name, SHA-256 checksum |
| `metadata_sync_runs` | sync | One row per run (`RUNNING` → `SUCCEEDED`/`FAILED`/`ABORTED`), counts (JSONB), `watermark_before/after`, message |
| `uc_schemas`, `uc_tables`, `uc_columns` | sync only | UC **structure** (actual state): technical properties, current `uc_comment`, `content_hash`, `uc_last_altered`, `is_deleted`/`deleted_at`, `first_seen_at`, `last_changed_at`, `last_changed_run_id`. Unique natural keys (`full_name`); FK chain column → table → schema |
| `table_definitions`, `column_definitions` | definitions import (UI/approval later) | **Governed definitions** (master): business name, definition, domain, owner (tables), sensitivity (CHECK constraint), `source` (`BASELINE_IMPORT`/`UPLOAD`/`UI`), `version` |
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

### 4.4 Planned (later phases)

| Table | Purpose |
|---|---|
| `metadata_access_permissions` | Explicit per-user grants beyond the role (ADR-009) |
| `approval_requests`, `approval_history` | Workflow state + immutable state transitions |
| `metadata_publish_jobs` | Publishing attempts, results, retry counts; also lets reconciliation tell `DRIFTED` (UC edited) from "pending publish" (definition newer) |
| `user_activity` | Behaviour events |
| `recommendation_results` | Precomputed recommendations per user and strategy |
| `metadata_embeddings` | Chunk text, metadata reference, `vector` column (pgvector) |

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
