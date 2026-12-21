"""Generated COMMENT statements must be exactly one statement with one string literal, for any text."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlglot
from sqlglot import exp

from datahub_ai.ingestion import validate_dictionary
from datahub_ai.metadata import InvalidIdentifierError
from datahub_ai.metadata.comment_sql import comment_on_column_sql, comment_on_table_sql

CASES_DIR = Path(__file__).resolve().parents[2] / "sample_data" / "validation_cases"
VALID_FILES = sorted(p.name for p in CASES_DIR.glob("valid_*.xlsx"))


def assert_single_comment_statement(sql: str, text: str) -> None:
    statements = sqlglot.parse(sql, read="databricks")
    assert len(statements) == 1
    literals = [lit for lit in statements[0].find_all(exp.Literal) if lit.is_string]
    assert len(literals) == 1
    assert not list(statements[0].find_all(exp.Concat, exp.DPipe, exp.Drop))
    assert isinstance(statements[0], (exp.Comment, exp.Alter))


def test_table_and_column_statement_shapes():
    assert comment_on_table_sql("c", "s", "t", "it's") == r"COMMENT ON TABLE `c`.`s`.`t` IS 'it\'s'"
    assert comment_on_column_sql("c", "s", "t", "col", "x") == "ALTER TABLE `c`.`s`.`t` ALTER COLUMN `col` COMMENT 'x'"


@pytest.mark.parametrize("bad", ["t`; DROP TABLE x; --", "Order", "a b"])
def test_unsafe_identifiers_are_rejected(bad):
    with pytest.raises(InvalidIdentifierError):
        comment_on_table_sql("c", "s", bad, "x")
    with pytest.raises(InvalidIdentifierError):
        comment_on_column_sql("c", "s", "t", bad, "x")


@pytest.mark.parametrize("file", VALID_FILES)
def test_every_valid_case_definition_renders_safely(file, empty_provider):
    """All definitions from the valid cases (quotes, backslashes, Unicode, newlines, SQL-like text)."""
    result = validate_dictionary(CASES_DIR / file, empty_provider)
    assert result.is_valid and result.changes
    for c in result.changes:
        sql = (comment_on_column_sql(c.catalog, c.schema, c.table, c.column, c.new_comment) if c.column
               else comment_on_table_sql(c.catalog, c.schema, c.table, c.new_comment))
        assert_single_comment_statement(sql, c.new_comment)
