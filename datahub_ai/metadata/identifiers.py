"""Identifier validation and SQL literal escaping for Databricks SQL.

These helpers are the only way object names and comment text may enter a SQL
statement in this project:

* identifiers (catalog, schema, table, column) are validated against a strict
  allow-list and then quoted with backticks;
* free text (comments) is escaped into a single-quoted string literal.

Escaping rule for Databricks (Spark SQL) string literals: the backslash is the
escape character, so ``'`` becomes ``\\'`` and ``\\`` becomes ``\\\\``. Doubling the
quote (``''``), as in standard SQL / PostgreSQL, is **wrong** here: Spark parses
``'it''s'`` as two adjacent literals and concatenates them to ``its``, silently
dropping the quote.
"""

from __future__ import annotations

import re

# Lower-case letters, digits and underscores; must not start with a digit.
_IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
MAX_IDENTIFIER_LENGTH = 255

_LITERAL_ESCAPES = {
    "\\": "\\\\",
    "'": "\\'",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}


class InvalidIdentifierError(ValueError):
    """Raised when a name is not a safe Unity Catalog identifier."""


def normalize_identifier(raw: str) -> str:
    """Trim and lower-case a user-supplied name (Unity Catalog names are case-insensitive)."""
    return raw.strip().lower()


def validate_identifier(name: str) -> str:
    """Return `name` unchanged if it is a safe identifier, otherwise raise.

    Validation does not normalise: callers decide explicitly whether user input
    should be normalised first, so a provider never silently rewrites a name.
    """
    if not isinstance(name, str):
        raise InvalidIdentifierError(f"identifier must be a string, got {type(name).__name__}")
    if len(name) > MAX_IDENTIFIER_LENGTH:
        raise InvalidIdentifierError(f"identifier longer than {MAX_IDENTIFIER_LENGTH} characters")
    if not _IDENTIFIER_RE.fullmatch(name):
        raise InvalidIdentifierError(
            f"invalid identifier {name!r}: use lower-case letters, digits and underscores only")
    return name


def quote_identifier(name: str) -> str:
    """Validate and back-quote one identifier, e.g. ``order_id`` -> ```order_id```."""
    return f"`{validate_identifier(name)}`"


def qualified_name(*parts: str) -> str:
    """Validate and quote a multi-part name, e.g. ```ecommerce_dev`.`sales`.`customer_order```."""
    if not parts:
        raise InvalidIdentifierError("qualified name needs at least one part")
    return ".".join(quote_identifier(p) for p in parts)


def escape_string_literal(text: str) -> str:
    """Return `text` as a complete single-quoted Databricks SQL string literal."""
    if not isinstance(text, str):
        raise TypeError(f"text must be a string, got {type(text).__name__}")
    return "'" + "".join(_LITERAL_ESCAPES.get(ch, ch) for ch in text) + "'"
