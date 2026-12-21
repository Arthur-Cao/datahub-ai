# Progress

_Last updated: 2026-12-21_

## Current phase

**Phase 0 — Planning and synthetic data: complete and committed (`8c897b2`, 2026-12-21).**
Next: Phase 1 — Unity Catalog setup (not started; awaiting plan approval).

## Completed

- Read-only environment inspection (see "Environment" below).
- Git repository initialised on branch `main`; first commit `8c897b2` ("Phase 0: project foundations and
  reproducible synthetic data").
- Project folder renamed `DataHub AI` → `DataHubAI` (removes spaces from paths); `.venv` recreated afterwards
  (a venv stores absolute paths and breaks when its folder moves). Tests re-run: **35 passed** (2026-12-21, ~10 s).
- Repository configuration: `.gitignore`, `.gitattributes`, `.env.example`, `pytest.ini`, `requirements-dev.txt`.
- Project venv `.venv` with pinned dependencies (pandas 3.1.2, numpy 2.5.5, openpyxl 3.1.5, Faker 40.83.0, pytest 9.2.0).
- Documentation: CLAUDE.md, README.md, REQUIREMENTS, ARCHITECTURE, SYNTHETIC_DATA, PROJECT_PLAN, PROGRESS,
  DECISIONS, LEARNING_NOTES, INTERVIEW_PREPARATION.
- **[Implemented]** Synthetic data generators (`scripts/synthetic_data/`) and datasets A–F in `sample_data/`.
- **[Implemented]** Data quality tests: `tests/data/test_synthetic_data.py` — **35 passed** (run on 2026-12-21,
  Python 3.14.4, pytest 9.2.0, ~16 s).

## Environment

| Tool | Status |
|---|---|
| Node.js 24.14.1 / npm 11.11.0 | Installed |
| Git 2.55.0 | Installed, user configured |
| Python 3.14.4 | Installed (project venv) |
| Claude Code 2.1.240 | Installed |
| Docker 29.8.2 / Compose v5.6.0 | Installed; Docker Desktop not running at inspection time |
| Java 17 | Installed (needed for local PySpark) |
| PostgreSQL | Not installed — will run in Docker (ADR-004) |
| GitHub CLI | Not installed (optional) |

Hardware: 16 GB RAM, Intel i7-7600U (2 cores), ~46 GB free disk — local LLMs will be slow (ADR-006).

## Known issues / limitations

- Python 3.14 compatibility of PySpark and sentence-transformers is not yet verified (Phase 1 / Phase 8).
- The permission model used by the synthetic data (RESTRICTED columns hidden from Business Users) is an
  assumption to be confirmed in Phase 5.
- Reproducibility is guaranteed for the pinned library versions; upgrading Faker/NumPy may change outputs
  (the freshness test will detect this).

## Next steps

Phase 1 — Unity Catalog setup: generate Databricks SQL from `catalog_spec.py`, verify Databricks Free Edition
capabilities (read-only first), design the `MetadataProvider` interface and implement the mock provider.
