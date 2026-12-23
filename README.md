# DataHub AI

**An AI-enabled metadata management and data governance platform** — a personal portfolio project
inspired by enterprise data catalogs such as Microsoft Purview.

DataHub AI combines (simulated) Databricks Unity Catalog metadata with a PostgreSQL serving layer to provide
fast metadata search, a governed approval workflow for business definitions, personalised dataset
recommendations and a Retrieval-Augmented Generation (RAG) assistant that answers questions about data.

> **Disclaimer:** all data, users, business definitions and scenarios are fictional and synthetically
> generated. This project uses no confidential or proprietary information.

## Project status

| Phase | Scope | Status |
|---|---|---|
| 0 | Planning, documentation, synthetic data | Complete |
| 1 | Unity Catalog setup (Databricks SQL, mock provider) | Complete — mock provider is Simulated; Databricks checks pending |
| 2 | Data dictionary ingestion, validation, publishing | Complete — publishing runs on the Simulated provider only |
| 3 | PostgreSQL, governed definitions, metadata sync and reconciliation | Complete — sync source is the Simulated provider |
| 4 | React frontend + Node.js REST API, metadata browsing | Complete — search API (p95 < 100 ms at 50k objects) and catalog UI |
| 5 | Authentication, approval workflow, audit | Complete — sign-in, roles and audit log (5a), change requests and approval (5b), publishing approved definitions through a job queue to the Simulated provider (5c) |
| 6 | User behaviour tracking | Complete — tracking API, recently viewed, popular datasets, sample activity, retention purge |
| 7 | Recommendation engine | Complete — rules + item-item CF hybrid, cold start, time-split evaluation ([EVALUATION.md](docs/EVALUATION.md)); semantic stage planned (Phase 8b) |
| 8 | Generative AI metadata assistant (RAG) | Complete — permission-filtered pgvector retrieval, citations, evaluation on 60 questions with 0 leaks (8a); optional local embedding model all-MiniLM-L6-v2 in Python and Node.js, semantic recommendation stage evaluated (8b). The default embedding and the answerer are Simulated mocks; a local LLM is optional future work |
| 9 | Testing, CI/CD, packaging, portfolio material | In progress — Docker Compose packaging (9a) and Playwright browser E2E tests (9b) done; CI and portfolio docs planned (9c–9d) |

Details: [docs/PROGRESS.md](docs/PROGRESS.md). Labels used throughout the docs:
**Implemented** (working and tested), **Simulated** (works against a local mock, e.g. the mock Unity Catalog),
**Planned** (not built yet).

## Planned features

- **Metadata catalog** — browse and search catalogs, schemas, tables and columns; filter by domain and sensitivity;
  find objects with missing definitions.
- **Data dictionary ingestion** — upload an Excel template; validate format, existence, duplicates and data types;
  preview changes against current Unity Catalog comments.
- **Approval workflow** — `DRAFT → PENDING_APPROVAL → APPROVED/REJECTED → PUBLISHED/PUBLISH_FAILED`,
  with role-based access control, separation of duties, optimistic concurrency and an audit trail.
- **Governed definitions, publishing and synchronisation** — business definitions are mastered in DataHub and
  published to Unity Catalog with `COMMENT ON TABLE/COLUMN` by a retrying job queue (transactional outbox,
  `SKIP LOCKED`); Unity Catalog structure is synced to PostgreSQL
  (watermark + hash change detection, soft delete, mass-deletion guard) and reconciled with the definitions to show
  what is in sync, pending publish, not yet published, drifted, undocumented or orphaned.
- **Recommendations** — rule-based, collaborative filtering and semantic recommendations, evaluated with Precision@K / Recall@K.
- **RAG metadata assistant** — permission-aware retrieval over pgvector with source citations.

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React, Vite, TypeScript, Tailwind CSS |
| Backend | Node.js, Express, TypeScript, REST |
| Database | PostgreSQL, pgvector, SQL migrations |
| Data engineering | Python, PySpark, Pandas, Databricks Unity Catalog (Free Edition where supported) |
| ML / AI | Pandas, NumPy, scikit-learn, embedding models, RAG, configurable LLM provider |
| Quality & DevOps | pytest, API integration tests, Playwright, GitHub Actions, Docker Compose |

## Getting started (Windows)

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
git clone <repository-url> DataHubAI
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

## Repository layout (current)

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
                          sync | reconcile | users | change-requests | activity | recommendations
api/                      REST API (Express + TypeScript): catalog, auth, workflow, publish jobs, activity, recommendations; tests, benchmark
web/                      UI (React + Vite + Tailwind): catalog, sign-in, requests, publishing, tracking, recommendations; page tests
db/migrations/            Numbered SQL migrations (PostgreSQL 17 + pgvector)
docker-compose.yml        PostgreSQL (default) and, with --profile app, init + app containers (loopback only)
docker/                   app.Dockerfile (API + built UI), jobs.Dockerfile (Python CLI), init.sh (idempotent set-up)
scripts/synthetic_data/   Synthetic data generators (catalog_spec.py is the single source of truth)
scripts/databricks/       Databricks SQL generator
scripts/metadata/         Mock Unity Catalog initialisation
databricks/sql/           Generated Databricks SQL (run manually in a workspace)
sample_data/              Generated datasets: data dictionary, users, activity, approvals,
                          validation cases, RAG evaluation set
tests/                    data/, databricks/, metadata/, ingestion/, publishing/, db/, sync/, CLI tests
docs/                     Requirements, architecture, plan, progress, decisions, learning notes, interview prep
```

## Architecture overview

```mermaid
flowchart LR
  XLS[Excel data dictionary / UI] --> VAL[Python validation] --> WF[Approval workflow] --> DEF[(Governed definitions<br/>master)]
  DEF --> PUB[Publish comments] --> UC[(Unity Catalog<br/>mock provider first)]
  UC -->|structure| SYNC[Metadata sync] --> PG[(PostgreSQL + pgvector)]
  DEF --- PG
  PG <--> API[Node.js REST API] <--> FE[React frontend]
  PG --> REC[Recommendation engine]
  PG --> RAG[RAG assistant]
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## Documentation

- [Requirements](docs/REQUIREMENTS.md) · [Architecture](docs/ARCHITECTURE.md) · [Project plan](docs/PROJECT_PLAN.md)
- [Progress](docs/PROGRESS.md) · [Decisions](docs/DECISIONS.md) · [Synthetic data](docs/SYNTHETIC_DATA.md)
- [Databricks capability report](docs/DATABRICKS_CAPABILITIES.md) · [Benchmarks](docs/BENCHMARKS.md) · [Recommendation evaluation](docs/EVALUATION.md)
- [Learning notes](docs/LEARNING_NOTES.md) · [Interview preparation](docs/INTERVIEW_PREPARATION.md)
