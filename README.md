# DataHub AI

**An AI-enabled metadata management and data governance platform** — a personal portfolio project
inspired by enterprise data catalogs such as Microsoft Purview.

DataHub AI combines (simulated) Databricks Unity Catalog metadata with a PostgreSQL serving layer to provide
fast metadata search, a governed approval workflow for business definitions, personalised dataset
recommendations and a Retrieval-Augmented Generation (RAG) assistant that answers questions about data.

> **Disclaimer:** all data, users, business definitions and scenarios are fictional and synthetically
> generated. This project uses no confidential or proprietary information.

[![CI](https://github.com/Arthur-Cao/datahub-ai/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Arthur-Cao/datahub-ai/actions/workflows/ci.yml)

| | |
|---|---|
| ![Catalog search](docs/images/catalog.png) | ![Restricted columns for a Business User](docs/images/table-restricted.png) |
| Catalog search with filters, sensitivity and sync status | A Business User sees that restricted columns exist, never their definitions |
| ![Change request review](docs/images/approval.png) | ![Metadata assistant](docs/images/assistant.png) |
| A Data Governance Officer reviews a proposed definition (field diff, history) | The assistant answers only from authorised metadata, with sources |

## What it does

Labels: **[Implemented]** working and tested · **[Simulated]** works against a local mock · **[Planned]** not built.

| Capability | Status | Highlights |
|---|---|---|
| Metadata catalog (search, filters, table detail) | **[Implemented]** | Trigram-indexed search; p95 54–64 ms at 50,000 objects on a 2-core laptop (target < 300 ms) |
| Governed definitions and Unity Catalog publishing | **[Implemented]** on a **[Simulated]** UC | Definitions mastered in PostgreSQL; `COMMENT ON` published by a job queue (outbox, `SKIP LOCKED`, retries, escaped literals) |
| UC structure sync and reconciliation | **[Implemented]** on a **[Simulated]** UC | Watermark + hash change detection, soft delete, mass-deletion guard; IN_SYNC / PENDING_PUBLISH / DRIFTED / … |
| Sign-in, roles, approval workflow, audit | **[Implemented]** | Server-side sessions, scrypt, separation of duties (no self-approval, also a DB CHECK), optimistic concurrency (two simultaneous approvals → one 200, one 409), append-only audit; reviewers see how many requests wait for them after sign-in ([ADR-039](docs/DECISIONS.md)), requesters see decisions on their requests until they dismiss them ([ADR-042](docs/DECISIONS.md)) |
| Two-stage approval: head of department, then Data Governance | **[Implemented]**; HR data **[Simulated]** | The requester's head of department is found in an HR hierarchy table (recursive CTE, snapshotted at submit; fail closed when none), approves first, then a different Data Governance Officer gives the final approval ([ADR-040](docs/DECISIONS.md)) |
| E-mail to the head of department | **[Implemented]**, delivery **[Simulated]** (local Mailpit) | Queued in the submit transaction (outbox), sent by a Python job with retries and no lock held during SMTP; the e-mail has a link, never the definition text ([ADR-041](docs/DECISIONS.md)) |
| Behaviour tracking | **[Implemented]** | Identity from the session only, minimal data, retention purge, popular = ≥ 2 distinct viewers |
| Recommendations | **[Implemented]** | Rules + item-item CF hybrid with cold start; time-split evaluation: precision@3 0.431 vs 0.354 popular / 0.285 random; semantic stage evaluated, not served |
| RAG metadata assistant | **[Implemented]** retrieval; **[Simulated]** answerer | Permission filter inside the pgvector query (0 leaks on 60 questions, asserted by tests); citations; optional local MiniLM embeddings via ONNX; extractive answers by default |
| Packaging, E2E tests, CI | **[Implemented]** | Docker Compose (non-root images, loopback only), 10 Playwright journeys, GitHub Actions running every suite plus a Compose smoke test on each push (green since 2026-12-24) |
| Optional local LLM summary (Ollama, qwen2.5 1.5B) | **[Implemented, opt-in]** | On request only; output validated (citations, names from cited sources), fails closed to the extractive answer; 0 leaks, but 13 of 34 accepted answers were unsupported on manual review ([ADR-038](docs/DECISIONS.md)) |
| Real Databricks provider, Excel upload in the UI | **[Planned]** | The `MetadataProvider` interface is ready for a Databricks implementation |

Measured numbers and their conditions: [BENCHMARKS.md](docs/BENCHMARKS.md), [EVALUATION.md](docs/EVALUATION.md).
Status per phase: [PROGRESS.md](docs/PROGRESS.md). Every design decision with its alternatives: [DECISIONS.md](docs/DECISIONS.md).

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React 19, React Router, TanStack Query, Vite, TypeScript, Tailwind CSS (theme tokens in `web/src/index.css`), Montserrat (bundled, OFL-1.1) |
| Backend | Node.js 24, Express 5, TypeScript, zod, helmet; REST |
| Database | PostgreSQL 17, pgvector (HNSW), numbered SQL migrations |
| Batch jobs | Python 3.14, pandas, NumPy, psycopg 3, openpyxl |
| AI | Feature-hashing mock embeddings (default), all-MiniLM-L6-v2 on ONNX Runtime (Python and Node.js), extractive answerer |
| Quality & delivery | pytest, Vitest, Testing Library, supertest, Playwright, Docker Compose, GitHub Actions |
| Unity Catalog | Mock provider (local JSON); Databricks SQL scripts generated, real workspace integration planned |

## Getting started (Windows)

Step-by-step guide with troubleshooting: [docs/INSTALL_WINDOWS.md](docs/INSTALL_WINDOWS.md). Five-minute demo script:
[docs/DEMO.md](docs/DEMO.md).

### Quick start with Docker only

Needs only Git and Docker Desktop. Copy `.env.example` to `.env` and replace every `change-me` value, then:

```powershell
docker compose --profile app up -d --build --wait   # init (migrations + synthetic sample data) then the app
start http://127.0.0.1:8080                         # sign in, e.g. as jill.rhodes, password DEMO_USER_PASSWORD
docker compose run --rm jobs publish-approved       # any `python -m datahub_ai` command, e.g. after approving
docker compose --profile app down                   # stop (data stays in the volume)
```

The first build takes several minutes (images: app ~450 MB, jobs ~650 MB). Everything listens on 127.0.0.1 only.

### Development set-up

Prerequisites: Git, Python 3.12+ (developed on 3.14), PowerShell, Docker Desktop (for PostgreSQL), Node.js 24+.

```powershell
git clone <repository-url> DataHubAI      # once the repository is published
cd DataHubAI
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt

# Regenerate the synthetic datasets (deterministic, seed 42)
.\.venv\Scripts\python -m scripts.synthetic_data.generate_all --seed 42 --output-dir sample_data

# Regenerate the Databricks SQL scripts (deterministic)
.\.venv\Scripts\python -m scripts.databricks.generate_sql --output-dir databricks/sql

# Create the local [Simulated] Unity Catalog (local_data/mock_uc/, git-ignored)
.\.venv\Scripts\python -m scripts.metadata.init_mock_uc

# Validate a data dictionary and preview changes against the mock Unity Catalog
.\.venv\Scripts\python -m datahub_ai validate sample_data\validation_cases\valid_single_quotes.xlsx

# Preview what a dictionary would change in UC (dry run, shows the Databricks SQL)
.\.venv\Scripts\python -m datahub_ai publish sample_data\validation_cases\valid_single_quotes.xlsx

# PostgreSQL: copy .env.example to .env and set POSTGRES_PASSWORD, start Docker Desktop, then
docker compose up -d --wait
.\.venv\Scripts\python -m datahub_ai db migrate
.\.venv\Scripts\python -m datahub_ai sync --mode full                              # UC structure -> PostgreSQL
.\.venv\Scripts\python -m datahub_ai definitions import sample_data\data_dictionary.xlsx
.\.venv\Scripts\python -m datahub_ai reconcile                                     # definitions vs UC comments
.\.venv\Scripts\python -m datahub_ai publish-jobs enqueue-unsynced                  # queue unpublished definitions
.\.venv\Scripts\python -m datahub_ai publish-approved                               # publish queued/approved ones

# Web app: least-privilege API role (POSTGRES_API_USER/PASSWORD in .env), demo users, then API + UI
.\.venv\Scripts\python -m datahub_ai db create-api-role
.\.venv\Scripts\python -m datahub_ai users load sample_data\users.csv   # password: DEMO_USER_PASSWORD in .env
.\.venv\Scripts\python -m datahub_ai hr load sample_data\hr_employees.csv  # HR hierarchy: who approves as head of department
docker compose --profile mail up -d --wait                                  # optional: local mail catcher, http://127.0.0.1:8025
.\.venv\Scripts\python -m datahub_ai emails send                           # deliver queued HOD e-mails to it
.\.venv\Scripts\python -m datahub_ai change-requests load-sample sample_data\approval_requests.csv   # optional
.\.venv\Scripts\python -m datahub_ai activity load-sample sample_data\user_activity.csv   # optional: behaviour data
.\.venv\Scripts\python -m datahub_ai recommendations generate     # optional: "Recommended for you" (needs activity)
.\.venv\Scripts\python -m datahub_ai recommendations evaluate     # optional: Precision/Recall@K on a time hold-out
.\.venv\Scripts\python -m datahub_ai rag index                    # Assistant: index metadata (re-run after changes)
# Optional, real local embedding model (~90 MB, free, offline afterwards): set EMBEDDING_PROVIDER=local in .env, then
.\.venv\Scripts\python -m datahub_ai rag model download
.\.venv\Scripts\python -m datahub_ai rag index                    # re-embeds every chunk with the new model
npm run rag:eval -w api                       # optional: assistant evaluation on dataset F (docs/EVALUATION.md)
npm install
npm run dev                                   # open http://127.0.0.1:5173 and sign in, e.g. as jill.rhodes

# Run all tests (database tests skip if PostgreSQL is not running; run the suites one after another)
.\.venv\Scripts\python -m pytest
npm run test:api
npm run test:web
npx playwright install chromium               # once: browser for the end-to-end tests (~1 GB unpacked)
npm run test:e2e                              # builds, prepares datahub_e2e, runs 10 Chromium tests
```

Changes made in the UI are approved by a Data Governance Officer and then published by `publish-approved` (run it
after approving). Publishing writes only to the local **simulated** Unity Catalog. `definitions import` is the
bootstrap path and writes definitions without approval.

## Repository layout

```
datahub_ai/metadata/      MetadataProvider interface, mock (Simulated) Unity Catalog, identifier/escaping, comment SQL
datahub_ai/ingestion/     Excel data dictionary reader and validator (change preview)
datahub_ai/publishing/    Publish job queue (SKIP LOCKED, backoff, audit) and dictionary preview
datahub_ai/db/            PostgreSQL settings, connections, migration runner
datahub_ai/definitions/   Governed definitions (master business metadata) import
datahub_ai/sync/          UC structure sync (watermark, hashes, soft delete, guard) and reconciliation
datahub_ai/auth/          Password hashing, user loading
datahub_ai/workflow/      Sample change-request loader
datahub_ai/activity/      Sample behaviour loader and retention purge
datahub_ai/recommendations/  Rule + item-CF hybrid recommender, time-split evaluation, batch writer
datahub_ai/rag/           Metadata chunks, mock (Simulated) or local ONNX embedding, incremental pgvector index
datahub_ai/cli.py         python -m datahub_ai validate | publish | publish-approved | publish-jobs | db | definitions |
                          sync | reconcile | users | change-requests | activity | recommendations | rag
api/                      REST API (Express + TypeScript): catalog, auth, workflow, publish jobs, activity, recommendations,
                          assistant; tests, benchmark, assistant evaluation
web/                      UI (React + Vite + Tailwind): catalog, sign-in, requests, publishing, tracking, recommendations,
                          assistant; page tests
e2e/                      Playwright end-to-end tests (Chromium) and the README screenshot script
.github/workflows/        CI: all test suites + Docker Compose smoke test
db/migrations/            Numbered SQL migrations (PostgreSQL 17 + pgvector)
docker-compose.yml        PostgreSQL (default) and, with --profile app, init + app containers (loopback only)
docker/                   app.Dockerfile (API + built UI), jobs.Dockerfile (Python CLI), init.sh (idempotent set-up)
scripts/synthetic_data/   Synthetic data generators (catalog_spec.py is the single source of truth)
scripts/databricks/       Databricks SQL generator
scripts/metadata/         Mock Unity Catalog initialisation
databricks/sql/           Generated Databricks SQL (run manually in a workspace)
sample_data/              Generated datasets: data dictionary, users, activity, approvals,
                          validation cases, RAG evaluation set
tests/                    Python tests: data, databricks, metadata, ingestion, publishing, db, sync, recommendations, rag, CLI
docs/                     Requirements, architecture, plan, progress, decisions, benchmarks, evaluation, install guide,
                          demo script, learning notes, interview preparation
```

## Architecture overview

```mermaid
flowchart LR
  XLS[Data dictionary .xlsx / UI] --> VAL[Python validation] --> WF[Approval workflow<br/>roles · audit]
  WF -->|approved| DEF[(Governed definitions<br/>master)]
  WF -->|outbox| PUB[Publish job queue] -->|COMMENT ON| UC[(Unity Catalog<br/>Simulated provider)]
  UC -->|structure| SYNC[Sync + reconcile] --> PG[(PostgreSQL + pgvector)]
  DEF --- PG
  PG <--> API[Node.js REST API<br/>session · permission filter in SQL] <--> FE[React UI]
  PG --> REC[Recommendation batch job] --> PG
  PG --> IDX[RAG index batch job] --> PG
  API --> RAG[Assistant<br/>authorised chunks only] --> PG
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## Documentation

- [Requirements](docs/REQUIREMENTS.md) · [Architecture](docs/ARCHITECTURE.md) · [Project plan](docs/PROJECT_PLAN.md)
- [Progress](docs/PROGRESS.md) · [Decisions](docs/DECISIONS.md) · [Synthetic data](docs/SYNTHETIC_DATA.md)
- [Databricks capability report](docs/DATABRICKS_CAPABILITIES.md) · [Benchmarks](docs/BENCHMARKS.md) · [Recommendation evaluation](docs/EVALUATION.md)
- [Install guide (Windows)](docs/INSTALL_WINDOWS.md) · [Demo script](docs/DEMO.md)
- [Learning notes](docs/LEARNING_NOTES.md) · [Interview preparation](docs/INTERVIEW_PREPARATION.md)
