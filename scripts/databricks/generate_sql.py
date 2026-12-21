"""Generate the Databricks SQL scripts that create the `ecommerce_dev` Unity Catalog structure.

Everything is derived from `scripts/synthetic_data/catalog_spec.py`; never edit the
generated .sql files by hand. Tables are created WITHOUT comments: business
definitions are added later by the governed publishing pipeline (Phase 2).

Usage (from the repository root):
    python -m scripts.databricks.generate_sql --output-dir databricks/sql

Run the generated files in order (01, 02, 03, then 99 to verify) in a Databricks SQL
editor or notebook. Running them is a manual step; this project never connects to
Databricks automatically.
"""

from __future__ import annotations

import argparse
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from datahub_ai.metadata.identifiers import escape_string_literal, qualified_name, quote_identifier
from scripts.synthetic_data.catalog_spec import CATALOG_NAME, TABLES, ColumnSpec, TableSpec

SAMPLE_ROWS_PER_TABLE = 3
_SAMPLE_BASE_DATE = date(2026, 11, 1)
_DECIMAL_RE = re.compile(r"^DECIMAL\((\d+),(\d+)\)$")

FILE_CATALOG = "01_create_catalog_schemas.sql"
FILE_TABLES = "02_create_tables.sql"
FILE_SAMPLE = "03_sample_rows.sql"
FILE_VERIFY = "99_verify.sql"


def _header(title: str, notes: list[str]) -> str:
    lines = [
        f"-- {title}",
        "-- GENERATED FILE - do not edit. Source: scripts/synthetic_data/catalog_spec.py",
        "-- Regenerate: python -m scripts.databricks.generate_sql --output-dir databricks/sql",
        "-- All names and data are fictional.",
        *(f"-- {n}" for n in notes),
    ]
    return "\n".join(lines) + "\n"


def _schemas(tables: tuple[TableSpec, ...]) -> list[str]:
    return list(dict.fromkeys(t.schema for t in tables))   # spec order, de-duplicated


# --------------------------------------------------------------------------- 01 catalog + schemas

def build_catalog_schemas_sql(catalog: str, tables: tuple[TableSpec, ...] = TABLES) -> str:
    stmts = [f"CREATE CATALOG IF NOT EXISTS {quote_identifier(catalog)};"]
    stmts += [f"CREATE SCHEMA IF NOT EXISTS {qualified_name(catalog, s)};" for s in _schemas(tables)]
    return _header("01 Create catalog and schemas", [
        "If CREATE CATALOG is not permitted in your workspace, see docs/DATABRICKS_CAPABILITIES.md.",
    ]) + "\n" + "\n".join(stmts) + "\n"


# --------------------------------------------------------------------------- 02 tables

def _column_ddl(c: ColumnSpec) -> str:
    not_null = " NOT NULL" if not c.nullable else ""
    return f"  {quote_identifier(c.name)} {c.data_type}{not_null}"


def build_tables_sql(catalog: str, tables: tuple[TableSpec, ...] = TABLES) -> str:
    blocks = []
    for t in tables:
        cols = ",\n".join(_column_ddl(c) for c in t.columns)
        blocks.append(
            f"CREATE TABLE IF NOT EXISTS {qualified_name(catalog, t.schema, t.name)} (\n{cols}\n) USING DELTA;")
    return _header("02 Create Delta tables (structure only, no metadata comments)", [
        "IF NOT EXISTS makes the script safe to re-run; it does not alter existing tables.",
    ]) + "\n" + "\n\n".join(blocks) + "\n"


# --------------------------------------------------------------------------- 03 sample rows

