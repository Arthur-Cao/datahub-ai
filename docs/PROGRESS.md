# Progress

_Last updated: 2026-12-24_

## Current phase

**Phase 10c — Decision notifications for the requester: complete, in review** (not committed yet). **[Implemented]** A
requester now sees on the start page which of their change requests were decided — approved or rejected, by the HOD
or by Data Governance — with a link to each request, until they press **Dismiss**. Still derived from
`change_requests` on every `GET /api/notifications` (new `decisions` field: count, newest time, up to five items; no
comment or definition text); only a read cursor is stored, `users.decisions_seen_at` (migration 018, column-level
`SELECT, UPDATE` for the API). `POST /api/notifications/decisions/seen` takes `{ upTo }` only — the newest decision
the client displayed, in microseconds — and moves the cursor forward only, never past now, so a decision arriving
while the user reads stays unseen (ADR-042). The navigation badge still counts only requests waiting for the user's
approval. Tests: Python 398 passed, 1 skipped (Mailpit stopped; the migration-count assertion moved to 18), API 226
passed (5 new), web 63 passed (3 new), E2E 10 passed (the approval journey now checks the requester's panel, Dismiss
and reload).

**First CI run on GitHub: green** (2026-12-24, repository `Arthur-Cao/datahub-ai`, public). **[Implemented]** The first
run ([51502721103](https://github.com/Arthur-Cao/datahub-ai/actions/runs/51502721103)) failed one Python test: `test_committed_sample_data_is_up_to_date` found the 14 `.xlsx`
files in `sample_data/` different on Linux. Two causes, both invisible on Windows, where the generator was always
compared with itself: deflate output depends on the zlib build (CPython 3.14 on Windows ships zlib-ng, Linux uses
zlib), and openpyxl writes a line break inside a cell as CRLF on Windows. Fix (`8233385`): the test hashes the
decompressed entries of an `.xlsx`, and the generator normalises CRLF to LF in its XML entries (no value changes;
only `valid_special_characters.xlsx` was regenerated); checked by regenerating in the Linux jobs image (20 of 20 files
match by content). Second run ([51527023219](https://github.com/Arthur-Cao/datahub-ai/actions/runs/51527023219)): both jobs green — tests job 3 min 05 s (typecheck;
Python 395 passed, 4 skipped; API 218 passed, 3 skipped; web 60 passed; audit 0 vulnerabilities; E2E 10 passed),
Docker Compose job 1 min 29 s. The skips need the local embedding model, which CI does not download. Phase 9
acceptance criterion "CI green" is now met.

**Phase 10b — E-mail to the head of department: complete** (committed `3738bc4`). **[Implemented; delivery
Simulated]** Submitting a request that goes to a HOD queues an e-mail in `email_outbox` in the same transaction
(transactional outbox; ids only, no address or text stored). `python -m datahub_ai emails send` (standard-library
`smtplib`) claims rows with `SKIP LOCKED`, commits the claim before the SMTP call (no lock during network I/O), retries
4xx/connection errors with backoff (FAILED after 5), skips requests that no longer wait for that HOD, re-claims after a
10-minute lease (at-least-once) and fences on `claimed_at`. Delivery only to a local Mailpit (`axllent/mailpit:v1.35.1`,
pinned by digest, MIT; profile `mail`, also with `app`; 127.0.0.1, non-root, read-only); `SMTP_HOST` must be local.
The e-mail has the request number, object, requester and a link — never the definition or justification. The
Approval stages panel shows the e-mail status (ADR-041). Checked by hand on the dev stack: API submit → `emails send`
(host and jobs container) → Mailpit. Tests: Python 399 passed (33 new, incl. a live Mailpit delivery), API 221 passed
(5 new), web 60 passed, E2E 10 passed; CI gains a Mailpit service.

**Phase 10a — Two-stage approval: complete** (committed `4d7f229`). **[Implemented; HR data Simulated]** A
submitted change request now goes first to the requester's head of department (HOD), then to Data Governance for the
final approval. The HOD is the nearest department head above the requester in the new `hr_employees` table (recursive
CTE), stored on the request at submit (`DEPARTMENT_HEAD` / `NEXT_HEAD_UP` for a HOD's own request /
`TOP_OF_ORGANISATION` straight to governance); no HR record, no head or no active account → 409, the request stays a
draft. Only the assigned HOD may approve stage 1 (any role); the final DGO must differ from requester and HOD (API and
CHECK constraints, migration 016). UI: **Requests → My approvals**, an **Approval stages** panel, and the start-page
banner / navigation badge now count both queues (ADR-039 mechanism). `python -m datahub_ai hr load` loads the synthetic
hierarchy (51 employees, 11 heads, a CEO without account), added to every seed path (API tests, E2E, Docker `init`).
Tests: Python 366 passed (14 new), API 216 passed (10 new), web 60 passed (4 new), E2E 10 passed (the approval journey
is now Business User → HOD → DGO). E-mail to the HOD followed in Phase 10b (ADR-040).

**UI refresh (after Phase 9): complete.** Visual restyle only, no behaviour change: a deep teal
header with a lime accent stripe and a second white navigation row, a start-page hero with pill buttons, pill-shaped
primary buttons, brand colour tokens in `web/src/index.css` (`@theme`: brand / accent / sand; the 39 former indigo
classes now use `brand`), and the Montserrat font bundled with the app (`@fontsource-variable/montserrat` 5.3.1,
OFL-1.1; no request to a font CDN). The layout takes inspiration from a public-sector website's visual style; no
third-party logo, name or content is used. Tests: web 56 passed, E2E 10 passed; README screenshots regenerated.

**Review notifications (after Phase 9): complete** (committed `9502164`). **[Implemented]** A Data Governance Officer
sees, after sign-in, how many submitted requests are waiting for their review: a count next to **Requests** and a
banner on the start page linking to the review queue. Derived from `change_requests` on each call (own requests
excluded), polled every 60 s, on focus and after approve/reject; no table, migration or new grant (ADR-039). Tests:
API 206 passed (3 new), web 56 passed (4 new), E2E 10 passed (the approval journey now checks the notification).

**Phase 8c — Optional local LLM: complete** (committed `e435ff2`). **[Implemented, opt-in]** `LLM_PROVIDER=ollama` adds a
"Write a summary (local LLM)" button (qwen2.5:1.5b-instruct in Ollama on this machine). The model gets only the viewer's
cited chunks; its output must pass a code validator or the extractive answer is kept. Dataset F (42 answerable
questions): 34 accepted, 8 fell back, 0 timeouts, **0 leaks**, p50 11.9 s on CPU; manual review: 21 faithful, **13
unsupported** — so it stays optional and is shown above the quotes, never instead of them (ADR-038). Cross-language:
documented only.

**Phase 9 — Testing, deployment, portfolio: complete.** 9a Docker Compose packaging (`1d99e99`), 9b Playwright E2E
(`316eade`), 9c CI workflow (`393b89a`; first green run on GitHub on 2026-12-24 after the fix `8233385`), 9d portfolio
documentation (`fbffd4b`). Phase 9 acceptance criteria: "app runs via Docker Compose" **met** (tested from an empty
volume); "docs complete" **met**; "CI green" **met** (2026-12-24).

**Phase 9b — Browser end-to-end tests: complete** (committed `316eade`). 10 Playwright tests (Chromium) against the
production build; 3 consecutive green runs; a deliberate masking regression was caught.

**Phase 9a — Docker Compose packaging: complete** (committed `1d99e99`). `docker compose --profile app up -d --build
--wait` starts the whole application from an empty volume (125 s).

**Phase 8b — Local embedding model + semantic recommendations: complete** (committed `e3a57e8`). The assistant can now
use a real sentence-embedding model (**[Implemented]** all-MiniLM-L6-v2 via ONNX Runtime, run locally in the Python
batch job and in the API process; files from a pinned revision with verified SHA-256). The mock stays the default.
Re-running dataset F with the local model (parameters re-tuned on dev only): test recall@5 0.812 (mock 0.831),
behaviour accuracy 0.769 (mock 0.821), 0 leaks; paraphrase and out-of-scope questions improve, ambiguous questions get
worse (docs/EVALUATION.md). Semantic recommendations (**[Implemented]** SEMANTIC, HYBRID_SEM) are evaluated but **not
served**: on the hold-out HYBRID_SEM 0.396 vs HYBRID 0.431 precision@3. The answerer is still the **[Simulated]**
extractive one; the optional local LLM followed in Phase 8c.

**Phase 8a — Metadata assistant: complete** (committed `18fbb8a`). Acceptance criteria of Phase 8 (PROJECT_PLAN), all
tested: retrieval recall@5 and answer behaviour measured on the 60 questions of dataset F with a dev/test split (test:
recall@5 0.831, behaviour accuracy 0.821); restricted questions never leak (0 leaks, asserted by the API test suite).

**Phase 7 — Recommendations: complete** (committed `16825ad`). Acceptance criteria (PROJECT_PLAN), all tested:
Precision@K / Recall@K reported on a time-based hold-out (docs/EVALUATION.md: HYBRID precision@3 0.431 vs RANDOM
0.285 and POPULAR 0.354, 30-day hold-out, 48 users); permissions respected (own rows only, `userId` → 400, reasons are
structured codes, department rule needs ≥ 2 colleagues, only existing tables, read-only API grants). Stage 3
(semantic, pgvector) was added in Phase 8b (evaluated, not served).

**Phase 6 — Behaviour tracking: complete** (committed `5ff6773`). Acceptance criteria (PROJECT_PLAN), all tested:
events are stored with session-derived identity (a `userId` in the body is a 400; anonymous calls 401); the recent and
popular endpoints are tested (own events only; ranking by distinct viewers within the window, ≥ 2 viewers); synthetic
activity loads (10,008 events, idempotent).

**Phase 5 — Governance workflow: complete** (5c committed `1b556f7`). **5a** sign-in + roles
(committed `ee6e20a`), **5b** change requests + approval + audit (committed `dfb9d45`), **5c** publishing approved
definitions through a job queue (committed `1b556f7`). Acceptance criteria, all tested: unauthorised approval impossible
(Business User, Data Engineer, Administrator and the requester all refused, also by a database CHECK); concurrent
approvals safe (two reviewers at the same moment → exactly one 200 and one 409, definition version +1 once); full
audit trail (every create/submit/withdraw/approve/reject audited with actor, approvals with before/after values;
history and audit append-only), extended by 5c to publishing (every publish outcome and retry audited, the replaced UC
comment kept, the request timeline shows PUBLISHED / PUBLISH_FAILED).

## Completed

### Phase 8c (committed `e435ff2`, 2026-12-23)
- `api/src/assistant/llm.ts`: `Llm` interface, Ollama client (`/api/chat`, temperature 0, seed 42, 220 output tokens,
  local-URL check), prompt builder (numbered `<source>` blocks, markup stripped), `validateOutput` (citations exist and
  cover every sentence, ≥ 3 words per sentence, no links, no citation as a noun, identifiers only from a source the
  sentence cites), `generateAnswer` (one at a time → BUSY; timeout; fail closed).
- `POST /api/assistant/summarize` (session, strict body; ANSWER only; 503 `LLM_NOT_CONFIGURED` with the mock); `/ask`
  returns `llmModel`; audit `ASSISTANT_SUMMARIZED` with status/model/ms only. Config `LLM_PROVIDER` (mock|ollama),
  `LLM_MODEL`, `OLLAMA_URL`, `LLM_TIMEOUT_MS`; `LLM_API_KEY` removed from `.env.example`. Compose `app` passes them
  (Ollama via `host.docker.internal`).
- UI: summary button, generating state, labelled summary above the quotes, fallback reason.
- `npm run llm:eval -w api` (`api/scripts/llm-eval.ts`): status, rejection reasons, latency, tokens/s, leaks per split.
- Measured: model spike qwen2.5 1.5B vs llama3.2 3B; two full runs; manual review (docs/EVALUATION.md, BENCHMARKS.md).
- Tests: `api/test/llm.test.ts` (fake LLM + fake local Ollama server; no Ollama needed, runs in CI) and 3 new web tests.
- Docs: ADR-038; EVALUATION (LLM + cross-language section), BENCHMARKS, ARCHITECTURE, README, INSTALL_WINDOWS, DEMO,
  PROJECT_PLAN (8c.1), CLAUDE.md, LEARNING_NOTES, INTERVIEW_PREPARATION (Q42–Q46).

### Phase 9d (committed `fbffd4b`, 2026-12-23)
- README rewritten for reviewers: screenshots, capability table with Implemented/Simulated/Planned labels and measured
  numbers linked to their sources, corrected technology stack (PySpark and scikit-learn were listed but never used;
  search is trigram-indexed, not full-text), updated architecture diagram, layout and documentation index.
- New `docs/INSTALL_WINDOWS.md` (Docker-only and development paths, troubleshooting from real issues) and
  `docs/DEMO.md` (five-minute demo script with users and talking points).
- `docs/ARCHITECTURE.md`: status header updated; 5 new Mermaid diagrams (change-request state machine, assistant
  sequence with the in-query permission filter, ER diagram, Docker Compose deployment, CI pipeline); stale labels
  fixed. All 7 diagrams parse with Mermaid 11 (checked in a scratch folder, not a project dependency).
- `docs/INTERVIEW_PREPARATION.md`: 30-second and 2-minute introductions, system-design walk-through, Q26–Q41 for
  Phases 5–9, five STAR stories, honest limitations, next steps, ADR list to ADR-037.
- `npm run docs:screenshots` (`e2e/docs/`) regenerates `docs/images/*.png` (5 images, 57–106 KB, synthetic data only,
  each reviewed); excluded from `npm run test:e2e`.
- Checks: 31 relative links, 0 broken; typecheck clean; E2E 10 passed (screenshot script not included).

### Phase 9c (committed `393b89a`, 2026-12-23; first green run 2026-12-24)
- **[Implemented]** `.github/workflows/ci.yml`: job `tests` (pgvector service container; Python 3.14,
  Node.js 24; typecheck → pytest → API → web → audit → E2E, sequential; Playwright report uploaded on failure) and job
  `docker` (Compose stack build + start + smoke test); `permissions: contents: read`; actions pinned to commit SHAs;
  throwaway CI passwords, no GitHub Secrets (ADR-037).
- Local checks: YAML parsed in a throwaway container (2 jobs, 13 + 6 steps, every action SHA-pinned); full-history scan
  for the three `.env` values: 0 hits in 16 commits and their messages, `.env` never committed.
- First runs on GitHub (2026-12-24): before the push the whole history (30 commits, 677 blobs) was scanned again for
  the real `.env` values and token patterns — 0 hits (one placeholder, `JWT_SECRET=change-me-…`, from the old
  `.env.example`). Run 1 failed on the `.xlsx` sample data (zlib build, CRLF in openpyxl); fixed in `8233385`; run 2
  green (see Current phase). New commits use the GitHub noreply e-mail address.

### Phase 9b (committed `316eade`, 2026-12-23)
- New dev dependency `@playwright/test` 1.66.1 (root); Chromium via `npx playwright install chromium` (~1 GB unpacked,
  outside the repository). `npm audit` 0.
- **[Implemented]** `e2e/`: `playwright.config.ts` (webServer = `node api/dist/server.js` with `WEB_DIST_DIR`, port
  3100, one worker, no retries, traces and screenshots on failure), `prepare.ts` (rebuilds `POSTGRES_E2E_DB` through
  the Python CLI before Playwright starts), helpers, 5 spec files / 10 tests; `npm run test:e2e`; `tsc -p e2e` is part
  of `npm run typecheck` (ADR-036).
- Findings while writing them: Playwright starts the webServer before globalSetup (database preparation moved to a
  separate step); an ambiguous text locator (fixed with the rows' `id`); the approval becomes visible only after the
  background search refresh (ADR-029) — the test reloads until it appears (≤ 20 s) instead of sleeping.
- Tests (2026-12-23): E2E **10 passed** in 3 consecutive runs (25–40 s each, ~1.5 min including builds and data
  set-up); mutation check: masking disabled → permissions test failed → reverted; API **188 passed**; web
  **49 passed**; typecheck clean (incl. `e2e/`). Python suite not re-run (no Python change).

### Phase 9a (committed `1d99e99`, 2026-12-23)
- **[Implemented]** `docker/app.Dockerfile`: multi-stage (build API with `tsc` + UI with Vite; runtime with production
  dependencies only, `node api/dist/server.js`), non-root, health check; 450 MB (1.29 GB before skipping the
  onnxruntime-node CUDA download and the macOS/Windows binaries). `docker/jobs.Dockerfile`: Python CLI, non-root, 653 MB.
- **[Implemented]** The API serves the built UI on the same origin when `WEB_DIST_DIR` is set (SPA fallback, immutable
  hashed assets, `index.html` not cached, `/api` stays JSON); CSP `upgrade-insecure-requests` only with
  `SESSION_COOKIE_SECURE=true` (ADR-035).
- **[Implemented]** `docker-compose.yml` profiles: default = PostgreSQL only (development unchanged); `app` = `init` +
  `app`; `tools` = `jobs` (`docker compose run --rm jobs <command>`). Each service gets only the variables it needs
  (the app: `datahub_api` login only); ports on 127.0.0.1; `.dockerignore` keeps `.env`, `models/`, `local_data/` out.
- Verified in a separate Compose project with an empty volume: init 0 → full sample data; app healthy; second `up`
  re-ran init without reloading sample data and kept an approved definition (v2); smoke tests in the container
  (sign-in, change request + two simultaneous approvals → 200/409, audit, BU 403 on audit log, assistant answers, DGO
  sees `mobile_number` and the Business User does not, foreign Origin → 403, anonymous → 401); publish through
  `docker compose run --rm jobs publish-approved`; headless Chrome rendered the sign-in page from a deep link under
  the CSP; no `.env` in either image.
- Fixed a flaky web test set-up: the jest-dom matchers are now registered in `src/test/setup.ts` with the tests'
  own `expect` (before: 37 "Invalid Chai property" failures in 3 of 3 runs after the API suite; after: 9 of 10 runs
  49/49, one run with a single failure that did not reproduce).
- Tests (2026-12-23): API **188 passed** (5 new: UI routes, asset caching, `/api` stays JSON, CSP, off by default);
  web **49 passed** (see above); `tsc --noEmit` clean; API and web builds OK; `npm audit` 0. Python suite not re-run
  (no Python code changed since `e3a57e8`, where it passed 351 + 1).

### Phase 8b (committed `e3a57e8`, 2026-12-22)
- **[Implemented]** `datahub_ai/rag/local_model.py` and `api/src/assistant/localModel.ts`: all-MiniLM-L6-v2 (384
  dimensions, max 256 tokens, mean pooling + L2 normalisation) on ONNX Runtime; CLI `rag model download|verify`
  (pinned revision, SHA-256 checked, partial files discarded); files in git-ignored `models/` (ADR-034).
- New dependencies: Python `onnxruntime` 1.32.0, `tokenizers` 0.23.3; Node.js `onnxruntime-node` 1.31.1,
  `@huggingface/tokenizers` 0.3.0 (`npm audit` 0).
- **[Implemented]** `EMBEDDING_PROVIDER=mock|local` in both the batch job and the API; the Python and TypeScript
  pipelines agree within 1e-7 per component (shared fixture `local_embedding_vectors.json`). Each chunk stores its
  model; the API returns 503 `INDEX_NOT_READY` if the index was built with another model (no mixed vector spaces).
- Answerer parameters per model (local: minScore 0.425, margin 0.16, chosen at the centre of the dev plateau). The UI
  notice says which embedding is used; the answerer is still labelled simulated.
- **[Implemented]** Migration `015_semantic_recommendations`: strategy SEMANTIC, reason SIMILAR_CONTENT (with its
  source table, CHECK). Content similarity from table chunk vectors; HYBRID_SEM = (1−w)·HYBRID + w·SEMANTIC with w
  chosen on a validation window before the hold-out; HYBRID_SEM is served only with a validation gain ≥ 0.02
  precision@3 (added after the hold-out, disclosed); `generate` keeps serving HYBRID (decision 2026-12-23).
- Evaluation re-run (dataset F and recommendations) with the local model; results in docs/EVALUATION.md.
- Benchmark found and fixed a latency bug: ONNX Runtime's default thread pool slowed the following pgvector query
  ~3× on 2 cores; the API session now uses one thread (assistant p95 0.8–1.5 s → 227–265 ms; BENCHMARKS.md).
- Measured (host CPU at 100 %): 50k chunks indexed with the local model in 60.5 min (mock: 5–6 min); HNSW recall@8
  vs exact 0.998 with local vectors; question embedding in Node.js p50 10.8 ms; all 900 bench requests p95 196 ms.
- Local database: migrated to 015, assistant index on the mock model (dev default); bench database re-indexed with
  mock after the local measurement. Smoke test against the dev API (answer, clarification, not found, DGO sees
  `mobile_number`, Business User does not, anonymous → 401).
- Tests (run 2026-12-22, sequentially): Python **351 passed** in the full run, plus 1 test added afterwards for the minimum-gain rule (passed with
  `tests/recommendations` and `tests/db/test_recommendations.py`) (18 new in total: model download/verification, local fixture and
  similarity, provider errors, CLI, re-embedding on model switch, semantic recommendation model and store, migration
  015 CHECKs); API **183 passed** (4 new: model guard 503, TypeScript–Python parity, dataset F with the local model
  0 leaks, restricted column only for a DGO); web **49 passed** (1 new); `tsc --noEmit` clean; `npm run build:web`
  OK; `npm audit` 0. Model-dependent tests skip when `models/` is absent.

### Phase 8a (committed `18fbb8a`, 2026-12-22)
- **[Implemented]** Migration `014_metadata_chunks`: one row per table/column chunk with `restricted` flag (CHECK: only
  columns), content hash, model name, `vector(384)` and an HNSW cosine index; API grant `SELECT` only (ADR-033).
- **[Implemented]** `datahub_ai/rag/`: chunk builder (table chunks list only non-restricted column names), incremental
  index (re-embed changed content only, delete stale, rebuild HNSW when ≥ 20 % change), CLI `rag index [--json]`
  (audited `RAG_INDEXED`).
- **[Simulated]** Mock embedding `mock-hash-384-v1` (feature hashing of words and trigrams, FNV-1a), implemented in
  Python and TypeScript and kept identical by a shared fixture tested in both suites. `EMBEDDING_PROVIDER` /
  `LLM_PROVIDER` accept only `mock`.
- **[Implemented]** API `POST /api/assistant/ask` (session required, strict body 3–500 chars): permission filter in the
  pgvector query with HNSW iterative scan; **[Simulated]** extractive answerer (ANSWER / CLARIFY / NO_ANSWER with
  numbered citations, never generated text); audit `ASSISTANT_ASKED` without the question text.
- **[Implemented]** UI: Assistant page (question, behaviour badge, answer, sources linked to the table or column,
  "Simulated" notice, example questions) and navigation link.
- **[Implemented]** Evaluation `npm run rag:eval -w api` (`--tune` on dev, `--json`): recall@5, behaviour accuracy, leaks;
  parameters tuned on the dev split only.
- Benchmark seed indexes 50,000 chunks; `npm run bench` adds three assistant scenarios.
- Local database: migrated to 014, indexed (249 chunks); smoke test against the dev API (answer, clarification,
  not found, DGO sees `mobile_number`, Business User does not, anonymous → 401).
- Tests (run 2026-12-22, sequentially): Python **334 passed** (15 new: 6 embedding incl. the shared fixture, 8 index
  database tests, 1 CLI); API **179 passed** (12 new: TypeScript parity, answerer, route security, audit, grants, full
  dataset-F evaluation with 0 leaks); web **48 passed** (3 new); `tsc --noEmit` clean; `npm run build:web` OK;
  `npm audit` 0.
- Measured (noisy host): 50k chunks first build 288–362 s (HNSW build 66–129 s), unchanged re-run 4.9 s, 500 changed
  7.1 s; HNSW recall@8 vs exact 0.998 (filtered) at ~10× the speed of an exact scan; assistant HTTP p95 79–118 ms.

### Phase 7 (committed `16825ad`, 2026-12-22)
- **[Implemented]** Migration `013_recommendations`: `recommendation_runs` (GENERATE / EVALUATE, params, metrics) and
  `recommendation_results` (top-K per user, structured reason with CHECKs); API grant `SELECT` only (ADR-032).
- **[Implemented]** `datahub_ai/recommendations/`: decayed user × table weights; RULE (department, ≥ 2 colleagues;
  domain share); item-item cosine CF; HYBRID with cold-start fallback; 14-day exclusion; deterministic ranking; offline
  evaluation with a time split against RANDOM and POPULAR. No new dependency (NumPy/pandas).
- **[Implemented]** CLI `recommendations generate [--k 5]` (one transaction, replaces the served set, audited) and
  `recommendations evaluate [--holdout-days 30]` (stored as a run, audited).
- **[Implemented]** API `GET /api/recommendations` (own rows, joined with the catalog). UI: "Recommended for you" panel
  with reasons ("Because you viewed …"); a click is tracked as `CLICK_RECOMMENDATION`.
- Local database: migrated to 013; recommendations generated for the 50 users; smoke test against the dev API.
- Tests (run 2026-12-22, sequentially): Python **319 passed** (21 new: 12 model/evaluation unit tests with hand-checked
  values, 8 database tests, 1 CLI); API **167 passed** (6 new); web **45 passed** (3 new); `tsc --noEmit` clean;
  `npm run build:web` OK; `npm audit` 0.
- Measured on datahub_bench (2,000 tables, 201 users, 170k usable events): `generate` 11–13 s end to end (≈4 s Python
  start-up, 3.8 s loading events, 1.5 s model), `evaluate` ~11 s.

### Phase 6 (committed `5ff6773`, 2026-12-22)
- **[Implemented]** Migration `012_user_activity`: one row per search, table view, column view or recommendation click;
  per-type CHECKs, normalised keyword CHECK, `source` UI/SAMPLE with a unique `external_ref`; API grants
  `SELECT, INSERT` only (ADR-031).
- **[Implemented]** API `POST /api/activity` (identity from the session; strict body; object must exist; RESTRICTED
  column views by Business Users not stored; same event within 30 s recorded once under a per-user advisory lock),
  `GET /api/activity/recent` (own tables), `GET /api/activity/popular?days=` (distinct viewers, ≥ 2, cached 60 s).
- **[Implemented]** UI: fire-and-forget tracking (`keepalive`, errors ignored, 5 s client-side duplicate skip) of table
  views, deep-linked column views and settled search terms; "Recently viewed" and "Popular in the last 30 days" panels
  on the catalog start page. `CLICK_RECOMMENDATION` is accepted by the API; the UI sends it from Phase 7 **[Planned]**.
- **[Implemented]** CLI `activity load-sample` (COPY into a staging table, classify in SQL, one insert; idempotent;
  timestamps shifted by whole days so the last event is yesterday, `--no-shift` to keep them) and `activity purge
  --older-than-days N` (default 365, `--dry-run`, audited).
- Benchmark seed adds 200 users and 200,000 events; `npm run bench` measures recent and popular.
- Local database: migrated to 012; sample activity loaded (10,008 events, shifted 21 days: 2026-06-25 .. 2026-12-21);
  smoke test against the dev API (view, duplicate, normalised search, forged `userId` → 400, anonymous → 401).
- Tests (run 2026-12-22, sequentially): Python **298 passed** (18 new: loader, skip rules, CHECKs, purge, CLI); API
  **161 passed** (20 new); web **42 passed** (7 new); `tsc --noEmit` clean; `npm run build:web` OK; `npm audit` 0.
- Measured on datahub_bench (50k objects, 200k events, host CPU ~70 %): recently viewed p95 26 ms; popular uncached
  ~100–170 ms median in the database (was 770 ms for 365 days with `count(DISTINCT)` before the rewrite), cached HTTP
  p95 8–12 ms.

### Phase 5c (committed `1b556f7`, 2026-12-22)
- **[Implemented]** Migration `011_publish_jobs`: `metadata_publish_jobs` (one pending job per object, backoff
  columns, replaced comment), reconciliation status `PENDING_PUBLISH` (views replaced in place), narrow API grants (ADR-030).
- **[Implemented]** Transactional outbox: the approval inserts the publish job in the same transaction and supersedes an
  older pending job for the object.
- **[Implemented]** on the **[Simulated]** provider: `python -m datahub_ai publish-approved` — `FOR UPDATE SKIP LOCKED`,
  one transaction per job, `SUPERSEDED` / `SKIPPED_UNCHANGED` / `PUBLISHED`, exponential backoff, `FAILED` after 5
  attempts, change request → `PUBLISHED` / `PUBLISH_FAILED`, audit, then an incremental sync.
  `publish-jobs enqueue-unsynced` queues definitions never published (bootstrap import).
- **[Implemented]** API `GET /api/publish-jobs` (DGO/Admin), `POST /api/publish-jobs/:id/retry` (`publish:retry`);
  request detail includes its publish job. UI: publish status panel on the request, Publishing page with status filter
  and Retry, `Pending publish` badge and overview card.
- Retired `publish --apply` (exit 2 with an explanation); `publish <file>` stays as a dry-run preview.
- Local database: migrated to 011; the 5b smoke-test change and a new approved change published to the mock UC;
  reconciliation 16/16 tables and 233/233 columns `IN_SYNC`.
- Tests (run 2026-12-22, sequentially): Python **280 passed** (7 new job tests incl. 3 concurrent workers over 30 jobs
  → each published exactly once, SKIP LOCKED with a claimed row, backoff then FAILED, superseded/unchanged, request
  status; CLI end-to-end updated); API **141 passed** (7 new: outbox + supersede, rolled-back approval leaves no job, list
  and retry permissions, retry re-opens the request, grants); web **35 passed** (4 new/changed); `tsc --noEmit` clean.
- Measured on datahub_bench (50k objects): search view refresh 2.3–3.1 s with 0 or 2,000 pending jobs (unchanged);
  HTTP bench p50 equal to 5a (e.g. table detail 8.5 ms), p95 129–200 ms across three runs on a loaded laptop
  (5a: 64 ms) — still under the 300 ms target; the search path itself did not change.

### Phase 5b (committed `dfb9d45`, 2026-12-22)
- **[Implemented]** Migration `010_workflow`: `change_requests` (base/current/proposed values, optimistic `version`,
  CHECKs for no self-review and consistent states, one pending request per object), immutable `approval_history`,
  `last_change_request_id` on definitions, `refresh_catalog_search()` SECURITY DEFINER function, narrow grants
  (ADR-029).
- **[Implemented]** API: `GET/POST /api/change-requests`, `GET/PATCH /api/change-requests/:id`,
  `POST …/:id/submit|withdraw|approve|reject`, `GET /api/audit-logs`; pure state machine; every action one transaction
  with row lock + version check; approval writes the governed definition; stale proposals refused; search view
  refreshed after commit by a single-flight background refresher (2.5–2.9 s per refresh measured at 50k objects).
- **[Implemented]** UI: "Propose change" on table and column rows (not for hidden RESTRICTED columns), proposal form
  (table sensitivity locked, ADR-008), Requests page (my requests / review queue / all), request detail with field
  diff, approve / reject (reason required) / edit / submit / withdraw, conflict messages, history timeline.
- **[Implemented]** CLI `change-requests load-sample`: 30 of the 32 open sample requests loaded into the local database
  (2 skipped: a Business User proposing a change to a RESTRICTED column — the synthetic generator does not apply that rule).
- Tests (run 2026-12-22, sequentially): Python **272 passed** (4 new: loader, one-pending index, CHECK constraints,
  history immutability); API **134 passed** (71 new: 43 state-machine cases, 28 workflow integration tests incl.
  concurrent approvals and submits, stale proposals, visibility, masking, undocumented objects, audit endpoint, grants);
  web **32 passed** (10 new); `tsc --noEmit` clean; `vite build` OK (102 kB gzipped JS); `npm audit` 0 vulnerabilities.

### Phase 5a (committed `ee6e20a`, 2026-12-22)
- **[Implemented]** Migration `009_auth`: `users` (scrypt hash, one role, lockout state), `user_sessions` (SHA-256 of
  the token only), append-only `audit_logs` (triggers block UPDATE/DELETE/TRUNCATE), `datahub_workflow` group with
  column-level grants and no DELETE (ADR-023 update, ADR-026).
- **[Implemented]** Python `datahub_ai/auth/`: scrypt hashing (N=2^15, r=8, p=3; ADR-027); CLI `users load` (50
  synthetic users, initial password `DEMO_USER_PASSWORD` from `.env`, idempotent, keeps changed passwords) and
  `users set-password` (prompt or `--password-stdin`; clears lockout, revokes sessions); every change audited.
- **[Implemented]** API: `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`; HttpOnly +
  SameSite=Strict session cookie (8 h); generic login errors, timing-equalised unknown users, lockout after 5 failures
  for 15 min; Origin/Sec-Fetch-Site check and JSON-only bodies (CSRF); every catalog endpoint requires sign-in and the
  viewer now comes from the session (ADR-024 update); role permission map with separation of duties (ADR-028);
  ADR-009 confirmed.
- **[Implemented]** UI: login page (safe `?next=` return path), user menu with role and sign-out, automatic return to
  the login page when a session expires; footer shows the real role.
- Benchmark re-run with sign-in (session lookup per request): **p95 64.0 ms** at 50,000 objects (was 54.4 ms).
- New dependency: API `cookie-parser` 1.4.7 (+ dev `@types/cookie-parser`); `npm audit`: 0 vulnerabilities.
- Local `datahub` database: migrated to 009, API role re-granted, 50 users loaded (full-cost hashes, ~36 s).
- Tests (run 2026-12-22, sequentially): Python **268 passed** (24 new: hashing, user load/reset/lockout/sessions, audit
  immutability, grants, CLI); API **63 passed** (28 new: login/logout/expiry/inactive, lockout, cookie flags, CSRF and
  input limits, four roles through real sessions, audit trail, cross-language hash vector, extended least-privilege
  checks); web **22 passed** (6 new: redirect + return, failed sign-in, open-redirect guard, sign-out, session expiry,
  role footer); `tsc --noEmit` clean; `vite build` OK (99 kB gzipped JS).

### Phase 4b (committed `0f57cd6`, 2026-12-22)
- **[Implemented]** `web/` (npm workspace): React 19 + React Router 8 + TanStack Query 5 + Tailwind 4 + Vite 8.
  - Catalog: debounced search, filters (type, domain, schema, sensitivity, status), pagination, "10,000+" totals,
    status and sensitivity badges, "Restricted — definition hidden" notes; all state in the URL (shareable, back button).
  - Table detail: approved definition vs current UC comment when drifted/not published, metadata, columns with
    per-column status, deep links to a column (`#col-<name>`).
  - Overview: status cards per object type linking to the filtered catalog, last successful sync, failed-sync warning,
    recent sync runs.
  - Dev server on 127.0.0.1:5173 proxies `/api` (same origin, no CORS); `npm run dev` starts API + UI (`concurrently`).
- New dependencies: `react`/`react-dom` 19.3.1, `react-router` 8.5.5, `@tanstack/react-query` 5.108.9; dev `vite` 8.4.5,
  `@vitejs/plugin-react`, `tailwindcss`/`@tailwindcss/vite` 4.3.5, `vitest`, `jsdom`, Testing Library; root
  `concurrently` 10.1.0 (`npm audit`: 0 vulnerabilities).
- Tests: web **16 passed** (badges, pagination, catalog URL/filters/restricted/empty/error, table drift view and
  404, overview, network failure); `tsc --noEmit` clean; `vite build` OK (97 kB gzipped JS).

### Phase 4a (committed `c11f8e5`, 2026-12-22)
- **[Implemented]** Migrations `006`–`008`: `catalog_search` materialized view (v2 after benchmarking), `pg_trgm`
  indexes, result-order B-tree, `datahub_readonly` group role (ADR-022, ADR-023, ADR-025).
- **[Implemented]** Python: sync and definitions import refresh the view `CONCURRENTLY` in their transaction;
  `python -m datahub_ai db create-api-role` (read-only login role from `.env`).
- **[Implemented]** `api/` (npm workspace): Express 5 + TypeScript, `pg`, zod validation, helmet; endpoints
  `/api/health`, `/api/catalog/overview`, `/api/search`, `/api/tables/:fullName`, `/api/sync-runs`; binds 127.0.0.1;
  connects as the read-only role; RESTRICTED column definitions hidden and unsearchable for the fixed server-side
  `BUSINESS_USER` viewer (ADR-024); errors without internals.
- **[Implemented]** Benchmark: `scripts/bench/seed_bench_db.py` (50,000 objects) + `npm run bench`. First version failed
  NFR1 (p95 823 ms); after diagnosis with `EXPLAIN ANALYZE` and migration 008: **p95 54 ms overall, worst scenario
  85 ms**; 536 ms with index scans disabled ([BENCHMARKS.md](BENCHMARKS.md)).
- New dependencies: API `express` 5.3.0, `pg` 8.23.1, `zod` 4.6.7, `helmet` 9.0.0; dev `typescript` 7.1.2, `tsx`,
  `vitest` 5.1.2, `supertest`, `@types/*` (`npm audit`: 0 vulnerabilities).
- Tests: Python **244 passed** (8 new: search-view refresh, API role); API **35 passed** (Vitest + supertest against
  `datahub_test` seeded by the Python CLI); `tsc --noEmit` clean. Run on 2026-12-22.

### Phase 3 (committed `1297529`, 2026-12-21)
Architecture change agreed at the start of Phase 3 (ADR-018): **governed definitions are mastered in DataHub**
(upload/UI); UC comments are a publish target; UC is authoritative only for structure.

- **[Implemented]** `docker-compose.yml`: `pgvector/pgvector:1.0.0-pg17` (PostgreSQL 17.12, pgvector 1.0.0), port on
  127.0.0.1 only, named volume, healthcheck; credentials in git-ignored `.env` (random local password) (ADR-021).
- **[Implemented]** `db/migrations/001–005` + runner `datahub_ai/db/migrate.py`: checksums, one transaction, advisory
  lock, tamper/missing detection (ADR-019). Tables: `metadata_sync_runs`, `uc_schemas`, `uc_tables`, `uc_columns`,
  `definition_import_runs`, `table_definitions`, `column_definitions`; views `catalog_table_entries`,
  `catalog_column_entries`.
- **[Implemented]** Governed definitions (`datahub_ai/definitions/`): validated import, versioned upsert, idempotent
  re-import, partial files touch only listed objects, rejected imports logged (ADR-018).
- **[Implemented]** Sync (`datahub_ai/sync/`): full + incremental (watermark, 5-min overlap), SHA-256 content hashes,
  soft delete/restore of schemas/tables/columns, mass-deletion guard (20 %, empty provider), one transaction per run,
  advisory lock against concurrent runs, `metadata_sync_runs` log (ADR-020).
- **[Implemented]** Reconciliation views and `reconcile` command: `IN_SYNC`, `NOT_PUBLISHED`, `DRIFTED`,
  `UNDOCUMENTED`, `ORPHANED`.
- CLI: `db migrate`, `definitions import`, `sync`, `reconcile`; DB connection errors exit 2 without exposing the password.
- Validator `Change` now carries business name, sensitivity, domain and owner (backward compatible).
- New pinned dependencies: `psycopg[binary]==3.3.10`, `python-dotenv==1.2.4`.
- Local demo database: migrated, full sync (6 schemas, 16 tables, 233 columns), baseline dictionary imported
  (249 definitions); reconciliation 16/16 tables and 233/233 columns `IN_SYNC`.
- Tests: **236 passed** (185 earlier + 51 Phase 3 = 13 migrations/settings + 5 hashing + 16 sync + 12 definitions/
  reconciliation + 5 CLI; 36 are `integration` tests). Run on 2026-12-21 with the container up: 236 passed in 48 s.
  With the container stopped: 201 passed, 35 skipped (skip reason printed).

### Phase 2 (committed `6defd76`, 2026-12-21)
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
| Docker 29.8.2 / Compose v5.6.0 | Installed; Docker Desktop started manually when needed |
| Java 17 | Installed (needed for local PySpark) |
| PostgreSQL 17.12 + pgvector 1.0.0 | Docker container `datahub-postgres` (ADR-004, ADR-021); not installed natively |
| GitHub CLI | Not installed (optional); repository `Arthur-Cao/datahub-ai` created through the REST API |
| Databricks Free Edition | Not yet checked (docs/DATABRICKS_CAPABILITIES.md) |

Hardware: 16 GB RAM, Intel i7-7600U (2 cores), ~46 GB free disk — local LLMs will be slow (ADR-006).

## Known issues / limitations

- Publishing works only against the **[Simulated]** mock provider; there is no Databricks provider yet.
- Complex Databricks types (ARRAY, MAP, STRUCT, INTERVAL) are reported as INVALID_DATA_TYPE (not used by the catalog).
- Only business definitions are published to Unity Catalog; business name, domain, owner and sensitivity are
  stored as governed definitions in PostgreSQL.
- `definitions import` writes governed definitions without approval (bootstrap path); definitions record the
  approving change request (`last_change_request_id`), not a user column.
- Publishing is asynchronous and run by hand (`publish-approved`); there is no scheduler yet, so approvals stay
  `PENDING_PUBLISH` until the next run. Only business definitions become UC comments.
- A direct UC edit is overwritten by the next publish of that object (DataHub is the master); until then it shows
  `DRIFTED`. The replaced text is kept in `metadata_publish_jobs.previous_comment`.
- The reconciliation summary gets slower with many pending jobs (~0.6 s for 48,000 columns with 2,000 jobs, CLI only).
- The mass-deletion guard covers tables only, not columns within surviving tables.
- Incremental sync still lists every table through the mock provider (needed to detect deletions); a Databricks
  provider should list names + `last_altered` cheaply and fetch columns only for candidates (ADR-020).
- The Python jobs connect as the database owner; only the API uses a least-privilege role (ADR-021, ADR-023).
- Sessions have an absolute lifetime (8 h) but no idle timeout; there is no per-IP rate limiting (account lockout
  only), so many usernames can be tried slowly from one address. Account lockout can be abused to lock out a known user
  for 15 minutes (accepted trade-off for a local demo).
- Users are managed only through the CLI (no admin UI); one role per user; explicit per-user grants are planned.
- Excel upload into change requests is planned (proposals are made in the UI).
- After an approval, search and table detail show the change only when the background view refresh has finished
  (instant on the demo data, ~3 s at 50,000 objects); a full refresh per approval will not scale to very large catalogs.
- Table sensitivity is not recomputed when a column's sensitivity changes (ADR-008 is applied at import time only).
- The synthetic `approval_requests.csv` contains 2 open requests that break the RESTRICTED rule; the loader skips them.
- The session cookie is not `Secure` in local development (plain HTTP on 127.0.0.1); set `SESSION_COOKIE_SECURE=true`
  behind HTTPS (Phase 9).
- The audit log's append-only triggers stop accidental or application changes; a database superuser could still
  disable them (a real deployment would ship audit events to separate, write-once storage).
- Expired and revoked session rows are kept (no clean-up job yet).
- Search totals above 10,000 are reported as "10,000+" and paging stops at result 10,000 (ADR-025).
- The search view is refreshed only by sync and definitions import; a manual change to the base tables needs a refresh.
- The Python and API test suites share `datahub_test` and must not run at the same time.
- Browser E2E tests cover 10 key journeys in Chromium only (no Firefox/WebKit, no accessibility audit, no visual
  regression); they run locally and in CI on every push.
- API response types are duplicated in `web/src/api/types.ts` (no shared package yet).
- Generated Databricks SQL is verified by parsing (sqlglot), not by execution; capability checks C1–C10 are pending.
- sqlglot cannot parse `CREATE CATALOG`; that statement is checked textually.
- If Free Edition does not allow `CREATE CATALOG`, the fallback catalog name differs from `ecommerce_dev`, which the
  synthetic datasets reference; a mapping would be needed in Phase 2.
- The mock provider is not safe for concurrent writers (single-user development simulation): run one
  `publish-approved` at a time against it; the concurrent-worker test uses a serialised wrapper.
- Mock UC starts with baseline comments; a real workspace starts without comments (ADR-012).
- PySpark on Python 3.14 is not yet verified (ADR-010; only if a phase needs it). ONNX Runtime 1.32.0 works on 3.14.
- Behaviour tracking: "popular" results can be up to 60 s old (cache per API process); search keywords are free text
  and may contain personal data typed by a user (bounded by `activity purge`, run by hand, no scheduler); no per-user
  rate limit beyond the 30 s duplicate check; `POST /api/activity` was not load-tested.
- Recommendations: generated by hand (no scheduler), so they are as fresh as the last run; no CTR (needs impression
  logging); evaluated on synthetic data whose generator encodes department affinity (RULE wins for that reason) with
  16 tables and 48 users (noisy); HYBRID weights not tuned on a validation window (only the semantic weight is); the semantic stage is evaluated but
  not served (it lost on the hold-out).
- Assistant (8a): the mock embedding is lexical, so synonyms and paraphrases fail (EVALUATION.md); common words such as
  "customer" make out-of-scope questions look answerable; the answerer only quotes definitions (cannot combine facts);
  `rag index` is run by hand after definition changes (no trigger or scheduler), so answers can lag behind approvals;
  a full HNSW rebuild blocks assistant queries until it commits; evaluated on 60 synthetic questions (small, noisy).
- Local embedding model (8b): English only (a question in another language retrieves poorly); worse than the mock on
  ambiguous questions; question embedding adds ~40 ms per question and the first question after start waits for the
  model to load (~4 s); ~90 MB of model files must be downloaded once; switching provider needs a full re-index
  (50k chunks: see BENCHMARKS.md) during which the API answers 503.
- Web tests: the "Invalid Chai property" set-up race is fixed (Phase 9a); one of ten later runs still had a single
  failure that did not reproduce (likely a timing-sensitive test on the loaded host).
- Docker: plain HTTP on 127.0.0.1 only (no TLS/reverse proxy); images are built locally, not published; the Docker
  stack and `npm run dev` share the same database and mock UC by default; `docker compose build` from Git Bash with a
  `/c/...` path fails (bake entitlement check) — use PowerShell.
- Local LLM (8c): validation checks form and names, not meaning — 13 of 34 accepted answers were confident but
  unsupported on manual review; 10–25 s per summary on this CPU; outputs are close to but not exactly repeatable
  (35/42 identical across runs); one generation at a time (others get BUSY); English only; needs Ollama and ~3 GB RAM.
- Popular counts only `VIEW_TABLE` events; column views count towards "recently viewed" but not popularity.
- Reproducibility is guaranteed for the pinned library versions; upgrading Faker/NumPy may change outputs
  (the freshness test will detect this).

## Next steps

1. Optional LLM follow-ups: gate generation on retrieval confidence (threshold on dev), sentence-level entailment
   check; cross-language support needs a translated evaluation set first.
2. Optional, any time: re-run the benchmark on an idle machine (the 2026-12-23 re-run on a busy host met NFR1 in every
   scenario, see BENCHMARKS.md); run capability checks C1–C10.
