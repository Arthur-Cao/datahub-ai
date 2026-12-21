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
| 0 | Planning, documentation, synthetic data | **In review** |
| 1 | Unity Catalog setup (Databricks SQL, mock provider) | Planned |
| 2 | Data dictionary ingestion, validation, publishing | Planned |
| 3 | PostgreSQL schema and metadata synchronisation | Planned |
| 4 | React frontend + Node.js REST API, metadata browsing | Planned |
| 5 | Authentication, approval workflow, audit | Planned |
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
- **Publishing and synchronisation** — publish approved definitions with `COMMENT ON TABLE/COLUMN`; sync Unity Catalog
  metadata to PostgreSQL with snapshot/hash-based change detection.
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

Prerequisites: Git, Python 3.12+ (developed on 3.14), PowerShell. Node.js and Docker Desktop are needed from later phases.

```powershell
git clone <repository-url> DataHubAI
cd DataHubAI
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt

# Regenerate the synthetic datasets (deterministic, seed 42)
.\.venv\Scripts\python -m scripts.synthetic_data.generate_all --seed 42 --output-dir sample_data

# Run the data quality tests
.\.venv\Scripts\python -m pytest
```

## Repository layout (current)

```
scripts/synthetic_data/   Synthetic data generators (catalog_spec.py is the single source of truth)
sample_data/              Generated datasets: data dictionary, users, activity, approvals,
                          validation cases, RAG evaluation set
tests/data/               Data quality and reproducibility tests
docs/                     Requirements, architecture, plan, progress, decisions, learning notes, interview prep
```

## Architecture overview

```mermaid
flowchart LR
  XLS[Excel data dictionary] --> VAL[Python validation] --> WF[Approval workflow] --> PUB[Publish to Unity Catalog]
  PUB --> UC[(Unity Catalog<br/>mock provider first)]
  UC --> SYNC[Metadata sync] --> PG[(PostgreSQL + pgvector)]
  PG <--> API[Node.js REST API] <--> FE[React frontend]
  PG --> REC[Recommendation engine]
  PG --> RAG[RAG assistant]
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

## Documentation

- [Requirements](docs/REQUIREMENTS.md) · [Architecture](docs/ARCHITECTURE.md) · [Project plan](docs/PROJECT_PLAN.md)
- [Progress](docs/PROGRESS.md) · [Decisions](docs/DECISIONS.md) · [Synthetic data](docs/SYNTHETIC_DATA.md)
- [Learning notes](docs/LEARNING_NOTES.md) · [Interview preparation](docs/INTERVIEW_PREPARATION.md)
