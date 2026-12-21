"""Minimal, transparent schema migrations (ADR-019).

Migrations are plain SQL files `db/migrations/NNN_name.sql`, applied in version order and recorded
in `schema_migrations` with a SHA-256 checksum. Rules:

* all pending migrations run in ONE transaction -- PostgreSQL DDL is transactional, so a failing
  migration leaves the database exactly as it was;
* an advisory lock stops two migrators running at the same time;
* an applied migration must never change: a checksum mismatch, or an applied version whose file is
  gone, is an error (add a new migration instead).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "db" / "migrations"
MIGRATION_LOCK_KEY = 4_206_000          # app-wide constant for pg_advisory_xact_lock
_FILE_NAME = re.compile(r"^(\d{3})_([a-z0-9_]+)\.sql$")


class MigrationError(Exception):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str
    checksum: str


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    migrations: dict[int, Migration] = {}
    for path in sorted(directory.glob("*.sql")):
        m = _FILE_NAME.match(path.name)
        if not m:
            raise MigrationError(f"invalid migration file name {path.name!r} (expected NNN_name.sql)")
        version = int(m.group(1))
        if version in migrations:
            raise MigrationError(f"duplicate migration version {version:03d}")
        # Normalise line endings so a Windows checkout does not change the checksum.
        sql = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
        migrations[version] = Migration(version, m.group(2), sql, hashlib.sha256(sql.encode("utf-8")).hexdigest())
    return [migrations[v] for v in sorted(migrations)]


def migrate(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Apply pending migrations; returns those applied (empty when already up to date)."""
    available = discover(directory)
    by_version = {m.version: m for m in available}
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK_KEY,))
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version    INTEGER PRIMARY KEY,
                name       TEXT        NOT NULL,
                checksum   CHAR(64)    NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )""")
        applied = {v: c for v, c in conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()}
        for version, checksum in sorted(applied.items()):
            m = by_version.get(version)
            if m is None:
                raise MigrationError(f"migration {version:03d} is applied in the database but its file is missing")
            if m.checksum != checksum:
                raise MigrationError(f"migration {version:03d}_{m.name} was modified after it was applied; "
                                     "add a new migration instead of editing an applied one")
        pending = [m for m in available if m.version not in applied]
        for m in pending:
            conn.execute(m.sql)
            conn.execute("INSERT INTO schema_migrations (version, name, checksum) VALUES (%s, %s, %s)",
                         (m.version, m.name, m.checksum))
    return pending
