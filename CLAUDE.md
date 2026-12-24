# CLAUDE.md — DataHub AI

Persistent context for Claude Code. Read this first in every session.

## What this project is

DataHub AI is a **personal portfolio project**: an AI-enabled metadata management and data governance
platform inspired by enterprise data catalogs (e.g. Microsoft Purview). It integrates (simulated)
Databricks Unity Catalog metadata with a PostgreSQL serving layer and adds governance workflows,
personalised dataset recommendations and a RAG-based metadata assistant.

- **All data is synthetic and fictional.** No company data, internal code, credentials or proprietary datasets.
- **Governed definitions** (business name, definition, domain, owner, sensitivity) are mastered in
  DataHub (PostgreSQL), entered via data dictionary upload or UI. **UC comments are a publish target**,
  never a source of definitions (ADR-018).
- UC is authoritative only for **structure**: which catalogs/schemas/tables/columns exist and their
  technical properties. The sync pipeline copies that structure into PostgreSQL and reconciles it with
  the governed definitions; it never writes definitions and never changes UC.
- Current phase and status: see `docs/PROGRESS.md`.

## The developer

An experienced Data Engineer (Databricks, PySpark, SQL, Unity Catalog), new to React, Node.js,
TypeScript, Docker, ML and GenAI. The goal is to *understand* every design decision well enough to
explain it in technical interviews.

- Code, documentation and UI: **English**.
- Explanations to the developer in chat: **simplified Chinese**, keeping English technical terms,
  with Data Engineering analogies.

## Working rules (mandatory)

1. Work on **one phase or one manageable feature at a time**. Never implement the whole project at once.
2. Before changing anything, explain: what, why, how, files to create/modify, commands to run, how to test.
   Then **wait for explicit approval**.
3. Do not start the next phase until the current one meets its acceptance criteria (`docs/PROJECT_PLAN.md`)
   and the developer confirms.
4. **Git:** show the changes and propose a commit message before every commit. Never commit or push
   without approval.
5. Never delete files, rewrite Git history or run destructive commands without explicit approval.
6. Explain any new dependency (what it does, why it is needed) before adding it.
7. No paid cloud resources or paid APIs without approval. Never connect to the developer's employer's infrastructure.
8. Clearly label features as **implemented**, **simulated** or **planned**. Never present the mock
   Unity Catalog provider as a real Databricks integration.
9. Never claim a test passed unless it was actually run and passed; report real output.
10. Prefer simple, maintainable solutions. No unnecessary frameworks or microservices.
11. At the end of each phase deliver the completion report: summary, files, important code, commands,
    actual test results, limitations, security notes, commit message, concepts to learn,
    five interview Q&As, next steps. Update `docs/PROGRESS.md` and the other relevant docs.

## Security rules

- Never commit secrets, API keys, passwords, tokens or `.env` files. Configuration goes in `.env`
  (git-ignored); `.env.example` holds placeholders only.
- Parameterised SQL only; never build SQL from user input by string concatenation.
- Metadata publishing uses validated identifiers and escaped string literals only
  (`COMMENT ON ... IS '<escaped>'`); never execute user-supplied SQL. Use only `qualified_name` and
  `escape_string_literal` from `datahub_ai/metadata/identifiers.py`. Databricks escapes quotes with a backslash
  (`\'`); doubling (`''`) silently drops the quote (ADR-011).
- Derive user identity from the authenticated session, never from a user ID sent by the frontend.
- Never store plaintext passwords. Never expose database credentials to the frontend.
- The RAG assistant answers only from **authorised** retrieved metadata; it cannot run SQL or modify metadata.

## Architecture constraints

- Flow: Excel data dictionary / UI → Python validation → approval workflow → governed definitions
  (PostgreSQL) → publish comments to UC; UC structure → sync pipeline → PostgreSQL `uc_*` tables →
  reconciliation views (`IN_SYNC`/`PENDING_PUBLISH`/`NOT_PUBLISHED`/`DRIFTED`/`UNDOCUMENTED`/`ORPHANED`) → Node.js REST
  API → React.
