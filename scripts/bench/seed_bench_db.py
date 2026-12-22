"""Seed the benchmark database with ~50,000 synthetic catalog objects (ADR-025).

The demo catalog has only 249 objects, too few for a meaningful latency measurement or index comparison.
This script builds a separate database (POSTGRES_BENCH_DB, default `datahub_bench`) with the real schema
(migrations) and deterministic synthetic content:

    40 schemas x 50 tables = 2,000 tables, x 24 columns = 48,000 columns  ->  50,000 searchable objects

Definitions exist for ~92 % of objects; UC comments equal the definition for most, are missing or differ for the
rest, so every reconciliation status occurs. Data is written with COPY (bulk load) and the search view is refreshed.

Usage:  python -m scripts.bench.seed_bench_db [--tables-per-schema 50] [--columns-per-table 24]
WARNING: resets the `public` schema of the benchmark database (never the application or test database).
"""

from __future__ import annotations

import argparse
import os
import random
import sys
from pathlib import Path

from dotenv import load_dotenv
from psycopg import sql

from datahub_ai.auth import load_users
from datahub_ai.db import DbSettings, connect, ensure_api_role, migrate

CATALOG = "bench_catalog"
BENCH_USER = {"user_id": "BENCH1", "username": "bench.reader", "department": "Benchmark", "role": "BUSINESS_USER",
              "email": "bench.reader@datahub-demo.example.com"}
SCHEMAS = 40
NOUNS = ("customer", "order", "payment", "invoice", "product", "stock", "shipment", "supplier", "refund",
         "campaign", "session", "account", "ledger", "price", "warehouse", "return", "loyalty", "review",
         "address", "contract", "carrier", "voucher", "basket", "category", "region", "employee", "tax",
         "budget", "forecast", "channel")
SUFFIXES = ("id", "code", "name", "amount", "date", "status", "type", "count", "flag", "ts", "pct", "desc",
            "ref", "qty", "value", "score", "level", "source")
WORDS = ("unique", "identifier", "of", "the", "record", "total", "value", "in", "local", "currency", "date",
         "when", "was", "created", "updated", "status", "current", "business", "rule", "applied", "to", "each",
         "transaction", "monthly", "aggregated", "reported", "by", "team", "used", "for", "reconciliation",
         "calculated", "from", "source", "system", "including", "tax", "excluding", "returns", "gross", "net")
DOMAINS = ("Customer", "Sales", "Finance", "Product", "Inventory", "Logistics", "Marketing", "HR")
SENSITIVITY_WEIGHTS = (("PUBLIC", 10), ("INTERNAL", 70), ("CONFIDENTIAL", 15), ("RESTRICTED", 5))
TYPES = ("BIGINT", "STRING", "DECIMAL(18,2)", "DATE", "TIMESTAMP", "BOOLEAN", "INT")


def _sentence(rng: random.Random, *topic: str) -> str:
    words = [*topic, *rng.choices(WORDS, k=rng.randint(10, 20))]
    rng.shuffle(words)
    return (" ".join(words).capitalize() + ".")


def _uc_comment(rng: random.Random, definition: str | None) -> str | None:
    roll = rng.random()
    if definition is None or roll < 0.07:
        return None
    return definition if roll < 0.92 else definition + " (edited directly in UC)"


