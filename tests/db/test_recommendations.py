"""Recommendation batch job against PostgreSQL (migrations 013, 015): generate, replace, evaluate, constraints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from datahub_ai.activity import load_sample_activity
from datahub_ai.auth import INSECURE_FAST_COST, load_users, read_users_csv
from datahub_ai.db import connect
from datahub_ai.definitions import import_definitions
from datahub_ai.ingestion import validate_dictionary
from datahub_ai.rag import MOCK_MODEL, index_metadata, mock_embed_batch
from datahub_ai.recommendations import generate_recommendations, run_evaluation
from datahub_ai.recommendations.store import load_table_vectors
from datahub_ai.recommendations.model import EXCLUDE_RECENT_DAYS
from datahub_ai.sync import Syncer, SyncMode

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"


@pytest.fixture
def activity_db(db, pg_settings, baseline_provider):
    """Synced structure, definitions, the 50 users and the sample behaviour (last event yesterday)."""
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    result = validate_dictionary(SAMPLE / "data_dictionary.xlsx", baseline_provider)
    import_definitions(db, result.changes, file_name="data_dictionary.xlsx")
    load_users(db, read_users_csv(SAMPLE / "users.csv"), initial_password="pytest-password-12",
               cost=INSECURE_FAST_COST)
    load_sample_activity(db, SAMPLE / "user_activity.csv", reference=datetime.now(UTC))
    return db


def test_generate_stores_top_k_for_every_active_user(activity_db):
    report = generate_recommendations(activity_db, k=5)
    assert report.users == 50 and report.recommendations == 250 and report.cold_start_users == 0
    rows = activity_db.execute(
        "SELECT user_id, rank, catalog_name || '.' || schema_name || '.' || table_name, reason_code, reason_table "
        "FROM recommendation_results ORDER BY user_id, rank").fetchall()
    assert len(rows) == 250 and {r[0] for r in rows} == {f"U{i:03d}" for i in range(1, 51)}
    tables = {t for (t,) in activity_db.execute("SELECT full_name FROM catalog_table_entries")}
    assert {r[2] for r in rows} <= tables
    for _, _, table, code, reason_table in rows:
        assert (code == "SIMILAR_TO_VIEWED") == (reason_table is not None)
        assert reason_table is None or (reason_table in tables and reason_table != table)

    # Never a table the user used in the last EXCLUDE_RECENT_DAYS days (those are in "Recently viewed").
    (overlap,) = activity_db.execute(
        "SELECT count(*) FROM recommendation_results r JOIN user_activity a ON a.user_id = r.user_id "
        "AND a.catalog_name = r.catalog_name AND a.schema_name = r.schema_name AND a.table_name = r.table_name "
        "AND a.action_type <> 'SEARCH' AND a.occurred_at > %s", (report.as_of - timedelta(days=EXCLUDE_RECENT_DAYS),)
    ).fetchone()
    assert overlap == 0
    (audit,) = activity_db.execute("SELECT details FROM audit_logs WHERE action = 'RECOMMENDATIONS_GENERATED'"
                                   ).fetchone()
    assert audit["recommendations"] == 250


def test_a_new_run_replaces_the_previous_results_and_covers_cold_start(activity_db):
    first = generate_recommendations(activity_db, k=3)
    activity_db.execute("INSERT INTO users (user_id, username, department, role, email) VALUES "
                        "('U900', 'new.colleague', 'Finance', 'BUSINESS_USER', 'new@datahub-demo.example.com')")
    second = generate_recommendations(activity_db, k=3)
    assert second.run_id > first.run_id and second.cold_start_users == 1
    runs = {r for (r,) in activity_db.execute("SELECT DISTINCT run_id FROM recommendation_results")}
    assert runs == {second.run_id}
    new_user = activity_db.execute("SELECT strategy, reason_code FROM recommendation_results WHERE user_id = 'U900'"
                                   ).fetchall()
    assert len(new_user) == 3 and all(s in ("RULE", "POPULAR") for s, _ in new_user)
    assert activity_db.execute("SELECT count(*) FROM recommendation_runs WHERE kind = 'GENERATE'").fetchone()[0] == 2


def test_evaluation_beats_the_random_baseline_and_is_stored(activity_db):
    run_id, report = run_evaluation(activity_db, holdout_days=30)
    assert report.users_evaluated >= 40 and report.tables == 16
    assert set(report.metrics) == {"RANDOM", "POPULAR", "RULE", "ITEM_CF", "HYBRID"}
    for strategy in ("RULE", "HYBRID"):
        assert report.metrics[strategy]["precision@3"] > report.metrics["RANDOM"]["precision@3"], strategy
        assert report.metrics[strategy]["recall@5"] > report.metrics["RANDOM"]["recall@5"], strategy
    (kind, metrics) = activity_db.execute("SELECT kind, metrics FROM recommendation_runs WHERE run_id = %s",
                                          (run_id,)).fetchone()
    assert kind == "EVALUATE" and metrics["metrics"]["HYBRID"] == report.metrics["HYBRID"]
    assert activity_db.execute("SELECT count(*) FROM recommendation_results").fetchone()[0] == 0   # no serving rows


def test_without_behaviour_everyone_gets_popular_or_nothing_breaks(db, pg_settings, baseline_provider):
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    load_users(db, read_users_csv(SAMPLE / "users.csv"), initial_password="pytest-password-12",
               cost=INSECURE_FAST_COST)
    report = generate_recommendations(db, k=2)
    assert report.users == 50 and report.cold_start_users == 50
    assert report.by_reason == {"POPULAR_OVERALL": 100}
    with pytest.raises(ValueError, match="no behaviour events"):
        run_evaluation(db)
    with pytest.raises(ValueError, match="between 1 and 20"):
        generate_recommendations(db, k=0)


@pytest.mark.parametrize("reason", [("SIMILAR_TO_VIEWED", None, None), ("SIMILAR_CONTENT", None, None),
                                    ("POPULAR_OVERALL", "c.s.t", None),
                                    ("POPULAR_IN_DOMAIN", None, None), ("POPULAR_OVERALL", None, "Sales")])
def test_reason_fields_must_match_the_reason_code(activity_db, reason):
    (run_id,) = activity_db.execute("INSERT INTO recommendation_runs (kind, as_of) VALUES ('GENERATE', now()) "
                                    "RETURNING run_id").fetchone()
    with pytest.raises(psycopg.errors.CheckViolation):
        activity_db.execute(
            "INSERT INTO recommendation_results (run_id, user_id, rank, catalog_name, schema_name, table_name, score, "
            "strategy, reason_code, reason_table, reason_domain) VALUES (%s, 'U001', 1, 'c', 's', 't', 0.5, 'RULE', "
            "%s, %s, %s)", (run_id, *reason))


def test_semantic_reason_is_accepted_with_its_source_table(activity_db):
    (run_id,) = activity_db.execute("INSERT INTO recommendation_runs (kind, as_of) VALUES ('GENERATE', now()) "
                                    "RETURNING run_id").fetchone()
    activity_db.execute(
        "INSERT INTO recommendation_results (run_id, user_id, rank, catalog_name, schema_name, table_name, score, "
        "strategy, reason_code, reason_table) VALUES (%s, 'U001', 1, 'c', 's', 't', 0.5, 'SEMANTIC', "
        "'SIMILAR_CONTENT', 'c.s.other')", (run_id,))


def test_table_vectors_come_from_one_model_only(activity_db):
    assert load_table_vectors(activity_db) == (None, {})                     # no index yet
    index_metadata(activity_db, MOCK_MODEL, mock_embed_batch)
    model, vectors = load_table_vectors(activity_db)
    assert model == MOCK_MODEL and len(vectors) == 16 and all(len(v) == 384 for v in vectors.values())
    activity_db.execute("UPDATE metadata_chunks SET embedding_model = 'other' WHERE full_name = "
                        "(SELECT min(full_name) FROM metadata_chunks WHERE object_type = 'TABLE')")
    assert load_table_vectors(activity_db) == (None, {})                     # mixed models: never compared


def test_evaluation_reports_the_semantic_stage_when_embeddings_exist(activity_db):
    index_metadata(activity_db, MOCK_MODEL, mock_embed_batch)
    _, report = run_evaluation(activity_db, holdout_days=30)
    assert {"SEMANTIC", "HYBRID_SEM"} <= set(report.metrics)
    assert report.semantic["embeddingModel"] == MOCK_MODEL and report.semantic["validationUsers"] > 0
    assert report.semantic["serve"] in ("HYBRID", "HYBRID_SEM")
    generated = generate_recommendations(activity_db, k=5)
    assert generated.strategy == "HYBRID"                                   # SERVED_STRATEGY (validation decision)
