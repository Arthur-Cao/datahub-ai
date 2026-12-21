# Architecture Decision Records

Format: context → decision → alternatives → consequences. Status: Accepted / Proposed / Superseded.

## ADR-001 Single catalog specification drives all synthetic data — Accepted (Phase 0)
- **Context:** six datasets plus (later) Databricks DDL must reference the same tables and columns.
- **Decision:** define the catalog once in `scripts/synthetic_data/catalog_spec.py`; generate everything from it.
- **Alternatives:** hand-written Excel/CSV files (drift and typos); YAML spec (extra dependency, no type checking).
- **Consequences:** referential integrity by construction; changing a definition requires regenerating data
  (enforced by a freshness test).

## ADR-002 Deterministic generation — Accepted (Phase 0)
- **Decision:** fixed seed (42) with independent NumPy streams per generator, fixed `REFERENCE_TIME`, pinned
  library versions, LF line endings, deterministic `.xlsx` zip rewriting.
- **Alternatives:** seed only (insufficient: clock timestamps inside `.xlsx` and `datetime.now()` break reproducibility).
- **Consequences:** byte-identical outputs, testable by hash; evaluation results are comparable over time.

## ADR-003 One Node.js API + Python batch jobs, no microservices — Accepted (Phase 0)
- **Decision:** a single Express/TypeScript API serves all online requests; Python runs batch jobs
  (validation, publishing, sync, recommendations, embeddings) and writes results to PostgreSQL.
- **Alternatives:** Python FastAPI backend only (stack requirement is Node.js); separate microservices per module
  (unnecessary operational complexity for a single-developer project).
- **Consequences:** simple deployment; Python ↔ Node integration happens through the database or CLI invocation.
  The online RAG query path needs a query embedding — options (Node-side model vs. small Python endpoint)
  will be decided in Phase 8.

## ADR-004 PostgreSQL + pgvector in Docker — Accepted (Phase 0)
- **Context:** PostgreSQL is not installed; pgvector on native Windows requires compiling with Visual Studio.
- **Decision:** run the official `pgvector/pgvector` image with Docker Compose from Phase 3.
- **Alternatives:** native PostgreSQL installer + manual pgvector build; managed cloud PostgreSQL (cost).
- **Consequences:** Docker Desktop must be running for database work. This is infrastructure only; the
  application itself is containerised in Phase 9, after it works locally.

## ADR-005 MetadataProvider abstraction with a mock provider first — Accepted (Phase 0, implemented in Phase 1)
- **Decision:** publishing and sync depend on an interface; a file-based mock simulates Unity Catalog until
  Databricks Free Edition capabilities are verified.
- **Consequences:** the application is fully testable offline; the mock is always labelled **Simulated**.

## ADR-006 Mock LLM and local embeddings during development — Accepted (Phase 0)
- **Context:** laptop CPU (i7-7600U, 2 cores) makes local LLM inference slow; paid APIs need approval.
- **Decision:** configurable providers; default `mock` LLM; local small embedding model (e.g. all-MiniLM-L6-v2) or mock.
- **Consequences:** zero cost during development; real LLM quality evaluated later with an approved provider.

## ADR-007 Add `column_name` to user activity — Accepted (Phase 0)
- **Context:** the requested activity schema has no column field, so `VIEW_COLUMN` events could not say which column.
- **Decision:** add nullable `column_name` (set only for `VIEW_COLUMN`).
- **Consequences:** column-level popularity and recommendations become possible; minor deviation from the brief.

## ADR-008 Table sensitivity derived from columns — Accepted (Phase 0)
- **Decision:** table classification = highest column classification.
- **Alternatives:** independent table-level classification (risk of a RESTRICTED column inside an INTERNAL table).
- **Consequences:** consistent classifications; tables with any PII column are `RESTRICTED`, which is why the
  permission model filters at column level (ADR-009).

## ADR-009 Column-level permission filtering for RESTRICTED metadata — Proposed (confirm in Phase 5)
- **Decision:** all users see table metadata; RESTRICTED column metadata only for Data Engineers, Data Governance
  Officers, Administrators or explicit grants. The synthetic activity and RAG evaluation data follow this assumption.

## ADR-010 Python 3.14 project venv — Accepted with risk (Phase 0)
- **Decision:** use the installed Python 3.14 in a project venv; verify PySpark and ML libraries in Phase 1/8 and
  fall back to Python 3.12 if needed (requires developer approval to install).