def seed(conn, tables_per_schema: int, columns_per_table: int, rng: random.Random) -> dict[str, int]:
    sensitivities, weights = zip(*SENSITIVITY_WEIGHTS)
    with conn.transaction():
        run_id = conn.execute(
            "INSERT INTO metadata_sync_runs (mode, provider, status, finished_at, watermark_after, message) "
            "VALUES ('FULL', 'bench', 'SUCCEEDED', now(), now(), 'synthetic benchmark data') RETURNING run_id"
        ).fetchone()[0]
        schema_ids = {}
        for s in range(1, SCHEMAS + 1):
            name = f"schema_{s:03d}"
            schema_ids[name] = conn.execute(
                "INSERT INTO uc_schemas (catalog_name, schema_name, last_changed_run_id) VALUES (%s, %s, %s) "
                "RETURNING schema_id", (CATALOG, name, run_id)).fetchone()[0]

        tables, table_defs = [], []
        for schema, sid in schema_ids.items():
            domain = DOMAINS[int(schema[-3:]) % len(DOMAINS)]
            for t in range(1, tables_per_schema + 1):
                a, b = rng.sample(NOUNS, 2)
                name = f"{a}_{b}_{t:03d}"
                full = f"{CATALOG}.{schema}.{name}"
                definition = _sentence(rng, a, b) if rng.random() < 0.92 else None
                tables.append((sid, name, full, "MANAGED", _uc_comment(rng, definition), "0" * 64, run_id))
                if definition:
                    table_defs.append((full, CATALOG, schema, name, f"{a.title()} {b.title()}", definition, domain,
                                       f"{domain} Data Team", rng.choices(sensitivities, weights)[0],
                                       "BASELINE_IMPORT"))
        with conn.cursor().copy("COPY uc_tables (schema_id, table_name, full_name, table_type, uc_comment, "
                                "content_hash, last_changed_run_id, uc_last_altered) FROM STDIN") as cp:
            for row in tables:
                cp.write_row((*row, "2026-12-01T00:00:00+00:00"))
        table_ids = dict(conn.execute("SELECT full_name, table_id FROM uc_tables").fetchall())

        columns, column_defs = [], []
        for (_, tname, tfull, *_rest) in tables:
            used: set[str] = set()
            for pos in range(1, columns_per_table + 1):
                noun, suffix = rng.choice(NOUNS), rng.choice(SUFFIXES)
                name = f"{noun}_{suffix}"
                if name in used:
                    name = f"{name}_{pos}"
                used.add(name)
                full = f"{tfull}.{name}"
                definition = _sentence(rng, noun, suffix) if rng.random() < 0.92 else None
                columns.append((table_ids[tfull], name, full, pos, rng.choice(TYPES), rng.random() < 0.6,
                                _uc_comment(rng, definition), "0" * 64, run_id))
                if definition:
                    _, schema, table = tfull.split(".")
                    column_defs.append((full, CATALOG, schema, table, name, f"{noun.title()} {suffix.title()}",
                                        definition, rng.choices(sensitivities, weights)[0], "BASELINE_IMPORT"))
        with conn.cursor().copy("COPY uc_columns (table_id, column_name, full_name, ordinal_position, data_type, "
                                "is_nullable, uc_comment, content_hash, last_changed_run_id) FROM STDIN") as cp:
            for row in columns:
                cp.write_row(row)
        with conn.cursor().copy("COPY table_definitions (full_name, catalog_name, schema_name, table_name, "
                                "business_name, business_definition, data_domain, data_owner, sensitivity, source) "
                                "FROM STDIN") as cp:
            for row in table_defs:
                cp.write_row(row)
        with conn.cursor().copy("COPY column_definitions (full_name, catalog_name, schema_name, table_name, "
                                "column_name, business_name, business_definition, sensitivity, source) "
                                "FROM STDIN") as cp:
            for row in column_defs:
                cp.write_row(row)
        conn.execute("REFRESH MATERIALIZED VIEW catalog_search")
    conn.execute("ANALYZE")
    return {"tables": len(tables), "columns": len(columns), "table_definitions": len(table_defs),
            "column_definitions": len(column_defs)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tables-per-schema", type=int, default=50)
    parser.add_argument("--columns-per-table", type=int, default=24)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    app = DbSettings.from_env()
    bench_db = os.environ.get("POSTGRES_BENCH_DB", "datahub_bench").strip()
    if bench_db in (app.dbname, os.environ.get("POSTGRES_TEST_DB", "datahub_test").strip()):
        print("POSTGRES_BENCH_DB must differ from POSTGRES_DB and POSTGRES_TEST_DB", file=sys.stderr)
        return 2

    with connect(app) as admin:
        if admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (bench_db,)).fetchone() is None:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(bench_db)))
    settings = app.with_dbname(bench_db)
    with connect(settings) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        migrate(conn)
        counts = seed(conn, args.tables_per_schema, args.columns_per_table, random.Random(args.seed))
        api_user, api_pw = os.environ.get("POSTGRES_API_USER", ""), os.environ.get("POSTGRES_API_PASSWORD", "")
        if api_user and api_pw:
            ensure_api_role(conn, user=api_user, password=api_pw, dbname=bench_db, owner=settings.user)
        demo_pw = os.environ.get("DEMO_USER_PASSWORD", "")
        if demo_pw:     # the benchmark signs in as this Business User (default hash cost, like a real account)
            load_users(conn, [BENCH_USER], initial_password=demo_pw, reset_passwords=True)
        objects = conn.execute("SELECT count(*) FROM catalog_search").fetchone()[0]
    print(f"Seeded {settings.describe()}: {counts} -> {objects} searchable objects")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