- Schema changes only via new files in `db/migrations/NNN_name.sql`; never edit an applied migration.
- The API connects as a member of `datahub_readonly` + `datahub_workflow` (narrow, column-level writes, no DELETE).
  Every endpoint except `/api/health` and login requires a session; the viewer comes only from the session
  (`currentViewer(res)`) and catalog queries apply the RESTRICTED-column rule in SQL (ADR-024, ADR-026, ADR-028).
  Never derive identity or role from client input. Users are created only by the Python CLI.
- Passwords: scrypt via `datahub_ai/auth/passwords.py` (create) and `api/src/auth/passwords.ts` (verify) (ADR-027).
  `--insecure-fast-hash` is for automated test setup only. Never print `DEMO_USER_PASSWORD`.
- Governed definitions change through approved change requests (ADR-029): one transaction per action with a row lock,
  the client's `version`, and a `base_version` staleness check; no self-review (API + CHECK). Do not refresh
  `catalog_search` inside the approval transaction (measured ~3 s at 50k objects); use the background refresher.
- UC comments are written only by the publish job queue (ADR-030): the approval inserts the job in the same transaction
  (outbox); `publish-approved` claims jobs with `FOR UPDATE SKIP LOCKED`, one short transaction per job, no sleeping
  while holding a lock. The mock provider is single-writer: run one worker at a time against it.
- Behaviour tracking (ADR-031): `POST /api/activity` takes the user from the session only (strict body: no user field),
  stores minimal data (event type, object or normalised keyword, time), never stores a RESTRICTED column view by someone
  who may not read it, and records the same event once per 30 s. The API may only SELECT/INSERT `user_activity`;
  deletion is `activity purge`. "Popular" shows aggregates only (≥ 2 distinct viewers).
- Recommendations (ADR-032) are computed by the Python batch job and replaced in one transaction; the API reads only
  the caller's own rows (`SELECT` grant only). Reasons are structured codes (never free text). Evaluate with a
  time-based split, never a random one; do not tune weights on the hold-out set.
- Assistant (ADR-033): the permission filter (`NOT restricted OR canSeeRestricted`, viewer from the session) is in the
  pgvector query, never applied after a top-k; Business Users never receive a restricted chunk, not even its name.
  Answers come only from retrieved chunks, with citations; the question text is never stored. The Python and TypeScript
  mock embedders must stay identical (`tests/fixtures/mock_embedding_vectors.json`; regenerate it from Python when the
  embedder changes). Tune answerer parameters on the dataset-F dev split only; the API suite asserts 0 leaks.
- Local embedding model (ADR-034): files only from the pinned revision with verified SHA-256 (`rag model download`,
  git-ignored `models/`); never mix vector spaces (model name per chunk; API 503 on mismatch). Regenerate
  `tests/fixtures/local_embedding_vectors.json` with `python -m scripts.rag.make_local_fixture` if the model changes.
  Local-model tests skip when the files are absent. Choose recommendation weights on a validation window, never the
  hold-out.
- Notifications (ADR-039): derived from `change_requests` on each `GET /api/notifications` (session only, no
  parameters), never stored; a reviewer's own requests are not counted; the UI polls (60 s, focus, after approve/reject).
- Decision notifications (ADR-042): also derived; only the read cursor `users.decisions_seen_at` is stored, moved by
  `POST /api/notifications/decisions/seen` `{ upTo }` (session user only; forward only, never past now). Dismiss up to
  the displayed `latestDecidedAt` (microseconds), never `now()`. No comment or definition text in notifications.
- Two-stage approval (ADR-040): the HOD is the nearest `is_department_head` above the requester in `hr_employees`
  (recursive CTE), stored on the request at submit; no HR record / no head / no active account → 409, never a guess.
  Only the assigned HOD approves stage 1; the final DGO must differ from requester and HOD (API + CHECK). Load HR after
  users (`hr load`) in every seed path.
