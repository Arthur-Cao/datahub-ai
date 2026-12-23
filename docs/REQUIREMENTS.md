# Requirements

## 1. Business context

A fictional e-commerce enterprise manages its analytical data in Databricks Unity Catalog under the catalog
`ecommerce_dev`, with six data domains: **Customer, Sales, Finance, Product, Inventory, Logistics**.

Actors:

| Role | Needs |
|---|---|
| Business User | Find datasets, understand definitions, propose definition changes |
| Data Engineer | Maintain metadata, run ingestion/publishing/sync pipelines |
| Data Governance Officer | Review and approve/reject metadata changes; see restricted metadata |
| Administrator | Manage users, roles, permissions; monitor platform health |

## 2. Business problems (BP)

| ID | Problem |
|---|---|
| BP1 | Difficulty discovering relevant datasets |
| BP2 | Difficulty understanding table and column business definitions |
| BP3 | Manual, inefficient data dictionary maintenance |
| BP4 | No streamlined metadata approval workflow |
| BP5 | No personalised dataset recommendations |
| BP6 | Datasets cannot be discovered using natural language |
| BP7 | Metadata retrieval from analytical platforms is too slow for interactive applications |

## 3. Functional requirements

| ID | Module | Requirement (summary) | Addresses |
|---|---|---|---|
| FR1 | Metadata catalog | Browse catalogs/schemas/tables/columns; search names and definitions; filter by domain, schema, sensitivity; show ownership and last sync time; list objects missing definitions; pagination + indexes | BP1, BP2, BP7 |
| FR2 | Data dictionary ingestion | Upload Excel; validate format, required fields, duplicates, existence, data types; compare with current UC comments; preview changes; error report; never publish unapproved changes | BP3 |
| FR3 | Approval workflow | States `DRAFT → PENDING_HOD_APPROVAL → PENDING_APPROVAL → APPROVED/REJECTED` (head of department from the HR hierarchy first, Phase 10a, ADR-040), then `APPROVED → PUBLISHING → PUBLISHED/PUBLISH_FAILED`; RBAC; comments; history; retry failed publishing; audit trail; transactions and concurrency control | BP4 |
| FR4 | UC publishing | Python/PySpark pipeline using `COMMENT ON TABLE/COLUMN`; safe identifiers; string escaping; validation before execution; skip unchanged; retries; logging; result reporting; idempotent | BP3, BP4 |
| FR5 | Metadata synchronisation | Extract from UC information_schema/APIs; full + incremental (snapshot/hash) load; upsert; deleted-object handling; reconciliation; mass-deletion safeguard; sync logging; last-success tracking | BP7 |
| FR6 | Behaviour tracking | Capture searches, table/column views, recommendation clicks via API; identity from session; minimal data | BP5 |
| FR7 | Recommendations | Stage 1 rule-based; Stage 2 collaborative filtering with cold start; Stage 3 semantic (pgvector); held-out evaluation (Precision@K, Recall@K, CTR); permission-aware | BP5 |
| FR8 | RAG assistant | Document construction, chunking, embeddings, pgvector search, LLM answer with citations, insufficient-information handling, permission-aware retrieval, re-embedding on change, deletion of stale embeddings; no SQL execution or metadata modification | BP2, BP6 |
| FR9 | Admin dashboard | Object counts, completeness %, pending approvals, publish failures, sync status, popular datasets, recommendation engagement | All |
| FR10 | Testing & deployment | Unit, API, DB, pipeline, Playwright E2E tests; recommendation and RAG evaluation; GitHub Actions; Docker after local success; Windows instructions | — |

## 4. Non-functional requirements

| ID | Category | Requirement |
|---|---|---|
| NFR1 | Performance | Catalog search API p95 < 300 ms on the synthetic dataset (local) |
| NFR2 | Security | No secrets in Git; parameterised SQL; no plaintext passwords; RBAC enforced server-side; identity from session |
| NFR3 | Governance | Every metadata change is approved, audited and traceable to a requester and approver |
| NFR4 | Reliability | Publishing and sync are idempotent and retryable; sync never mass-deletes on incomplete extraction |
| NFR5 | Reproducibility | Synthetic data is deterministic for a given seed |
| NFR6 | Cost | Development uses free/local/mock providers; paid services only with explicit approval |
| NFR7 | Portability | Runs on Windows with documented setup; Unity Catalog provider replaceable without redesign |
| NFR8 | Honesty | Documentation distinguishes implemented, simulated and planned features |
| NFR9 | Privacy | Behaviour tracking stores only what recommendations need; no business records in the serving DB |

## 5. Acceptance criteria

Phase-level acceptance criteria are defined in [PROJECT_PLAN.md](PROJECT_PLAN.md). Feature-level acceptance
criteria are added to this document when each phase is planned in detail.

### Phase 0 — synthetic data (detailed)

1. Generator runs with one command and produces datasets A–F.
2. Re-running with the same seed produces byte-identical files.
3. Volumes: 16 tables (10–20 columns each), 50 users, ~10,000 events (±5%), 100 approval requests, ≥ 50 RAG questions.
4. Referential integrity across all datasets and the catalog spec.
5. Workflow rules hold (approvers are Data Governance Officers; timestamps consistent).
6. Behavioural patterns are measurable (department-domain affinity; overlapping interests).
7. Validation cases cover all ten required scenarios with machine-readable expected results.
8. All of the above verified by automated pytest tests that were actually run.
