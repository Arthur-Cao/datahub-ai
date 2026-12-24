# Learning Notes

## Phase 0

### Python virtual environment (venv)
A venv is an isolated Python installation for one project (`.venv/`). Packages installed there do not affect the
global Python. Data Engineering analogy: a Databricks cluster with its own library set. A venv stores absolute
paths, so it must be recreated if the project folder is moved or renamed — it is never committed to Git.

### Reproducible randomness
`np.random.default_rng([seed, stream])` gives a pseudo-random generator: same seed → same sequence. Using a separate
*stream* per generator means editing the users generator does not change the activity generator's random numbers.
Reproducibility also needs: no `datetime.now()`, pinned library versions and deterministic file formats.

### Why an .xlsx file is not deterministic by default
An `.xlsx` is a zip archive of XML files. Each zip entry stores a modification time, and `docProps/core.xml` stores
created/modified timestamps. `common.write_xlsx` rewrites the archive with fixed timestamps so the file hash is stable.

### Behaviour modelling instead of random data
Random events contain no signal, so a recommender trained on them can learn nothing. The generator encodes
structure — department → domain preferences, popularity, personal taste (Dirichlet distribution) and session
patterns — so that collaborative filtering and evaluation are meaningful.

**Dirichlet distribution:** produces a random probability vector around a base vector. A high concentration
(40) keeps each user close to their department profile; a low one makes users more individual.

### Data quality tests with pytest
Tests are plain functions starting with `test_`; `assert` statements express expectations; fixtures (`@pytest.fixture`)
provide shared inputs (here: one generated dataset per test session). Analogy: Great Expectations / DLT expectations,
but in code. A test immediately found a real bug: late-night sessions produced events after the reference time.

### Git line endings on Windows
Windows uses CRLF, Linux/macOS use LF. `.gitattributes` with `eol=lf` stores generated data with LF everywhere so
hashes are identical on every OS (important for CI on Linux later). The first CI run showed that this is not enough
for `.xlsx`: a workbook is a zip, its deflated bytes depend on the zlib build, and openpyxl writes CRLF inside cells on
Windows — so the staleness test compares decompressed entries and the generator normalises CRLF in the XML.

## Phase 1

### Interface vs implementation (`typing.Protocol`)
`MetadataProvider` only lists method signatures; `MockMetadataProvider` implements them. Publishing and sync code
will accept "anything with these methods", so swapping the mock for a real Databricks provider changes no caller.
`Protocol` is *structural typing*: a class satisfies it by having the methods, without inheriting from it.
Analogy: a Spark `DataSource` — the job reads `spark.read.format(x)` and does not care whether `x` is Delta or CSV.

### Why validate identifiers but escape literals
Identifiers (table/column names) have a tiny legal alphabet, so the safe approach is an **allow-list**
(`^[a-z_][a-z0-9_]*$`) and reject everything else. Comments are free text and must allow any character, so they are
**escaped** into a string literal instead. Two different problems, two different tools.

### Databricks string literals are not PostgreSQL string literals
In PostgreSQL `'it''s'` means `it's`. In Spark/Databricks SQL the backslash is the escape character, and `'it''s'`
is two adjacent literals that get concatenated to `its` — no error, just silently wrong data. Lesson: escaping rules
are dialect-specific; test them with a parser, and confirm on the real engine (capability check C7).

### Atomic file writes
Writing a JSON file in place can leave a half-written file if the process dies. Writing to a temporary file in the
same folder and then `os.replace` (an atomic rename) means readers see either the old or the new file, never a mix.
Analogy: a Delta commit — the transaction log entry appears all at once or not at all.

### Generated SQL instead of hand-written SQL
The DDL is generated from `catalog_spec.py`, like the datasets. A freshness test regenerates it and compares bytes
with the committed files, so the spec and the SQL can never drift apart unnoticed.

### What a parser test proves (and what it does not)
sqlglot parses the generated SQL with a Databricks dialect, so tests can check structure (column names, types,
NOT NULL, foreign key values) rather than strings. It does not prove the statements run in Databricks: permissions,
Free Edition limits and engine behaviour are verified separately and manually.

