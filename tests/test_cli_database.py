"""CLI commands that use PostgreSQL: db migrate, definitions import, sync, reconcile."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from datahub_ai.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]
DICTIONARY = REPO_ROOT / "sample_data" / "data_dictionary.xlsx"
CASES = REPO_ROOT / "sample_data" / "validation_cases"


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def test_db_env(pg_conn, pg_settings, monkeypatch):
    """Point the CLI at the (empty) test database instead of the application database."""
    monkeypatch.setenv("POSTGRES_DB", pg_settings.dbname)
    return pg_settings


@pytest.mark.integration
def test_end_to_end_governed_flow(capsys, test_db_env, baseline_snapshot):
    snap = ("--mock-snapshot", str(baseline_snapshot))

    code, out, _ = run(capsys, "db", "migrate")
    assert code == 0 and "Applied 15 migration(s)" in out and test_db_env.password not in out
    assert run(capsys, "db", "migrate")[1].strip().endswith("is up to date.")

    code, out, _ = run(capsys, *snap, "sync", "--mode", "full", "--json")
    report = json.loads(out)
    assert code == 0 and report["status"] == "SUCCEEDED" and report["counts"]["tables_inserted"] == 16

    code, out, _ = run(capsys, *snap, "reconcile", "--json")
    assert json.loads(out)["summary"]["TABLE"]["UNDOCUMENTED"] == 16

    code, out, _ = run(capsys, *snap, "definitions", "import", "--json", str(DICTIONARY))
    assert code == 0 and json.loads(out)["import"]["counts"] == {"INSERTED": 249}

    code, out, _ = run(capsys, *snap, "reconcile")
    assert code == 0
    table_line = next(line for line in out.splitlines() if line.startswith("TABLE"))
    assert table_line.split()[1:] == ["16", "0", "0", "0", "0", "0"]

    # New definitions (bootstrap import) differ from UC until they are published through the job queue.
    run(capsys, *snap, "definitions", "import", str(CASES / "valid_modified_comments.xlsx"))
    code, out, _ = run(capsys, *snap, "reconcile", "--json")
    assert {e["sync_status"] for e in json.loads(out)["entries"]} == {"DRIFTED"}
    code, out, _ = run(capsys, *snap, "publish-jobs", "enqueue-unsynced", "--json")
    assert code == 0 and len(json.loads(out)["enqueued"]) == 4
    code, out, _ = run(capsys, *snap, "reconcile", "--json")
    assert {e["sync_status"] for e in json.loads(out)["entries"]} == {"PENDING_PUBLISH"}

    # Publishing writes the [Simulated] UC, then an incremental sync sees exactly that table.
    code, out, _ = run(capsys, *snap, "publish-approved", "--json")
    report = json.loads(out)
    assert code == 0 and report["publish"]["counts"] == {"PUBLISHED": 4}
    assert report["sync"]["mode"] == "INCREMENTAL" and report["sync"]["counts"]["tables_updated"] == 1
    code, out, _ = run(capsys, *snap, "reconcile", "--json")
    assert json.loads(out)["entries"] == []
    code, out, _ = run(capsys, *snap, "publish-approved", "--json")      # nothing left: no sync either
    assert code == 0 and json.loads(out) == {"publish": {"ok": True, "counts": {}, "jobs": []}, "sync": None}


@pytest.mark.integration
def test_import_of_invalid_file_is_rejected(capsys, test_db_env, baseline_snapshot):
    run(capsys, "db", "migrate")
    code, out, _ = run(capsys, "--mock-snapshot", str(baseline_snapshot), "definitions", "import",
                       str(CASES / "invalid_empty_values.xlsx"))
    assert code == 1 and "REJECTED" in out


@pytest.mark.integration
def test_users_load_and_set_password(capsys, test_db_env, monkeypatch):
    run(capsys, "db", "migrate")
    monkeypatch.setenv("DEMO_USER_PASSWORD", "cli-test-password-42")
    users_csv = str(REPO_ROOT / "sample_data" / "users.csv")
    code, out, _ = run(capsys, "users", "load", users_csv, "--insecure-fast-hash")
    assert code == 0 and "{'created': 50, 'updated': 0, 'unchanged': 0}" in out
    assert "cli-test-password-42" not in out and "WARNING" in out
    code, out, _ = run(capsys, "users", "load", users_csv, "--insecure-fast-hash")
    assert "{'created': 0, 'updated': 0, 'unchanged': 50}" in out

    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("a-brand-new-password\n"))
    code, out, _ = run(capsys, "users", "set-password", "jill.rhodes", "--password-stdin")
    assert code == 0 and "sessions revoked" in out and "a-brand-new-password" not in out

    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("short\n"))
    code, _, err = run(capsys, "users", "set-password", "jill.rhodes", "--password-stdin")
    assert code == 2 and "at least 12" in err


@pytest.mark.integration
def test_users_load_requires_a_demo_password(capsys, test_db_env, monkeypatch):
    run(capsys, "db", "migrate")
    monkeypatch.setenv("DEMO_USER_PASSWORD", "")
    code, _, err = run(capsys, "users", "load", str(REPO_ROOT / "sample_data" / "users.csv"))
    assert code == 2 and "DEMO_USER_PASSWORD" in err


@pytest.mark.integration
def test_unknown_reconcile_status_is_a_config_error(capsys, test_db_env):
    code, _, err = run(capsys, "reconcile", "--show", "BOGUS")
    assert code == 2 and "unknown status BOGUS" in err


def test_unreachable_database_exits_2_without_leaking_the_password(capsys, monkeypatch):
    monkeypatch.setenv("POSTGRES_HOST", "127.0.0.1")
    monkeypatch.setenv("POSTGRES_PORT", "1")               # nothing listens on port 1
    monkeypatch.setenv("POSTGRES_DB", "datahub")
    monkeypatch.setenv("POSTGRES_USER", "datahub_app")
    monkeypatch.setenv("POSTGRES_PASSWORD", "very-secret-pw")
    code, out, err = run(capsys, "db", "migrate")
    assert code == 2 and "Cannot connect to PostgreSQL" in err
    assert "very-secret-pw" not in out + err


def test_missing_database_settings_exit_2(capsys, monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "")
    code, _, err = run(capsys, "db", "migrate")
    assert code == 2 and "POSTGRES_PASSWORD" in err


@pytest.mark.integration
def test_activity_load_sample_and_purge(capsys, test_db_env, baseline_snapshot, monkeypatch):
    run(capsys, "db", "migrate")
    run(capsys, "--mock-snapshot", str(baseline_snapshot), "sync", "--mode", "full")
    monkeypatch.setenv("DEMO_USER_PASSWORD", "cli-test-password-42")
    run(capsys, "users", "load", str(REPO_ROOT / "sample_data" / "users.csv"), "--insecure-fast-hash")
    activity_csv = str(REPO_ROOT / "sample_data" / "user_activity.csv")

    code, out, _ = run(capsys, "activity", "load-sample", activity_csv, "--json")
    first = json.loads(out)
    assert code == 0 and first["loaded"] > 9000 and first["shiftDays"] > 0
    code, out, _ = run(capsys, "activity", "load-sample", activity_csv)
    assert code == 0 and "0 event(s) loaded" in out and f"skipped {first['loaded']:>6}: already loaded" in out

    code, out, _ = run(capsys, "activity", "purge", "--older-than-days", "365", "--dry-run", "--json")
    assert code == 0 and json.loads(out)["events"] == 0 and json.loads(out)["dryRun"] is True
    code, out, _ = run(capsys, "activity", "purge", "--older-than-days", "30")
    assert code == 0 and "deleted" in out
    code, _, err = run(capsys, "activity", "purge", "--older-than-days", "0")
    assert code == 2 and "at least 1" in err


@pytest.mark.integration
def test_recommendations_generate_and_evaluate(capsys, test_db_env, baseline_snapshot, monkeypatch):
    run(capsys, "db", "migrate")
    run(capsys, "--mock-snapshot", str(baseline_snapshot), "sync", "--mode", "full")
    monkeypatch.setenv("DEMO_USER_PASSWORD", "cli-test-password-42")
    run(capsys, "users", "load", str(REPO_ROOT / "sample_data" / "users.csv"), "--insecure-fast-hash")
    code, _, err = run(capsys, "recommendations", "evaluate")
    assert code == 2 and "no behaviour events" in err
    run(capsys, "activity", "load-sample", str(REPO_ROOT / "sample_data" / "user_activity.csv"))

    code, out, _ = run(capsys, "recommendations", "generate", "--json")
    assert code == 0 and json.loads(out)["recommendations"] == 250
    code, out, _ = run(capsys, "recommendations", "evaluate")
    assert code == 0 and "HYBRID" in out and "precision@3" in out
    code, _, err = run(capsys, "recommendations", "generate", "--k", "50")
    assert code == 2 and "between 1 and 20" in err


@pytest.mark.integration
def test_rag_index(capsys, test_db_env, baseline_snapshot, monkeypatch, tmp_path):
    run(capsys, "db", "migrate")
    run(capsys, "--mock-snapshot", str(baseline_snapshot), "sync", "--mode", "full")
    code, out, _ = run(capsys, "rag", "index", "--json")
    assert code == 0 and json.loads(out)["inserted"] == 249
    code, out, _ = run(capsys, "rag", "index")
    assert code == 0 and "249 unchanged" in out and "[Simulated]" in out
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    code, _, err = run(capsys, "rag", "index")
    assert code == 2 and "not supported" in err
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    monkeypatch.setenv("EMBEDDING_MODEL_DIR", str(tmp_path / "no-model"))
    code, _, err = run(capsys, "rag", "index")
    assert code == 2 and "rag model download" in err
    code, _, err = run(capsys, "rag", "model", "verify")
    assert code == 1 and "model.onnx: missing" in err
