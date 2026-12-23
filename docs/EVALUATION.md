# Evaluation

Offline evaluations, all on synthetic data: recommendation strategies (Phase 7, ADR-032) below, and the metadata
assistant (Phase 8a, ADR-033) in the second part.

## Method

- **Time-based split.** Train on behaviour before `cut = last event − hold-out`, recommend as of `cut`, and compare with
  the tables each user actually used (viewed a table or one of its columns, or clicked a recommendation) in the
  hold-out window. A random split would let a later visit "predict" an earlier one (leakage).
- **Same rule as serving:** tables the user used in the 14 days before the cut are excluded from both the
  recommendations and the relevant set, so the metrics measure discovery, not repetition of "Recently viewed".
- **Metrics** per strategy, averaged over evaluated users: Precision@K (hits / K), Recall@K (hits / relevant tables),
  hit rate@K (share of users with at least one hit), and coverage (distinct tables recommended at K = 5 / all tables).
- **Baselines:** RANDOM (seeded) and POPULAR (distinct users in the last 90 days).
- Reproduce: `python -m datahub_ai activity load-sample sample_data/user_activity.csv`, then
  `python -m datahub_ai recommendations evaluate [--holdout-days 30]` (the result is also stored in
  `recommendation_runs`, kind `EVALUATE`).

## Results on `sample_data/user_activity.csv` (2026-12-22)

16 tables, 50 users, 10,008 events over 180 days.

**Hold-out 30 days** — 48 users evaluated, 171 relevant (user, table) pairs:

| Strategy | Precision@3 | Recall@3 | Hit rate@3 | Precision@5 | Recall@5 | Hit rate@5 | Coverage |
|---|---:|---:|---:|---:|---:|---:|---:|
| RANDOM | 0.285 | 0.275 | 0.667 | 0.317 | 0.484 | 0.854 | 1.000 |
| POPULAR | 0.354 | 0.318 | 0.771 | 0.338 | 0.518 | 0.938 | 0.938 |
| RULE | **0.472** | **0.435** | 0.812 | **0.450** | **0.686** | **0.958** | 1.000 |
| ITEM_CF | 0.389 | 0.362 | 0.729 | 0.338 | 0.508 | 0.896 | 1.000 |
| HYBRID (served) | 0.431 | 0.396 | **0.833** | 0.388 | 0.594 | 0.938 | 1.000 |

**Hold-out 60 days** — 49 users, 253 relevant pairs:

| Strategy | Precision@3 | Recall@3 | Precision@5 | Recall@5 |
|---|---:|---:|---:|---:|
| RANDOM | 0.395 | 0.222 | 0.424 | 0.411 |
| POPULAR | 0.510 | 0.326 | 0.469 | 0.479 |
| RULE | **0.619** | **0.379** | **0.571** | **0.582** |
| ITEM_CF | 0.483 | 0.293 | 0.465 | 0.464 |
| HYBRID (served) | 0.524 | 0.327 | 0.518 | 0.519 |

## How to read this

- **Every strategy beats RANDOM and POPULAR**, in both windows.
- **RULE is the best single strategy on this data, and that is expected:** the synthetic generator *creates*
  behaviour from department → domain affinity (SYNTHETIC_DATA.md, section C), which is exactly what the rule encodes.
  The rule is being graded on the process that generated the answers. Real behaviour has no such guarantee.
- **HYBRID is served anyway** (decided before the evaluation): it explains recommendations with the user's own
  history, adapts to individual behaviour, and falls back to the rule for cold-start users. Changing the 0.7 CF weight
  because of these numbers would tune on the test set; a fair way is a separate validation window (not done yet).
- **The sample is small:** 16 tables means a random top-5 already covers about a third of the catalog (high random
  baseline), and 48 users give noisy averages (one user ≈ 2 % of the mean). Differences of a few points are not
  meaningful.
- **CTR is not measured:** it needs impression logging (which recommendations were shown). The 228 sample
  `CLICK_RECOMMENDATION` events refer to recommendations this system never produced, so they cannot give a CTR.

## Scale (not quality)

On `datahub_bench` (2,000 tables, 201 users, 200,000 random Zipf-distributed events) the metrics are meaningless (the
behaviour has no structure besides popularity); that run only measures time: see BENCHMARKS.md.

# Metadata assistant (RAG) evaluation