- HOD e-mail (ADR-041): queued in `email_outbox` in the submit transaction (ids only; API SELECT/INSERT); sent only by
  `emails send` (commit the claim before SMTP, fence on `claimed_at`, at-least-once). Only a local catcher
  (`SMTP_HOST` 127.0.0.1/localhost/::1/mailpit; Mailpit pinned, non-root); no SMTP credentials. Never put definition
  text, justification or addresses in e-mails' stored data, audit or API responses beyond what the template needs.
- API test files run in alphabetical order (custom sequencer): `workflow.test.ts` changes definitions and runs last.
- Browser E2E tests (ADR-036): Playwright + Chromium in `e2e/`, against the compiled API serving the built UI on
  127.0.0.1:3100 with its own database `POSTGRES_E2E_DB` (rebuilt by `e2e/prepare.ts` before Playwright starts). Locate by
  role/label; no retries; wait for documented eventual consistency by reloading, never with fixed sleeps.
- CI (ADR-037): `.github/workflows/ci.yml` runs every suite sequentially against a throwaway PostgreSQL service plus a
  Docker Compose smoke job. Actions are pinned to commit SHAs; `permissions: contents: read`; CI uses test-only passwords
  written in the workflow, never the real `.env` or GitHub Secrets. Never push without approval.
- Measure performance claims with `npm run bench` (docs/BENCHMARKS.md); do not state latencies that were not measured.
- One backend API service (Node.js/Express/TypeScript). Python is used for batch/offline jobs
  (validation, publishing, sync, recommendations, embeddings) that write results to PostgreSQL.
- `MetadataProvider` interface: `mock` (local file-based UC simulation) now; `databricks` later.
- PostgreSQL + pgvector run in Docker locally (`docker compose up`). Phase 9a (ADR-035): `--profile app` adds `init`
  (idempotent `docker/init.sh`; sample data only into an empty database) and `app` (API serving the built UI, 127.0.0.1:8080);
  images run as non-root, get secrets only from the environment, and the app container gets only the `datahub_api` login.
- Local LLM (ADR-038): optional (`LLM_PROVIDER=ollama`), on request only (`POST /api/assistant/summarize`), Ollama on this
  machine only (`OLLAMA_URL` must be local; no API keys). The model sees only the viewer's cited chunks, as delimited data;
  `validateOutput` must pass or the extractive answer is kept (fail closed). Never store the question or generated text.
  Evaluate with `npm run llm:eval -w api`; change the prompt on dev questions only; leaks must stay 0.
- Embedding model and LLM provider are configurable; `mock` providers are the development default
  (`EMBEDDING_PROVIDER=local` = all-MiniLM-L6-v2 via ONNX, Phase 8b).
- See `docs/ARCHITECTURE.md` and `docs/DECISIONS.md`.

## Environment (Windows)

- Python 3.14 project venv at `.venv` (recreate it if the folder is moved or renamed).
- Node.js 24, npm 11, Git 2.55, Docker Desktop (must be started manually), Java 17.
- PostgreSQL is **not** installed natively; it runs via Docker Compose (`pgvector/pgvector:1.0.0-pg17`,
  port bound to 127.0.0.1). Use `POSTGRES_HOST=127.0.0.1`, not `localhost` (IPv6 fallback adds ~2 s per connection).
- Tests marked `integration` need the container and use the separate `POSTGRES_TEST_DB`; they skip if it is down.
- Shell: PowerShell. Paths may contain spaces; always quote them.

## Common commands

