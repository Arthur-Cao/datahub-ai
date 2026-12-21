"""Governed definitions (master) and reconciliation against Unity Catalog (integration: needs PostgreSQL)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from datahub_ai.db import connect
from datahub_ai.definitions import import_definitions, record_rejected_import
from datahub_ai.ingestion import validate_dictionary
from datahub_ai.metadata import MockMetadataProvider
from datahub_ai.sync import Syncer, SyncMode, entries_with_status, status_summary

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
DICTIONARY = REPO_ROOT / "sample_data" / "data_dictionary.xlsx"
CASES = REPO_ROOT / "sample_data" / "validation_cases"
N_TABLES, N_COLUMNS = 16, 233
SALES_ORDER = "ecommerce_dev.sales.customer_order"


def _import(db, path: Path, provider) -> object:
    result = validate_dictionary(path, provider)
    assert result.is_valid, result.errors
    return import_definitions(db, result.changes, file_name=path.name)


def _sync(pg_settings, provider, mode=SyncMode.FULL):
    report = Syncer(provider, lambda: connect(pg_settings)).run(mode)
    assert report.ok, report.message
    return report


# ------------------------------------------------------------------ definitions import

def test_import_inserts_then_is_idempotent(db, baseline_provider):
    first = _import(db, DICTIONARY, baseline_provider)
    assert first.counts == {"INSERTED": N_TABLES + N_COLUMNS}
    assert db.execute("SELECT count(*) FROM table_definitions").fetchone()[0] == N_TABLES
    row = db.execute("SELECT data_domain, data_owner, sensitivity, source, version FROM table_definitions "
                     "WHERE full_name = %s", (SALES_ORDER,)).fetchone()
    assert row == ("Sales", "Sales Analytics Team", row[2], "BASELINE_IMPORT", 1)
    assert row[2] in ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED")

    second = _import(db, DICTIONARY, baseline_provider)
    assert second.counts == {"UNCHANGED": N_TABLES + N_COLUMNS}
    assert db.execute("SELECT max(version) FROM column_definitions").fetchone()[0] == 1
    runs = db.execute("SELECT status, counts FROM definition_import_runs ORDER BY run_id").fetchall()
    assert runs == [("SUCCEEDED", {"INSERTED": 249}), ("SUCCEEDED", {"UNCHANGED": 249})]


def test_partial_file_updates_only_listed_objects(db, baseline_provider):
    _import(db, DICTIONARY, baseline_provider)
    report = _import(db, CASES / "valid_modified_comments.xlsx", baseline_provider)
    assert report.counts == {"UPDATED": 4}
    assert {i.version for i in report.items} == {2}
    assert db.execute("SELECT count(*) FROM column_definitions WHERE version = 1").fetchone()[0] == N_COLUMNS - 3


def test_special_characters_are_stored_verbatim(db, baseline_provider):
    _import(db, DICTIONARY, baseline_provider)
    path = CASES / "valid_special_characters.xlsx"
    expected = {c.full_name: c.new_comment for c in validate_dictionary(path, baseline_provider).changes}
    _import(db, path, baseline_provider)
    for full_name, text in expected.items():
        stored = db.execute("SELECT business_definition FROM column_definitions WHERE full_name = %s",
                            (full_name,)).fetchone()[0]
        assert stored == text


def test_failed_import_writes_nothing(db, baseline_provider):
    result = validate_dictionary(DICTIONARY, baseline_provider)
    broken = result.changes[:5] + [replace(result.changes[5], business_name=None)]
    with pytest.raises(ValueError, match="business attributes are missing"):
        import_definitions(db, broken, file_name="broken.xlsx")
    assert db.execute("SELECT count(*) FROM table_definitions").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM definition_import_runs").fetchone()[0] == 0


def test_rejected_import_is_logged(db):
    run_id = record_rejected_import(db, file_name="invalid.xlsx", error_count=7)
    assert db.execute("SELECT status, error_count FROM definition_import_runs WHERE run_id = %s",
                      (run_id,)).fetchone() == ("REJECTED", 7)


# ------------------------------------------------------------------ reconciliation

def test_all_in_sync_after_baseline(db, pg_settings, baseline_provider):
    _sync(pg_settings, baseline_provider)
    _import(db, DICTIONARY, baseline_provider)
    summary = status_summary(db)
    assert summary["TABLE"]["IN_SYNC"] == N_TABLES
    assert summary["COLUMN"]["IN_SYNC"] == N_COLUMNS
    assert entries_with_status(db, ("DRIFTED", "NOT_PUBLISHED", "UNDOCUMENTED", "ORPHANED")) == []


def test_undocumented_before_any_definition(db, pg_settings, baseline_provider):
    _sync(pg_settings, baseline_provider)
    summary = status_summary(db)
    assert summary["TABLE"]["UNDOCUMENTED"] == N_TABLES and summary["COLUMN"]["UNDOCUMENTED"] == N_COLUMNS


def test_not_published_on_a_workspace_without_comments(db, pg_settings, empty_provider):
    _sync(pg_settings, empty_provider)
    _import(db, DICTIONARY, empty_provider)
    summary = status_summary(db)
    assert summary["TABLE"]["NOT_PUBLISHED"] == N_TABLES and summary["COLUMN"]["NOT_PUBLISHED"] == N_COLUMNS


def test_direct_uc_edit_is_drifted_and_sync_never_touches_definitions(db, pg_settings, baseline_provider):
    _sync(pg_settings, baseline_provider)
    _import(db, DICTIONARY, baseline_provider)
    approved = db.execute("SELECT business_definition, version, updated_at FROM table_definitions "
                          "WHERE full_name = %s", (SALES_ORDER,)).fetchone()

    baseline_provider.set_table_comment("ecommerce_dev", "sales", "customer_order", "Edited directly in Databricks.")
    _sync(pg_settings, baseline_provider, SyncMode.INCREMENTAL)

    drifted = entries_with_status(db, ("DRIFTED",))
    assert [(e["object_type"], e["full_name"], e["uc_comment"]) for e in drifted] == [
        ("TABLE", SALES_ORDER, "Edited directly in Databricks.")]
    # UC is the publish target, not the source: the governed definition is unchanged.
    assert db.execute("SELECT business_definition, version, updated_at FROM table_definitions "
                      "WHERE full_name = %s", (SALES_ORDER,)).fetchone() == approved


def test_definition_newer_than_uc_shows_until_published_then_in_sync(db, pg_settings, baseline_provider):
    _sync(pg_settings, baseline_provider)
    _import(db, DICTIONARY, baseline_provider)
    _import(db, CASES / "valid_modified_comments.xlsx", baseline_provider)
    assert status_summary(db)["TABLE"]["DRIFTED"] == 1          # Phase 3 cannot tell the direction (see view)

    from datahub_ai.publishing import Publisher
    changes = validate_dictionary(CASES / "valid_modified_comments.xlsx", baseline_provider).changes
    assert Publisher(baseline_provider).publish(changes, dry_run=False).ok
    _sync(pg_settings, baseline_provider, SyncMode.INCREMENTAL)
    summary = status_summary(db)
    assert summary["TABLE"]["IN_SYNC"] == N_TABLES and summary["COLUMN"]["IN_SYNC"] == N_COLUMNS


def test_orphaned_when_the_uc_object_disappears(db, pg_settings, baseline_snapshot):
    import json
    provider = MockMetadataProvider(baseline_snapshot)
    _sync(pg_settings, provider)
    _import(db, DICTIONARY, provider)

    data = json.loads(baseline_snapshot.read_text(encoding="utf-8"))
    del data["catalogs"]["ecommerce_dev"]["schemas"]["sales"]["tables"]["customer_order"]
    baseline_snapshot.write_text(json.dumps(data), encoding="utf-8")
    _sync(pg_settings, provider)

    orphaned = entries_with_status(db, ("ORPHANED",))
    assert SALES_ORDER in {e["full_name"] for e in orphaned}
    assert all(e["full_name"].startswith(SALES_ORDER) for e in orphaned)
    assert status_summary(db)["TABLE"]["ORPHANED"] == 1
    # The definition itself is kept.
    assert db.execute("SELECT count(*) FROM table_definitions WHERE full_name = %s",
                      (SALES_ORDER,)).fetchone()[0] == 1


def test_unknown_status_is_rejected(db):
    with pytest.raises(ValueError, match="unknown status"):
        entries_with_status(db, ("BOGUS",))
