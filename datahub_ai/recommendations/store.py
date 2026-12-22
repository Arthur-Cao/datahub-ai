"""Database side of the recommendation job (Phase 7, ADR-032): read behaviour, write results and runs.

`generate_recommendations` replaces the served results in ONE transaction (readers see the old set until commit) and
takes an EXCLUSIVE lock on recommendation_results, so two concurrent runs cannot interleave their rows; readers
(the API) are not blocked by that lock mode.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from . import model
from .evaluation import EvaluationReport, evaluate

DEFAULT_K = 5


def load_inputs(conn: psycopg.Connection, as_of: datetime) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Behaviour before `as_of`, active users, and the tables that exist in Unity Catalog (not ORPHANED)."""
    events = pd.DataFrame(conn.execute(
        "SELECT user_id, action_type, concat_ws('.', catalog_name, schema_name, table_name), occurred_at "
        "FROM user_activity WHERE action_type = ANY(%s) AND occurred_at < %s",
        (list(model.ACTION_WEIGHTS), as_of)).fetchall(), columns=list(model.EVENT_COLUMNS))
    if events.empty:
        events = pd.DataFrame({c: pd.Series(dtype="object") for c in model.EVENT_COLUMNS})
    events["occurred_at"] = pd.to_datetime(events["occurred_at"], utc=True)
    users = pd.DataFrame(conn.execute("SELECT user_id, department FROM users WHERE is_active ORDER BY user_id"
                                      ).fetchall(), columns=["user_id", "department"])
    tables = pd.DataFrame(conn.execute("SELECT full_name, data_domain FROM catalog_table_entries "
                                       "WHERE sync_status <> 'ORPHANED' ORDER BY full_name").fetchall(),
                          columns=["full_name", "data_domain"])
    return events, users, tables


def load_table_vectors(conn: psycopg.Connection) -> tuple[str | None, dict[str, list[float]]]:
    """Table embeddings from the assistant index (Phase 8b): (model, {table full name: vector}); ({}, None) if empty.
    Table chunks list only non-restricted column names, so content similarity reveals nothing restricted."""
    rows = conn.execute("SELECT embedding_model, full_name, embedding::text FROM metadata_chunks "
                        "WHERE object_type = 'TABLE' ORDER BY full_name").fetchall()
    models = {m for m, _, _ in rows}
    if len(models) != 1:
        return None, {}                          # empty, or a half-finished model switch: do not mix models
    return models.pop(), {name: json.loads(vec) for _, name, vec in rows}


@dataclass
class GenerateReport:
    run_id: int
    as_of: datetime
    k: int
    users: int = 0
    recommendations: int = 0
    by_strategy: dict[str, int] = field(default_factory=dict)
    by_reason: dict[str, int] = field(default_factory=dict)
    cold_start_users: int = 0
    strategy: str = "HYBRID"
    embedding_model: str | None = None

    def to_dict(self) -> dict:
        return {"runId": self.run_id, "asOf": self.as_of.isoformat(), "k": self.k, "users": self.users,
                "recommendations": self.recommendations, "byStrategy": self.by_strategy, "byReason": self.by_reason,
                "coldStartUsers": self.cold_start_users, "strategy": self.strategy,
                "embeddingModel": self.embedding_model}