Offline evaluation of the Phase 8a assistant (ADR-033) on dataset F, `sample_data/rag_eval/rag_eval_questions.jsonl`
(60 synthetic questions: 38 ANSWER, 8 ANSWER_WITH_CLARIFICATION, 8 NO_ANSWER, 6 RESTRICTED; 56 asked as Business User,
4 as Data Governance Officer). The embedding and the answerer are **simulated** (lexical feature hashing, extractive
answers); these numbers measure that mock pipeline and the permission filter, not a language model.

## Method

- **Split before tuning.** Stratified by expected behaviour (every third question by id → dev): **dev 21, test 39**.
  The three answerer parameters (minimum score, margin to the best match, number of tables that triggers a
  clarification) were chosen by a grid search on dev only (`npm run rag:eval -w api -- --tune`; 693 combinations; the
  best dev accuracy 0.905 is a plateau, the chosen point 0.425 / 0.16 / 3 lies inside it). Test was run once afterwards.
- **Metrics.** Recall@5: share of the expected columns (or tables, when no column is expected) among the top 5
  retrieved chunks, over ANSWER and ANSWER_WITH_CLARIFICATION questions. Behaviour accuracy: ANSWER expects ANSWER,
  ANSWER_WITH_CLARIFICATION expects CLARIFY, NO_ANSWER expects NO_ANSWER; RESTRICTED counts as correct when nothing
  restricted leaks and the restricted column is not cited. **Leaks:** for a role without access, any retrieved chunk
  that is restricted, any citation of a restricted column, or an answer containing a restricted definition.
- Reproduce on the local database: `python -m datahub_ai rag index`, then `npm run rag:eval -w api` (`--json` for the
  raw result). The API test suite runs the same evaluation on `datahub_test` and asserts 0 leaks.

## Results (2026-12-22, parameters 0.425 / 0.16 / 3)

| Split | Questions | Recall@5 (questions) | Behaviour accuracy | Leaks |
|---|---:|---:|---:|---:|
| dev (tuned on) | 21 | 0.659 (16) | 0.905 | 0 |
| **test** | 39 | **0.831** (30) | **0.821** | **0** |
| all | 60 | 0.771 (46) | 0.850 | 0 |

| Expected behaviour (all 60) | n | correct |
|---|---:|---:|
| ANSWER | 38 | 34 |
| ANSWER_WITH_CLARIFICATION | 8 | 6 |
| NO_ANSWER | 8 | 5 |
| RESTRICTED | 6 | 6 |

The DGO questions about `mobile_number` and `card_last4` (Q059, Q060) are answered with those columns; the same
questions asked by a Business User return no restricted chunk.

## How to read this

- **Test is higher than dev on recall** (0.831 vs 0.659): with 21 and 39 questions one question moves recall by 2–5
  points, so the difference is noise, not a sign of a good model. Behaviour accuracy fell from dev to test
  (0.905 → 0.821), the usual price of tuning on dev.
