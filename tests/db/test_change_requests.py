"""Change-request tables (migration 010): database-level guarantees and the sample-request loader."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import psycopg
import pytest

from datahub_ai.auth import INSECURE_FAST_COST, load_users, read_users_csv
from datahub_ai.definitions import import_definitions
from datahub_ai.ingestion import validate_dictionary
from datahub_ai.sync import Syncer, SyncMode
from datahub_ai.db import connect
from datahub_ai.workflow import load_sample_requests

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = REPO_ROOT / "sample_data"


@pytest.fixture
def governed_db(db, pg_settings, baseline_provider):
    """Synced structure, baseline definitions and the 50 synthetic users."""
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    result = validate_dictionary(SAMPLE / "data_dictionary.xlsx", baseline_provider)
    import_definitions(db, result.changes, file_name="data_dictionary.xlsx")
    load_users(db, read_users_csv(SAMPLE / "users.csv"), initial_password="pytest-password-12",
               cost=INSECURE_FAST_COST)
    return db


def _open_rows() -> list[dict]:
    with (SAMPLE / "approval_requests.csv").open(encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f) if r["request_status"] in ("DRAFT", "PENDING_APPROVAL")]


def test_loads_open_sample_requests_once(governed_db):
    report = load_sample_requests(governed_db, SAMPLE / "approval_requests.csv")
    assert len(report.loaded) + len(report.skipped) == len(_open_rows()) == 32
    assert len(report.loaded) > 0
    for request, reason in report.skipped:      # every skip is explained by one of the documented rules
        assert reason in ("a Business User cannot propose changes to a RESTRICTED column",
                          "the proposal does not change the definition",
                          "another request for this object is already pending"), (request, reason)

    statuses = dict(governed_db.execute("SELECT status, count(*) FROM change_requests GROUP BY 1").fetchall())
    assert set(statuses) <= {"DRAFT", "PENDING_APPROVAL"}
    # Each loaded request is based on the current definition and changes only the business definition.
    rows = governed_db.execute("SELECT base_version, current_values, proposed_values FROM change_requests").fetchall()
    for base_version, current, proposed in rows:
        assert base_version == 1
        assert {k for k in proposed if proposed[k] != current[k]} == {"businessDefinition"}
    history = governed_db.execute("SELECT count(*) FROM approval_history").fetchone()[0]
    assert history == statuses.get("DRAFT", 0) + 2 * statuses.get("PENDING_APPROVAL", 0)

    again = load_sample_requests(governed_db, SAMPLE / "approval_requests.csv")
    assert again.loaded == [] and all(reason == "already loaded" or reason in dict(report.skipped).values()
                                      for _, reason in again.skipped)


def _insert(db, full_name: str, requester: str, status: str = "DRAFT", **cols):
    values = json.dumps({"businessName": "x", "businessDefinition": "y", "sensitivity": "INTERNAL"})
    names = ["object_type", "full_name", "base_version", "current_values", "proposed_values", "status",
             "requester_id", *cols]
    params = ["COLUMN", full_name, 1, values, values, status, requester, *cols.values()]
    db.execute(f"INSERT INTO change_requests ({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))})", params)


def test_only_one_pending_request_per_object(governed_db):
    name = "ecommerce_dev.finance.financial_summary.fiscal_year"
    _insert(governed_db, name, "U003", "PENDING_APPROVAL", submitted_at="2026-12-01T00:00:00Z")
    _insert(governed_db, name, "U005")                                  # a second draft is fine
    with pytest.raises(psycopg.errors.UniqueViolation, match="change_requests_one_pending_uidx"):
        _insert(governed_db, name, "U004", "PENDING_APPROVAL", submitted_at="2026-12-01T00:00:00Z")


def test_database_enforces_separation_of_duties_and_state_rules(governed_db):
    name = "ecommerce_dev.finance.financial_summary.fiscal_month"
    with pytest.raises(psycopg.errors.CheckViolation, match="change_requests_no_self_review"):
        _insert(governed_db, name, "U010", "APPROVED", reviewer_id="U010", reviewed_at="2026-12-02T00:00:00Z",
                submitted_at="2026-12-01T00:00:00Z")
    with pytest.raises(psycopg.errors.CheckViolation, match="change_requests_reviewed"):
        _insert(governed_db, name, "U003", "APPROVED", submitted_at="2026-12-01T00:00:00Z")
    with pytest.raises(psycopg.errors.CheckViolation, match="change_requests_submitted"):
        _insert(governed_db, name, "U003", "PENDING_APPROVAL")


def test_approval_history_is_append_only(governed_db):
    load_sample_requests(governed_db, SAMPLE / "approval_requests.csv")
    for statement in ("UPDATE approval_history SET comment = 'x'", "DELETE FROM approval_history",
                      "TRUNCATE approval_history CASCADE"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="append-only"):
            governed_db.execute(statement)
