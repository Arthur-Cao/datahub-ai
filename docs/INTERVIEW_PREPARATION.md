# Interview Preparation

Answers describe what is **actually implemented**; planned features are labelled as such.

## Project introduction (30 seconds)

DataHub AI is a personal portfolio project: a metadata management and data governance platform inspired by
Microsoft Purview. It treats Databricks Unity Catalog as the authoritative metadata source, serves metadata from
PostgreSQL for low-latency search, routes definition changes through an approval workflow before publishing them
back to Unity Catalog, and adds personalised dataset recommendations and a RAG-based metadata assistant.
All data is synthetic. *(Status: Phase 0 complete — architecture, documentation and reproducible synthetic data.)*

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

**Q5. How do you plan to evaluate the RAG assistant?**
A 60-question dataset with six categories — exact keyword, semantic, cross-domain, ambiguous, no-answer and
restricted — each with expected tables/columns, reference definitions, the asking role and the expected behaviour
(answer, ask for clarification, say no answer, or refuse restricted metadata). This allows measuring retrieval
recall, citation accuracy, hallucination on unanswerable questions and permission leakage. *(Evaluation itself is planned for Phase 8.)*

## Design decisions to be able to explain
See [DECISIONS.md](DECISIONS.md): single spec (ADR-001), determinism (ADR-002), one API + batch jobs (ADR-003),
PostgreSQL in Docker (ADR-004), provider abstraction (ADR-005), mock LLM (ADR-006).

## Engineering challenges and lessons learned
- *Hidden non-determinism:* `.xlsx` files contain timestamps — reproducibility must be tested by hash, not assumed.
- *Tests catch real bugs early:* a timestamp test found sessions spilling past the reference time on the last day.
