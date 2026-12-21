# Architecture

> Status labels: **[Implemented]**, **[Simulated]**, **[Planned]**. After Phase 2: synthetic data generators,
> the Databricks SQL generator, the `MetadataProvider` interface, the dictionary validator and the publisher are
> implemented; the only provider is the **[Simulated]** mock. Nothing has been executed against a real Databricks workspace yet
> (see [DATABRICKS_CAPABILITIES.md](DATABRICKS_CAPABILITIES.md)).

## 1. System context

```mermaid
flowchart LR
  subgraph Governance["Metadata governance flow"]
    BU[Business User] -->|upload| XLS[Data dictionary .xlsx]
    XLS --> VAL[Python validation]
    VAL --> WF[Approval workflow<br/>DRAFT→PENDING→APPROVED/REJECTED]
    WF -->|APPROVED| PUB[Publishing pipeline<br/>COMMENT ON TABLE/COLUMN]
  end

  subgraph UC["Unity Catalog (authoritative source)"]
    MP{{MetadataProvider}}
    MOCK[Mock UC provider<br/>local JSON snapshot]
    DBX[Databricks provider<br/>planned]
    MP --- MOCK
    MP -.- DBX
  end

  PUB --> MP
  MP -->|extract| SYNC[Sync pipeline<br/>hash diff · upsert · soft delete]
  SYNC --> PG[(PostgreSQL + pgvector)]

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
| Sync pipeline **[Planned, Phase 3]** | Python | UC → PostgreSQL full/incremental sync, reconciliation, deletion safeguard | Batch job |
| REST API **[Planned, Phase 4+]** | TypeScript (Express) | Catalog, search, workflow, auth, activity, recommendations, assistant endpoints | Node.js service |
| Frontend **[Planned, Phase 4+]** | TypeScript (React) | Catalog UI, upload, approvals, dashboard, assistant chat | Static SPA (Vite) |
| Recommendation engine **[Planned, Phase 7]** | Python (Pandas/NumPy/scikit-learn) | Compute recommendations, write `recommendation_results` | Batch job |
| Embedding + RAG **[Planned, Phase 8]** | Python (batch embeddings) + TypeScript (query path) | Build chunks, embed, store in pgvector, retrieve, generate answers | Batch + API |

**Why one API and batch Python jobs (not microservices):** the online path only needs to *read* precomputed
results quickly; heavy computation (validation, sync, model training, embeddings) is batch work — the same
split a Data Engineer knows from "Databricks jobs write tables, BI tools read them". See DECISIONS.md (ADR-003).

## 3. Key data flows

### 3.1 Governance: dictionary → approval → publish → sync
1. A user uploads an Excel dictionary. Validation produces errors or a change preview (MODIFIED/UNCHANGED rows).
2. Valid changes become change requests (`DRAFT`), submitted as `PENDING_APPROVAL`.
3. A Data Governance Officer approves or rejects (row-level lock / optimistic version check).
4. Approval moves the request to `APPROVED`; the publisher picks it up → `PUBLISHING` → `PUBLISHED` or `PUBLISH_FAILED` (retryable).
5. The sync pipeline re-reads UC so PostgreSQL reflects what is **actually** published (UC stays authoritative).

### 3.2 Behaviour → recommendations
Frontend events → API (identity from session) → `user_activity` → batch recommendation job → `recommendation_results` → API → UI.

### 3.3 RAG assistant
Metadata in PostgreSQL → documents per table/column → chunks → embeddings in `metadata_embeddings` (pgvector).
Question → embed → vector search **filtered by the user's permissions** → top-k chunks → LLM prompt with
citations → answer, or "insufficient information".

## 4. Database design (planned, Phase 3)

| Table | Purpose |
|---|---|
| `catalogs`, `schemas`, `metadata_tables`, `metadata_columns` | Serving copy of UC metadata, with `content_hash`, `is_deleted`, `last_synced_at` |
| `users`, `roles`, `user_roles` | Identity and RBAC (password hashes only) |
| `metadata_access_permissions` | Which roles/users can see which domains / sensitivity levels |
| `approval_requests`, `approval_history` | Workflow state + immutable state transitions |
| `metadata_publish_jobs` | Publishing attempts, results, retry counts |
| `metadata_sync_runs` | Sync run log, counts, status, last successful run |
| `user_activity` | Behaviour events |
| `recommendation_results` | Precomputed recommendations per user and strategy |
| `metadata_embeddings` | Chunk text, metadata reference, `vector` column (pgvector) |
| `audit_logs` | Append-only audit trail |

Detailed DDL, keys and indexes will be designed and documented in Phase 3.

## 5. Permission model (assumption, to be confirmed in Phase 5)

- Table-level metadata is visible to all authenticated users.
- Column metadata classified `RESTRICTED` (PII such as mobile number, email, date of birth, card last four
  digits) is visible only to Data Engineers, Data Governance Officers and Administrators, or via explicit grant.
- Search, recommendations and RAG retrieval apply the same filter **in the database query**, before ranking.

## 6. Synthetic data

See [SYNTHETIC_DATA.md](SYNTHETIC_DATA.md).