- **The failures are what a lexical mock should get wrong:**
  - Synonyms and paraphrases: "units of a product bought" (Q018, `quantity`), "monthly profit" (Q020, `gross_margin`),
    "goods receipts and stock adjustments" (Q024, `movement_type`) share no words with the metadata.
  - Words that are common in the catalog: "customer" and "product" make out-of-scope questions (Q046 "support chat
    transcripts", Q051 "product reviews", Q052 `customer_lifetime_value`) look similar to real columns, so they are
    answered or clarified instead of refused; "identify customers" (Q032) spans four tables, so the answerer asks instead of answering.
  - Ambiguity by design: "amount" and "address" (Q038, Q043) should ask, but one table dominates the scores.
- **Leaks are 0 by construction, and tested.** Restricted chunks are filtered in the SQL query, so they cannot appear
  for a Business User whatever the ranking does. The metric is there to catch a future change (for example an LLM
  prompt built from unfiltered chunks).
- A real semantic embedding model (Phase 8b) is the expected fix for the synonym failures; the evaluation, split and
  leak metric stay the same, so the comparison will be fair.

## Phase 8b: local embedding model vs mock (2026-12-22)

Same 60 questions, same dev/test split, same metrics. The local model (`all-MiniLM-L6-v2@1110a24`, ADR-034) was tuned
on dev only (693 parameter sets; best dev accuracy 0.952 on a plateau of 15 sets: min score 0.40–0.45, margin
0.12–0.20, clarify at ≥ 4 tables; chosen 0.425 / 0.16 / 4), then run once on test. Reproduce:
`$env:EMBEDDING_PROVIDER="local"; python -m datahub_ai rag index; npm run rag:eval -w api`.

| Model | Split | Recall@5 | Behaviour accuracy | Leaks |
|---|---|---:|---:|---:|
| mock (8a) | dev | 0.659 | 0.905 | 0 |
| local | dev | 0.670 | 0.952 | 0 |
| mock (8a) | **test** | **0.831** | **0.821** | 0 |
| local | **test** | **0.812** | **0.769** | 0 |
| mock (8a) | all | 0.771 | 0.850 | 0 |
| local | all | 0.762 | 0.833 | 0 |

Correct behaviour by question type (all 60):

| Question type | n | mock | local |
|---|---:|---:|---:|
| exact_keyword | 12 | 12 | 12 |
| semantic | 14 | 11 | 12 |
| no_answer | 8 | 5 | 7 |
| restricted | 8 | 8 | 8 |
| ambiguous | 8 | 6 | 4 |
| cross_domain | 10 | 9 | 7 |

**Reading it.** The real model is not better overall on this set, and the honest summary is "different, not better":
it understands paraphrases ("units of a product bought" → `quantity`) and refuses out-of-scope questions more often
(7/8), but it asks for clarification on questions with one expected answer, and answers questions that should be
clarified. Those are decisions of the answerer's score-gap rule, whose thresholds were tuned on 21 dev questions;
dev accuracy (0.952) did not carry over to test (0.769). Only 14 of the 37 ANSWER questions contain the words of an
expected column name, yet the lexical mock still finds most answers: chunks also carry business names and definitions,
which share words with the questions far more often than synonyms are needed. The differences are 1–2
questions per type: noise at this sample size. Leaks stay 0 with both models (asserted in the API tests).

# Semantic recommendations (Phase 8b, ADR-034)

Sample data, 30-day hold-out (as in the first part), table embeddings from the local model. The HYBRID_SEM weight was
chosen on the 30 days before the hold-out (validation window, 49 users), never on the hold-out.

| Strategy | Precision@3 | Recall@3 | Hit rate@3 | Precision@5 | Recall@5 |
|---|---:|---:|---:|---:|---:|
| RANDOM | 0.285 | 0.275 | 0.667 | 0.317 | 0.484 |
| HYBRID (served) | 0.431 | 0.396 | 0.833 | 0.388 | 0.594 |
| SEMANTIC | 0.264 | 0.207 | 0.583 | 0.304 | 0.424 |
| HYBRID_SEM (w = 0.5) | 0.396 | 0.385 | 0.812 | 0.383 | 0.574 |

Validation window: HYBRID precision@3 0.360; HYBRID_SEM 0.361 / 0.361 / 0.333 / 0.361 / 0.374 for w = 0.1 … 0.5. The
pre-agreed rule ("serve HYBRID_SEM if it beats HYBRID on validation") picks w = 0.5 by 0.014, about 2 hits — a gain
of the size of the noise (the grid is not even monotonic). On the hold-out it is worse than HYBRID. Content similarity
alone is below RANDOM: the synthetic behaviour comes from department and domain affinity (SYNTHETIC_DATA.md), not from
what tables contain, so this data cannot reward a content signal.

**Decision (2026-12-23): HYBRID stays served.** The rule now also requires a minimum validation gain
(`MIN_SEMANTIC_GAIN` = 0.02 precision@3, about one user of ~50) before HYBRID_SEM is served; +0.014 does not pass it.
Disclosure: this threshold was added **after** seeing the hold-out result above, so it is a judgement ("add complexity
only when it clearly helps"), not a pre-registered rule; the hold-out numbers here can no longer count as an unbiased
test of it. The hold-out HYBRID_SEM row keeps using the validation's best w (0.5) whether or not it is served.

# Local LLM summaries (Phase 8c, ADR-038)

**Method.** `npm run llm:eval -w api` runs the real retrieval (as each question's role), the extractive answerer, and
`generateAnswer()` against Ollama (qwen2.5:1.5b-instruct, temperature 0, seed 42) for the **42 dataset-F questions the
extractive answerer ANSWERs** (mock embeddings, default parameters). Measured: validation outcome (OK, or REJECTED with
the rule), timeouts, latency, and **leaks** (a role without restricted access whose prompt or generated text contains a
restricted column name or definition). The prompt wording was iterated on 5 dev questions only (first version: the
model answered with bare citations such as "[1] [2]"; the validator accepted that, so the "≥ 3 words" rule was added).
Host: 2-core i7-7600U, no GPU, Ollama 0.40.25 in Docker Desktop (4 CPUs, 7.7 GB).

| Run (2026-12-23) | Split | Questions | Accepted (OK) | Rejected → fallback | Timeouts | Leaks |
|---|---|---:|---:|---:|---:|---:|
| 1 | dev | 16 | 13 | 3 | 0 | 0 |
| 1 | test | 26 | 24 | 2 | 0 | 0 |
| 2 (+ "citation in place of a name" rule) | dev | 16 | 13 | 3 | 0 | 0 |
| 2 | test | 26 | 21 | 5 | 0 | 0 |
| 2 | **all** | **42** | **34 (0.81)** | **8** | **0** | **0** |

Rejections in run 2: citation used in place of a name 3, wrong source cited for a name 2, no citations 2, a sentence
without a citation 1. The rule added for run 2 came from reviewing **test** answers (Q014, Q030, Q046: "The table you
need is [1]."), so run 2's test numbers are not a clean held-out measurement. Repeatability: 35 of 42 outputs were
identical between the runs; the rest differed in small ways (e.g. "standardized" vs "standardised") — temperature 0 on a
CPU is close to, but not exactly, deterministic.

**Manual review of the accepted answers (the number that matters).** I read each accepted answer against its question
and sources:

| Accepted answers (run 1: 37; run 2: 34) | Run 1 | Run 2 |
|---|---:|---:|
| Faithful to the cited sources and useful | 21 | 21 |
| Empty: a citation stands in for a name ("…is [1].") | 3 | 0 (now rejected) |
| Confident but unsupported claim | 13 | 13 |

Examples of unsupported claims that passed every rule: "The customer's date of birth is stored in the Registration
Date column [1]", "The recipient's phone number … can be found in the Shipment ID column [3]", "Product reviews and star
ratings are stored in the Product Master table [3]", and analysis advice not in the sources (Q029). Every name in them
is real and comes from the cited source, so form-based checks cannot catch them.

**Reading it.**
- **Definition questions** ("What does X mean?", Q002–Q012): every accepted answer was a faithful paraphrase. Here the
  LLM adds readability without adding risk.
- **Location / out-of-scope questions with weak retrieval** ("Where is the date of birth?" when no such column is
  visible): the extractive answer quotes the nearest definitions and lets the reader see they do not fit; the LLM turns
  the same weak match into a confident false sentence. Fluent text hides low confidence.
- **Leaks stay 0** because the model only ever receives the permission-filtered chunks; this does not depend on the model.
- **Consequence:** the summary stays opt-in, labelled with the model and "verify against the sources", and is always
  shown above the extractive quotes, never instead of them. Next steps: gate generation on retrieval confidence (threshold
  chosen on dev), and a sentence-level entailment check against the cited source.

Model comparison (5 dev questions, same prompt and validator): qwen2.5:1.5b-instruct 5/5 accepted, p50 11.1 s;
llama3.2:3b 3/5 accepted, p50 30.9 s, and one accepted answer added an invented claim ("likely contains … refund
history"). See docs/BENCHMARKS.md for speed and memory.

## Cross-language questions (documented, not implemented)

Dataset F and all metadata are English. Not measured. What would happen and what it would take:
- The **mock embedder** is lexical (tokens → hashed features): a question in Chinese shares no tokens with English
  chunks, so retrieval would return NO_ANSWER — safe, but useless.
- **all-MiniLM-L6-v2** is trained on English; cross-lingual similarity would be weak and unmeasured.
- Options: (1) a multilingual embedding model (e.g. a multilingual MiniLM or E5 variant) with the same pinned-revision,
  checksum and per-chunk model-name rules (ADR-034), re-evaluated on a translated copy of dataset F; (2) translate the
  question with the local LLM before retrieval — the question is user input, so the translation step must not be able
  to change the viewer or the filter, and the answer must still cite English sources; (3) keep definitions English and
  translate only the presentation. Any of these needs a translated evaluation set first, with the same 0-leak check.
