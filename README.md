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
| 5 | Authentication, approval workflow, audit | **In progress** — sign-in, roles and audit log done (5a); change requests and approval in review (5b); publishing from the workflow planned (5c) |
| 6 | User behaviour tracking | Planned |
| 7 | Recommendation engine | Planned |
| 8 | Generative AI metadata assistant (RAG) | Planned |
| 9 | Testing, CI/CD, packaging, portfolio material | Planned |

Details: [docs/PROGRESS.md](docs/PROGRESS.md). Labels used throughout the docs:
**Implemented** (working and tested), **Simulated** (works against a local mock, e.g. the mock Unity Catalog),
**Planned** (not built yet).

## Planned features

- **Metadata catalog** — browse and search catalogs, schemas, tables and columns; filter by domain and sensitivity;
  find objects with missing definitions.
- **Data dictionary ingestion** — upload an Excel template; validate format, existence, duplicates and data types;
  preview changes against current Unity Catalog comments.
- **Approval workflow** — `DRAFT → PENDING_APPROVAL → APPROVED/REJECTED → PUBLISHING → PUBLISHED/PUBLISH_FAILED`,
  with role-based access control and an audit trail.
- **Governed definitions, publishing and synchronisation** — business definitions are mastered in DataHub and
  published to Unity Catalog with `COMMENT ON TABLE/COLUMN`; Unity Catalog structure is synced to PostgreSQL
  (watermark + hash change detection, soft delete, mass-deletion guard) and reconciled with the definitions to show
  what is in sync, not yet published, drifted, undocumented or orphaned.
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

# Publish: dry run (shows the Databricks SQL), then apply to the mock
.\.venv\Scripts\python -m datahub_ai publish sample_data\validation_cases\valid_single_quotes.xlsx
.\.venv\Scripts\python -m datahub_ai publish sample_data\validation_cases\valid_single_quotes.xlsx --apply

# PostgreSQL: copy .env.example to .env and set POSTGRES_PASSWORD, start Docker Desktop, then
docker compose up -d --wait
.\.venv\Scripts\python -m datahub_ai db migrate
.\.venv\Scripts\python -m datahub_ai sync --mode full                              # UC structure -> PostgreSQL
.\.venv\Scripts\python -m datahub_ai definitions import sample_data\data_dictionary.xlsx
.\.venv\Scripts\python -m datahub_ai reconcile                                     # definitions vs UC comments

# Web app: least-privilege API role (POSTGRES_API_USER/PASSWORD in .env), demo users, then API + UI
.\.venv\Scripts\python -m datahub_ai db create-api-role
.\.venv\Scripts\python -m datahub_ai users load sample_data\users.csv   # password: DEMO_USER_PASSWORD in .env
.\.venv\Scripts\python -m datahub_ai change-requests load-sample sample_data\approval_requests.csv   # optional
npm install
npm run dev                                   # open http://127.0.0.1:5173 and sign in, e.g. as jill.rhodes

# Run all tests (database tests skip if PostgreSQL is not running; run the suites one after another)
.\.venv\Scripts\python -m pytest
npm run test:api
npm run test:web
```

`publish --apply` writes only to the local **simulated** Unity Catalog and `definitions import` writes definitions
directly; both stand in for an approved change request until the approval workflow exists (Phase 5).

## Repository layout (current)

```
datahub_ai/metadata/      MetadataProvider interface, mock (Simulated) Unity Catalog, identifier/escaping, comment SQL
datahub_ai/ingestion/     Excel data dictionary reader and validator (change preview)
datahub_ai/publishing/    Publisher (idempotent, conflict-aware, retries, run log)
datahub_ai/db/            PostgreSQL settings, connections, migration runner
datahub_ai/definitions/   Governed definitions (master business metadata) import
datahub_ai/sync/          UC structure sync (watermark, hashes, soft delete, guard) and reconciliation
datahub_ai/cli.py         python -m datahub_ai validate | publish | db | definitions | sync | reconcile
api/                      Read-only catalog REST API (Express + TypeScript), tests, benchmark
web/                      Catalog UI (React + Vite + Tailwind), component/page tests
db/migrations/            Numbered SQL migrations (PostgreSQL 17 + pgvector)
docker-compose.yml        Local PostgreSQL (loopback only)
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
- [Databricks capability report](docs/DATABRICKS_CAPABILITIES.md)
- [Learning notes](docs/LEARNING_NOTES.md) · [Interview preparation](docs/INTERVIEW_PREPARATION.md)