```powershell
# Python environment
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt

# Regenerate all synthetic data (deterministic)
.\.venv\Scripts\python -m scripts.synthetic_data.generate_all --seed 42 --output-dir sample_data

# Regenerate Databricks SQL / create the local mock Unity Catalog
.\.venv\Scripts\python -m scripts.databricks.generate_sql --output-dir databricks/sql
.\.venv\Scripts\python -m scripts.metadata.init_mock_uc [--empty] [--force]

# Validate / preview a data dictionary (publish is a dry run only; --apply was retired in Phase 5c)
.\.venv\Scripts\python -m datahub_ai validate <file.xlsx> [--json]
.\.venv\Scripts\python -m datahub_ai publish <file.xlsx> [--json]

# PostgreSQL (Docker Desktop must be running; credentials in the git-ignored .env)
docker compose up -d --wait
.\.venv\Scripts\python -m datahub_ai db migrate
.\.venv\Scripts\python -m datahub_ai definitions import <file.xlsx> [--json]   # bootstrap, no approval yet
.\.venv\Scripts\python -m datahub_ai sync [--mode full|incremental] [--allow-mass-delete] [--json]
.\.venv\Scripts\python -m datahub_ai reconcile [--show STATUS ...] [--json]
.\.venv\Scripts\python -m datahub_ai publish-jobs enqueue-unsynced [--json]   # queue never-published definitions
.\.venv\Scripts\python -m datahub_ai publish-approved [--limit N] [--no-sync] [--json]   # mock provider only
.\.venv\Scripts\python -m datahub_ai db create-api-role      # least-privilege login for the API (POSTGRES_API_*)
.\.venv\Scripts\python -m datahub_ai users load sample_data/users.csv   # 50 demo users, password DEMO_USER_PASSWORD
.\.venv\Scripts\python -m datahub_ai hr load sample_data/hr_employees.csv   # HR hierarchy (head of department lookup)
.\.venv\Scripts\python -m datahub_ai emails send [--limit N] [--json]   # queued HOD e-mails -> local Mailpit
docker compose --profile mail up -d --wait     # Mailpit only: SMTP 127.0.0.1:1025, UI http://127.0.0.1:8025
.\.venv\Scripts\python -m datahub_ai users set-password <username>     # prompts; clears lockout, revokes sessions
.\.venv\Scripts\python -m datahub_ai change-requests load-sample sample_data/approval_requests.csv   # open sample requests
.\.venv\Scripts\python -m datahub_ai activity load-sample sample_data/user_activity.csv [--no-shift]   # behaviour events
.\.venv\Scripts\python -m datahub_ai activity purge [--older-than-days 365] [--dry-run]              # retention
.\.venv\Scripts\python -m datahub_ai recommendations generate [--k 5]          # replace served recommendations
.\.venv\Scripts\python -m datahub_ai recommendations evaluate [--holdout-days 30]   # docs/EVALUATION.md
.\.venv\Scripts\python -m datahub_ai rag model download|verify             # local model files (~90 MB, pinned, verified)
.\.venv\Scripts\python -m datahub_ai rag index [--json]                     # incremental assistant index (EMBEDDING_PROVIDER)
npm run rag:eval -w api [-- --tune|--json]     # assistant evaluation on dataset F (tune on dev only)
npm run llm:eval -w api [-- --model M --split dev --limit N --show --json]   # local LLM (needs Ollama)

# Node.js workspaces at the repo root: api/ (http://127.0.0.1:3000) and web/ (http://127.0.0.1:5173)
npm install
npm run dev                 # API + UI together (or dev:api / dev:web)
npm run test:api            # needs the container; reseeds datahub_test via the Python CLI
npm run test:web            # component/page tests with a mocked API
npm run typecheck
npm run build:web
npm run test:e2e            # Playwright (once: npx playwright install chromium); own database datahub_e2e
npm run docs:screenshots    # regenerate docs/images/*.png for the README (E2E stack, synthetic data)
.\.venv\Scripts\python -m scripts.bench.seed_bench_db   # 50k objects in datahub_bench, then:
npm run bench

# Whole application in Docker (Phase 9a; build from PowerShell, see ADR-035)
docker compose --profile app up -d --build --wait    # http://127.0.0.1:8080
docker compose run --rm jobs <command>               # any python -m datahub_ai command

# Run tests (do not run the Python and API suites at the same time: both reset datahub_test)
.\.venv\Scripts\python -m pytest
```

## Conventions

- Python: type hints, small pure functions, `pathlib`, no `datetime.now()` in generators (use `REFERENCE_TIME`).
- Synthetic data is generated **only** from `scripts/synthetic_data/catalog_spec.py` (single source of truth).
  After changing a generator, regenerate `sample_data/` — a test fails if committed data is stale.
- Generated text files use LF line endings (`.gitattributes`).
- Create directories progressively; do not add empty modules for future phases.