## Phase 2

### Test cases first, code second
The 13 validation files and `expected_results.json` were written in Phase 0, before any validator existed. One
parametrised test runs every case and compares errors as a multiset (`collections.Counter`), so order does not matter
but every missing or extra error fails. Analogy: writing the DLT expectations before the pipeline.

### Validation order matters
Required fields → identifier format → enumerations/types → duplicates → existence → type mismatch → change
preview. Later checks are skipped when earlier ones make them meaningless (no existence check for an invalid name;
only the first missing level is reported). This keeps error lists short and actionable for business users.

### Idempotency
Running the same operation twice gives the same end state. The publisher re-reads the current comment and skips the
write if it already matches, so a failed run can simply be re-run. Analogy: `MERGE` instead of `INSERT` in a pipeline.

### Optimistic concurrency (CONFLICT)
The preview records the comment it saw. Just before writing, the publisher checks that the comment has not changed;
if it has, it refuses (CONFLICT) instead of overwriting someone else's edit. No locks are held — the check happens at
write time. Same idea as Delta Lake's optimistic concurrency control on concurrent writes.

### Retries: transient vs permanent errors
Only errors that can disappear on their own (timeouts, throttling, a warehouse starting) are retried, with
exponential backoff (0.5 s, 1 s, ...). Permanent errors (object not found, no permission) fail immediately —
retrying them wastes time and hides the real problem. The sleep function is injected so tests run instantly.

### Dependency injection for testability
`Publisher(provider, sleep=..., clock=...)` receives its collaborators instead of creating them. Tests pass a fake
provider that fails twice, a sleep that records delays, and a fixed clock — no real waiting, no randomness.

### Text encoding across process boundaries
Python on Windows writes to a pipe using the system code page unless told otherwise. If that is cp1252, printing
`中文` crashes. The CLI forces UTF-8 so the Node API (Phase 4) can always decode the output. Lesson: whenever two
programs exchange text, agree on the encoding explicitly.

## Phase 3

### Desired state vs actual state
Governed definitions are the *desired state* (what the business approved); Unity Catalog is the *actual state*
(what is really there). Publishing moves actual towards desired; reconciliation reports the difference
(`IN_SYNC`, `NOT_PUBLISHED`, `DRIFTED`, `UNDOCUMENTED`, `ORPHANED`). Analogy: Terraform `.tf` files vs real
resources, `apply` and drift detection. Never copy actual state back into desired state automatically.

### Docker Compose for local infrastructure
`docker compose up -d --wait` starts PostgreSQL and waits for its healthcheck. Data lives in a named *volume*, so
`docker compose down` keeps it and only `down -v` deletes it. The port is published on `127.0.0.1` only, so nothing
on the network can reach the database. Credentials come from `.env`, which Compose reads automatically.

### Migrations
A migration is a numbered SQL file applied once, in order, and recorded in `schema_migrations`. Never edit an applied
migration (a checksum detects it) — add a new one, like never rewriting a published Delta table version. PostgreSQL
DDL is transactional: `CREATE TABLE` inside a failed transaction disappears. (Databricks/Delta DDL is not
transactional in this way.)

### Watermark + hash incremental load
Watermark (`last_altered > last successful max − overlap`) chooses *what to look at*; a content hash decides *whether
to write*. Same pattern as an incremental Spark job with `MERGE ... WHEN MATCHED AND src.hash <> tgt.hash`. Only a
SUCCEEDED run moves the watermark, so a failed run is simply retried.

### Soft delete and the mass-deletion guard
Missing objects get `is_deleted = true` instead of `DELETE`, keeping history and references. If a run would delete
"too much" (> 20 % of tables, or the source returns nothing), it is far more likely a source problem than real
deletes, so the run aborts. Analogy: a DLT expectation with `ON VIOLATION FAIL UPDATE`.

### One transaction per run, run log outside it
All writes of a sync happen in one transaction: commit = all, failure = nothing. The run log row is written with
separate statements, so a FAILED or ABORTED run is still recorded even though its data changes were rolled back.

