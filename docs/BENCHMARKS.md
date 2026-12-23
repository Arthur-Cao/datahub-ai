# Benchmarks

## Catalog search API (NFR1: p95 < 300 ms locally) — Phase 4a, 2026-12-22

**Setup.** `python -m scripts.bench.seed_bench_db` builds `datahub_bench` with the real migrations and 50,000
deterministic synthetic objects (40 schemas × 50 tables × 24 columns; ~92 % documented). `npm run bench` starts the
real Express app on 127.0.0.1, connected as the read-only API role, and measures end-to-end HTTP latency
(routing, validation, SQL, JSON) sequentially: 60 rounds × 9 scenarios after 5 warm-up rounds. The run is repeated
with `enable_indexscan = off, enable_bitmapscan = off` for the session to show what the indexes contribute.

**Machine.** Laptop, Intel i7-7600U (2 cores), 16 GB RAM, Windows 10, Docker Desktop, PostgreSQL 17.12 + pgvector
1.0.0 (`pgvector/pgvector:1.0.0-pg17`, default settings, `work_mem` 4 MB), Node.js 24.14.

The synthetic vocabulary is small (~40 words), so a "common" keyword such as `transaction` matches 14,038 of 50,000
objects (28 %) — a deliberately harsh case; real definitions are far more varied.

### Phase 8c: local LLM summaries (Ollama on CPU, 2026-12-23)

Host: i7-7600U (2 cores / 4 threads), no usable GPU; Ollama 0.40.25 in Docker Desktop (4 CPUs, 7.7 GB). Prompts are
the real ones built from dataset-F retrievals (mean 291 prompt tokens, 29 output tokens). One generation at a time.
Latency is per `/summarize` generation, excluding the one-off model load. Reproduce: `npm run llm:eval -w api`.

| Model | Questions | p50 | p95 | Max | Prompt tok/s | Output tok/s | Model load | Container RAM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| qwen2.5:1.5b-instruct (run 1) | 42 | 13.3 s | 25.5 s | 28.0 s | 34.7 | 4.9 | 7–31 s | 2.8 GB |
| qwen2.5:1.5b-instruct (run 2) | 42 | 11.9 s | 17.2 s | 19.3 s | 47.2 | 5.3 | 8.6 s | — |
| llama3.2:3b (spike) | 5 | 30.9 s | 56.5 s | 56.5 s | 22.0 | 2.7 | 117 s | 5.2 GB |

Model load is the first call after Ollama starts (31 s cold, 7–9 s when the files are in the OS cache); `keep_alive`
15 min keeps the model in memory. The two qwen runs differ by up to 30 % on the same prompts: the laptop was also running
other work, so treat these as orders of magnitude (10–25 s), not precise figures. No timeouts at `LLM_TIMEOUT_MS`
60 s. This is why generation is on demand (a button), not part of every question.

### Phase 8b: local embedding model (all-MiniLM-L6-v2, ONNX Runtime, 2026-12-22) — heavily loaded host

Host CPU at 100 % during all of these runs (other desktop programs), so absolute times are upper bounds.

| Operation | Time |
|---|---:|
| `rag model download` (~90 MB, SHA-256 verified) | 35 s |
| Model load (Python / Node.js) | 4.7 s / 3.7 s |
| Python batch embedding, idle-ish host (batches of 32) | ~32 chunks/s |
| `rag index` of the 50,000 bench chunks with the local model (all re-embedded + HNSW rebuilt) | 60.5 min |
| … of which embedding (~17 chunks/s under load) | ~50 min |
| … of which `CREATE INDEX … USING hnsw` | ~8 min |
| One question in Node.js (tokenise + model + pooling), 1 thread | p50 10.8 / p95 40.6 ms |

The mock embedding built the same index in 288–362 s; the model makes the first build ~10× slower. Incremental
re-runs only embed changed chunks, so day-to-day cost depends on how many definitions change.

**HNSW quality with local vectors** (same 50 queries and method as 8a, top 8, `prepare=False`):

| Viewer | HNSW recall@8 vs exact | HNSW median | Exact median |
|---|---:|---:|---:|
| Business User (restricted filtered) | 0.998 (min 0.875) | 64 ms | 979 ms |
| Governance Officer (no filter) | 0.998 (min 0.875) | 76 ms | 1,017 ms |

