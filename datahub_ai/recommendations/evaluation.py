"""Offline evaluation with a time-based split (Phase 7, ADR-032).

Train on behaviour before `cut = last event - holdout_days`, recommend as of `cut`, and compare with what each user
actually used in the hold-out window. Like serving, tables the user used in the 14 days before the cut are excluded
from both the recommendations and the relevant set, so the metrics measure discovery, not repetition.
A random split would leak the future into training (a later visit predicting an earlier one).

Metrics per strategy and K: precision@K (hits / K), recall@K (hits / relevant), hit rate@K (share of users with at
least one hit), averaged over the evaluated users; coverage (distinct tables recommended at the largest K / tables).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from .model import ACTION_WEIGHTS, STRATEGIES, build_context, recommend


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

    def to_dict(self) -> dict:
        return {"cut": self.cut.isoformat(), "end": self.end.isoformat(), "holdoutDays": self.holdout_days,
                "ks": list(self.ks), "usersEvaluated": self.users_evaluated,
                "usersWithoutRelevant": self.users_without_relevant, "relevantItems": self.relevant_items,
                "tables": self.tables, "metrics": self.metrics}


def evaluate(events: pd.DataFrame, users: pd.DataFrame, tables: pd.DataFrame, *, holdout_days: int = 30,
             ks: tuple[int, ...] = (3, 5), seed: int = 42) -> EvaluationReport:
    if holdout_days < 1:
        raise ValueError("holdout_days must be at least 1")
    usable = events[events["action_type"].isin(ACTION_WEIGHTS)]
    if usable.empty:
        raise ValueError("no behaviour events to evaluate (load activity first)")
    end = usable["occurred_at"].max()
    cut = end - timedelta(days=holdout_days)
    ctx = build_context(usable, users, tables, as_of=cut)
    report = EvaluationReport(cut=cut, end=end, holdout_days=holdout_days, ks=tuple(sorted(ks)),
                              tables=len(ctx.tables))

    test = usable[(usable["occurred_at"] >= cut) & usable["table"].isin(set(ctx.tables))]
    tested = test.groupby("user_id")["table"].agg(set).to_dict()
    relevant: dict[str, set[str]] = {}
    for u, user in enumerate(ctx.users):
        if user not in tested:
            continue
        recent = {ctx.tables[t] for t in range(len(ctx.tables)) if ctx.recent[u, t]}
        items = tested[user] - recent
        if items:
            relevant[user] = items
        else:
            report.users_without_relevant += 1
    report.users_evaluated = len(relevant)
    report.relevant_items = sum(len(v) for v in relevant.values())
    if not relevant:
        return report

    k_max = max(report.ks)
    for strategy in STRATEGIES:
        recs = recommend(ctx, strategy, k=k_max, seed=seed)
        row: dict[str, float] = {}
        for k in report.ks:
            results = [precision_recall_at_k([r.table for r in recs[user]], rel, k) for user, rel in relevant.items()]
            row[f"precision@{k}"] = round(sum(p for p, _, _ in results) / len(results), 4)
            row[f"recall@{k}"] = round(sum(r for _, r, _ in results) / len(results), 4)
            row[f"hitRate@{k}"] = round(sum(h for _, _, h in results) / len(results), 4)
        shown = {r.table for user in relevant for r in recs[user][:k_max]}
        row["coverage"] = round(len(shown) / len(ctx.tables), 4)
        report.metrics[strategy] = row
    return report
