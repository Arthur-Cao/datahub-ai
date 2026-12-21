"""Database settings and the migration runner."""

from __future__ import annotations

import shutil

import psycopg
import pytest

from datahub_ai.db import DbConfigError, DbSettings, MigrationError, discover, migrate
from datahub_ai.db.migrate import MIGRATIONS_DIR

EXPECTED_TABLES = {
    "schema_migrations", "metadata_sync_runs", "uc_schemas", "uc_tables", "uc_columns",
    "definition_import_runs", "table_definitions", "column_definitions",
}
EXPECTED_VIEWS = {"catalog_table_entries", "catalog_column_entries"}
ENV = {"POSTGRES_HOST": "localhost", "POSTGRES_PORT": "5432", "POSTGRES_DB": "datahub",
       "POSTGRES_USER": "datahub_app", "POSTGRES_PASSWORD": "s3cret-value"}


# ------------------------------------------------------------------ settings (unit)

def test_settings_from_env_and_password_never_shown(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    s = DbSettings.from_env()
    assert (s.host, s.port, s.dbname, s.user) == ("localhost", 5432, "datahub", "datahub_app")
    assert "s3cret" not in repr(s)
    assert "s3cret" not in s.describe()
    assert s.with_dbname("datahub_test").dbname == "datahub_test"


def test_settings_missing_values_are_reported(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("POSTGRES_PASSWORD")
    monkeypatch.setenv("POSTGRES_USER", "  ")
    with pytest.raises(DbConfigError, match="POSTGRES_USER, POSTGRES_PASSWORD"):
        DbSettings.from_env()


def test_settings_port_must_be_integer(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("POSTGRES_PORT", "abc")
    with pytest.raises(DbConfigError, match="POSTGRES_PORT"):
        DbSettings.from_env()


# ------------------------------------------------------------------ discovery (unit)

def test_discover_project_migrations_in_order():
    migrations = discover()
    assert [m.version for m in migrations] == list(range(1, len(migrations) + 1))
    assert all(len(m.checksum) == 64 for m in migrations)


def test_checksum_ignores_line_endings(tmp_path):
    (tmp_path / "001_a.sql").write_bytes(b"SELECT 1;\nSELECT 2;\n")
    lf = discover(tmp_path)[0].checksum
    (tmp_path / "001_a.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    assert discover(tmp_path)[0].checksum == lf


@pytest.mark.parametrize("names, message", [
    (["1_bad.sql"], "invalid migration file name"),
    (["001_Upper.sql"], "invalid migration file name"),
    (["001_a.sql", "001_b.sql"], "duplicate migration version 001"),
])
def test_discover_rejects_bad_files(tmp_path, names, message):
    for n in names:
        (tmp_path / n).write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError, match=message):
        discover(tmp_path)


# ------------------------------------------------------------------ applying (integration)

def _relations(conn: psycopg.Connection, kind: str) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind = %s", (kind,)).fetchall()}


@pytest.mark.integration
def test_migrate_from_scratch_then_noop(pg_conn):
    applied = migrate(pg_conn)
    assert [m.version for m in applied] == [m.version for m in discover()]
    assert EXPECTED_TABLES <= _relations(pg_conn, "r")
    assert EXPECTED_VIEWS <= _relations(pg_conn, "v")
    assert pg_conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone() is not None
    assert migrate(pg_conn) == []          # second run: nothing to do


@pytest.mark.integration
def test_pgvector_type_works(db):
    distance = db.execute("SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector").fetchone()[0]
    assert distance == pytest.approx(1.0)


@pytest.mark.integration
def test_modified_applied_migration_is_rejected(pg_conn, tmp_path):
    for f in MIGRATIONS_DIR.glob("*.sql"):
        shutil.copy(f, tmp_path / f.name)
    migrate(pg_conn, tmp_path)
    first = sorted(tmp_path.glob("*.sql"))[0]
    first.write_text(first.read_text(encoding="utf-8") + "\n-- edited\n", encoding="utf-8")
    with pytest.raises(MigrationError, match="modified after it was applied"):
        migrate(pg_conn, tmp_path)


@pytest.mark.integration
def test_missing_applied_migration_is_rejected(pg_conn, tmp_path):
    (tmp_path / "001_a.sql").write_text("CREATE TABLE a (id int);", encoding="utf-8")
    (tmp_path / "002_b.sql").write_text("CREATE TABLE b (id int);", encoding="utf-8")
    migrate(pg_conn, tmp_path)
    (tmp_path / "002_b.sql").unlink()
    with pytest.raises(MigrationError, match="002 is applied in the database but its file is missing"):
        migrate(pg_conn, tmp_path)


@pytest.mark.integration
def test_failing_migration_rolls_back_everything(pg_conn, tmp_path):
    (tmp_path / "001_ok.sql").write_text("CREATE TABLE good_table (id int);", encoding="utf-8")
    (tmp_path / "002_broken.sql").write_text("CREATE TABLE broken (id int); SELECT * FROM no_such_table;",
                                             encoding="utf-8")
    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate(pg_conn, tmp_path)
    # Transactional DDL: neither migration left anything behind, not even schema_migrations.
    assert _relations(pg_conn, "r") == set()