def _sample_value(t: TableSpec, c: ColumnSpec, row: int) -> str:
    """Deterministic literal for row `row` (1-based). Keys are 1..N in every table, so FKs resolve."""
    if c.primary_key:
        return str(row)
    if c.foreign_key:
        ref_schema, ref_table, _ = c.foreign_key.split(".")
        if (ref_schema, ref_table) == (t.schema, t.name):      # self-reference: row 1 is the root
            return "NULL" if row == 1 else "1"
        return str(row)
    dt = c.data_type
    if dt in ("BIGINT", "INT"):
        return str(row)
    if dt == "STRING":
        return escape_string_literal(f"{c.name}_{row}")
    if dt == "BOOLEAN":
        return "TRUE" if row % 2 else "FALSE"
    if dt == "DATE":
        return f"DATE'{(_SAMPLE_BASE_DATE + timedelta(days=row - 1)).isoformat()}'"
    if dt == "TIMESTAMP":
        ts = datetime.combine(_SAMPLE_BASE_DATE + timedelta(days=row - 1), datetime.min.time()).replace(hour=9)
        return f"TIMESTAMP'{ts:%Y-%m-%d %H:%M:%S}'"
    if dt == "DOUBLE":
        return f"{row * 1.5}"
    if m := _DECIMAL_RE.fullmatch(dt):
        scale = int(m.group(2))
        return f"{row * 10}.{'0' * scale}" if scale else str(row * 10)
    raise ValueError(f"no sample value rule for data type {dt} ({t.full_name}.{c.name})")


def build_sample_rows_sql(catalog: str, tables: tuple[TableSpec, ...] = TABLES,
                          rows: int = SAMPLE_ROWS_PER_TABLE) -> str:
    blocks = []
    for t in tables:
        cols = ", ".join(quote_identifier(c.name) for c in t.columns)
        values = ",\n".join(
            "  (" + ", ".join(_sample_value(t, c, r) for c in t.columns) + ")" for r in range(1, rows + 1))
        blocks.append(f"INSERT OVERWRITE TABLE {qualified_name(catalog, t.schema, t.name)} ({cols})\nVALUES\n{values};")
    return _header(f"03 Sample rows ({rows} fictional rows per table)", [
        "INSERT OVERWRITE replaces the table contents, so re-running gives the same result.",
        "Keys are 1..N in every table, so every foreign key value resolves.",
    ]) + "\n" + "\n\n".join(blocks) + "\n"


# --------------------------------------------------------------------------- 99 verify

def build_verify_sql(catalog: str, tables: tuple[TableSpec, ...] = TABLES) -> str:
    info = f"{quote_identifier(catalog)}.`information_schema`"
    per_schema = {s: sum(1 for t in tables if t.schema == s) for s in _schemas(tables)}
    expected = ", ".join(f"{s}={n}" for s, n in sorted(per_schema.items()))
    n_columns = sum(len(t.columns) for t in tables)
    stmts = [
        f"-- Expected: {len(per_schema)} rows: {expected}\n"
        f"SELECT table_schema, COUNT(*) AS table_count\nFROM {info}.`tables`\n"
        "WHERE table_schema <> 'information_schema'\nGROUP BY table_schema\nORDER BY table_schema;",
        f"-- Expected: column_count = {n_columns}\n"
        f"SELECT COUNT(*) AS column_count\nFROM {info}.`columns`\nWHERE table_schema <> 'information_schema';",
        "-- Expected: 0 rows before the first governed publish (tables are created without comments)\n"
        f"SELECT table_schema, table_name, comment\nFROM {info}.`tables`\n"
        "WHERE table_schema <> 'information_schema' AND comment IS NOT NULL;",
    ]
    return _header("99 Verify the created structure (read-only)", [
        "Compare each result with the expected value in the comment above the query.",
    ]) + "\n" + "\n\n".join(stmts) + "\n"


# --------------------------------------------------------------------------- CLI

def generate_sql(output_dir: Path, catalog: str = CATALOG_NAME) -> list[Path]:
    files = {
        FILE_CATALOG: build_catalog_schemas_sql(catalog),
        FILE_TABLES: build_tables_sql(catalog),
        FILE_SAMPLE: build_sample_rows_sql(catalog),
        FILE_VERIFY: build_verify_sql(catalog),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, content in files.items():
        path = output_dir / name
        path.write_text(content, encoding="utf-8", newline="\n")
        paths.append(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, default=Path("databricks/sql"), help="output directory")
    parser.add_argument("--catalog", default=CATALOG_NAME, help=f"catalog name (default: {CATALOG_NAME})")
    args = parser.parse_args()
    for path in generate_sql(args.output_dir, args.catalog):
        print(f"  wrote {path.as_posix()}")


if __name__ == "__main__":
    main()
