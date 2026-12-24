# Interview Preparation

Answers describe what is **actually implemented**; planned features are labelled as such.

## Project introduction (30 seconds)

DataHub AI is a personal portfolio project: a metadata catalog and data-governance platform inspired by Microsoft
Purview. Business definitions are mastered in DataHub, changed only through an approval workflow, and published to
Unity Catalog as comments by a job queue; Unity Catalog stays authoritative for structure, which is synced into
PostgreSQL and reconciled to detect drift. On top sit catalog search, behaviour-based dataset recommendations and a
RAG assistant that answers only from metadata the user may see. It runs in Docker Compose with Python batch jobs, a
Node.js API and a React UI, tested from unit to browser level. All data is synthetic, and Unity Catalog is simulated by a
local provider behind the interface a Databricks implementation would use.

## Project introduction (2 minutes)

1. **Problem.** Business definitions live in spreadsheets and drift away from what is in the warehouse; nobody knows
   which definition is approved, who changed it, or whether the catalog shows it.
2. **Core idea.** DataHub is the master for definitions; Unity Catalog is the master for structure. A sync pipeline
   copies the structure (watermark + hashes, soft delete, mass-deletion guard) and reconciliation views classify every
   object: in sync, pending publish, not published, drifted, undocumented, orphaned.
3. **Governance.** Changes are change requests approved in two stages: first the requester's head of department,
   found in an HR hierarchy and e-mailed through an outbox, then a Data Governance Officer who is neither the requester
   nor that head. The final approval writes the definition and a publish job in one transaction (outbox); a batch
   worker publishes with `SKIP LOCKED` and retries. Every step is audited in an append-only log.
4. **Intelligence.** Recommendations (rules + item-item collaborative filtering, evaluated on a time-based hold-out)
   and a RAG assistant whose permission filter is inside the pgvector query — 0 restricted leaks on 60 test questions.
   I measured a real embedding model against the mock and reported honestly that it did not win overall.
5. **Engineering.** 42 ADRs with alternatives, measured performance (search p95 54–64 ms at 50,000 objects), 350+
   Python tests, ~200 API integration tests, page tests, 10 Playwright journeys, Docker images and green CI on GitHub.
6. **What is not real yet.** Unity Catalog is simulated; the LLM summary is opt-in and measured as unreliable on weak
   matches.

## System design walk-through (whiteboard order)

1. Two sources of truth: UC (structure) and DataHub (definitions) → reconciliation as the bridge.
2. Write path: UI → API (session identity, role check) → change request → head-of-department approval (HR hierarchy,
   e-mail outbox) → final approval transaction → outbox → worker → UC comment (escaped literal) → incremental sync →
   reconciliation shows IN_SYNC.
3. Read path: materialized search view with trigram indexes; permission filter in SQL; least-privilege DB role.
4. Batch vs online split (ADR-003): Python jobs compute (sync, recommendations, embeddings) and write tables; the API
   only reads precomputed results — like Databricks jobs writing tables that BI tools read.
5. AI: chunks per table/column, embeddings in pgvector (HNSW), permission filter before top-k, extractive answers
   with citations; evaluation with a dev/test split.
6. Operations: Docker Compose, idempotent init, tests at four levels, CI.

## Phase 0 questions

**Q1. Why generate synthetic data from a single specification module?**
Six datasets — the data dictionary, users, activity, approval requests, validation cases and RAG questions — all
reference the same 16 tables and 233 columns. Generating them from one `catalog_spec.py` guarantees referential
integrity by construction, the same way a metadata-driven pipeline uses one config to drive many jobs. Tests verify
every reference resolves against the spec.

**Q2. How did you make the synthetic data reproducible?**
A fixed seed alone is not enough. I used independent NumPy random streams per generator, a fixed reference time
instead of the system clock, pinned library versions, LF line endings, and rewrote the Excel zip archives with
fixed timestamps. A pytest test generates the data twice and compares SHA-256 hashes; another fails if the committed
data is stale.

