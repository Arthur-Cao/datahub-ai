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
hashes are identical on every OS (important for CI on Linux later).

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
