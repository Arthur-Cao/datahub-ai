# Recommendation evaluation

Offline evaluation of the Phase 7 recommendation strategies (ADR-032). All data is synthetic.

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