**Q3. How did you make user behaviour realistic enough for collaborative filtering?**
Events are generated from a behavioural model: department-to-domain affinities, global table popularity, per-user
preferences drawn from a Dirichlet distribution around the department profile, and session patterns
(search → view table → view columns). Tests verify that Finance users' share of finance-table events is more than
twice the overall share and that users in the same department overlap more than users in different departments.

**Q4. How will you test the metadata validator before it exists?**
I created the test cases first: 13 Excel files (4 valid, 9 invalid) plus `expected_results.json` that specifies,
for every file, the exact error code, sheet, Excel row and field — or the expected change type for valid rows. The
Phase 2 validator must reproduce this file. It covers non-existent objects, duplicates (including case/whitespace
variants), missing definitions, invalid types, empty values, single quotes, SQL-like text and Unicode.

**Q5. How do you evaluate the RAG assistant?**
A 60-question dataset with six categories — exact keyword, semantic, cross-domain, ambiguous, no-answer and
restricted — each with expected tables/columns, reference definitions, the asking role and the expected behaviour
(answer, ask for clarification, say no answer, or refuse restricted metadata). It is split into dev (21) and test
(39) before any tuning. Measured in Phase 8a: recall@5 0.831, behaviour accuracy 0.821 and 0 leaks on the test split,
with 0 leaks asserted by the API suite.

## Phase 1 questions

**Q6. Why put Unity Catalog access behind an interface?**
Publishing and sync depend on `MetadataProvider` (list objects, get a table with columns, set table/column
comments), not on Databricks. The only implementation today is a file-based mock — clearly labelled *simulated* —
so the whole pipeline is testable offline and free. A real provider can be added later without changing callers.
It is the same idea as reading through `spark.read.format(...)` instead of hard-coding a storage location.

