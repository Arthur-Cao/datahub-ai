"""Tests for the generated Databricks SQL scripts.

What these tests prove: the SQL matches `catalog_spec`, is deterministic, is up to date
and parses with the Databricks dialect of sqlglot. What they do NOT prove: that the
statements execute successfully in a real workspace (see docs/DATABRICKS_CAPABILITIES.md).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlglot
from sqlglot import exp

from scripts.databricks.generate_sql import (FILE_CATALOG, FILE_SAMPLE, FILE_TABLES, FILE_VERIFY,
                                             SAMPLE_ROWS_PER_TABLE, generate_sql)
from scripts.synthetic_data.catalog_spec import CATALOG_NAME, TABLES, TABLES_BY_KEY

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMITTED_SQL = REPO_ROOT / "databricks" / "sql"


@pytest.fixture(scope="module")
def sql_dir(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("sql")
    generate_sql(out)
    return out


def parse(sql_dir: Path, name: str) -> list[exp.Expression]:
    return [s for s in sqlglot.parse((sql_dir / name).read_text(encoding="utf-8"), read="databricks") if s]


def table_key(table: exp.Table) -> tuple[str, str, str]:
    return table.catalog, table.db, table.name


# --------------------------------------------------------------------------- reproducibility

def test_generation_is_deterministic(sql_dir, tmp_path):
    generate_sql(tmp_path)
    for name in (FILE_CATALOG, FILE_TABLES, FILE_SAMPLE, FILE_VERIFY):
        assert (tmp_path / name).read_bytes() == (sql_dir / name).read_bytes()


def test_committed_sql_is_up_to_date(sql_dir):
    generated = sorted(p.name for p in sql_dir.iterdir())
    committed = sorted(p.name for p in COMMITTED_SQL.glob("*.sql"))
    assert committed == generated, "databricks/sql/ is stale: re-run python -m scripts.databricks.generate_sql"
    for name in generated:
        assert (COMMITTED_SQL / name).read_bytes() == (sql_dir / name).read_bytes(), \
            f"{name} is stale: re-run python -m scripts.databricks.generate_sql"


def test_files_use_lf_line_endings(sql_dir):
    for p in sql_dir.iterdir():
        assert b"\r\n" not in p.read_bytes()


# --------------------------------------------------------------------------- 01 catalog + schemas

def test_catalog_and_schema_statements(sql_dir):
    stmts = parse(sql_dir, FILE_CATALOG)
    expected_schemas = sorted({t.schema for t in TABLES})
    assert len(stmts) == 1 + len(expected_schemas)
    # sqlglot has no grammar for CREATE CATALOG (it logs a warning and keeps a generic Command),
    # so this statement is checked textually rather than structurally.
    assert stmts[0].sql("databricks", comments=False) == f"CREATE CATALOG IF NOT EXISTS `{CATALOG_NAME}`"
    schemas = []
    for s in stmts[1:]:
        assert isinstance(s, exp.Create) and s.kind == "SCHEMA" and s.args.get("exists")
        schemas.append((s.this.catalog, s.this.db))
    assert sorted(schemas) == [(CATALOG_NAME, name) for name in expected_schemas]


# --------------------------------------------------------------------------- 02 tables

def test_create_table_statements_match_spec(sql_dir):
    stmts = parse(sql_dir, FILE_TABLES)
    assert len(stmts) == len(TABLES)
    seen = set()
    for s in stmts:
        assert isinstance(s, exp.Create) and s.kind == "TABLE" and s.args.get("exists")
        catalog, schema, name = table_key(s.this.this)
        assert catalog == CATALOG_NAME
        spec = TABLES_BY_KEY[(schema, name)]
        seen.add((schema, name))

        defs = list(s.this.expressions)
        assert [d.name for d in defs] == [c.name for c in spec.columns]
        for d, c in zip(defs, spec.columns, strict=True):
            assert d.args["kind"].sql("databricks").replace(" ", "") == c.data_type
            not_null = any(isinstance(k.kind, exp.NotNullColumnConstraint) for k in d.constraints)
            assert not_null == (not c.nullable), f"{spec.full_name}.{c.name}"
        assert "DELTA" in s.sql("databricks").upper()
    assert seen == set(TABLES_BY_KEY)


def test_tables_are_created_without_comments(sql_dir):
    for name in (FILE_CATALOG, FILE_TABLES):
        for s in parse(sql_dir, name):
            assert not list(s.find_all(exp.CommentColumnConstraint, exp.SchemaCommentProperty)), name


# --------------------------------------------------------------------------- 03 sample rows

@pytest.fixture(scope="module")
def sample_values(sql_dir) -> dict[tuple[str, str], list[dict[str, exp.Expression]]]:
    """(schema, table) -> list of {column: literal expression} rows."""
    result = {}
    for s in parse(sql_dir, FILE_SAMPLE):
        assert isinstance(s, exp.Insert) and s.args.get("overwrite")
        target = s.this
        catalog, schema, name = table_key(target.this)
        assert catalog == CATALOG_NAME
        cols = [c.name for c in target.expressions]
        rows = [dict(zip(cols, row.expressions, strict=True)) for row in s.expression.expressions]
        result[(schema, name)] = rows
    return result


def test_sample_rows_cover_every_table_and_column(sample_values):
    assert set(sample_values) == set(TABLES_BY_KEY)
    for key, rows in sample_values.items():
        assert len(rows) == SAMPLE_ROWS_PER_TABLE
        assert all(list(r) == [c.name for c in TABLES_BY_KEY[key].columns] for r in rows)


def test_sample_rows_respect_not_null(sample_values):
    for key, rows in sample_values.items():
        for c in TABLES_BY_KEY[key].columns:
            if not c.nullable:
                assert all(not isinstance(r[c.name], exp.Null) for r in rows), f"{key}.{c.name}"


def test_sample_foreign_keys_resolve(sample_values):
    def key_values(schema: str, table: str, column: str) -> set[str]:
        return {r[column].sql() for r in sample_values[(schema, table)]}

    for t in TABLES:
        for c in t.columns:
            if not c.foreign_key:
                continue
            ref = c.foreign_key.split(".")
            targets = key_values(*ref)
            for r in sample_values[(t.schema, t.name)]:
                v = r[c.name]
                assert isinstance(v, exp.Null) or v.sql() in targets, f"{t.full_name}.{c.name}={v.sql()}"


def test_primary_keys_are_unique(sample_values):
    for t in TABLES:
        pk = next(c.name for c in t.columns if c.primary_key)
        values = [r[pk].sql() for r in sample_values[(t.schema, t.name)]]
        assert len(values) == len(set(values))


# --------------------------------------------------------------------------- 99 verify

def test_verify_queries_are_read_only_and_expect_spec_counts(sql_dir):
    stmts = parse(sql_dir, FILE_VERIFY)
    assert len(stmts) == 3 and all(isinstance(s, exp.Select) for s in stmts)
    text = (sql_dir / FILE_VERIFY).read_text(encoding="utf-8")
    assert f"column_count = {sum(len(t.columns) for t in TABLES)}" in text
    assert f"Expected: {len({t.schema for t in TABLES})} rows" in text


def test_other_catalog_name_is_supported(tmp_path):
    generate_sql(tmp_path, catalog="workspace")
    text = (tmp_path / FILE_TABLES).read_text(encoding="utf-8")
    assert "`workspace`.`sales`.`customer_order`" in text and CATALOG_NAME not in text
