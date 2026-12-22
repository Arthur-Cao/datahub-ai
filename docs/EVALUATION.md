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