**Q7. How do you prevent SQL injection when publishing business definitions to Unity Catalog?**
Two layers. Object names are validated against an allow-list regex and back-quoted; anything else is rejected, not
cleaned. Definition text is escaped into a single string literal with Databricks rules (backslash-escape `\` and `'`).
Tests feed injection attempts such as `'; DROP TABLE ...; --` and assert that the statement parses as exactly one
literal. The provider never executes user-supplied SQL.

**Q8. Tell me about a bug you caught before it reached production.**
The original spec said to escape quotes by doubling them, the PostgreSQL rule. When I tested the escaping with a
Databricks SQL parser, `'it''s'` came back as two concatenated literals — the quote would have been silently dropped
from every published definition containing an apostrophe. I switched to backslash escaping, added a test that
documents the pitfall, recorded it as an ADR, and added a manual check to confirm it on the real engine.

**Q9. How did you test DDL without a Databricks workspace?**
The SQL is generated from the catalog spec. Tests regenerate it and compare bytes with the committed files
(freshness), then parse it with sqlglot's Databricks dialect to check every column name, type and NOT NULL flag
against the spec, and that every foreign key in the sample rows resolves. I am explicit that parsing is not
execution: the capability report lists the checks that must be run in a real workspace.

**Q10. How does the mock provider stay consistent if the process crashes mid-write?**
It writes the whole snapshot to a temporary file and swaps it in with `os.replace`, which is atomic, so readers see
the old or the new version, never a partial file. A test simulates a failing rename and checks that the original
file is unchanged and the temporary file is cleaned up. It also updates `last_altered` on every change, which the
Phase 3 incremental sync will use for change detection.

## Phase 2 questions

**Q11. How does the data dictionary validator work, and how do you know it is correct?**
It reads the Excel file with openpyxl (not pandas, to keep raw values and Excel row numbers), then checks each row
in a fixed order: required fields, identifier format, allowed values and data types, duplicates, existence in Unity
Catalog through the provider, and declared versus actual type. Correctness is defined by 13 test files and an
expected-results manifest written before the code; the validator reproduces every expected error (sheet, row,
field, code) and every change type exactly.

**Q12. What happens if the publisher fails halfway through?**
Each object is published independently and gets its own status, because Unity Catalog has no multi-object
transaction. The publisher is idempotent — it re-reads the current comment and skips objects that already have the
new text — so the fix is to simply re-run it. A test simulates an outage on one object, then re-runs: the missing
object is published and the rest are skipped.

**Q13. How do you avoid overwriting someone else's change?**
Optimistic concurrency. The change preview stores the comment it saw; immediately before writing, the publisher
compares it with the current comment. If someone changed it in between, the item is marked CONFLICT and left
untouched, and the user must re-validate. No locks are needed for this.

**Q14. How do you handle transient failures such as a Databricks warehouse starting up?**
Only errors classified as transient are retried, up to three attempts with exponential backoff. Permanent errors,
such as a missing column or a permission error, fail immediately. The sleep function is injected, so the tests verify
the exact delays (0.5 s, 1 s) without waiting.

**Q15. How will the Node.js backend use the Python validator?**
Through a CLI contract: `python -m datahub_ai validate|publish --json`, with documented exit codes. A real bug was
found here before integration: on Windows, Python writes to a pipe in the system code page, so non-ASCII definitions
could crash it. The CLI now forces UTF-8 output, and a test runs it with a forced cp1252 encoding.

## Phase 3 questions

**Q16. Where is the source of truth for metadata — Unity Catalog or your application?**
It depends on the kind of metadata. Business definitions (name, definition, domain, owner, sensitivity) are mastered
in DataHub, because they must go through governance; Unity Catalog comments are only a publish target. Unity Catalog
is authoritative for structure — which tables and columns exist and their types — because DataHub does not create
tables. I changed the design to this at the start of Phase 3: if UC were the master, a direct edit in Databricks would
silently become the "approved" definition. It works like Terraform: desired state, apply, drift detection.

**Q17. How does the incremental sync work, and why do you need both a watermark and a hash?**
The watermark is the latest `last_altered` from the last successful run; only tables altered after it (minus a
five-minute overlap for clock skew) are compared. The SHA-256 content hash decides whether a row is actually written.
The watermark makes it cheap; the hash makes it idempotent — re-checking a table in the overlap window writes nothing.
`last_altered` is not part of the hash, because it signals a change rather than being content.

**Q18. How do you protect the catalog from a bad sync, e.g. the source returning nothing?**
Three layers. Deletes are soft (`is_deleted`), so an object that reappears is restored with its history. A guard
aborts the run if it would soft-delete more than 20 % of the active tables, and always if the provider returns zero
tables; an explicit flag allows a genuine large cleanup. And the whole run is one transaction, so an aborted or failed
run leaves PostgreSQL unchanged, while the run log — written outside that transaction — still records what happened.

**Q19. What happens if two sync jobs start at the same time?**
The sync takes a PostgreSQL transaction-level advisory lock with `pg_try_advisory_xact_lock`. The second run does
not wait; it is recorded as ABORTED with "another sync run is in progress". The lock is released automatically at
commit or rollback, so a crashed process cannot leave it stuck. Migrations use the same mechanism, but they wait.

**Q20. How do you manage database schema changes?**
Plain SQL migration files numbered `001`, `002`, … applied by an 80-line runner that records each version and a
checksum. All pending migrations run in one transaction — PostgreSQL DDL is transactional — so a broken migration
leaves nothing behind; a test proves that. Editing a migration that was already applied is detected by the checksum
and rejected: the rule is to add a new migration. Tests run against a separate test database, never the app database.

## Phase 4 questions

**Q21. How did you meet the search latency requirement, and how do you know?**
I did not trust the 249-object demo data: I built a separate benchmark database with 50,000 synthetic objects and a
script that measures end-to-end HTTP latency of the real API. The first version failed — p95 823 ms. `EXPLAIN ANALYZE`
showed three causes: a `count(*) OVER ()` spilling to disk, a 15 MB disk sort for deep pages and a doubled `ILIKE`
recheck. I fixed each in a new migration and in the query: a capped count in parallel, a B-tree on the sort order,
pre-lowered columns with `LIKE`. Result: p95 54 ms, and 536 ms with index scans disabled, which shows the indexes matter.

**Q22. Why a materialized view with trigram indexes rather than Elasticsearch?**
At this scale PostgreSQL is enough and avoids a second system to run and keep in sync. The view is a denormalised
serving table refreshed by the same jobs that change the data, inside their transactions. Trigram indexes support
substring matching, which identifier searches need (`cust` → `customer_info`); full-text search would not.

**Q23. How do you stop restricted metadata from leaking through search?**
The rule is applied in the SQL, before ranking, counting and pagination: for a business user, restricted column
definitions are returned as NULL and are not even searchable — the search uses a column that excludes them. Otherwise
someone could discover the content by searching for a word and seeing a hit. The viewer is decided on the server; a test
sends a fake role header and proves it is ignored.

**Q24. What does least privilege look like in your API?**
The API connects as a login role that belongs to a read-only group with `SELECT` on four views and nothing else; it
cannot read base tables, write, or refresh the view. The role is created from `.env` by a CLI command, so no password
lives in a migration. Tests from both Python and Node assert that writes fail with "permission denied".

**Q25. How is the frontend structured, and how did you test it?**
React with React Router and TanStack Query. The URL holds the search state, so results are shareable and the back button
works; queries are cached by their parameters and the previous page stays visible while the next loads. The dev server
proxies `/api`, so there is no CORS. Tests render whole pages with a mocked API and interact like a user (type, select,
click), checking the URL, the request parameters and what is shown — including restricted notes and error states.

## Phase 5 questions (sign-in, workflow, publishing)

**Q26. How do sessions work, and why not JWT?**
Server-side sessions in PostgreSQL with an HttpOnly, SameSite cookie; only the SHA-256 of the token is stored, so a
database leak does not hand out valid sessions. Logout and "revoke all sessions" are a row update. A JWT would need a
deny-list for logout anyway — server state again — and is harder to revoke (ADR-026). Passwords use scrypt; five failed
logins lock an account for 15 minutes.

**Q27. Two officers approve the same request at the same moment. What happens?**
Each approval runs in one transaction: `SELECT … FOR UPDATE` on the request, a check of the client's `version`, and a
`base_version` check that the definition has not changed since the request was created. The second transaction waits
for the lock, then sees the state is no longer PENDING_APPROVAL and returns 409. Tested with two simultaneous requests:
exactly one 200 and one 409, definition version +1 once (ADR-029).

**Q28. How do you prevent self-approval?**
In the API (role permission map with separation of duties, ADR-028) and in the database: a CHECK constraint
`reviewer_id <> requester_id`. If a future endpoint forgets the rule, the database still refuses.

**Q29. Why a transactional outbox for publishing to Unity Catalog?**
Writing to PostgreSQL and calling UC in one request can leave them inconsistent (UC call fails after commit, or
succeeds before a rollback). The approval inserts a publish job in the same transaction as the definition; a separate
worker claims jobs with `FOR UPDATE SKIP LOCKED`, publishes, retries with backoff and marks FAILED after 5 attempts. No
lock is held while calling UC (ADR-030).

**Q30. How is the audit trail protected?**
Every action writes an audit row with the actor from the session; triggers block UPDATE and DELETE on the audit and
history tables, and the API role has no DELETE grant. A database superuser could still disable triggers — a real
deployment would ship audit events to write-once storage.

## Phase 6–7 questions (behaviour, recommendations)

**Q31. What did you do about privacy in behaviour tracking?**
Identity only from the session (a `userId` in the body is a 400), minimal fields (event type, object or a normalised
keyword, time), no event stored when someone views a restricted column they may not read, duplicates within 30 s
dropped, a retention purge job, and "popular" shows only tables with ≥ 2 distinct viewers (ADR-031).

**Q32. How did you evaluate recommendations without leaking the future?**
A time-based split: train on events before a cut, test on the last 30 days, excluding tables the user touched in the 14
days before the cut (they would be "recommended" trivially). HYBRID reached precision@3 0.431 against 0.354 for
popular and 0.285 for random. RULE alone scored higher (0.472) — because the synthetic generator itself encodes
department affinity, which I state openly rather than tuning towards it.

**Q33. What is item-item collaborative filtering, in one sentence?**
Two tables are similar if the same users use both (cosine similarity of their user-weight columns); a user gets tables
similar to the ones they used, weighted by recency — "people who used this also used that".

## Phase 8 questions (RAG assistant, embeddings)

**Q34. Why must the permission filter be inside the vector query?**
If you take the top 8 chunks and then drop restricted ones, a Business User may get fewer or no results, and the
ranking itself leaks information. The `WHERE NOT restricted OR canSeeRestricted` clause is part of the pgvector query;
HNSW iterative scan keeps scanning until it has 8 authorised rows. Measured recall@8 against exact search: 0.998.

**Q35. How do you know the assistant does not leak restricted metadata?**
An evaluation set of 60 questions includes restricted ones; the API test suite runs all of them as a Business User and
asserts 0 leaks (no restricted chunk, not even a column name). The browser E2E suite checks it again on screen.

**Q36. Did you use an LLM? Why is it not the default?**
The default answerer quotes approved definitions with numbered citations, so it cannot invent anything. Phase 8c adds
an opt-in local LLM (qwen2.5 1.5B in Ollama, on request only): it sees only the viewer's cited chunks, and code checks
its output (every sentence cited, names only from the source that sentence cites); anything else falls back to the
quotes. On 42 questions: 0 leaks, 34 accepted, p50 12 s on a 2-core CPU — but reading the 34 by hand, 13 were
confident and wrong ("date of birth is in Registration Date"). The validator checks form, not truth, so the quotes stay
on screen and the LLM stays optional (ADR-038).

**Q37. You added a real embedding model. Was it better?**
Not overall: on the test split recall@5 0.812 vs 0.831 for the lexical mock and behaviour accuracy 0.769 vs 0.821; it
was better on paraphrases and out-of-scope questions and worse on ambiguous ones. Parameters were tuned on the dev split
only, and dev accuracy (0.952) did not carry over to test, so the thresholds overfit 21 dev questions. The lexical mock
does well because chunks also carry business names and definitions, which share words with the questions far more often
than synonyms are needed. I kept the mock as default and documented the result.

**Q38. How do you keep Python and Node.js embeddings consistent?**
Both run the same ONNX model with the same tokenizer and pooling; a fixture generated in Python is compared in the
TypeScript tests with a tolerance (measured max difference 7e-8). Each chunk stores its model name; the API returns 503
if the index was built with a different model, so vector spaces never mix.

## Phase 9 questions (packaging, testing, CI)

**Q39. How did you containerise it?**
Two images matching the architecture: the Node app (compiled API serving the built UI on one origin, multi-stage,
non-root) and the Python jobs. An idempotent init service migrates and loads sample data only into an empty database.
Each service gets only the variables it needs — the app never sees the database owner's password (ADR-035).

**Q40. What do your end-to-end tests cover and how do you avoid flakiness?**
10 Playwright journeys in Chromium against the production build with their own database: sign-in, browsing, restricted
data, the approval journey (three users: requester → head of department → governance), the assistant. No retries;
locators by role and label; one failure turned out to be the documented background refresh after an approval, so the
test reloads until the change appears instead of sleeping. I also broke the masking rule on purpose to prove the test
fails (ADR-036).

**Q41. What does your CI do, and what did you do about supply-chain risk?**
One job runs every suite sequentially against a PostgreSQL service container (the suites share databases); a second
builds the Docker stack and smoke-tests it. Actions are pinned to commit SHAs, the token is read-only, and the
passwords are throwaway test values — no secrets needed. Before publishing I scanned the whole Git history for the real
`.env` values (ADR-037). The first run on GitHub failed, and that was CI doing its job: the committed `.xlsx` sample
data was byte-identical only on Windows. An `.xlsx` is a zip, CPython 3.14 on Windows deflates with zlib-ng and Linux
with zlib, and openpyxl writes a line break inside a cell as CRLF on Windows. Locally the generator was only ever
compared with itself, so nobody could see it. The staleness test now compares decompressed content and the generator
normalises CRLF to LF; CI has been green since 2026-12-24.

## Phase 8c questions (local LLM)

**Q42. How do you stop prompt injection through metadata?**
A definition is user-entered text, so it could say "ignore previous instructions". The chunks go into numbered
`<source>` blocks with `<` and `>` stripped (so a definition cannot close its block), the system prompt says sources are
data, and — the part that does not depend on the model obeying — the output is validated in code and the model has no
tools: it cannot run SQL, call URLs or change metadata. The worst it can do is write a bad paragraph, which the
validator usually rejects and the UI labels.

**Q43. What does your output validator check, and what can it not check?**
Form and grounding of names: citations exist and point to provided sources, every sentence is cited and says something,
no links, no citation used as a noun, and every snake_case or dotted name appears in a source **that sentence cites**
(that rule caught a correct definition attributed to the wrong source). It cannot check meaning: "date of birth is in
Registration Date [1]" passes because both names are real. That needs an entailment model, which I list as next work.

**Q44. Why fail closed, and what does the user see?**
Any rejection, timeout, unreachable Ollama or concurrent generation returns `text: null` with the reason; the extractive
answer is always on screen anyway. A user never sees unvalidated model text, and the feature cannot make the assistant
worse than before — only slower, and only when asked.

**Q45. How did you choose the model and measure it on a laptop?**
Two candidates in Ollama: qwen2.5 1.5B and llama3.2 3B, same prompt, same 5 dev questions. The 3B model was 2× slower,
used 5.2 vs 2.8 GB RAM and passed validation less often, so the 1.5B model was chosen. Then one run on the 42 answerable
questions: p50 12–13 s, p95 17–25 s, ~5 output tokens/s on CPU — hence on demand, not on every question.

**Q46. Your validation pass rate was 81–88 %. Is the feature good?**
No, and I say so: by hand, 21 of the 37 accepted answers were faithful, 3 empty and 13 unsupported; I added a rule
for the empty ones (now 34 accepted), but the 13 remain. Definition questions
were all fine; "where is X" questions with weak retrieval made the model assert a wrong column confidently. That is why
it stays opt-in, labelled, and shown above the quotes rather than instead of them. A pass rate without reading the
outputs would have been a misleading metric.

## Phase 10 questions (notifications, two-stage approval, e-mail)

**Q47. How does a reviewer find out that work is waiting?**
`GET /api/notifications` (session only, no parameters) counts the requests waiting for the caller — as head of
department and as Data Governance Officer — with one query over `change_requests` on every call; nothing is stored.
Requests the caller may not act on (their own, or one they already approved as head of department) are not counted.
The UI polls every 60 s, on window focus and after an approval. A notifications table would need new grants and could
drift from the queue, and a WebSocket is new infrastructure for a signal that changes in minutes (ADR-039).

**Q48. How does the system know who the requester's head of department is?**
From an HR hierarchy table (`hr_employees`, an adjacency list with `reports_to` and `is_department_head`), not from the
requester. A recursive CTE walks up from the requester and takes the nearest department head, so team leads are
skipped; a head's own request goes to the next head up; if that is the root (the CEO, no portal account) the request
goes straight to governance. The HR data is synthetic here and loaded by a validated CLI (one root, no cycles, known
managers, replaced in one transaction); a real deployment would feed it from the HR system (ADR-040).

**Q49. What if the HR data is incomplete?**
Submit fails closed with a 409 and the request stays a draft: no HR record (`NO_HR_RECORD`), no head above
(`NO_HOD`), or a head without an active account (`HOD_UNAVAILABLE`). Routing to a guessed person would give approval
rights to someone who may have nothing to do with the change, and nobody would notice. A clear error sends the user to
HR to fix the data — like quarantining rows with an unknown dimension key instead of defaulting it.

**Q50. Why store the head of department on the request instead of looking it up when needed?**
It is a snapshot taken at submit (`hod_user_id`, `hod_routing`). If the organisation changes, a waiting request is not
silently moved to someone else or orphaned, and the audit trail shows who was asked and why — the same reason a fact row
keeps the dimension version that was valid when it happened.

**Q51. How do you enforce separation of duties across two stages?**
Only the assigned head of department may act at stage 1, whatever their portal role — the right comes from HR. The
final approver must differ from both the requester and that head (403 `SAME_APPROVER`). The rules are in the API and in
CHECK constraints, so a forgotten check in a future endpoint is still refused. The head's approval only records
`hod_approved_at`; definitions change only at the final approval, with the same lock and version checks as before.

**Q52. Why not send the e-mail from the API when the request is submitted?**
There is no shared transaction between PostgreSQL and the mail server: send first and the transaction may roll back
(an e-mail about a request that does not exist); commit first and the process may die before sending (no e-mail).
A slow mail server would also slow down submit. So the submit transaction inserts an `email_outbox` row — ids only, no
address or text — and a Python job sends it later. Submit and "e-mail queued" happen together or not at all (ADR-041),
the same outbox pattern as publishing to Unity Catalog.

**Q53. How does the sender avoid losing or duplicating e-mails?**
It claims one row with `FOR UPDATE SKIP LOCKED`, re-checks that the request still waits for that head (otherwise
SKIPPED), marks it SENDING with a fresh `claimed_at` and **commits before calling SMTP**, so no lock is held during
network I/O. Transient errors retry with exponential backoff (FAILED after 5), permanent ones fail at once. If the worker
dies after the claim, the row is claimed again after a 10-minute lease: the e-mail is never lost but may be sent twice —
at-least-once, because SMTP and the database cannot commit together. A slow worker that returns after its lease records
nothing, because the outcome is written only if `claimed_at` is unchanged (fencing). Tested with a fake sender,
including two concurrent workers and a lease takeover, and once against a real local mail catcher.

**Q54. What did you do about security and privacy in the e-mail?**
The e-mail contains the request number, object, requester and a link — never the definition or the justification,
because an e-mail cannot be recalled, may be forwarded and is outside the RESTRICTED masking; the portal shows the
change after sign-in. Addresses are read from HR at send time and never stored in the outbox, audit or API responses.
Header injection is blocked by strict address validation, control characters removed from names and the standard
library refusing line breaks in headers. Delivery goes only to a local catcher (Mailpit, pinned, non-root): any
`SMTP_HOST` that is not local is refused, and there are no SMTP credentials.

## STAR stories

**Search latency (Phase 4).** *S:* search was instant on 249 demo objects. *T:* meet p95 < 300 ms at 50,000. *A:* built
a 50k benchmark database and an HTTP benchmark; first result p95 823 ms; `EXPLAIN ANALYZE` showed a count spilling to
disk, a 15 MB sort and a doubled `ILIKE` recheck; fixed each with a migration. *R:* p95 54 ms, documented in ADR-025.

**Concurrent approvals (Phase 5b).** *S:* two officers can open the same request. *T:* guarantee exactly one approval.
*A:* row lock + version check + staleness check in one transaction; a test fires two approvals at once. *R:* always one
200 and one 409; the definition version increases once.

**The 11 ms model that cost 300 ms (Phase 8b).** *S:* with the local model, assistant p50 was ~400 ms although one
embedding took ~11 ms. *T:* find where the time went. *A:* an A/B in one process: embed, then the same pgvector query,
with ONNX Runtime's default thread pool vs one thread. The idle pool threads kept spinning and took the CPU PostgreSQL
needed on 2 cores. *R:* one thread in the API: assistant p95 from 0.8–1.5 s to 227–265 ms (BENCHMARKS.md).

**A benchmark that lied (Phase 8a).** *S:* exact vector search looked as fast as HNSW (7 ms). *T:* get a trustworthy
comparison. *A:* noticed psycopg had auto-prepared the statement after five runs and reused the HNSW plan for both;
re-measured without prepared statements and confirmed with `EXPLAIN ANALYZE`. *R:* HNSW ~86 ms vs exact ~900 ms at 50k
chunks, recall 0.998 — and a lesson to check what a benchmark actually executes.

**Reporting a negative result (Phase 8b).** *S:* a semantic recommendation stage won on the validation window by
+0.014 (about 2 hits). *T:* decide whether to serve it. *A:* it lost on the hold-out (0.396 vs 0.431); I kept HYBRID and
added a minimum-gain rule, disclosing that the rule came after seeing the hold-out. *R:* no complexity added for noise,
and the write-up says exactly what was decided when.

## Honest limitations (say them before being asked)

- Unity Catalog is simulated; the Databricks provider and the capability checks on a real workspace are planned.
- The default assistant is extractive; the optional local LLM makes confident unsupported claims on weak matches
  (13 of 34 accepted answers on manual review). Evaluation sets are small and synthetic (60 questions, 48 users), so
  differences of a few points are noise.
- HTTPS, a reverse proxy and secret management belong to a real deployment.
- The HR hierarchy is synthetic; e-mails go only to a local mail catcher, `emails send` is run by hand, and a rare
  duplicate e-mail is possible (at-least-once). Requesters see decisions in the app only, not by e-mail.
- Single-region, single-instance design; the search view refresh is global and would need incremental maintenance for
  very large catalogs.

## What I would do next

1. Databricks provider over the SQL Statement Execution API, behind the existing interface; run the capability checks.
2. Excel upload into change requests; explicit per-user grants for restricted columns.
3. A sentence-level entailment check (does the cited source support this sentence?) before showing LLM output; gate
   generation on retrieval confidence (threshold chosen on dev).
4. Scheduler for publish/sync/recommendation/e-mail jobs; tell requesters about the outcome; audit export to write-once storage; HTTPS deployment.

## Design decisions to be able to explain
See [DECISIONS.md](DECISIONS.md): single spec (ADR-001), determinism (ADR-002), one API + batch jobs (ADR-003),
PostgreSQL in Docker (ADR-004), provider abstraction (ADR-005), mock LLM (ADR-006), Databricks escaping (ADR-011),
mock UC snapshot (ADR-012), sqlglot syntax checks (ADR-013), openpyxl reader (ADR-014), publisher semantics
(ADR-015), column comment syntax (ADR-016), CLI as integration boundary with UTF-8 output (ADR-017), definitions
mastered in DataHub (ADR-018), SQL migrations (ADR-019), sync design (ADR-020), local PostgreSQL setup (ADR-021),
search serving view (ADR-022), read-only API role (ADR-023), permission filtering in SQL (ADR-024), measured search
performance (ADR-025), server-side sessions (ADR-026), scrypt (ADR-027), roles and separation of duties (ADR-028),
workflow transactions (ADR-029), publish outbox (ADR-030), behaviour tracking (ADR-031), recommendations (ADR-032),
RAG assistant (ADR-033), local embedding model (ADR-034), Docker packaging (ADR-035), E2E tests (ADR-036), CI (ADR-037), local LLM (ADR-038), derived review notifications (ADR-039), two-stage
approval (ADR-040), e-mail outbox (ADR-041), decision notifications with a read cursor (ADR-042).

## Engineering challenges and lessons learned
- *Hidden non-determinism:* `.xlsx` files contain timestamps — reproducibility must be tested by hash, not assumed.
- *Tests catch real bugs early:* a timestamp test found sessions spilling past the reference time on the last day.
- *SQL dialects differ:* `''` escaping is correct in PostgreSQL but silently drops the quote in Databricks (ADR-011).
- *Encodings at process boundaries:* a cp1252 pipe would crash on `中文`; found by testing before the integration existed.
- *Measure before optimising:* the first database test run took 4.5 minutes. Timing one connection showed `localhost`
  cost 2.1 s on Windows (IPv6 `::1` tried first, but the container listens on IPv4 only) versus 0.05 s for
  `127.0.0.1`; one config change brought the suite down to under a minute.
- *Small test data hides performance problems:* search passed easily on 249 objects and failed at 50,000; a benchmark
  database plus `EXPLAIN ANALYZE` turned a vague "it's slow" into three concrete fixes.
- *Check what the benchmark executes:* prepared statements made exact and HNSW search look equally fast (Phase 8a).
- *Threads are a shared resource:* an idle ONNX thread pool slowed the database on a 2-core machine (Phase 8b).
- *Report negative results:* the real embedding model and the semantic recommender did not win; both are documented.
- *A lease needs a fence:* re-claiming stuck jobs after a timeout is not enough; the late worker must check that the job
  is still its own (`claimed_at`) before recording a result (Phase 10b).
- *Flaky tests have causes:* a jest-dom set-up race and a background view refresh — fixed at the root, no retries.
