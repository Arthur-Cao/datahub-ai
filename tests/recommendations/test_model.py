"""Recommendation model and evaluation (Phase 7): pure functions, hand-checked on tiny data (no database)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from datahub_ai.recommendations import (build_context, cosine_similarity, evaluate, precision_recall_at_k, recommend,
                                        score_matrix)
from datahub_ai.recommendations.model import EXCLUDE_RECENT_DAYS, HALF_LIFE_DAYS

AS_OF = datetime(2026, 12, 1, tzinfo=UTC)
T1, T2, T3, T4 = "c.sales.t1", "c.sales.t2", "c.finance.t3", "c.finance.t4"
TABLES = pd.DataFrame({"full_name": [T1, T2, T3, T4], "data_domain": ["Sales", "Sales", "Finance", "Finance"]})


def users(*rows: tuple[str, str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["user_id", "department"])


def events(*rows: tuple[str, str, str, int]) -> pd.DataFrame:
    """(user, action, table, days before AS_OF)."""
    return pd.DataFrame([(u, a, t, AS_OF - timedelta(days=d)) for u, a, t, d in rows],
                        columns=["user_id", "action_type", "table", "occurred_at"])


def tables_of(recs) -> list[str]:
    return [r.table for r in recs]


def test_cosine_similarity_by_hand():
    R = np.array([[1.0, 1.0, 0.0], [1.0, 0.0, 0.0]])
    S = cosine_similarity(R)
    assert S[0, 1] == pytest.approx(1 / np.sqrt(2))          # (1,1)·(1,0) / (√2 · 1)
    assert S[0, 2] == 0 and S[2, 2] == 0 and S[0, 0] == 0      # unused table, diagonal
    assert np.allclose(S, S.T)


def test_weights_and_decay():
    ctx = build_context(events(("A", "VIEW_TABLE", T1, 30), ("A", "VIEW_COLUMN", T1, 0.5),
                               ("A", "SEARCH", T1, 1), ("A", "VIEW_TABLE", T2, -1)),     # SEARCH ignored; T2 future
                        users(("A", "Sales")), TABLES, AS_OF)
    expected = 1.0 * 0.5 ** (30 / HALF_LIFE_DAYS) + 0.5 * 0.5 ** (0.5 / HALF_LIFE_DAYS)
    assert ctx.R[0, ctx.tables.index(T1)] == pytest.approx(expected)
    assert ctx.R[0, ctx.tables.index(T2)] == 0                 # an event after as_of never leaks in
    assert ctx.events_per_user[0] == 2
    assert ctx.recent[0, ctx.tables.index(T1)]                 # used 12 hours ago


def test_item_cf_recommends_what_similar_users_used_and_explains_why():
    ev = events(*[(u, "VIEW_TABLE", t, 20) for u in ("A", "B") for t in (T1, T2)],
                ("C", "VIEW_TABLE", T1, 20), ("D", "VIEW_TABLE", T3, 20), ("D", "VIEW_TABLE", T4, 20))
    ctx = build_context(ev, users(("A", "Sales"), ("B", "Sales"), ("C", "Marketing"), ("D", "Finance")), TABLES,
                        AS_OF)
    first = recommend(ctx, "ITEM_CF", k=4)["C"][0]
    assert first.table == T2 and first.strategy == "ITEM_CF"
    assert first.reason_code == "SIMILAR_TO_VIEWED" and first.reason_table == T1
    assert T1 in tables_of(recommend(ctx, "ITEM_CF", k=4)["C"])   # used 20 days ago: not excluded


def test_recently_used_tables_are_excluded():
    ev = events(("A", "VIEW_TABLE", T1, EXCLUDE_RECENT_DAYS - 1), ("A", "VIEW_COLUMN", T2, EXCLUDE_RECENT_DAYS + 1),
                ("B", "VIEW_TABLE", T1, 20), ("B", "VIEW_TABLE", T3, 20))
    ctx = build_context(ev, users(("A", "Sales"), ("B", "Sales")), TABLES, AS_OF)
    for strategy in ("RANDOM", "POPULAR", "RULE", "ITEM_CF", "HYBRID"):
        recs = recommend(ctx, strategy, k=4)["A"]
        assert T1 not in tables_of(recs) and len(recs) == 3, strategy


def test_cold_start_uses_the_department_only_with_two_colleagues_then_popularity():
    ev = events(("F1", "VIEW_TABLE", T4, 20),
                ("S1", "VIEW_TABLE", T1, 20), ("S2", "VIEW_TABLE", T1, 20), ("S3", "VIEW_TABLE", T2, 20))
    people = users(("NEW", "Finance"), ("F1", "Finance"), ("S1", "Sales"), ("S2", "Sales"), ("S3", "Sales"))
    recs = recommend(build_context(ev, people, TABLES, AS_OF), "HYBRID", k=4)["NEW"]
    # One Finance colleague is not enough (privacy): plain popularity, T1 (2 users) first, then by name
    # ("c.finance.t4" sorts before "c.sales.t2"), unused T3 last.
    assert tables_of(recs) == [T1, T4, T2, T3]
    assert {r.reason_code for r in recs} == {"POPULAR_OVERALL"} and {r.strategy for r in recs} == {"POPULAR"}

    ev2 = pd.concat([ev, events(("F2", "VIEW_TABLE", T4, 20))])
    people2 = pd.concat([people, users(("F2", "Finance"))])
    first = recommend(build_context(ev2, people2, TABLES, AS_OF), "HYBRID", k=4)["NEW"][0]
    assert first.table == T4 and first.reason_code == "POPULAR_IN_DEPARTMENT" and first.strategy == "RULE"


def test_a_colleague_count_excludes_the_user_themself():
    ev = events(("F1", "VIEW_TABLE", T4, 20), ("F2", "VIEW_TABLE", T4, 20))
    ctx = build_context(ev, users(("F1", "Finance"), ("F2", "Finance")), TABLES, AS_OF)
    assert ctx.dept_score.max() == 0          # each has only one colleague who used T4


def test_domain_affinity_reason():
    ev = events(*[("A", "VIEW_TABLE", T3, 5)] * 3)       # T3 itself is excluded (used recently)
    ctx = build_context(ev, users(("A", "Finance")), TABLES, AS_OF)
    first = recommend(ctx, "RULE", k=4)["A"][0]
    assert first.table == T4 and first.reason_code == "POPULAR_IN_DOMAIN" and first.reason_domain == "Finance"


def test_hybrid_uses_cf_only_for_users_with_enough_events():
    ev = events(*[(u, "VIEW_TABLE", t, 20) for u in ("A", "B") for t in (T1, T2)],
                *[("W", "VIEW_TABLE", T1, d) for d in (20, 21, 22, 23, 24)],     # warm: 5 events
                ("K", "VIEW_TABLE", T1, 20))                                       # cold: 1 event
    ctx = build_context(ev, users(("A", "X"), ("B", "X"), ("W", "Y"), ("K", "Z")), TABLES, AS_OF)
    assert recommend(ctx, "HYBRID", k=1)["W"][0].strategy == "ITEM_CF"
    assert recommend(ctx, "HYBRID", k=1)["K"][0].strategy != "ITEM_CF"
    hybrid, _ = score_matrix(ctx, "HYBRID")
    rule, _ = score_matrix(ctx, "RULE")
    k = ctx.users.index("K")
    assert np.array_equal(hybrid[k], rule[k])


def test_results_are_deterministic_and_scores_bounded():
    ev = events(*[(u, "VIEW_TABLE", t, d) for u, t, d in
                  [("A", T1, 3), ("A", T2, 20), ("B", T2, 40), ("B", T3, 50), ("C", T4, 60), ("C", T1, 15)]])
    people = users(("A", "Sales"), ("B", "Sales"), ("C", "Finance"))
    ctx = build_context(ev, people, TABLES, AS_OF)
    for strategy in ("RANDOM", "POPULAR", "RULE", "ITEM_CF", "HYBRID"):
        assert recommend(ctx, strategy, k=3) == recommend(build_context(ev, people, TABLES, AS_OF), strategy, k=3)
        scores, _ = score_matrix(ctx, strategy)
        assert scores.min() >= 0 and scores.max() <= 1 + 1e-9
    with pytest.raises(ValueError, match="unknown strategy"):
        score_matrix(ctx, "MAGIC")


def test_precision_recall_at_k_by_hand():
    assert precision_recall_at_k(["a", "b", "c"], {"b", "d"}, 2) == (0.5, 0.5, True)
    p, r, hit = precision_recall_at_k(["a", "b", "c"], {"b", "d"}, 3)
    assert p == pytest.approx(1 / 3) and r == 0.5 and hit
    assert precision_recall_at_k(["a"], {"z"}, 1) == (0.0, 0.0, False)


def test_evaluate_splits_by_time_and_scores_every_strategy():
    # Train: A and B use T1+T2; C uses T1 (40 days before the end). Test (last 10 days): C uses T2, A re-uses T1.
    end = 0
    ev = events(*[(u, "VIEW_TABLE", t, end + 40) for u in ("A", "B") for t in (T1, T2)],
                ("C", "VIEW_TABLE", T1, end + 40), ("C", "VIEW_TABLE", T2, end + 2), ("A", "VIEW_TABLE", T1, end))
    report = evaluate(ev, users(("A", "S"), ("B", "S"), ("C", "M")), TABLES, holdout_days=10, ks=(1, 2))
    assert report.cut == AS_OF - timedelta(days=10)
    assert report.users_evaluated == 2 and report.relevant_items == 2      # C: {T2}; A: {T1}
    assert set(report.metrics) == {"RANDOM", "POPULAR", "RULE", "ITEM_CF", "HYBRID"}
    # C's top-1 by item CF is T2 (similar to T1, which C used). A used T1 and T2 in training (not recently), so T1
    # (similar to T2) outranks the never-used finance tables, whose CF score is 0.
    assert report.metrics["ITEM_CF"]["hitRate@1"] == 1.0
    assert report.metrics["ITEM_CF"]["precision@1"] == 1.0
    assert set(report.to_dict()) >= {"cut", "usersEvaluated", "metrics"}


def test_evaluate_rejects_empty_behaviour():
    with pytest.raises(ValueError, match="no behaviour events"):
        evaluate(events(), users(("A", "S")), TABLES)
    with pytest.raises(ValueError, match="at least 1"):
        evaluate(events(("A", "VIEW_TABLE", T1, 1)), users(("A", "S")), TABLES, holdout_days=0)


# --- Phase 8b: content similarity (SEMANTIC, HYBRID_SEM) ---------------------------------------------------------

VECTORS = {T1: [1.0, 0.0], T2: [0.0, 1.0], T3: [0.8, 0.6], T4: [-1.0, 0.0]}     # T3 is close to T1, T4 opposite


def test_content_similarity_by_hand():
    from datahub_ai.recommendations.model import content_similarity
    E = content_similarity([T1, T2, T3, T4, "c.x.no_vector"], VECTORS)
    assert E[0, 2] == pytest.approx(0.8) and E[1, 2] == pytest.approx(0.6)
    assert E[0, 3] == 0                                           # negative similarity clipped to 0
    assert E[0, 0] == 0 and not E[4].any()                        # diagonal; a table without a vector
    assert np.allclose(E, E.T)


def test_semantic_recommends_content_similar_tables_and_names_the_source():
    ctx = build_context(events(("U1", "VIEW_TABLE", T1, 20)), users(("U1", "Sales")), TABLES, AS_OF,
                        table_vectors=VECTORS)
    first = recommend(ctx, "SEMANTIC", k=1)["U1"][0]
    assert (first.table, first.strategy, first.reason_code, first.reason_table) == (T3, "SEMANTIC", "SIMILAR_CONTENT", T1)


def test_hybrid_sem_blends_and_falls_back_to_hybrid_at_weight_zero():
    ctx = build_context(events(("U1", "VIEW_TABLE", T1, 20), ("U2", "VIEW_TABLE", T1, 20), ("U2", "VIEW_TABLE", T2, 20)),
                        users(("U1", "Sales"), ("U2", "Sales")), TABLES, AS_OF, table_vectors=VECTORS)
    hybrid, _ = score_matrix(ctx, "HYBRID")
    assert np.allclose(score_matrix(ctx, "HYBRID_SEM", semantic_weight=0.0)[0], hybrid)
    blended, _ = score_matrix(ctx, "HYBRID_SEM", semantic_weight=0.5)
    sem, _ = score_matrix(ctx, "SEMANTIC")
    assert np.allclose(blended, 0.5 * hybrid + 0.5 * sem)


def test_semantic_strategies_need_embeddings():
    ctx = build_context(events(("U1", "VIEW_TABLE", T1, 20)), users(("U1", "Sales")), TABLES, AS_OF)
    with pytest.raises(ValueError, match="needs table embeddings"):
        recommend(ctx, "SEMANTIC")


def test_evaluation_chooses_the_weight_on_the_validation_window_only():
    # Behaviour: content-driven. Each user views T1 early, then the content-similar T3 later.
    rows = []
    for i in range(6):
        u = f"U{i}"
        rows += [(u, "VIEW_TABLE", T1, 100), (u, "VIEW_TABLE", T1, 75), (u, "VIEW_TABLE", T3, 55), (u, "VIEW_TABLE", T3, 5)]
    us = users(*[(f"U{i}", "Sales") for i in range(6)])
    plain = evaluate(events(*rows), us, TABLES, holdout_days=30, ks=(1,))
    assert plain.semantic is None and "SEMANTIC" not in plain.metrics           # no embeddings: skipped
    report = evaluate(events(*rows), us, TABLES, holdout_days=30, ks=(1,), table_vectors=VECTORS, validation_days=30)
    sem = report.semantic
    assert sem["validationStart"] < report.cut.isoformat()                      # validation ends where the hold-out starts
    assert set(sem["grid"]) == {"0.1", "0.2", "0.3", "0.4", "0.5"}
    assert {"HYBRID", "SEMANTIC", "HYBRID_SEM"} <= set(report.metrics)


def test_semantic_is_served_only_with_the_minimum_validation_gain():
    from datahub_ai.recommendations.evaluation import serve_decision
    grid = {"0.1": 0.36, "0.2": 0.36, "0.3": 0.33, "0.4": 0.36, "0.5": 0.374}
    assert serve_decision(0.360, grid) == (0.5, "HYBRID")          # +0.014: below the 0.02 minimum gain
    assert serve_decision(0.350, grid) == (0.5, "HYBRID_SEM")      # +0.024
    assert serve_decision(0.354, grid) == (0.5, "HYBRID_SEM")      # exactly +0.02 counts
    assert serve_decision(0.40, {k: 0.38 for k in grid}) == (0.1, "HYBRID")   # ties go to the smaller weight