**ONNX Runtime threads (bug found by the benchmark).** The first `EMBEDDING_PROVIDER=local npm run bench` gave the
assistant p50 ~400 ms and p95 0.8–1.5 s although one embedding takes ~11 ms. An A/B in one process (embed, then the
same pgvector query, 45 questions × 2 rounds) showed the cause: with ONNX Runtime's default thread pool the query after
an embedding took p50 180–183 ms; with `intraOpNumThreads: 1, interOpNumThreads: 1` 51–59 ms. The pool threads keep
spinning after each run and take the CPU PostgreSQL needs (2 cores). The API now uses one thread (ADR-034); the Python
batch job keeps the default pool (throughput, no database query competing per text).

**HTTP (`EMBEDDING_PROVIDER=local npm run bench`, with indexes):**

| Scenario | Default thread pool p50 / p95 ms | One thread p50 / p95 ms |
|---|---:|---:|
| assistant: column question | 393.6 / 1094.9 | 88.6 / 264.7 |
| assistant: table question | 417.3 / 828.9 | 75.9 / 257.5 |
| assistant: nothing similar | 403.1 / 1472.2 | 97.1 / 227.1 |
| all requests (900) | 103.6 / 608.5 | 39.5 / 195.6 |

With one thread NFR1 (p95 < 300 ms) is met for every scenario, also on this loaded host (8a mock on a noisy host:
assistant p95 78–118 ms; the model adds ~10–40 ms per question plus the load). One earlier run stopped at the first
scenario with an HTTP 500 right after the 60-minute index build (cold cache; not reproduced in the two later runs).

After the measurement the bench database was re-indexed with the mock model, so the default `npm run bench` works
(the API answers 503 `INDEX_NOT_READY` when the index was built with another model).

### Phase 8a: metadata assistant (migration 014, 2026-12-22) — noisy host

The seed script now also runs `rag index`: 50,000 chunks (2,000 tables + 48,000 columns, 4.5 % restricted).
Windows Update (TiWorker), Defender and Explorer kept the host CPU near 100 % for part of these runs, so absolute
times are upper bounds; the ratios are the point.

| Index operation (Python batch, 50k chunks) | Time |
|---|---:|
| First build, rows inserted into the existing HNSW graph (first version) | 405 s |
| First build, rows loaded then HNSW built once (`should_rebuild`, ADR-033) | 288–362 s |
| … of which: embedding in pure Python (~1 ms/chunk) + `to_pgvector` text | ~80 s |
| … of which: `CREATE INDEX … USING hnsw` (`maintenance_work_mem` 64 MB) | 66–129 s |
| Re-run, nothing changed (build chunks + compare hashes) | 4.9 s |
| Re-run, 500 chunks changed (1 %, inserted into the graph) | 7.1 s |

`maintenance_work_mem` 256 MB fails in the container (`/dev/shm` is 64 MB by default in Docker); raising it would need
`shm_size` in docker-compose. The HNSW index is 98 MB, the table with TOAST 217 MB.

**Retrieval quality of the index (50 queries built from bench names, top 8, `prepare=False`):**

| Viewer | HNSW recall@8 vs exact | HNSW median | Exact (seq scan) median |
|---|---:|---:|---:|
| Business User (restricted filtered, iterative scan) | 0.998 (min 0.875) | 86 ms | 894 ms |
| Governance Officer (no filter) | 1.000 | 97 ms | 922 ms |

A single `EXPLAIN ANALYZE` on a quieter moment: HNSW index scan 21.5 ms (2,300 buffers), exact 1,115 ms (129,000
buffers: every vector is read). A first attempt reported "exact 7 ms" — psycopg had auto-prepared the statement after
five runs and both variants reused the HNSW plan; measured again without prepared statements.

**HTTP (`npm run bench`, with indexes, quieter of two runs):** assistant column question p50 35.2 / p95 118.2 ms,
table question 29.6 / 98.7 ms, no similar chunk 32.4 / 78.1 ms; all 900 requests p50 18.8 / p95 112.8 ms — NFR1
(p95 < 300 ms) still met. The second run was slow across all scenarios (browse p50 120 ms instead of 12 ms) because of
the host load. In both runs the "index scans disabled" mode aborted at the deep-page scenario with the API's 5 s
statement timeout (the same query took 1.2–1.4 s in psql at that moment, against ~0.5 s in Phase 5a); a re-run on an
idle machine is still to do.

