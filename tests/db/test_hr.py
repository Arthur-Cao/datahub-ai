"""HR hierarchy and the head-of-department stage in PostgreSQL (migration 016, ADR-040)."""

from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest

from datahub_ai.auth import INSECURE_FAST_COST, load_users, read_users_csv
from datahub_ai.hr import load_hr, read_hr_csv

pytestmark = pytest.mark.integration

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data"


@pytest.fixture
def hr_db(db):
    load_users(db, read_users_csv(SAMPLE / "users.csv"), initial_password="pytest-password-12", cost=INSECURE_FAST_COST)
    return db


def test_loads_and_replaces_the_hierarchy_in_one_audited_transaction(hr_db):
    rows = read_hr_csv(SAMPLE / "hr_employees.csv")
    report = load_hr(hr_db, rows)
    assert report.to_dict() == {"employees": 51, "department_heads": 11, "without_account": 1}
    again = load_hr(hr_db, rows)                                     # a new snapshot replaces the old one
    assert again == report
    assert hr_db.execute("SELECT count(*) FROM hr_employees").fetchone()[0] == 51
    audits = hr_db.execute("SELECT count(*) FROM audit_logs WHERE action = 'HR_HIERARCHY_LOADED'").fetchone()[0]
    assert audits == 2


def test_refuses_an_unknown_user_and_keeps_the_previous_hierarchy(hr_db):
    load_hr(hr_db, read_hr_csv(SAMPLE / "hr_employees.csv"))
    bad = [{"employee_id": "E000", "user_id": "U999", "full_name": "X", "email": "x@example.com", "department": "D",
            "job_title": "T", "reports_to": None, "is_department_head": True}]
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        load_hr(hr_db, bad)
    assert hr_db.execute("SELECT count(*) FROM hr_employees").fetchone()[0] == 51


def _insert(db, status: str, **cols):
    values = json.dumps({"businessName": "x", "businessDefinition": "y", "sensitivity": "INTERNAL"})
    names = ["object_type", "full_name", "base_version", "current_values", "proposed_values", "status", "requester_id",
             "submitted_at", *cols]
    params = ["COLUMN", "c.s.t.col", 1, values, values, status, "U003", "2026-12-01T00:00:00Z", *cols.values()]
    db.execute(f"INSERT INTO change_requests ({', '.join(names)}) VALUES ({', '.join(['%s'] * len(names))})", params)


def test_database_enforces_the_hod_stage(hr_db):
    with pytest.raises(psycopg.errors.CheckViolation, match="change_requests_hod_stage"):
        _insert(hr_db, "PENDING_HOD_APPROVAL")                                     # no HOD assigned
    with pytest.raises(psycopg.errors.CheckViolation, match="change_requests_hod_not_requester"):
        _insert(hr_db, "PENDING_HOD_APPROVAL", hod_user_id="U003")
    with pytest.raises(psycopg.errors.CheckViolation, match="change_requests_hod_stage"):
        _insert(hr_db, "PENDING_APPROVAL", hod_user_id="U049")                     # skipped the HOD's approval
    with pytest.raises(psycopg.errors.CheckViolation, match="change_requests_two_approvers"):
        _insert(hr_db, "APPROVED", hod_user_id="U034", hod_approved_at="2026-12-02T00:00:00Z",
                reviewer_id="U034", reviewed_at="2026-12-03T00:00:00Z")


def test_one_pending_request_per_object_across_both_stages(hr_db):
    _insert(hr_db, "PENDING_HOD_APPROVAL", hod_user_id="U049")
    with pytest.raises(psycopg.errors.UniqueViolation, match="change_requests_one_pending_uidx"):
        _insert(hr_db, "PENDING_APPROVAL")
