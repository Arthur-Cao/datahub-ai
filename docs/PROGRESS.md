# Progress

_Last updated: 2026-12-21_

## Current phase

**Phase 2 — Ingestion & publishing: implementation complete, awaiting developer review and commit.**
Acceptance criteria met on the **[Simulated]** provider: the validator passes all 13 validation cases; the publisher
is idempotent and escaping-safe. Publishing on a real Databricks workspace: **not authorised / not run**.

## Completed

### Phase 2 (2026-12-21)
- **[Implemented]** `datahub_ai/ingestion/`: openpyxl reader (Excel row numbers, 5 MB / 10,000-row limits),
  data type rules, validator with the 14 Phase 0 error codes + `INVALID_FILE`, MODIFIED/UNCHANGED change preview (ADR-014).
- **[Implemented]** `datahub_ai/metadata/comment_sql.py`: `COMMENT ON TABLE` / `ALTER TABLE … ALTER COLUMN … COMMENT`
  built only from validated identifiers and escaped literals (ADR-016).
- **[Implemented]** `datahub_ai/publishing/`: skip-unchanged (idempotent), CONFLICT detection (optimistic concurrency),
  retries for `TransientProviderError` with exponential backoff, per-object results, JSON-lines run log (ADR-015).
- **[Implemented]** CLI `python -m datahub_ai validate|publish` — dry run by default, `--apply` writes to the
  **[Simulated]** mock only (stands in for approval until Phase 5), `--json`, forced UTF-8 output (ADR-017).
- ADR-010 updated: PySpark is not needed for publishing; verify it only in a phase that needs it.
- Tests: **185 passed** (Phase 0–1: 106; Phase 2: 79 = 30 reader/types + 17 validation cases + 8 comment SQL +
  15 publisher + 9 CLI; run on 2026-12-21, Python 3.14.4, pytest 9.2.0, ~17 s).

### Phase 1 (committed `54c2bce`, 2026-12-21)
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

- Publishing works only against the **[Simulated]** mock provider; there is no Databricks provider yet.
- `publish --apply` has no approval gate yet (Phase 5); it is a development shortcut on the mock.
- Complex Databricks types (ARRAY, MAP, STRUCT, INTERVAL) are reported as INVALID_DATA_TYPE (not used by the catalog).
- Only business definitions are published to Unity Catalog; business name, domain, owner and sensitivity are
  validated but stored later in PostgreSQL (Phase 3/5).
- Generated Databricks SQL is verified by parsing (sqlglot), not by execution; capability checks C1–C10 are pending.
- sqlglot cannot parse `CREATE CATALOG`; that statement is checked textually.
- If Free Edition does not allow `CREATE CATALOG`, the fallback catalog name differs from `ecommerce_dev`, which the
  synthetic datasets reference; a mapping would be needed in Phase 2.
- The mock provider is not safe for concurrent writers (single-user development simulation).
- Mock UC starts with baseline comments; a real workspace starts without comments (ADR-012).
- Python 3.14 compatibility of sentence-transformers (Phase 8) and PySpark (only if a phase needs it) is not yet
  verified (ADR-010).
- The permission model used by the synthetic data (RESTRICTED columns hidden from Business Users) is an
  assumption to be confirmed in Phase 5.
- Reproducibility is guaranteed for the pinned library versions; upgrading Faker/NumPy may change outputs
  (the freshness test will detect this).

## Next steps

1. Developer review and commit of Phase 2.
2. Optional, any time: run capability checks C1–C10 and record the results.
3. Phase 3 — PostgreSQL & sync: Docker Compose for PostgreSQL + pgvector, migrations, full and incremental sync
   from the `MetadataProvider` (hashing, `last_altered`), soft delete, mass-deletion guard, sync run log.
