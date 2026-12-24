# Project Plan

Each phase ends with a completion report and requires explicit approval before the next phase starts.

| Phase | Goal | Key tasks | Depends on | Acceptance criteria (summary) |
|---|---|---|---|---|
| **0** Planning & synthetic data | Foundations | Environment check; requirements; architecture; docs; Git; reproducible datasets A–F; data tests | — | Datasets A–F generated deterministically; 35 data tests pass; docs complete; nothing committed without approval |
| **1** Unity Catalog setup | UC structure exists | Generate Databricks SQL (catalog, schemas, Delta tables without comments, few sample rows) from `catalog_spec`; verify Free Edition capabilities (warehouse, API/PAT, `COMMENT ON` permission, networking); define `MetadataProvider`; implement mock provider | 0 | SQL scripts generated from spec and tested; capability report written; mock provider passes unit tests; real vs simulated clearly documented |
| **2** Ingestion & publishing | Validate and publish definitions | Excel validator (all error codes in `expected_results.json`); change preview; publisher with identifier validation, escaping, skip-unchanged, retries, logs, idempotency | 1 | Validator passes every validation case; publisher idempotent and escaping-safe on mock provider (and on Databricks if authorised) |
| **3** PostgreSQL & sync | Serving layer | Docker Compose for PostgreSQL + pgvector; migrations; governed definitions (master); UC structure sync (full + incremental, hashing, soft delete, mass-deletion guard, run log); reconciliation | 1, 2 | Migrations apply from scratch; full + incremental sync tests pass; deletion guard tested; sync never overwrites definitions (tested) |
| **4** Full-stack app | Browse & search | Express + TypeScript API; React + Vite + Tailwind UI; catalog browse/search/filter/pagination; indexes | 3 | API integration tests pass; search p95 < 300 ms locally; UI shows catalog and details |
| **5** Governance workflow | Controlled change | Auth (hashed passwords, JWT/session); RBAC; workflow state machine with transactions + concurrency control; approval → publish; audit | 2, 4 | Unauthorised approval impossible (tested); concurrent approvals safe (tested); full audit trail |
| **6** Behaviour tracking | Activity data | Tracking API; recently viewed; popular datasets; load synthetic activity | 4, 5 | Events stored with session-derived identity; recent/popular endpoints tested |
| **7** Recommendations | Personalisation | Rule-based; item/user CF with cold start; semantic; time-based held-out evaluation | 6 (+8 embeddings for semantic stage) | Precision@K/Recall@K reported on held-out data; permissions respected (tested) |
| **8** Generative AI | RAG assistant | Chunking; embeddings (local/mock); pgvector; permission-aware retrieval; LLM (mock first); citations; evaluation on dataset F | 3, 5 | Retrieval recall@k and answer behaviour measured on 60 questions; restricted questions never leak (tested) |
| **9** Testing, deployment, portfolio | Production-quality finish | Playwright E2E; GitHub Actions; Dockerfiles; Windows install guide; diagrams; interview material | all | CI green; app runs via Docker Compose; docs complete |
| **10** Two-stage approval | HOD sign-off before governance | 10a: HR hierarchy table and loader; HOD resolved at submit; HOD stage, My approvals, notifications; 10b: e-mail to the HOD (outbox + local SMTP catcher); 10c: decisions shown to the requester | 5, 9 | HOD found from HR (fail closed, tested); only the assigned HOD approves stage 1 and a different DGO the final stage (tested, also DB CHECKs); e-mails contain no definition text |

## Phase 0 task list

| # | Task | Status |
|---|---|---|
| 0.1 | Inspect environment (read-only) | Done |
| 0.2 | Confirm requirements and decisions | Done (all recommendations accepted) |
| 0.3 | `git init`, `.gitignore`, `.gitattributes`, `.env.example` | Done |
| 0.4 | Python venv + pinned `requirements-dev.txt` | Done |
| 0.5 | CLAUDE.md, README.md, docs | Done |
| 0.6 | `catalog_spec.py` + generators for datasets A–F | Done |
| 0.7 | Data quality tests | Done — 35/35 passing |
| 0.8 | Review and first commit | Done (`8c897b2`) |

## Phase 1 task list