### Advisory locks
`pg_try_advisory_xact_lock(key)` is an application-defined lock on a number, released automatically at the end of the
transaction. It prevents two sync jobs from running at once — like `max_concurrent_runs = 1` on a Databricks job.

### Parameterised queries with psycopg
`conn.execute("... WHERE full_name = %s", (name,))` sends the value separately from the SQL text, so it can never
change the statement. Identifiers that must be composed (e.g. `CREATE DATABASE`) use `psycopg.sql.Identifier`.
PostgreSQL uses standard `''` quote doubling, unlike Databricks (ADR-011) — but with parameters you never escape by hand.

### Integration tests with a real database
Tests use a separate `datahub_test` database, reset before every test, and skip with a clear reason if Docker is not
running. Real database tests catch what mocks cannot: constraint violations, transaction behaviour, lock behaviour.

### Measure before optimising
The first test run took 4.5 minutes. Timing a single connection showed `localhost` cost 2.1 s on Windows (IPv6 tried
first) and `127.0.0.1` 0.05 s. One setting fixed it.

## Phase 4

### Materialized view as a serving table
`catalog_search` is precomputed from the reconciliation views — like a Gold table built for one read pattern.
`REFRESH MATERIALIZED VIEW CONCURRENTLY` rebuilds it without blocking readers (needs a unique index); running it inside
the writer's transaction means the API sees new data exactly when it is committed.

### Trigram indexes (`pg_trgm`)
A trigram index splits text into 3-character pieces (`cus`, `ust`, `sto`, …), so `LIKE '%cust%'` can use an index —
a normal B-tree cannot help with a leading `%`. Full-text search works on words and would not match `cust` inside
`customer_info`.

### Reading `EXPLAIN (ANALYZE, BUFFERS)`
Look for `Seq Scan` vs `Bitmap Index Scan`, `Sort Method: external merge  Disk`, `temp read/written` (spill to disk),
and `Rows Removed by Filter`. Same habit as reading the Spark UI for spills and skew. Here it showed a window count
spilling to disk, a 15 MB disk sort and a double recheck — three different fixes.

### Pagination and counts
`OFFSET` reads and discards rows, so deep pages get slower; an index on the sort order keeps it cheap, and capping
paging at 10,000 bounds the worst case. Exact counts of broad searches are expensive and rarely useful: count up to a
cap and show "10,000+". Keyset pagination (`WHERE (type, name) > (last_type, last_name)`) suits infinite scroll.

### Least privilege in the database
The API logs in as a role that can only `SELECT` four views. Views run with their owner's rights, so the API never
touches base tables. Even an SQL injection bug could not change metadata — defence in depth.

### Permission filtering in the query, identity on the server
RESTRICTED definitions are removed inside the SQL (before ranking and counting), not in the UI — hiding in the browser
is not security. The viewer comes from the server (fixed until Phase 5), never from a header or parameter.

### Express + TypeScript + zod
Express routes stay thin: zod parses and validates query parameters (unknown or out-of-range values → 400), a query
function talks to PostgreSQL with `$1` parameters, one error handler turns exceptions into a stable JSON shape without
leaking internals. Express 5 forwards errors thrown in async handlers automatically.

### React data fetching with TanStack Query
`useQuery({ queryKey, queryFn })` caches responses by key, deduplicates requests and tracks loading/error state.
`placeholderData: keepPreviousData` keeps the old page visible while the next one loads. The analogy: a cache in
front of a slow source, keyed by the request parameters.

### URL as state
Search text, filters and page live in the URL (`useSearchParams`), so a result list can be bookmarked, shared and
restored with the back button. Typing is debounced (300 ms) so the API is not called on every keystroke.

### Dev proxy instead of CORS
The browser talks only to Vite on :5173; Vite forwards `/api` to the API on :3000. Same origin means no CORS
configuration and no cross-origin attack surface during development.

### Testing layers
API: integration tests against a real, seeded database (Vitest + supertest). UI: component/page tests in jsdom with a
mocked `fetch` (Testing Library queries by role and label, like a user). Browser end-to-end tests come in Phase 9.

## Phase 5a

