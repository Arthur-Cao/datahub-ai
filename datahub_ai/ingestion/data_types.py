"""Databricks data type normalisation and validation for the data dictionary.

Supported: primitive types and DECIMAL/VARCHAR/CHAR with parameters. Complex types
(ARRAY, MAP, STRUCT) and INTERVAL are out of scope: the catalog does not use them,
so they are reported as INVALID_DATA_TYPE rather than half-supported.
"""

from __future__ import annotations

import re

_PRIMITIVES = frozenset({
    "BIGINT", "INT", "SMALLINT", "TINYINT", "STRING", "BOOLEAN", "DATE", "TIMESTAMP",
    "TIMESTAMP_NTZ", "DOUBLE", "FLOAT", "BINARY",
})
_ALIASES = {"INTEGER": "INT", "LONG": "BIGINT", "SHORT": "SMALLINT", "BYTE": "TINYINT", "REAL": "FLOAT",
            "DEC": "DECIMAL", "NUMERIC": "DECIMAL"}
_PARAM_RE = re.compile(r"^(DECIMAL|DEC|NUMERIC|VARCHAR|CHAR)(?:\((\d+)(?:,(\d+))?\))?$")
MAX_DECIMAL_PRECISION = 38


def normalize_data_type(raw: str) -> str:
    """Upper-case and remove all whitespace, e.g. 'decimal(18, 2)' -> 'DECIMAL(18,2)'."""
    return re.sub(r"\s+", "", raw).upper()


def canonical_data_type(raw: str) -> str | None:
    """Canonical form of a valid type (aliases resolved, DECIMAL defaults filled in), else None."""
    t = normalize_data_type(raw)
    t = _ALIASES.get(t, t)
    if t in _PRIMITIVES:
        return t
    m = _PARAM_RE.fullmatch(t)
    if not m:
        return None
    name, p, s = _ALIASES.get(m.group(1), m.group(1)), m.group(2), m.group(3)
    if name == "DECIMAL":
        precision = int(p) if p is not None else 10
        scale = int(s) if s is not None else 0
        if not (1 <= precision <= MAX_DECIMAL_PRECISION and 0 <= scale <= precision):
            return None
        return f"DECIMAL({precision},{scale})"
    # VARCHAR(n) / CHAR(n): length required, no scale
    if p is None or s is not None or int(p) < 1:
        return None
    return f"{name}({int(p)})"


def is_valid_data_type(raw: str) -> bool:
    return canonical_data_type(raw) is not None


def same_data_type(a: str, b: str) -> bool:
    """True when both are valid and denote the same type (e.g. 'integer' and 'INT')."""
    ca, cb = canonical_data_type(a), canonical_data_type(b)
    return ca is not None and ca == cb