| # | Task | Status |
|---|---|---|
| 1.1 | Identifier validation, quoting and string-literal escaping (`datahub_ai/metadata/identifiers.py`) | Done — 30 tests |
| 1.2 | Databricks SQL generator + generated `databricks/sql/` (catalog, schemas, tables, sample rows, verify) | Done — 12 tests (structure + sqlglot parsing); **not yet run on Databricks** |
| 1.3 | `MetadataProvider` interface + **[Simulated]** mock provider + `init_mock_uc` CLI | Done — 29 tests |
| 1.4 | Capability report (`docs/DATABRICKS_CAPABILITIES.md`) | Checklist written; **checks C1–C10 pending (manual, developer)** |
| 1.5 | Fix Phase 0 escaping description (ADR-011), regenerate `sample_data/` | Done |
| 1.6 | Review and commit | Done (`54c2bce`) |

## Phase 2 task list

| # | Task | Status |
|---|---|---|
| 2.1 | Excel reader with Excel row numbers, size/row limits (`datahub_ai/ingestion/reader.py`) | Done |
| 2.2 | Validator + data types + change preview (`validator.py`, `data_types.py`) | Done — 13/13 validation cases match `expected_results.json` |
| 2.3 | Comment SQL rendering (`datahub_ai/metadata/comment_sql.py`) | Done — every valid-case definition parses as one literal |
| 2.4 | Publisher: skip-unchanged, conflict detection, retries, per-object results, run log | Done on the **[Simulated]** provider |
| 2.5 | CLI `python -m datahub_ai validate|publish` (dry run by default, `--json`, UTF-8 output) | Done |
| 2.6 | Publishing on a real Databricks workspace | **Not authorised / not run** — needs capability checks C1–C10 and a Databricks provider |
| 2.7 | Review and commit | Done (`6defd76`) |

## Phase 3 task list

Scope change agreed at the start of the phase (ADR-018): governed definitions are mastered in DataHub; the sync
copies UC **structure** and reconciles it with the definitions instead of treating UC comments as the source.

| # | Task | Status |
|---|---|---|
| 3.1 | Docker Compose: PostgreSQL 17 + pgvector, loopback only, `.env` credentials | Done (ADR-021) |
| 3.2 | Migration runner + migrations 001–005 | Done — from scratch, no-op re-run, tamper and rollback tested |
| 3.3 | Governed definitions: tables + validated, versioned, idempotent import (`definitions import`) | Done — bootstrap path, approval in Phase 5 |
| 3.4 | Sync: full + incremental (watermark, hashes), soft delete/restore, mass-deletion guard, run log | Done on the **[Simulated]** provider |
| 3.5 | Reconciliation views + `reconcile` command | Done — all five statuses tested |
| 3.6 | Integration tests on a separate test database (skip when the DB is down) | Done — 236 passed; 35 skip without DB |
| 3.7 | Review and commit | Done (`1297529`) |

## Phase 4 task list

Split into 4a (backend) and 4b (frontend) with a demo in between (agreed with the developer).

| # | Task | Status |
|---|---|---|
| 4a.1 | `catalog_search` materialized view + trigram/B-tree indexes, refreshed by sync/import | Done (migrations 006, 008) |
| 4a.2 | Read-only database role for the API | Done (migration 007, `db create-api-role`) |
| 4a.3 | Express + TypeScript API: health, overview, search, table detail, sync runs | Done |
| 4a.4 | API integration tests (Vitest + supertest, data seeded by the Python CLI) | Done — 35 passed |
| 4a.5 | Benchmark at 50,000 objects, p95 < 300 ms | Done — p95 54 ms (first version 823 ms, fixed) |
| 4a.6 | Checkpoint commit | Done (`c11f8e5`) |
| 4b.1 | React + Vite + Tailwind app, API proxy, `npm run dev` for both | Done |
| 4b.2 | Catalog page: search, filters, pagination, status badges (URL-synced) | Done |
| 4b.3 | Table detail page (definition vs UC comment, columns) and overview page | Done |
| 4b.4 | Component/page tests (Vitest + Testing Library); review and commit | Done — 16 passed (`0f57cd6`) |

## Phase 5 task list

