# Progress

_Last updated: 2026-12-21_

## Current phase

**Phase 1 — Unity Catalog setup: implementation complete, awaiting developer review and commit.**
Offline acceptance criteria met (generated SQL tested, mock provider tested, real vs simulated documented).
The capability report is written as a checklist; the checks themselves (C1–C10) require the developer to run them
manually in a personal Databricks Free Edition workspace.

## Completed

### Phase 1 (2026-12-21)
- **[Implemented]** `datahub_ai/metadata/identifiers.py` — identifier allow-list validation, backtick quoting,
  Databricks string-literal escaping (ADR-011).
- **[Implemented]** `scripts/databricks/generate_sql.py` → `databricks/sql/` (01 catalog + 6 schemas, 02 16 Delta tables
  without comments, 03 three sample rows per table, 99 read-only verification queries). **Not yet executed on Databricks.**
- **[Implemented]** `MetadataProvider` interface (`datahub_ai/metadata/provider.py`) and models.
- **[Simulated]** `MockMetadataProvider` — JSON snapshot in git-ignored `local_data/mock_uc/`, atomic writes,
  `last_altered` tracking; `scripts/metadata/init_mock_uc.py` seeds it with baseline comments (or `--empty`) (ADR-012).
- `docs/DATABRICKS_CAPABILITIES.md` — checklist C1–C10 with pass criteria; all **Unverified**.
- Fixed the Phase 0 validation-case description (`''` → backslash escaping) and regenerated `sample_data/`;
  only `validation_cases/expected_results.json` changed.
- New pinned dev dependency: `sqlglot==30.41.0` (ADR-013).
- Tests: **106 passed** (35 data + 12 generated SQL + 30 identifiers + 29 mock provider; run on 2026-12-21,
  Python 3.14.4, pytest 9.2.0, ~7 s).

### Phase 0 (committed `8c897b2`, 2026-12-21)
- Read-only environment inspection (see "Environment" below).
- Git repository on branch `main`; project folder renamed `DataHub AI` → `DataHubAI` and `.venv` recreated
  (a venv stores absolute paths and breaks when its folder moves).
- Repository configuration: `.gitignore`, `.gitattributes`, `.env.example`, `pytest.ini`, `requirements-dev.txt`.
- Documentation: CLAUDE.md, README.md, REQUIREMENTS, ARCHITECTURE, SYNTHETIC_DATA, PROJECT_PLAN, PROGRESS,
  DECISIONS, LEARNING_NOTES, INTERVIEW_PREPARATION.
- **[Implemented]** Synthetic data generators (`scripts/synthetic_data/`) and datasets A–F in `sample_data/`, with
  35 data quality tests.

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
| Databricks Free Edition | Not yet checked (docs/DATABRICKS_CAPABILITIES.md) |

Hardware: 16 GB RAM, Intel i7-7600U (2 cores), ~46 GB free disk — local LLMs will be slow (ADR-006).

## Known issues / limitations

- Generated Databricks SQL is verified by parsing (sqlglot), not by execution; capability checks C1–C10 are pending.
- sqlglot cannot parse `CREATE CATALOG`; that statement is checked textually.
- If Free Edition does not allow `CREATE CATALOG`, the fallback catalog name differs from `ecommerce_dev`, which the
  synthetic datasets reference; a mapping would be needed in Phase 2.
- The mock provider is not safe for concurrent writers (single-user development simulation).
- Mock UC starts with baseline comments; a real workspace starts without comments (ADR-012).
- Python 3.14 compatibility of PySpark (Phase 2) and sentence-transformers (Phase 8) is not yet verified (ADR-010).
- The permission model used by the synthetic data (RESTRICTED columns hidden from Business Users) is an
  assumption to be confirmed in Phase 5.
- Reproducibility is guaranteed for the pinned library versions; upgrading Faker/NumPy may change outputs
  (the freshness test will detect this).

## Next steps

1. Developer review and commit of Phase 1.
2. Optional, any time: run capability checks C1–C10 and record the results.
3. Phase 2 — Ingestion & publishing: Excel validator against `expected_results.json`, change preview, publisher
   (identifier validation, escaping, skip-unchanged, retries, logs, idempotency) on the mock provider.