### Phase 7: recommendation batch job (migration 013, 2026-12-22)

On `datahub_bench` (2,000 tables, 201 users, 200,000 events of which 170k are table/column views or clicks), host CPU
~64 %, three runs of `python -m datahub_ai recommendations generate` (top 5 per user, 1,005 rows written):
11–13 s end to end. Profiled in one process: loading the events 3.8 s (psycopg rows → DataFrame), building the
model 1.2 s (user × table matrices, 2,000 × 2,000 cosine), ranking 0.3 s; Python start-up and imports ≈ 4 s.
`recommendations evaluate` (five strategies, two Ks): ~11 s. Quality metrics on this random benchmark data are
meaningless; see EVALUATION.md for the sample-data results. A faster load (`COPY … TO STDOUT`) is the first
optimisation if it ever matters; it does not for a batch job.

### Phase 6: behaviour endpoints (migration 012, 2026-12-22) — measured with 200,000 events

The seed script now also creates 200 users and 200,000 events over 180 days (Zipf-like table popularity; ~33 %
`VIEW_TABLE`), and `npm run bench` adds three scenarios. Host CPU was at ~70 % from other software during these runs.

| Scenario (with indexes) | p50 ms | p95 ms | max ms |
|---|---:|---:|---:|
| recently viewed (own events, ~1,000 for the bench user) | 13.9 | 25.7 | 92.3 |
| popular datasets, 30 days (cached 60 s) | 4.5 | 12.0 | 36.0 |
| popular datasets, 365 days (cached 60 s) | 4.5 | 8.0 | 16.5 |
| all 720 requests (incl. search scenarios) | 11.4 | 77.3 | 211.7 |

The cached figures are mostly cache hits (the run is shorter than the TTL); the cost of a miss is the database query.
First version, measured in the database with `EXPLAIN ANALYZE`: `count(DISTINCT user_id) … GROUP BY table` **sorted
every event on four text keys** — 98 ms for 30 days (10,926 events), 768 ms for 365 days (65,967 events, external merge
sort, 4 MB on disk with `work_mem` 4 MB); over HTTP, uncached, p95 283 ms and 1,215 ms. Fix (ADR-031): two hash
aggregations (per table and user, then per table) — 10 runs each: 30 days median 98 ms (52–210), 365 days median
166 ms (117–267) — plus the 60 s cache, because the list is the same for every user.

### Re-check after Phase 5c (migration 011, 2026-12-22) — NFR1 still met, noisy run

Migration 011 adds a `PENDING_PUBLISH` branch (an `EXISTS` on `metadata_publish_jobs`) to the reconciliation views that
`catalog_search` is built from; the search queries and the view's columns did not change. Three `npm run bench` runs on
the same laptop while other software kept the CPU at ~30–70 %:

| Run | all 540 requests p50 ms | p95 ms | max ms |
|---|---:|---:|---:|
| 1 | 39.5 | 200.5 | 431.7 |
| 2 | 15.5 | 137.3 | 680.0 |
| 3 | 13.6 | 129.2 | 304.1 |

Run 3 per scenario p50 matches 5a (browse 8.7, table detail 8.5, deep page 18.8 ms); the tails are background load, not
the change. Measured directly in `datahub_bench` (`REFRESH MATERIALIZED VIEW CONCURRENTLY catalog_search`): 2.6–3.1 s
with no pending jobs and 2.3–3.1 s with 2,000 pending jobs — the same as before 5c (2.5–2.9 s). The full
reconciliation summary over 48,000 columns goes from ~0.1 s to ~0.6 s with 2,000 pending jobs (used by the CLI only).
A re-run on an idle machine is still to do before quoting new p95 figures.

### Result: with sign-in (Phase 5a, migration 009) — NFR1 met

Since Phase 5a every request is authenticated: the bench signs in once as `bench.reader` (a Business User created by
the seed script) and each request carries the session cookie, so the measured time includes the session lookup
(one indexed query on `user_sessions` ⋈ `users`). Same machine, same data, run on 2026-12-22.