Split into 5a (sign-in, roles), 5b (workflow) and 5c (publishing), each with a demo (agreed with the developer).

| # | Task | Status |
|---|---|---|
| 5a.1 | Migration 009: `users`, `user_sessions`, append-only `audit_logs`, `datahub_workflow` grants | Done |
| 5a.2 | scrypt hashing shared by Python and Node; CLI `users load`, `users set-password` | Done |
| 5a.3 | API login/logout/me, sessions, lockout, CSRF defences; sign-in required; viewer from the session | Done |
| 5a.4 | Role permission map with separation of duties (ADR-028); ADR-009 confirmed | Done |
| 5a.5 | UI: login page, user menu, sign-out, session-expiry redirect | Done |
| 5a.6 | Tests (Python, API, web) and benchmark re-run; review and commit | Done — 268 / 63 / 22 passed, p95 64 ms (`ee6e20a`) |
| 5b.1 | Migration 010: `change_requests`, `approval_history`, `last_change_request_id`, view-refresh function | Done |
| 5b.2 | Workflow state machine + endpoints; approval transaction with row locks and version checks | Done (ADR-029) |
| 5b.3 | UI: propose change, my requests, approval queue with diff, request timeline | Done |
| 5b.4 | Tests: unauthorised/self approval → 403, concurrent approvals → one 200 + one 409, stale base → 409, audit | Done — 272 / 134 / 32 passed (`dfb9d45`) |
| 5b.5 | Load the 32 open sample requests (DRAFT + PENDING_APPROVAL) | Done — 30 loaded, 2 skipped by rule |
| 5c.1 | Migration 011 `metadata_publish_jobs`, `PENDING_PUBLISH` status; outbox insert in the approval transaction | Done (ADR-030) |
| 5c.2 | `publish-approved` batch job (`SKIP LOCKED`, backoff, superseded/unchanged, request status, audit, sync); `publish-jobs enqueue-unsynced` | Done |
| 5c.3 | API list/retry endpoints; UI publish status and Publishing page | Done |
| 5c.4 | Retire Excel `publish --apply`; tests, measurements, review and commit | Done — 280 / 141 / 35 passed (`1b556f7`) |
| 6.1 | Migration 012 `user_activity` (per-type CHECKs, normalised keywords, insert-only API grants) | Done (ADR-031) |
| 6.2 | `POST /api/activity` (session identity, validation, RESTRICTED rule, 30 s dedupe), `GET /api/activity/recent`, `/popular` | Done |
| 6.3 | UI tracking (fire-and-forget) and "Recently viewed" / "Popular" panels | Done |
| 6.4 | `activity load-sample` (time shift, idempotent) and `activity purge` (retention) | Done — 10,008 events loaded |
| 6.5 | Tests, benchmark (200k events), review and commit | Done — 298 / 161 / 42 passed (`5ff6773`) |
| 7.1 | Migration 013 `recommendation_runs`, `recommendation_results` (structured reasons, read-only API) | Done (ADR-032) |
| 7.2 | Model: RULE (department ≥ 2 colleagues, domain), item-item CF, HYBRID with cold start, 14-day exclusion | Done |
| 7.3 | Time-split evaluation (Precision/Recall/hit rate @3, @5, coverage) vs RANDOM / POPULAR | Done — docs/EVALUATION.md |
| 7.4 | `recommendations generate` / `evaluate`; `GET /api/recommendations`; UI panel with reasons and click tracking | Done |
| 7.5 | Stage 3 semantic recommendations (pgvector) | Done in Phase 8b (8b.3) |
| 7.6 | Tests, scale measurement, review and commit | Done — 319 / 167 / 45 passed (`16825ad`) |
| 8a.1 | Migration 014 `metadata_chunks` (restricted flag, content hash, `vector(384)`, HNSW, read-only API) | Done (ADR-033) |
| 8a.2 | Mock embedding in Python and TypeScript with a shared parity fixture; `rag index` (incremental, HNSW rebuild rule) | Done |
| 8a.3 | `POST /api/assistant/ask`: permission filter in SQL, iterative scan, extractive answerer, audit without question | Done |
| 8a.4 | Evaluation on dataset F (dev/test split, recall@5, behaviour accuracy, leaks); Assistant page | Done — docs/EVALUATION.md |
| 8a.5 | Tests, 50k benchmark, review and commit | Done — 334 / 179 / 48 passed |
| 8b.1 | Real local embedding model: all-MiniLM-L6-v2 via ONNX Runtime in Python (batch) and Node.js (questions), pinned revision + SHA-256, model guard (503 on mismatch) | Done (ADR-034) |
| 8b.2 | Re-run the dataset-F evaluation against 8a (parameters re-tuned on dev only) | Done — docs/EVALUATION.md |
| 8b.3 | Stage 3 semantic recommendations (SEMANTIC, HYBRID_SEM with the weight chosen on a validation window) | Done — not served by default (EVALUATION.md) |
| 8b.4 | Tests, 50k benchmark with the local model (ONNX thread fix), review and commit | Done — 351 (+1) / 183 / 49 passed |
| 8c.1 | Optional: local LLM (Ollama) under the same answer-only-from-citations contract; cross-language handling | Done (local LLM opt-in, ADR-038); cross-language documented only (EVALUATION.md) |
| 9a.1 | App image (compiled API serving the built UI, multi-stage, non-root) and jobs image (Python CLI) | Done (ADR-035) |
| 9a.2 | Compose profiles: idempotent `init`, `app`, `jobs`; least-privilege environment per service | Done |
| 9a.3 | From-scratch start, re-run, smoke tests in the container, review and commit | Done — see PROGRESS |
| 9b | Playwright end-to-end tests (Chromium) of the main user journeys against the production build | Done — 10 tests, 3 green runs (ADR-036) |
| 9c | GitHub Actions CI (Python, API, web, E2E + Docker Compose smoke) — needs a GitHub repository and an approved push | Done — green on GitHub since 2026-12-24 after a Linux fix (`8233385`, ADR-037) |
| 9d | Windows install guide, diagrams, interview material, README finish, demo script, screenshots | Done |