def generate_recommendations(conn: psycopg.Connection, *, k: int = DEFAULT_K) -> GenerateReport:
    if not 1 <= k <= 20:
        raise ValueError("k must be between 1 and 20")
    with conn.transaction():
        conn.execute("LOCK TABLE recommendation_results IN EXCLUSIVE MODE")
        (as_of,) = conn.execute("SELECT now()").fetchone()
        events, users, tables = load_inputs(conn, as_of)
        embedding_model, vectors = load_table_vectors(conn)
        # Serve HYBRID_SEM only when the validation decision says so and table embeddings exist (ADR-034).
        strategy = model.SERVED_STRATEGY if vectors or model.SERVED_STRATEGY == "HYBRID" else "HYBRID"
        ctx = model.build_context(events, users, tables, as_of, table_vectors=vectors or None)
        recs = model.recommend(ctx, strategy, k=k)

        flat = [(user, rank, r) for user, items in recs.items() for rank, r in enumerate(items, start=1)]
        params = {"strategy": strategy, "k": k, "semanticWeight": model.SEMANTIC_WEIGHT,
                  "embeddingModel": embedding_model if strategy == "HYBRID_SEM" else None, "halfLifeDays": model.HALF_LIFE_DAYS,
                  "ruleLookbackDays": model.RULE_LOOKBACK_DAYS, "excludeRecentDays": model.EXCLUDE_RECENT_DAYS,
                  "minColleagues": model.MIN_COLLEAGUES, "minCfEvents": model.MIN_CF_EVENTS,
                  "cfWeight": model.CF_WEIGHT, "departmentWeight": model.DEPARTMENT_WEIGHT}
        report = GenerateReport(run_id=0, as_of=as_of, k=k, users=len(recs), recommendations=len(flat),
                                by_strategy=dict(sorted(Counter(r.strategy for _, _, r in flat).items())),
                                by_reason=dict(sorted(Counter(r.reason_code for _, _, r in flat).items())),
                                cold_start_users=int((ctx.events_per_user < model.MIN_CF_EVENTS).sum()),
                                strategy=strategy,
                                embedding_model=embedding_model if strategy == "HYBRID_SEM" else None)
        (report.run_id,) = conn.execute(
            "INSERT INTO recommendation_runs (kind, as_of, params, metrics) VALUES ('GENERATE', %s, %s, %s) "
            "RETURNING run_id", (as_of, Jsonb(params), Jsonb({}))).fetchone()
        conn.execute("DELETE FROM recommendation_results")
        with conn.cursor().copy(
                "COPY recommendation_results (run_id, user_id, rank, catalog_name, schema_name, table_name, score, "
                "strategy, reason_code, reason_table, reason_domain) FROM STDIN") as copy:
            for user, rank, r in flat:
                catalog, schema, table = r.table.split(".")
                copy.write_row((report.run_id, user, rank, catalog, schema, table, r.score, r.strategy,
                                r.reason_code, r.reason_table, r.reason_domain))
        summary = report.to_dict()
        conn.execute("UPDATE recommendation_runs SET metrics = %s WHERE run_id = %s",
                     (Jsonb({k_: summary[k_] for k_ in ("users", "recommendations", "byStrategy", "byReason",
                                                        "coldStartUsers")}), report.run_id))
        conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                     "VALUES (NULL, 'RECOMMENDATIONS_GENERATED', 'RECOMMENDATION_RUN', %s, %s)",
                     (str(report.run_id), Jsonb({"via": "cli", "users": report.users,
                                                 "recommendations": report.recommendations})))
    return report


def run_evaluation(conn: psycopg.Connection, *, holdout_days: int = 30, ks: tuple[int, ...] = (3, 5),
                   seed: int = 42, validation_days: int = 30) -> tuple[int, EvaluationReport]:
    with conn.transaction():
        (now,) = conn.execute("SELECT now()").fetchone()
        events, users, tables = load_inputs(conn, now)
        embedding_model, vectors = load_table_vectors(conn)
        report = evaluate(events, users, tables, holdout_days=holdout_days, ks=ks, seed=seed,
                          table_vectors=vectors or None, validation_days=validation_days)
        if report.semantic is not None:
            report.semantic["embeddingModel"] = embedding_model
        (run_id,) = conn.execute(
            "INSERT INTO recommendation_runs (kind, as_of, params, metrics) VALUES ('EVALUATE', %s, %s, %s) "
            "RETURNING run_id",
            (report.cut, Jsonb({"holdoutDays": holdout_days, "ks": list(ks), "seed": seed,
                                "validationDays": validation_days}),
             Jsonb(report.to_dict()))).fetchone()
        conn.execute("INSERT INTO audit_logs (actor_user_id, action, entity_type, entity_id, details) "
                     "VALUES (NULL, 'RECOMMENDATIONS_EVALUATED', 'RECOMMENDATION_RUN', %s, %s)",
                     (str(run_id), Jsonb({"via": "cli", "usersEvaluated": report.users_evaluated})))
    return run_id, report
