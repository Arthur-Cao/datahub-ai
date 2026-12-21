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