## Phase 10 task list

| # | Task | Status |
|---|---|---|
| 10a.1 | Synthetic HR hierarchy (`hr_employees.csv`) and `hr load` (validated, one transaction, audited) | Done |
| 10a.2 | Migration 016: `hr_employees`, HOD columns and CHECKs on `change_requests`, `PENDING_HOD_APPROVAL` | Done (ADR-040) |
| 10a.3 | API: HOD resolution at submit (recursive CTE, fail closed), HOD stage in the state machine, `scope=hod`, notifications for both queues | Done |
| 10a.4 | UI: My approvals tab, approval-stages panel, banner and badge for HODs | Done |
| 10a.5 | Tests (Python, API, web, E2E three-user journey), docs, review and commit | Done — 366 / 216 / 60 / 10 passed (`4d7f229`) |
| 10b.1 | Migration 017 `email_outbox` (ids only, one per request); queued in the submit transaction | Done (ADR-041) |
| 10b.2 | `emails send`: `SKIP LOCKED` claim, no lock during SMTP, backoff, lease, fencing, audit; local-only settings | Done |
| 10b.3 | Mailpit in Docker Compose and CI (pinned, non-root, read-only, 127.0.0.1); e-mail status in the UI | Done |
| 10b.4 | Tests (Python incl. live Mailpit, API, web), docs, review and commit | Done — 399 / 221 / 60 / 10 passed (`3738bc4`) |
| 10c.1 | Migration 018: read cursor `users.decisions_seen_at`, column-level grant | Done (ADR-042) |
| 10c.2 | API: `decisions` in `GET /api/notifications`, `POST /api/notifications/decisions/seen` | Done |
| 10c.3 | UI: decisions panel on the start page with Dismiss; tests (API, web, E2E), docs, review and commit | In review |

## Milestones

| Milestone | Phases | Outcome |
|---|---|---|
| M1 Data foundations | 0–1 | Synthetic catalog and data, UC structure (mock and/or real) |
| M2 Governed metadata | 2–3 | Validate → publish → sync to PostgreSQL |
| M3 Usable product | 4–6 | Web app with catalog, workflow, tracking |
| M4 Intelligent product | 7–8 | Recommendations and RAG assistant with evaluation |
| M5 Portfolio ready | 9 | CI/CD, Docker, documentation, interview pack |
