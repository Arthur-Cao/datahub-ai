"""Full and incremental sync, soft delete, mass-deletion guard, run log (integration: needs PostgreSQL)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from datahub_ai.db import connect
from datahub_ai.metadata import MetadataProvider, TableMetadata
from datahub_ai.sync import Syncer, SyncMode
from scripts.metadata.init_mock_uc import tables_from_spec

pytestmark = pytest.mark.integration

SPEC_TABLES = tables_from_spec(with_comments=True)
N_TABLES = len(SPEC_TABLES)                              # 16
N_COLUMNS = sum(len(t.columns) for t in SPEC_TABLES)      # 233
N_SCHEMAS = len({t.schema for t in SPEC_TABLES})          # 6


class FakeProvider:
    """In-memory read-only provider whose tables a test can change between runs."""

    def __init__(self, tables: list[TableMetadata]) -> None:
        self.tables = {t.full_name: t for t in tables}
        self.fail_with: Exception | None = None

    def list_catalogs(self):
        return sorted({t.catalog for t in self.tables.values()})

    def list_schemas(self, catalog):
        return sorted({t.schema for t in self.tables.values() if t.catalog == catalog})

    def list_tables(self, catalog, schema):
        if self.fail_with:
            raise self.fail_with
        return sorted((t for t in self.tables.values() if (t.catalog, t.schema) == (catalog, schema)),
                      key=lambda t: t.name)

    def get_table(self, catalog, schema, table):
        return self.tables.get(f"{catalog}.{schema}.{table}")

    def set_table_comment(self, *a):
        raise NotImplementedError

    def set_column_comment(self, *a):
        raise NotImplementedError

    # helpers for tests
    def alter(self, full_name: str, **changes) -> TableMetadata:
        t = self.tables[full_name]
        self.tables[full_name] = replace(t, last_altered=t.last_altered + timedelta(hours=1), **changes)
        return self.tables[full_name]


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider(SPEC_TABLES)


@pytest.fixture
def syncer(db, pg_settings, provider) -> Syncer:
    return Syncer(provider, lambda: connect(pg_settings), provider_name="fake")


def _scalar(db, query, *params):
    return db.execute(query, params).fetchone()[0]


def test_fake_provider_satisfies_the_interface(provider):
    assert isinstance(provider, MetadataProvider)


def test_full_sync_loads_everything_then_is_idempotent(db, syncer):
    first = syncer.run(SyncMode.FULL)
    assert first.status == "SUCCEEDED"
    assert first.counts == {"columns_inserted": N_COLUMNS, "schemas_inserted": N_SCHEMAS,
                            "tables_inserted": N_TABLES}
    assert _scalar(db, "SELECT count(*) FROM uc_columns") == N_COLUMNS
    assert first.watermark_after == max(t.last_altered for t in SPEC_TABLES)

    second = syncer.run(SyncMode.FULL)
    assert second.counts == {"tables_unchanged": N_TABLES}
    # Nothing was re-written: every row still points at run 1.
    assert _scalar(db, "SELECT count(*) FROM uc_columns WHERE last_changed_run_id <> %s", first.run_id) == 0


def test_comments_and_types_are_stored_literally(db, syncer, provider):
    tricky = "It's a \\ backslash; DROP TABLE x; -- 中文"
    t = provider.alter(SPEC_TABLES[0].full_name, comment=tricky)
    syncer.run(SyncMode.FULL)
    assert _scalar(db, "SELECT uc_comment FROM uc_tables WHERE full_name = %s", t.full_name) == tricky
    c = t.columns[0]
    row = db.execute("SELECT data_type, is_nullable, ordinal_position FROM uc_columns WHERE full_name = %s",
                     (f"{t.full_name}.{c.name}",)).fetchone()
    assert row == (c.data_type, c.nullable, c.position)


def test_incremental_only_compares_tables_altered_after_the_watermark(db, pg_settings, provider):
    syncer = Syncer(provider, lambda: connect(pg_settings), provider_name="fake", overlap=timedelta(0))
    full = syncer.run(SyncMode.FULL)

    nothing = syncer.run(SyncMode.INCREMENTAL)
    assert nothing.counts == {"tables_skipped": N_TABLES}
    assert nothing.watermark_before == nothing.watermark_after == full.watermark_after

    t = provider.alter(SPEC_TABLES[3].full_name, comment="Changed in UC.")
    inc = syncer.run(SyncMode.INCREMENTAL)
    assert inc.counts == {"tables_skipped": N_TABLES - 1, "tables_updated": 1}
    assert inc.watermark_after == t.last_altered > inc.watermark_before
    assert _scalar(db, "SELECT last_changed_run_id FROM uc_tables WHERE full_name = %s", t.full_name) == inc.run_id


def test_overlap_rechecks_recent_tables_without_rewriting_them(syncer):
    syncer.run(SyncMode.FULL)
    report = syncer.run(SyncMode.INCREMENTAL)          # default 5-minute overlap covers the watermark itself
    assert report.counts == {"tables_unchanged": N_TABLES}


def test_incremental_without_previous_run_compares_everything(syncer):
    report = syncer.run(SyncMode.INCREMENTAL)
    assert report.status == "SUCCEEDED"
    assert report.counts["tables_inserted"] == N_TABLES
    assert "no previous successful run" in report.message


def test_column_change_marks_the_table_updated(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    t = provider.tables[SPEC_TABLES[0].full_name]
    cols = (replace(t.columns[0], comment="New column comment"),) + t.columns[1:]
    provider.alter(t.full_name, columns=cols)
    report = syncer.run(SyncMode.INCREMENTAL)
    assert report.counts["tables_updated"] == 1
    assert report.counts["columns_updated"] == 1


def test_dropped_and_added_columns(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    t = provider.tables[SPEC_TABLES[0].full_name]
    new_col = replace(t.columns[0], name="brand_new_col", position=len(t.columns))
    provider.alter(t.full_name, columns=t.columns[:-1] + (new_col,))
    report = syncer.run(SyncMode.INCREMENTAL)
    assert report.counts["columns_deleted"] == 1 and report.counts["columns_inserted"] == 1
    dropped = f"{t.full_name}.{t.columns[-1].name}"
    assert _scalar(db, "SELECT is_deleted FROM uc_columns WHERE full_name = %s", dropped) is True


def test_missing_table_is_soft_deleted_and_restored(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    gone = provider.tables.pop(SPEC_TABLES[0].full_name)
    report = syncer.run(SyncMode.INCREMENTAL)
    assert report.status == "SUCCEEDED"
    assert report.counts["tables_deleted"] == 1
    assert report.counts["columns_deleted"] == len(gone.columns)
    row = db.execute("SELECT is_deleted, deleted_at IS NOT NULL FROM uc_tables WHERE full_name = %s",
                     (gone.full_name,)).fetchone()
    assert row == (True, True)

    provider.tables[gone.full_name] = gone
    back = syncer.run(SyncMode.INCREMENTAL)
    assert back.counts["tables_restored"] == 1
    assert back.counts["columns_restored"] == len(gone.columns)
    assert _scalar(db, "SELECT count(*) FROM uc_columns WHERE is_deleted") == 0


def test_missing_schema_is_soft_deleted(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    schema = "logistics"
    removed = [fn for fn, t in provider.tables.items() if t.schema == schema]
    assert 0 < len(removed) / N_TABLES <= 0.2
    for fn in removed:
        del provider.tables[fn]
    report = syncer.run(SyncMode.FULL)
    assert report.counts["schemas_deleted"] == 1
    assert _scalar(db, "SELECT is_deleted FROM uc_schemas WHERE schema_name = %s", schema) is True


def test_mass_deletion_guard_aborts_and_writes_nothing(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    for fn in list(provider.tables)[:4]:               # 4 of 16 = 25 % > 20 %
        del provider.tables[fn]
    report = syncer.run(SyncMode.FULL)
    assert report.status == "ABORTED"
    assert "mass-deletion guard" in report.message and "4 of 16" in report.message
    assert report.counts == {}
    assert _scalar(db, "SELECT count(*) FROM uc_tables WHERE is_deleted") == 0
    assert _scalar(db, "SELECT status FROM metadata_sync_runs WHERE run_id = %s", report.run_id) == "ABORTED"

    allowed = syncer.run(SyncMode.FULL, allow_mass_delete=True)
    assert allowed.status == "SUCCEEDED" and allowed.counts["tables_deleted"] == 4


def test_empty_provider_is_aborted(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    provider.tables.clear()
    report = syncer.run(SyncMode.FULL, allow_mass_delete=True)   # even when mass deletes are allowed
    assert report.status == "ABORTED" and "no tables" in report.message
    assert _scalar(db, "SELECT count(*) FROM uc_tables WHERE is_deleted") == 0


def test_provider_failure_is_logged_and_changes_nothing(db, syncer, provider):
    first = syncer.run(SyncMode.FULL)
    provider.fail_with = TimeoutError("warehouse did not respond")
    report = syncer.run(SyncMode.FULL)
    assert report.status == "FAILED" and "TimeoutError" in report.message
    row = db.execute("SELECT status, finished_at IS NOT NULL, message FROM metadata_sync_runs WHERE run_id = %s",
                     (report.run_id,)).fetchone()
    assert row[:2] == ("FAILED", True) and "warehouse did not respond" in row[2]
    # The failed run does not move the watermark used by the next incremental run.
    provider.fail_with = None
    assert syncer.run(SyncMode.INCREMENTAL).watermark_before == first.watermark_after


def test_failure_during_write_rolls_back_the_whole_run(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    names = sorted(provider.tables)                     # the syncer processes tables in name order
    provider.alter(names[0], comment="first change")    # written first ...
    bad = provider.tables[names[-1]]                    # ... then this one violates NOT NULL
    provider.alter(bad.full_name, columns=(replace(bad.columns[0], data_type=None),) + bad.columns[1:])
    report = syncer.run(SyncMode.FULL)
    assert report.status == "FAILED" and "NotNullViolation" in report.message
    # The valid change to the first table was rolled back with the rest of the transaction.
    original = next(t for t in SPEC_TABLES if t.full_name == names[0])
    assert _scalar(db, "SELECT uc_comment FROM uc_tables WHERE full_name = %s", names[0]) == original.comment


def test_concurrent_sync_is_aborted(db, pg_settings, syncer):
    with connect(pg_settings) as other, other.transaction():
        other.execute("SELECT pg_advisory_xact_lock(4206001)")
        report = syncer.run(SyncMode.FULL)
    assert report.status == "ABORTED" and "another sync run" in report.message
    assert _scalar(db, "SELECT count(*) FROM uc_tables") == 0


def test_every_run_is_logged(db, syncer, provider):
    syncer.run(SyncMode.FULL)
    syncer.run(SyncMode.INCREMENTAL)
    provider.tables.clear()
    syncer.run(SyncMode.FULL)
    rows = db.execute("SELECT mode, status, provider FROM metadata_sync_runs ORDER BY run_id").fetchall()
    assert rows == [("FULL", "SUCCEEDED", "fake"), ("INCREMENTAL", "SUCCEEDED", "fake"),
                    ("FULL", "ABORTED", "fake")]
    assert _scalar(db, "SELECT count(*) FROM metadata_sync_runs WHERE finished_at IS NULL") == 0
