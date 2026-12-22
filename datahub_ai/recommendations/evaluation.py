"""Offline evaluation with a time-based split (Phase 7, ADR-032).

Train on behaviour before `cut = last event - holdout_days`, recommend as of `cut`, and compare with what each user
actually used in the hold-out window. Like serving, tables the user used in the 14 days before the cut are excluded
from both the recommendations and the relevant set, so the metrics measure discovery, not repetition.
A random split would leak the future into training (a later visit predicting an earlier one).

Phase 8b: with table embeddings, the HYBRID_SEM weight is chosen on a validation window just before the cut
(`choose_semantic_weight`), never on the hold-out; the hold-out then reports all strategies once.

Metrics per strategy and K: precision@K (hits / K), recall@K (hits / relevant), hit rate@K (share of users with at
least one hit), averaged over the evaluated users; coverage (distinct tables recommended at the largest K / tables).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from .model import (ACTION_WEIGHTS, MIN_SEMANTIC_GAIN, SEMANTIC_STRATEGIES, SEMANTIC_WEIGHT, SEMANTIC_WEIGHT_GRID, STRATEGIES, Context,
                    build_context, recommend)


def precision_recall_at_k(recommended: list[str], relevant: set[str], k: int) -> tuple[float, float, bool]:
    hits = len(set(recommended[:k]) & relevant)
    return hits / k, (hits / len(relevant) if relevant else 0.0), hits > 0


@dataclass
class EvaluationReport:
    cut: datetime
    end: datetime
    holdout_days: int
    ks: tuple[int, ...]
    users_evaluated: int = 0
    users_without_relevant: int = 0
    relevant_items: int = 0
    tables: int = 0
    metrics: dict[str, dict] = field(default_factory=dict)   # strategy -> {"p@3":…, "r@3":…, "hit@3":…, "coverage":…}
    semantic: dict | None = None                              # validation-window choice of the HYBRID_SEM weight

    def to_dict(self) -> dict:
        return {"cut": self.cut.isoformat(), "end": self.end.isoformat(), "holdoutDays": self.holdout_days,
                "ks": list(self.ks), "usersEvaluated": self.users_evaluated,
                "usersWithoutRelevant": self.users_without_relevant, "relevantItems": self.relevant_items,
                "tables": self.tables, "metrics": self.metrics, "semantic": self.semantic}


def _relevant(ctx: Context, events: pd.DataFrame, start: datetime, end: datetime) -> tuple[dict[str, set[str]], int]:
    """Tables each user used in [start, end), minus those used in the exclusion window before `start` (as served).
    Returns the relevant sets and the number of active users left with nothing new."""
    window = events[(events["occurred_at"] >= start) & (events["occurred_at"] < end) & events["table"].isin(set(ctx.tables))]
    used = window.groupby("user_id")["table"].agg(set).to_dict()
    relevant, empty = {}, 0
    for u, user in enumerate(ctx.users):
        if user not in used:
            continue
        items = used[user] - {ctx.tables[t] for t in range(len(ctx.tables)) if ctx.recent[u, t]}
        if items:
            relevant[user] = items
        else:
            empty += 1
    return relevant, empty


def _metrics(ctx: Context, relevant: dict[str, set[str]], strategy: str, ks: tuple[int, ...], seed: int,
             semantic_weight: float = SEMANTIC_WEIGHT) -> dict[str, float]:
    k_max = max(ks)
    recs = recommend(ctx, strategy, k=k_max, seed=seed, semantic_weight=semantic_weight)
    row: dict[str, float] = {}
    for k in ks:
        results = [precision_recall_at_k([r.table for r in recs[user]], rel, k) for user, rel in relevant.items()]
        row[f"precision@{k}"] = round(sum(p for p, _, _ in results) / len(results), 4)
        row[f"recall@{k}"] = round(sum(r for _, r, _ in results) / len(results), 4)
        row[f"hitRate@{k}"] = round(sum(h for _, _, h in results) / len(results), 4)
    shown = {r.table for user in relevant for r in recs[user][:k_max]}
    row["coverage"] = round(len(shown) / len(ctx.tables), 4)
    return row


def choose_semantic_weight(events: pd.DataFrame, users: pd.DataFrame, tables: pd.DataFrame,
                           table_vectors: dict[str, list[float]], cut: datetime, validation_days: int,
                           seed: int = 42) -> dict:
    """Pick w for HYBRID_SEM on the validation window [cut - validation_days, cut) only (ADR-034).

    Criterion: precision@3, ties to the smaller w. Serve HYBRID_SEM only if it beats HYBRID on validation by at least
    MIN_SEMANTIC_GAIN."""
    start = cut - timedelta(days=validation_days)
    ctx = build_context(events, users, tables, as_of=start, table_vectors=table_vectors)
    relevant, _ = _relevant(ctx, events, start, cut)
    if not relevant:
        return {"validationUsers": 0, "chosenWeight": 0.0, "serve": "HYBRID", "grid": {}}
    hybrid = _metrics(ctx, relevant, "HYBRID", (3,), seed)["precision@3"]
    grid = {str(w): _metrics(ctx, relevant, "HYBRID_SEM", (3,), seed, w)["precision@3"] for w in SEMANTIC_WEIGHT_GRID}
    best_w, serve = serve_decision(hybrid, grid)
    return {"validationStart": start.isoformat(), "validationUsers": len(relevant), "hybridPrecision@3": hybrid,
            "grid": grid, "bestWeight": best_w, "minGain": MIN_SEMANTIC_GAIN,
            "chosenWeight": best_w if serve == "HYBRID_SEM" else 0.0, "serve": serve}


def serve_decision(hybrid: float, grid: dict[str, float], min_gain: float = MIN_SEMANTIC_GAIN) -> tuple[float, str]:
    """Best validation weight (ties to the smaller w) and the strategy to serve."""
    best_w = max(SEMANTIC_WEIGHT_GRID, key=lambda w: (grid[str(w)], -w))
    return best_w, ("HYBRID_SEM" if grid[str(best_w)] >= hybrid + min_gain - 1e-12 else "HYBRID")


def evaluate(events: pd.DataFrame, users: pd.DataFrame, tables: pd.DataFrame, *, holdout_days: int = 30,
             ks: tuple[int, ...] = (3, 5), seed: int = 42, table_vectors: dict[str, list[float]] | None = None,
             validation_days: int = 30) -> EvaluationReport:
    if holdout_days < 1:
        raise ValueError("holdout_days must be at least 1")
    usable = events[events["action_type"].isin(ACTION_WEIGHTS)]
    if usable.empty:
        raise ValueError("no behaviour events to evaluate (load activity first)")
    end = usable["occurred_at"].max()
    cut = end - timedelta(days=holdout_days)
    ctx = build_context(usable, users, tables, as_of=cut, table_vectors=table_vectors)
    report = EvaluationReport(cut=cut, end=end, holdout_days=holdout_days, ks=tuple(sorted(ks)),
                              tables=len(ctx.tables))
    relevant, report.users_without_relevant = _relevant(ctx, usable, cut, end + timedelta(microseconds=1))
    report.users_evaluated = len(relevant)
    report.relevant_items = sum(len(v) for v in relevant.values())
    if not relevant:
        return report

    weight = SEMANTIC_WEIGHT
    if table_vectors:
        report.semantic = choose_semantic_weight(usable, users, tables, table_vectors, cut, validation_days, seed)
        weight = report.semantic.get("bestWeight") or SEMANTIC_WEIGHT_GRID[0]   # validation's best w, served or not
        report.semantic["holdoutWeight"] = weight
    for strategy in STRATEGIES:
        if strategy in SEMANTIC_STRATEGIES and not table_vectors:
            continue
        report.metrics[strategy] = _metrics(ctx, relevant, strategy, report.ks, seed, weight)
    return report