| Scenario | p50 ms | p95 ms | max ms |
|---|---:|---:|---:|
| browse, first page | 10.1 | 19.0 | 30.2 |
| keyword in definitions (common) | 62.2 | 99.8 | 179.4 |
| name fragment (`refu`) | 15.1 | 21.4 | 33.1 |
| specific name (`refund_amount`) | 11.9 | 20.2 | 54.4 |
| no match | 7.5 | 15.5 | 26.8 |
| filters only | 9.3 | 17.3 | 25.3 |
| keyword + status filter | 11.5 | 25.1 | 40.7 |
| deep page (page 200 × 50) | 18.7 | 42.8 | 53.6 |
| table detail (24 columns) | 7.5 | 19.5 | 48.0 |
| **all 540 requests** | **12.2** | **64.0** | **179.4** |

Compared with the Phase 4a run below, p50 rose by ~4 ms and p95 by ~10 ms (session lookup plus run-to-run noise on a
2-core laptop). With index scans disabled: p95 545.0 ms. `q=refund` executes in 8.4 ms with the trigram bitmap scans.
Login itself is deliberately slow (scrypt, ~0.7 s measured through the dev proxy) and is not part of this benchmark.

### Result: v2 (migration 008, Phase 4a) — NFR1 met

| Scenario | p50 ms | p95 ms | max ms |
|---|---:|---:|---:|
| browse, first page | 6.0 | 12.5 | 38.0 |
| keyword in definitions (common) | 52.5 | 85.1 | 112.3 |
| name fragment (`refu`) | 11.3 | 20.9 | 39.0 |
| specific name (`refund_amount`) | 8.3 | 16.2 | 35.8 |
| no match | 3.9 | 10.8 | 19.4 |
| filters only | 5.2 | 11.5 | 13.9 |
| keyword + status filter | 7.5 | 16.5 | 30.3 |
| deep page (page 200 × 50) | 14.2 | 30.9 | 37.8 |
| table detail (24 columns) | 4.4 | 12.8 | 54.6 |
| **all 540 requests** | **8.1** | **54.4** | **112.3** |

Same run with index scans disabled: all requests p50 59.3 ms, **p95 535.5 ms**; `q=refund` executes in 60.2 ms
with a sequential scan versus 6.2 ms with the trigram bitmap index scans.

### Result: v1 (migration 006) — NFR1 failed, kept for the record

| Scenario | p50 ms | p95 ms |
|---|---:|---:|
| browse, first page | 127.7 | 268.6 |
| keyword in definitions (common) | 197.6 | 302.3 |
| deep page (page 200 × 50) | 811.8 | 1162.8 |
| targeted searches (fragment, name, no match, filters) | 4–16 | 9–29 |
| **all 540 requests** | **11.5** | **823.4** |

`EXPLAIN (ANALYZE, BUFFERS)` showed three causes:

1. `count(*) OVER ()` materialised every matching row (wide rows with definitions) and **spilled to disk**
   (`temp read/written`), even when only 20 rows were returned.
2. Deep pages sorted 50,000 rows with an **external merge sort (15 MB on disk)** because no index matched the
   result order.
3. Definition matches were re-checked **twice** with `ILIKE` (index recheck, then the filter), because the
   permission rule was inside the `OR`.

### Changes that fixed it (ADR-025)

| Change | Effect |
|---|---|
| Separate count query, capped at 10,000 (`total` + `totalCapped`), run in parallel with the page query | No window materialisation; the count stops early |
| Paging limited to the first 10,000 results (like Elasticsearch `max_result_window`) | Bounded `OFFSET` cost |
| B-tree index on the result order `(object_type DESC, full_name)`; no `ORDER BY` rank when there is no search term | Browsing and deep pages walk the index instead of sorting |
| Pre-lowered `search_name` / `search_definition_*` columns; `LIKE` instead of `ILIKE` | Cheaper recheck (byte comparison) |
| `search_definition_public` (NULL for RESTRICTED column definitions) chosen by viewer | Permission rule becomes the indexed condition; no second pass |

Reproduce: `python -m scripts.bench.seed_bench_db` then `npm run bench` (Docker Desktop running).
