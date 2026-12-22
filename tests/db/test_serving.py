"""Serving layer: the catalog_search view is refreshed by the writers, and the API role is read-only."""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest

from datahub_ai.db import READONLY_GROUP, WORKFLOW_GROUP, DbSettings, connect, ensure_api_role
from datahub_ai.definitions import import_definitions
from datahub_ai.ingestion import validate_dictionary
from datahub_ai.sync import Syncer, SyncMode

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
DICTIONARY = REPO_ROOT / "sample_data" / "data_dictionary.xlsx"
API_USER = "datahub_api_pytest"           # a role used only by these tests
API_PASSWORD = "pytest-only-password-0123456789"


def _search_counts(db) -> dict[tuple[str, str], int]:
    return {(t, s): n for t, s, n in db.execute(
        "SELECT object_type, sync_status, count(*) FROM catalog_search GROUP BY 1, 2").fetchall()}


def test_search_view_follows_sync_and_import(db, pg_settings, baseline_provider):
    assert _search_counts(db) == {}
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    assert _search_counts(db) == {("TABLE", "UNDOCUMENTED"): 16, ("COLUMN", "UNDOCUMENTED"): 233}

    result = validate_dictionary(DICTIONARY, baseline_provider)
    import_definitions(db, result.changes, file_name=DICTIONARY.name)
    assert _search_counts(db) == {("TABLE", "IN_SYNC"): 16, ("COLUMN", "IN_SYNC"): 233}
    row = db.execute("SELECT data_domain, data_owner FROM catalog_search WHERE full_name = %s",
                     ("ecommerce_dev.sales.customer_order.order_amount",)).fetchone()
    assert row == ("Sales", "Sales Analytics Team")      # columns inherit domain/owner from their table


def test_failed_sync_does_not_refresh_the_view(db, pg_settings, baseline_provider):
    Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL)
    before = _search_counts(db)
    with connect(pg_settings) as other, other.transaction():
        other.execute("SELECT pg_advisory_xact_lock(4206001)")     # force the next run to abort
        assert Syncer(baseline_provider, lambda: connect(pg_settings)).run(SyncMode.FULL).status == "ABORTED"
    assert _search_counts(db) == before


@pytest.fixture
def api_role(db, pg_settings):
    ensure_api_role(db, user=API_USER, password=API_PASSWORD, dbname=pg_settings.dbname, owner=pg_settings.user)
    return DbSettings(pg_settings.host, pg_settings.port, pg_settings.dbname, API_USER, API_PASSWORD)


def test_api_role_is_idempotent_and_not_privileged(db, pg_settings, api_role):
    assert ensure_api_role(db, user=API_USER, password=API_PASSWORD, dbname=pg_settings.dbname,
                           owner=pg_settings.user) is False      # second call updates, does not fail
    flags = db.execute("SELECT rolsuper, rolcreatedb, rolcreaterole, rolcanlogin FROM pg_roles WHERE rolname = %s",
                       (API_USER,)).fetchone()
    assert flags == (False, False, False, True)
    for group in (READONLY_GROUP, WORKFLOW_GROUP):
        assert db.execute("SELECT pg_has_role(%s, %s, 'MEMBER')", (API_USER, group)).fetchone()[0]


def test_api_role_can_read_serving_objects_only(api_role):
    with connect(api_role) as conn:
        for view in ("catalog_search", "catalog_table_entries", "catalog_column_entries", "metadata_sync_runs"):
            conn.execute(f"SELECT count(*) FROM {view}").fetchone()
        for statement in ("SELECT * FROM uc_columns", "SELECT * FROM uc_tables",
                          "DELETE FROM metadata_sync_runs", "CREATE TABLE hack (id int)",
                          "SELECT email FROM users", "UPDATE users SET role = 'ADMINISTRATOR'",
                          "DELETE FROM user_sessions", "DELETE FROM change_requests",
                          "UPDATE change_requests SET requester_id = 'x'"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


@pytest.mark.parametrize("user, password, message", [
    ("Bad-Name", API_PASSWORD, "invalid role name"),
    ("datahub_readonly", API_PASSWORD, "must differ"),
    ("datahub_workflow", API_PASSWORD, "must differ"),
    (API_USER, "short", "at least 16"),
])
def test_api_role_input_is_validated(db, pg_settings, user, password, message):
    with pytest.raises(ValueError, match=message):
        ensure_api_role(db, user=user, password=password, dbname=pg_settings.dbname, owner=pg_settings.user)


def test_api_role_cannot_be_the_owner(db, pg_settings):
    with pytest.raises(ValueError, match="must differ"):
        ensure_api_role(db, user=pg_settings.user, password=API_PASSWORD, dbname=pg_settings.dbname,
                        owner=pg_settings.user)
