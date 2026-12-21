"""Databricks SQL statements that set metadata comments.

Built only from `qualified_name` (validated, back-quoted identifiers) and
`escape_string_literal` (backslash-escaped text), so a comment can never change
the statement's structure. Used for the publisher's dry-run preview and by the
planned Databricks provider.

Column comments use ``ALTER TABLE ... ALTER COLUMN ... COMMENT``, the long-standing
Databricks form; ``COMMENT ON COLUMN`` exists only on newer runtimes (capability check C6).
"""

from __future__ import annotations

from .identifiers import escape_string_literal, qualified_name, quote_identifier


def comment_on_table_sql(catalog: str, schema: str, table: str, comment: str) -> str:
    return f"COMMENT ON TABLE {qualified_name(catalog, schema, table)} IS {escape_string_literal(comment)}"


def comment_on_column_sql(catalog: str, schema: str, table: str, column: str, comment: str) -> str:
    return (f"ALTER TABLE {qualified_name(catalog, schema, table)} "
            f"ALTER COLUMN {quote_identifier(column)} COMMENT {escape_string_literal(comment)}")
