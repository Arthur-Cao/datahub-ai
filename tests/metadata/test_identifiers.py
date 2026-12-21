"""Unit tests for identifier validation and Databricks string-literal escaping."""

from __future__ import annotations

import pytest
import sqlglot
from sqlglot import exp

from datahub_ai.metadata.identifiers import (InvalidIdentifierError, escape_string_literal,
                                             normalize_identifier, qualified_name, quote_identifier,
                                             validate_identifier)


@pytest.mark.parametrize("name", ["customer_info", "order_id", "_staging", "col2", "a"])
def test_valid_identifiers_are_returned_unchanged(name):
    assert validate_identifier(name) == name


@pytest.mark.parametrize("name", [
    "", "Customer", "order id", "order-id", "1st_col", "table;", "x`y", "a.b",
    "customer_info; DROP TABLE x", "naïve", " order_id", "a" * 256,
])
def test_invalid_identifiers_are_rejected(name):
    with pytest.raises(InvalidIdentifierError):
        validate_identifier(name)


def test_non_string_identifier_is_rejected():
    with pytest.raises(InvalidIdentifierError):
        validate_identifier(None)  # type: ignore[arg-type]


def test_validation_does_not_normalise_but_normalize_identifier_does():
    with pytest.raises(InvalidIdentifierError):
        validate_identifier(" Order_ID ")
    assert validate_identifier(normalize_identifier(" Order_ID ")) == "order_id"


def test_quote_and_qualify():
    assert quote_identifier("order_id") == "`order_id`"
    assert qualified_name("ecommerce_dev", "sales", "customer_order") == "`ecommerce_dev`.`sales`.`customer_order`"
    with pytest.raises(InvalidIdentifierError):
        qualified_name("ecommerce_dev", "sales`; DROP", "x")
    with pytest.raises(InvalidIdentifierError):
        qualified_name()


def test_escape_rules():
    assert escape_string_literal("plain") == "'plain'"
    assert escape_string_literal("it's") == r"'it\'s'"
    assert escape_string_literal("PO\\2026") == r"'PO\\2026'"
    assert escape_string_literal("a\nb\tc\rd") == r"'a\nb\tc\rd'"
    assert escape_string_literal("") == "''"
    with pytest.raises(TypeError):
        escape_string_literal(None)  # type: ignore[arg-type]


TRICKY_TEXTS = [
    "Customer's current loyalty tier; 'PLATINUM' is the highest.",
    "Sales tax (≥ 0.00) — 9% GST & charges; see <Tax Policy>. \"N/A\" never used.",
    "Legacy exports use a backslash separator, e.g. PO\\2026\\0001.",
    "Ends with a backslash \\",
    "Line one\nLine two",
    "'; DROP TABLE ecommerce_dev.sales.customer_order; --",
    "\\'; DROP TABLE x; --",
    "''",
]


@pytest.mark.parametrize("text", TRICKY_TEXTS)
def test_escaped_literal_parses_as_exactly_one_string(text):
    """Whatever the text, the statement must stay a single string literal (no injection, no concatenation)."""
    sql = f"COMMENT ON TABLE `c`.`s`.`t` IS {escape_string_literal(text)}"
    statements = sqlglot.parse(sql, read="databricks")
    assert len(statements) == 1
    literals = [lit for lit in statements[0].find_all(exp.Literal) if lit.is_string]
    assert len(literals) == 1
    assert not list(statements[0].find_all(exp.Concat, exp.DPipe))


def test_doubled_quote_would_lose_the_quote_in_databricks():
    """Documents why '' is NOT used: Databricks concatenates adjacent literals ('it''s' -> its)."""
    parsed = sqlglot.parse_one("SELECT 'it''s'", read="databricks")
    assert parsed.find(exp.Concat) is not None
