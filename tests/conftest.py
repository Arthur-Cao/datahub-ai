"""Shared fixtures: fresh [Simulated] Unity Catalog snapshots, and an isolated PostgreSQL test database.

Database tests use POSTGRES_TEST_DB (default `datahub_test`), never the application database, and
reset its `public` schema before every test. They are skipped when PostgreSQL is not reachable.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import sql

from datahub_ai.db import DbConfigError, DbSettings, connect, migrate
from datahub_ai.metadata import MockMetadataProvider
from datahub_ai.metadata.mock_provider import write_snapshot
from scripts.metadata.init_mock_uc import tables_from_spec

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def pg_settings() -> DbSettings:
    """Settings for the dedicated test database (created on first use)."""
    load_dotenv(REPO_ROOT / ".env", override=False)
    try:
        app = DbSettings.from_env()
    except DbConfigError as e:
        pytest.skip(f"PostgreSQL not configured: {e}")
    test_db = os.environ.get("POSTGRES_TEST_DB", "datahub_test").strip()
    if not test_db or test_db == app.dbname:
        pytest.fail("POSTGRES_TEST_DB must be set and differ from POSTGRES_DB (tests wipe it)")
    try:
        with connect(app) as conn:
            exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (test_db,)).fetchone()
            if not exists:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(test_db)))
    except psycopg.OperationalError as e:
        pytest.skip(f"PostgreSQL not reachable (start Docker Desktop, then docker compose up -d): {e}")
    return app.with_dbname(test_db)


@pytest.fixture
def pg_conn(pg_settings):
    """An autocommit connection to an EMPTY test database."""
    with connect(pg_settings) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        yield conn


@pytest.fixture
def db(pg_conn):
    """An autocommit connection to a freshly migrated test database."""
    migrate(pg_conn)
    return pg_conn


@pytest.fixture
def baseline_snapshot(tmp_path) -> Path:
    """Mock UC whose comments equal the spec definitions (the validation-case baseline)."""
    path = tmp_path / "uc_baseline.json"
    write_snapshot(path, tables_from_spec(with_comments=True))
    return path


@pytest.fixture
def empty_snapshot(tmp_path) -> Path:
    """Mock UC without comments, like a freshly created workspace."""
    path = tmp_path / "uc_empty.json"
    write_snapshot(path, tables_from_spec(with_comments=False))
    return path


@pytest.fixture
def baseline_provider(baseline_snapshot) -> MockMetadataProvider:
    return MockMetadataProvider(baseline_snapshot)


@pytest.fixture
def empty_provider(empty_snapshot) -> MockMetadataProvider:
    return MockMetadataProvider(empty_snapshot)
