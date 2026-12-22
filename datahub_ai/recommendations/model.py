"""Recommendation model (Phase 7, ADR-032): pure functions over pandas/NumPy, no database access.

Items are tables. Behaviour becomes a user x table weight matrix:
  * VIEW_TABLE and CLICK_RECOMMENDATION weigh 1, VIEW_COLUMN 0.5 (credited to its table); SEARCH is not used;
  * time decay with a 30-day half-life (`R`), and undecayed counts over the last 90 days for the rules (`R90`).

Strategies (scores are in [0, 1] per user):
  POPULAR  share of distinct users who used the table in the last 90 days (relative to the most used table);
  RULE     0.6 x "used by colleagues in your department" (at least 2 colleagues) + 0.4 x "share of your activity in
           the table's domain";
  ITEM_CF  item-item collaborative filtering: cosine similarity between table columns of R, scored as the
           activity-weighted average similarity to the tables the user used;
  HYBRID   0.7 x ITEM_CF + 0.3 x RULE for users with at least 5 events; RULE only (cold start) otherwise;
  RANDOM   baseline for the evaluation only.
Tables the user used in the last 14 days are excluded (they are in "Recently viewed"). Ties are broken by
popularity, then by name, so a user with no usable signal gets the most popular tables (POPULAR_OVERALL).
Results are deterministic for the same input.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd

ACTION_WEIGHTS = {"VIEW_TABLE": 1.0, "CLICK_RECOMMENDATION": 1.0, "VIEW_COLUMN": 0.5}
HALF_LIFE_DAYS = 30.0
RULE_LOOKBACK_DAYS = 90
EXCLUDE_RECENT_DAYS = 14
MIN_COLLEAGUES = 2
MIN_CF_EVENTS = 5
CF_WEIGHT = 0.7
DEPARTMENT_WEIGHT = 0.6
STRATEGIES = ("RANDOM", "POPULAR", "RULE", "ITEM_CF", "HYBRID", "SEMANTIC", "HYBRID_SEM")
SEMANTIC_STRATEGIES = ("SEMANTIC", "HYBRID_SEM")      # need table embeddings (metadata_chunks, Phase 8b)
# HYBRID_SEM = (1 - w) * HYBRID + w * SEMANTIC. w is chosen on a validation window before the hold-out
# (`recommendations evaluate`, ADR-034), never on the hold-out itself; these two constants record that decision.
SEMANTIC_WEIGHT_GRID = (0.1, 0.2, 0.3, 0.4, 0.5)
SEMANTIC_WEIGHT = 0.0
SERVED_STRATEGY = "HYBRID"
# Serve HYBRID_SEM only if it beats HYBRID on validation by at least this much precision@3 (~1 user of ~50).
# Added after the first hold-out run (a +0.014 validation gain became -0.035 on the hold-out); see EVALUATION.md.
MIN_SEMANTIC_GAIN = 0.02

EVENT_COLUMNS = ("user_id", "action_type", "table", "occurred_at")


@dataclass(frozen=True)
class Recommendation:
    table: str
    score: float
    strategy: str                   # ITEM_CF | SEMANTIC | RULE | POPULAR: which signal decided the rank
    reason_code: str                # SIMILAR_TO_VIEWED | SIMILAR_CONTENT | POPULAR_IN_DEPARTMENT | POPULAR_IN_DOMAIN
                                    # | POPULAR_OVERALL
    reason_table: str | None = None
    reason_domain: str | None = None


@dataclass
class Context:
    """Everything the strategies need, computed once from behaviour up to `as_of`."""
    as_of: datetime
    users: list[str]
    tables: list[str]               # sorted: index order == name order (deterministic tie-break)
    domains: list[str | None]       # per table
    R: np.ndarray                   # users x tables, decayed weights
    R90: np.ndarray                 # users x tables, undecayed weights over the rule lookback
    events_per_user: np.ndarray
    recent: np.ndarray              # users x tables, bool: used in the last EXCLUDE_RECENT_DAYS days
    S: np.ndarray                   # tables x tables cosine similarity, diagonal 0
    popularity: np.ndarray          # distinct users per table over the lookback
    dept_score: np.ndarray          # users x tables in [0, 1]
    domain_share: np.ndarray        # users x tables in [0, 1]
    E: np.ndarray | None = None     # tables x tables content similarity (embeddings), diagonal 0; None = unavailable


def _normalise_rows(m: np.ndarray) -> np.ndarray:
    peak = m.max(axis=1, keepdims=True) if m.size else m
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(peak > 0, m / np.where(peak > 0, peak, 1), 0.0)


def cosine_similarity(R: np.ndarray) -> np.ndarray:
    """Cosine similarity between the columns (tables) of R; 0 for unused tables and on the diagonal."""
    norms = np.sqrt((R * R).sum(axis=0))
    dots = R.T @ R
    denom = np.outer(norms, norms)
    S = np.divide(dots, denom, out=np.zeros_like(dots, dtype=float), where=denom > 0)
    np.fill_diagonal(S, 0.0)
    return S


def content_similarity(tables: list[str], vectors: dict[str, list[float]]) -> np.ndarray:
    """Cosine similarity between table embeddings (unit vectors: a dot product); negatives and the diagonal are 0,
    and a table without a vector is similar to nothing."""
    dims = len(next(iter(vectors.values()))) if vectors else 0
    V = np.array([vectors.get(t, [0.0] * dims) for t in tables], dtype=float).reshape(len(tables), dims)
    norms = np.linalg.norm(V, axis=1, keepdims=True)
    V = np.divide(V, norms, out=np.zeros_like(V), where=norms > 0)
    E = np.clip(V @ V.T, 0.0, None)
    np.fill_diagonal(E, 0.0)
    return E


def build_context(events: pd.DataFrame, users: pd.DataFrame, tables: pd.DataFrame, as_of: datetime,
                  table_vectors: dict[str, list[float]] | None = None) -> Context:
    """`events`: user_id, action_type, table, occurred_at (tz-aware). `users`: user_id, department.
    `tables`: full_name, data_domain. Only events strictly before `as_of`, by known users on known tables, count.
    `table_vectors`: embedding per table full name (enables SEMANTIC and HYBRID_SEM)."""
    user_list = sorted(users["user_id"])
    table_list = sorted(tables["full_name"])
    uidx = {u: i for i, u in enumerate(user_list)}
    tidx = {t: i for i, t in enumerate(table_list)}
    domain_by_table = dict(zip(tables["full_name"], tables["data_domain"]))
    domains = [d if isinstance(d, str) and d else None for d in (domain_by_table[t] for t in table_list)]

    e = events[(events["occurred_at"] < as_of) & events["action_type"].isin(ACTION_WEIGHTS)
               & events["user_id"].isin(uidx) & events["table"].isin(tidx)]
    ui = e["user_id"].map(uidx).to_numpy(dtype=int)
    ti = e["table"].map(tidx).to_numpy(dtype=int)
    weight = e["action_type"].map(ACTION_WEIGHTS).to_numpy(dtype=float)
    age_days = ((as_of - e["occurred_at"]).dt.total_seconds() / 86_400).to_numpy(dtype=float)

    n_u, n_t = len(user_list), len(table_list)
    R = np.zeros((n_u, n_t))
    np.add.at(R, (ui, ti), weight * 0.5 ** (age_days / HALF_LIFE_DAYS))
    R90 = np.zeros((n_u, n_t))
    in_lookback = age_days < RULE_LOOKBACK_DAYS
    np.add.at(R90, (ui[in_lookback], ti[in_lookback]), weight[in_lookback])
    recent = np.zeros((n_u, n_t), dtype=bool)
    is_recent = age_days < EXCLUDE_RECENT_DAYS
    recent[ui[is_recent], ti[is_recent]] = True
    events_per_user = np.bincount(ui, minlength=n_u)

    # Department rule: weight and number of colleagues (the user excluded) per table, over the lookback.
    dept_by_user = dict(zip(users["user_id"], users["department"]))
    depts = np.array([dept_by_user[u] for u in user_list], dtype=object)
    used = R90 > 0
    dept_score = np.zeros((n_u, n_t))
    for d in set(depts):
        members = depts == d
        total_weight, total_users = R90[members].sum(axis=0), used[members].sum(axis=0)
        colleagues = total_users[None, :] - used[members]
        weight_from_colleagues = total_weight[None, :] - R90[members]
        dept_score[members] = np.where(colleagues >= MIN_COLLEAGUES, weight_from_colleagues, 0.0)
    dept_score = _normalise_rows(dept_score)

    # Domain affinity: the share of the user's (decayed) activity in each table's domain.
    domain_share = np.zeros((n_u, n_t))
    totals = R.sum(axis=1)
    for d in {x for x in domains if x}:
        cols = np.array([x == d for x in domains])
        share = np.divide(R[:, cols].sum(axis=1), totals, out=np.zeros(n_u), where=totals > 0)
        domain_share[:, cols] = share[:, None]

    return Context(as_of=as_of, users=user_list, tables=table_list, domains=domains, R=R, R90=R90,
                   events_per_user=events_per_user, recent=recent, S=cosine_similarity(R),
                   popularity=used.sum(axis=0), dept_score=dept_score, domain_share=domain_share,
                   E=content_similarity(table_list, table_vectors) if table_vectors else None)


def _rule_parts(ctx: Context) -> tuple[np.ndarray, np.ndarray]:
    return DEPARTMENT_WEIGHT * ctx.dept_score, (1 - DEPARTMENT_WEIGHT) * ctx.domain_share


def _similarity_scores(ctx: Context, sim: np.ndarray) -> np.ndarray:
    """Activity-weighted average similarity to the tables each user used, scaled to [0, 1] per user."""
    totals = ctx.R.sum(axis=1, keepdims=True)
    raw = np.divide(ctx.R @ sim, totals, out=np.zeros_like(ctx.R), where=totals > 0)
    return _normalise_rows(raw)


def _cf_scores(ctx: Context) -> np.ndarray:
    return _similarity_scores(ctx, ctx.S)


def score_matrix(ctx: Context, strategy: str, seed: int = 0,
                 semantic_weight: float = SEMANTIC_WEIGHT) -> tuple[np.ndarray, np.ndarray]:
    """Scores (users x tables) and, per cell, which signal dominates: 0 popular, 1 department, 2 domain, 3 CF,
    4 content similarity."""
    n_u, n_t = ctx.R.shape
    dominant = np.zeros((n_u, n_t), dtype=int)
    if strategy == "RANDOM":
        return np.random.default_rng(seed).random((n_u, n_t)), dominant
    if strategy == "POPULAR":
        peak = ctx.popularity.max() if n_t else 0
        pop = ctx.popularity / peak if peak else np.zeros(n_t)
        return np.tile(pop, (n_u, 1)), dominant
    dept, dom = _rule_parts(ctx)
    rule = dept + dom
    rule_dominant = np.where(rule > 0, np.where(dept >= dom, 1, 2), 0)
    if strategy == "RULE":
        return rule, rule_dominant
    cf = _cf_scores(ctx)
    if strategy == "ITEM_CF":
        return cf, np.where(cf > 0, 3, 0)
    warm = (ctx.events_per_user >= MIN_CF_EVENTS)[:, None]
    cf_part, rule_part = CF_WEIGHT * cf, (1 - CF_WEIGHT) * rule
    hybrid = np.where(warm, cf_part + rule_part, rule)
    hybrid_dominant = np.where(warm & (cf_part > 0) & (cf_part >= rule_part), 3, rule_dominant)
    if strategy == "HYBRID":
        return hybrid, np.where(hybrid > 0, hybrid_dominant, 0)
    if strategy in SEMANTIC_STRATEGIES:
        if ctx.E is None:
            raise ValueError(f"{strategy} needs table embeddings (run `python -m datahub_ai rag index`)")
        sem = _similarity_scores(ctx, ctx.E)
        if strategy == "SEMANTIC":
            return sem, np.where(sem > 0, 4, 0)
        sem_part, hybrid_part = semantic_weight * sem, (1 - semantic_weight) * hybrid
        score = hybrid_part + sem_part
        dominant = np.where((sem_part > 0) & (sem_part > hybrid_part), 4, hybrid_dominant)
        return score, np.where(score > 0, dominant, 0)
    raise ValueError(f"unknown strategy {strategy!r}; choose from {', '.join(STRATEGIES)}")


def recommend(ctx: Context, strategy: str = "HYBRID", k: int = 5, seed: int = 0,
              semantic_weight: float = SEMANTIC_WEIGHT) -> dict[str, list[Recommendation]]:
    """Top-k tables per user, excluding the tables the user used in the last EXCLUDE_RECENT_DAYS days."""
    scores, dominant = score_matrix(ctx, strategy, seed, semantic_weight)
    scores = np.round(scores, 12)          # floating-point noise must not decide ties
    names = np.arange(len(ctx.tables))
    out: dict[str, list[Recommendation]] = {}
    for u, user in enumerate(ctx.users):
        candidates = np.flatnonzero(~ctx.recent[u])
        order = candidates[np.lexsort((names[candidates], -ctx.popularity[candidates], -scores[u, candidates]))]
        recs = []
        for t in order[:k]:
            recs.append(_explain(ctx, u, int(t), float(scores[u, t]), int(dominant[u, t])))
        out[user] = recs
    return out


def _explain(ctx: Context, u: int, t: int, score: float, dominant: int) -> Recommendation:
    table = ctx.tables[t]
    if dominant == 4 and ctx.E is not None:
        contribution = ctx.R[u] * ctx.E[:, t]
        source = int(np.argmax(contribution))
        if contribution[source] > 0:
            return Recommendation(table, score, "SEMANTIC", "SIMILAR_CONTENT", reason_table=ctx.tables[source])
    if dominant == 3:
        contribution = ctx.R[u] * ctx.S[:, t]
        source = int(np.argmax(contribution))
        if contribution[source] > 0:
            return Recommendation(table, score, "ITEM_CF", "SIMILAR_TO_VIEWED", reason_table=ctx.tables[source])
    if dominant == 1:
        return Recommendation(table, score, "RULE", "POPULAR_IN_DEPARTMENT")
    if dominant == 2 and ctx.domains[t]:
        return Recommendation(table, score, "RULE", "POPULAR_IN_DOMAIN", reason_domain=ctx.domains[t])
    return Recommendation(table, score, "POPULAR", "POPULAR_OVERALL")