### Password hashing is deliberately slow
A password hash (scrypt) is designed to cost time *and memory*: ~0.6 s and 32 MB per attempt here. One login does not
notice; an attacker with a stolen table who tries billions of guesses does. A random salt per user means equal
passwords get different hashes, so one cracked hash does not reveal the others. Fast hashes (SHA-256) are right for
change detection (Phase 3 content hashes) and wrong for passwords.

### Sessions vs JWT
A session is a row on the server; the browser holds only a random ticket (like a claim ticket at a cloakroom). Logout
deletes the right to use it immediately. A JWT carries the claims itself and is valid until it expires — logout needs a
deny-list, which is server state again. Storing only SHA-256 of the ticket means a leaked `user_sessions` table cannot
be replayed.

### Cookie flags
`HttpOnly`: JavaScript cannot read the cookie (an XSS bug cannot steal the session). `SameSite=Strict`: the browser does
not send it on requests started by other sites (CSRF). `Secure`: HTTPS only (off on http://127.0.0.1, on in Phase 9).

### Do not leak which usernames exist
Same message and roughly the same time for "no such user" and "wrong password": the API runs scrypt against a dummy
hash when the user does not exist. Otherwise an attacker could first collect valid usernames, then guess passwords.

### Lockout with one atomic UPDATE
`SET failed_login_count = failed_login_count + 1 ...` in a single statement: two concurrent failed logins cannot both
read 4 and write 5. Same idea as a MERGE instead of read-modify-write in a pipeline.

### Append-only audit log
A trigger rejects UPDATE/DELETE/TRUNCATE on `audit_logs`, and the API role only has INSERT. Like an immutable bronze
layer: you add facts, you never rewrite history. A superuser can still disable triggers — a real system ships audit
events to separate write-once storage.

### UI hiding is not security
The UI receives the user's permission list only to hide buttons. Every rule is enforced by the API (middleware) and the
database (grants, SQL filters). Tests call the API directly to prove it.

## Phase 5b

### A state machine as a table
The workflow rules are one small table: action → allowed source states → target state → who may do it. A pure function
`decide(action, request, actor)` answers "allowed?" and is unit-tested for every action × state combination (40 cases)
without a database. The API and the UI ("which buttons?") both use it.

### Pessimistic vs optimistic locking — and why both
- `SELECT … FOR UPDATE` (pessimistic): the second approver *waits* for the first transaction, then sees `APPROVED`
  and gets 409. Like a table lock during a MERGE, but on one row.
- `version` (optimistic): the screen remembers the version it showed; if someone changed the request meanwhile the
  action fails with 409 instead of silently overwriting. Like Delta Lake's optimistic concurrency on commit.
- `base_version`: the proposal remembers which definition it was written against; if the definition moved on, the
  proposal is stale. The same idea as a watermark check before applying an incremental batch.

### Constraints as the last line of defence
"No self-approval" is checked in the API *and* as a `CHECK (reviewer_id <> requester_id)`; "one pending request per
object" is a partial unique index (`WHERE status = 'PENDING_APPROVAL'`). Even a buggy or bypassed API cannot break them.

### Keep transactions short
A materialized view refresh takes ~3 s at 50k objects. Inside the approval transaction it would hold row locks for 3 s
and queue all approvals behind each other. So: commit the business change first, refresh afterwards (single-flight,
merging requests). Same rule as in pipelines: do not hold locks while doing slow work.

### SECURITY DEFINER, carefully
A function that runs with its owner's rights lets the API do exactly one privileged thing (refresh the view) without
owning it. Fix `search_path` and revoke `EXECUTE` from `PUBLIC`, or the function becomes a privilege-escalation hole.

### 404 instead of 403 for things you may not see
A Business User asking for someone else's request gets 404 — the same as for a request that does not exist — so IDs
cannot be probed. Users who may see the request but not act on it get 403.

## Phase 5c

### Transactional outbox
Problem: "update the database AND call an external system" cannot be one transaction. If the API approved and then
called Unity Catalog, a crash in between would lose the publish (or a UC call followed by a rollback would publish an
unapproved text). Fix: write the *intention* (a job row) in the same transaction as the approval; a separate worker
carries it out later. Same idea as writing to a CDC/staging table that a downstream Databricks job consumes.

### `FOR UPDATE SKIP LOCKED` — a queue in PostgreSQL
`SELECT … FROM metadata_publish_jobs WHERE status = 'PENDING' … LIMIT 1 FOR UPDATE SKIP LOCKED` gives each worker a
different row and never makes one worker wait for another — like executors each taking a different partition. No
message broker is needed for this volume.

### Short transactions, retries without sleeping
One transaction per job, holding one row lock for one UC call. A transient error does not `sleep()` inside the
transaction; it records `next_attempt_at = now() + 30 s × 2^(attempt-1)` and moves on. The next run picks the job up
when it is due. Sleeping while holding a lock would block an approval that wants to supersede that job.

### At-least-once + idempotency = effectively once
If the worker dies after writing UC but before committing, the job runs again — and finds the comment already equal
(`SKIPPED_UNCHANGED`). Every external write is preceded by a re-read, like a MERGE that only updates changed rows.

### Supersede instead of queueing every version
Two approvals of the same column before the worker runs: the second marks the first job `SUPERSEDED`; the worker also
checks the definition version before writing. Only the newest text reaches UC — like keeping only the latest row per
key in an SCD1 merge.

## Phase 6

### Identity from the session, never from the payload
The tracking body is `{ actionType, fullName | keyword }`; the user is whoever owns the session cookie. The schema is
`strict()`, so a `userId` field is rejected (400) rather than silently ignored — a client that sends one has a bug or
is probing. Same principle as a Databricks job writing `current_user()` instead of trusting a column in the input.

### Minimal data, enforced by the schema
NFR9 is turned into constraints: per-type `CHECK`s (a SEARCH row has a keyword and no table, a VIEW_COLUMN row has all
four names), a normalised keyword `CHECK`, and no columns for IP, user agent or URL. Like a curated (silver) table that
keeps only the columns the gold layer needs.

### Deduplication under concurrency: advisory locks
"Insert unless the same event exists in the last 30 s" is a check-then-act race: two requests can both see "no row".
`pg_advisory_xact_lock(hash(user_id))` serialises one user's inserts for the length of a tiny transaction; other users
are not affected. A unique index cannot express "within 30 seconds", so the lock is the simple tool here.

### Staging + merge for a bulk load
`activity load-sample` COPYs the CSV into a temporary table, marks bad rows with a reason in one `UPDATE … CASE`, then
inserts the good rows in one `INSERT … SELECT … ON CONFLICT DO NOTHING`. One transaction, set-based, idempotent on the
event id — the same shape as a bronze → silver `MERGE` with a quarantine column.

### Reading a query plan: sort vs hash aggregation
`count(DISTINCT x) GROUP BY y` makes PostgreSQL sort all rows by (y, x); with text keys and a 4 MB `work_mem` that
spilled to disk at 66k rows (770 ms). Aggregating twice (`GROUP BY y, x`, then `GROUP BY y`) lets the planner use two
hash aggregates (~170 ms). In Spark terms: avoiding a big sort-based shuffle by pre-aggregating.

### Cache what is the same for everyone
"Popular datasets" does not depend on who asks and tolerates a minute of staleness, so the API caches it for 60 s
(single-flight: concurrent misses share one query). Per-user data ("recently viewed") is not cached.

### Fire-and-forget tracking in the browser
`fetch(..., { keepalive: true })` lets a request finish even if the user navigates away; errors are swallowed so
analytics can never break the page. React StrictMode runs effects twice in development, so the client also skips an
identical event sent in the last few seconds; the server-side check is the real guarantee.

### Retention is part of privacy
Behaviour data is personal data. Unlike the audit log (append-only), `user_activity` can be purged:
`activity purge --older-than-days 365`, run by the table owner and audited with the count only.

## Phase 7

### Batch scoring + serving table
The model runs as a batch job and writes the top-5 per user into `recommendation_results`; the API only reads. Same
pattern as a scheduled Databricks scoring job that writes predictions to a serving table: the request path stays fast
and simple, and the model can be slow or rebuilt without touching the API.

### Item-item collaborative filtering in a few NumPy lines
Build the user × table matrix R (weighted, decayed views). Cosine similarity between tables = `RᵀR` divided by the
product of column norms. A user's score for table j = weighted average of `S[i, j]` over the tables i they used.
"Because you viewed X" is simply the i with the largest contribution `R[u, i] · S[i, j]`.

### Cold start
A new user has no row in R, so CF has nothing to say. Fall back to what the department uses (only with ≥ 2
colleagues, so no single person's behaviour is exposed), then to global popularity. Deterministic tie-breaks
(popularity, then name) make results reproducible and testable.

### Time-based split, not random
Train on everything before a cut date and test on the period after it, exactly like back-testing a forecast. A random
split leaks the future: a visit next week would help predict a visit last week.

### Baselines keep you honest
Report RANDOM and POPULAR next to the model. With only 16 tables a random top-5 already hits often; a model is only
interesting by how much it beats these, not by its absolute precision.

### Beware evaluating on synthetic data
The generator created behaviour from department → domain affinity, so the department rule "knows the answer key" and
scores best. Saying this out loud is part of the result. Changing weights after looking at the test set would be
tuning on the test set; a separate validation window is the fair way.

### Atomic replace of a serving set
`LOCK TABLE … IN EXCLUSIVE MODE` (readers still allowed), `DELETE`, `COPY` the new rows, commit. Readers see the old
set until the commit, never a mix — like swapping a table version with an atomic overwrite in Delta.

## Phase 8a

### RAG in one sentence
Retrieval-Augmented Generation = find the few documents relevant to a question (retrieval), then answer only from
them (generation), citing them. Like answering a question by first running a filtered query against the catalog and
only then writing a summary of the rows that came back.

### Embeddings and cosine similarity
An embedding turns text into a fixed-length vector so that "similar" texts have vectors pointing in a similar
direction; cosine similarity (dot product of unit vectors) measures it. pgvector stores vectors in a column and
`embedding <=> $q` is the cosine distance (1 − similarity), so "top-k" is just `ORDER BY … LIMIT k`.

### Feature hashing (the mock embedding)
Instead of a learned model, hash each word and character trigram into one of 384 buckets (the "hashing trick", like
bucketing a high-cardinality key into a fixed number of partitions). Same words → overlapping buckets → high cosine.
It is lexical: "client" and "customer" share nothing. Good enough to build and test the whole pipeline for free.

### Twin implementations need a shared fixture
The batch job embeds chunks in Python, the API embeds questions in TypeScript. If they differ by one bit, the vectors
live in different spaces and search silently degrades. A JSON fixture generated by Python and compared by both test
suites is the contract — like a schema contract test between a producer and a consumer job.

### HNSW: approximate nearest neighbours
An exact search compares the question with every vector (a full scan). HNSW builds a layered graph and walks it
towards the nearest vectors: about 10× faster here at 50k rows and finds 99.8 % of the exact top 8. Building the graph
once is much cheaper than inserting rows one by one, so a large reload drops and rebuilds it (like disabling indexes
before a bulk load).

### Filter inside the query, not after
`WHERE NOT restricted OR $canSeeRestricted` runs before the ranking. Post-filtering a top-k would return fewer
results and means restricted rows were fetched at all. An approximate index with a filter can stop early with too
few rows; pgvector's iterative scan keeps walking the graph until k rows pass. Same principle as row-level security.

### Incremental indexing by content hash
Each chunk stores a hash of what was embedded. A re-run only embeds chunks whose hash changed and deletes the ones
that disappeared — CDC on the embedding input, so a no-change run over 50k objects takes ~5 s instead of minutes.

### Evaluating a RAG system
Split the questions into dev and test before tuning anything; tune thresholds on dev, report test. Measure retrieval
(recall@k: were the right objects found?) separately from behaviour (did it answer, ask, or refuse correctly?), and
count leaks as a hard 0 that a test enforces. An extractive answerer that only quotes cannot hallucinate, which makes
it a useful baseline before an LLM is added.

### Measure what you think you measure
The first exact-vs-HNSW timing said "exact 7 ms": psycopg had auto-prepared the statement and both variants reused
the HNSW plan. An `EXPLAIN ANALYZE` showed the truth (1.1 s). Always check the plan behind a surprising number.

## Phase 8b

### A sentence-embedding model is three steps
Tokenize (WordPiece: "order_amount" → `order`, `_`, `amount`, max 256 tokens), run the transformer (one 384-float
vector per token), then **mean pooling** (average the token vectors, ignoring padding via the attention mask) and L2
normalisation. sentence-transformers does this for you; with ONNX Runtime it is ~30 lines, the same in Python and
TypeScript.

### ONNX = portable model file
The trained network is exported once to `model.onnx`; any ONNX Runtime (Python, Node.js, C#, browser) can run it on
CPU. Like writing data in Parquet so Spark, pandas and DuckDB can all read it. Different runtime builds give results
that differ in the 7th decimal, so cross-language tests compare with a tolerance, not bit for bit.

### Pin and verify what you download
The model comes from a fixed revision hash and is checked against SHA-256 before use — like pinning a package version
and checking a file checksum after an SFTP transfer. A truncated or tampered download is deleted, never loaded.

### Never mix vector spaces
Vectors from two models are not comparable (two different coordinate systems), the same way you would not join on
keys from two unrelated sequences. The model name is stored with every vector and part of the change hash; the API
refuses to search an index built with another model.

### "Better model" is a hypothesis, not a fact
The real model understood paraphrases but did not beat the lexical mock overall on 60 synthetic questions; the
answerer's thresholds, tuned on 21 dev questions, did not transfer. Report it as measured. The fix (more data, or a
different answer rule) has to be decided on dev, not on the test results you just saw.

### Validation, then hold-out
To choose a parameter (here the semantic weight) use a validation window **before** the hold-out, then report the
hold-out once. A decision rule needs a minimum gain too: "better by 2 hits out of 147" is noise, and a rule without a
threshold will happily pick noise.

## Phase 9a

### Image vs container vs Compose
An **image** is a frozen, versioned package (OS libraries + runtime + your code), like a built wheel or JAR; a
**container** is one running instance of it; **Compose** describes several containers, their settings and start order in
one YAML file — the local equivalent of a Databricks job with several tasks and dependencies.

### Multi-stage builds
Stage 1 has the whole toolchain (TypeScript compiler, Vite, dev dependencies) and produces build output; stage 2 starts
from a clean base and copies only that output plus production dependencies. The final image never contains the
compiler or the tests — like building a JAR on a CI agent and deploying only the JAR, not the agent.

### Same origin
The API serves the built UI itself, so the browser sees one origin (`http://127.0.0.1:8080`): no CORS, and the session
cookie stays first-party. `/api` is matched first; everything else returns `index.html` so a React route such as
`/tables/...` still works after a page reload.

### Idempotent initialisation
`init` runs on every `up`. Migrations and the API role are safe to repeat, but importing the sample dictionary again
would overwrite definitions that were changed through approved requests — so sample data is loaded only into an empty
database. Same idea as a pipeline that does `CREATE TABLE IF NOT EXISTS` and never re-runs a one-off backfill.

### Least privilege also in containers
Non-root user, ports on 127.0.0.1, secrets only from the environment (never baked into an image layer, where anyone
with the image could read them), and each service gets only the variables it needs: the web app never sees the
database owner's password. Image size matters too: skipping unused GPU libraries cut the app image from 1.29 GB to 450 MB.

## Phase 9b

### What an end-to-end test adds
Unit and component tests check pieces with the neighbours mocked; an E2E test drives a real browser against the real
API and database, like running the whole pipeline on a staging workspace and checking the output tables. It is slower,
so it covers a few key journeys, not every rule (those stay in the API tests).

### Test what users get
The E2E server is the production build (compiled API + built UI on one origin), the same code as the Docker image,
not the Vite dev server — otherwise a bug in static serving or the CSP would pass the tests and fail in production.

### Locators like a user
`getByRole("button", { name: "Approve" })` and `getByLabel("Password")` find elements the way a person (or a screen
reader) does; a test written this way breaks when the page really changes, not when a CSS class is renamed. When text
is ambiguous, use a stable id the app already has (`tr#col-quantity`).

### Two users, two contexts
A browser context is a fresh profile with its own cookies. One test can sign in a Business User and a Governance
Officer side by side and play the whole approval workflow between them.

### Flaky tests: fix the cause, do not retry
Retries are off. One failure (an approval not yet visible) turned out to be the documented background refresh of the
search view; the test now reloads until the change appears, like a user, with a time limit — never a fixed `sleep`.

### Prove the test can fail
After the suite was green, the masking rule was broken on purpose: the permissions test failed, so it really guards
the rule. Then the change was reverted.

## Phase 9c

### What CI gives you
Continuous integration runs the same checks on a clean machine for every push and pull request — like a scheduled
validation job on a fresh cluster, so "works on my laptop" (installed tools, a warm cache, Windows paths) cannot hide a
problem. A red build blocks a bad change before anyone relies on it.

### Service containers
The job starts PostgreSQL (the same pgvector image as locally) next to the runner, waits for its health check and
throws it away afterwards: every run starts from an empty database.

### Why the suites still run one after another
They share databases (`datahub_test`, `datahub_e2e`) and reset them; running them in parallel would make them destroy
each other's data. Parallelism is used where it is safe: the Docker job runs next to the test job.

### Supply-chain hygiene
`uses: actions/checkout@<40-character SHA>` pins the exact code of a third-party action; a tag like `v7` can be moved
by whoever controls that repository. `permissions: contents: read` means a compromised step still cannot push code.

### Test values are not secrets
The CI passwords protect a database that lives for a few minutes inside a disposable runner, so they can sit in the
workflow file. Real secrets would go into GitHub Secrets — and before publishing a repository, scan the whole Git
history, not just the current files: deleting a file does not remove it from old commits.

## Phase 9d

### Documentation is part of the product
A reviewer reads the README for a few minutes: what it does, what is real and what is simulated, the measured numbers
with their conditions, and how to run it. Every claim should point to its evidence (BENCHMARKS.md, EVALUATION.md, a
test) — and claims that are no longer true (e.g. a library listed in the stack but never used) must go.

### Diagrams as code
Mermaid diagrams live in Markdown, render on GitHub and change in the same commit as the code. They were checked with
the Mermaid parser (a `;` inside a sequence-diagram message ends the statement — one diagram failed for that reason).

### Reproducible screenshots
The README images are produced by a Playwright script against the E2E stack (synthetic data), so they can be
regenerated after a UI change instead of being edited by hand.

## Phase 8c

### Retrieval decides what the model may know
The LLM is called after the permission-filtered retrieval, with only the chunks that query returned for this viewer.
Like a view with row-level security in front of a table: the consumer cannot leak what it never received. That is why
the leak count stays 0 without trusting the model.

### Prompt = untrusted data inside a template
Metadata definitions are user input. They are delimited, stripped of characters that could close the delimiter, and the
model is told they are not instructions — but the real guarantee is that the model has no tools and its output is
checked in code. Think of it as parameterised SQL: never let data become an instruction.

### Validate outputs like a data-quality rule
`validateOutput` is a set of expectations on each generated row: not null, citations reference existing keys, every
name exists in the cited source (a foreign-key check). Rows that fail are not "fixed"; the request falls back to the
trusted path, as a pipeline sends bad records to quarantine.

### A pass rate is not a quality metric
88 % passed validation; reading them showed 13 of 37 confident but wrong answers (and 3 empty ones, which a new
rule now rejects). Validation measures form; correctness
needs a human review or an entailment check. Always read a sample of outputs before believing an aggregate.

### CPU inference numbers
Ollama reports prompt and output token counts and durations. On this 2-core CPU: ~35–45 prompt tokens/s, ~5 output
tokens/s; a 300-token prompt plus a 30-token answer is 10–25 s, plus a one-off model load (7–30 s). Small models (1.5B)
are often the only practical option without a GPU; temperature 0 and a fixed seed make runs repeatable.
