"""[Simulated] File-based Unity Catalog used for offline development and tests.

This is NOT a Databricks integration. It stores a catalog snapshot in one local JSON
file and mimics the behaviour that publishing and sync rely on: listing objects,
reading comments, setting comments and updating `last_altered`.

Snapshot format (version 1)::

    {"format_version": 1, "simulated": true,
     "catalogs": {"<catalog>": {"schemas": {"<schema>": {"tables": {"<table>": {
         "table_type": "MANAGED", "comment": str | null, "last_altered": "<ISO-8601 UTC>",
         "columns": [{"name", "data_type", "nullable", "comment"}, ...]}}}}}}}

Writes are atomic (temporary file + `os.replace`), so a crash never leaves a
half-written snapshot -- the same idea as a Delta commit being all-or-nothing.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .identifiers import validate_identifier
from .models import ColumnMetadata, TableMetadata
from .provider import ObjectNotFoundError

FORMAT_VERSION = 1

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def _to_iso(ts: datetime) -> str:
    if ts.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware (UTC)")
    return ts.astimezone(UTC).isoformat()


def write_snapshot(path: Path, tables: Iterable[TableMetadata]) -> None:
    """Create (or replace) a snapshot file containing exactly `tables`."""
    catalogs: dict[str, Any] = {}
    for t in tables:
        for name in (t.catalog, t.schema, t.name, *(c.name for c in t.columns)):
            validate_identifier(name)
        schema = catalogs.setdefault(t.catalog, {"schemas": {}})["schemas"].setdefault(t.schema, {"tables": {}})
        if t.name in schema["tables"]:
            raise ValueError(f"duplicate table {t.full_name}")
        schema["tables"][t.name] = {
            "table_type": t.table_type,
            "comment": t.comment,
            "last_altered": _to_iso(t.last_altered),
            "columns": [
                {"name": c.name, "data_type": c.data_type, "nullable": c.nullable, "comment": c.comment}
                for c in sorted(t.columns, key=lambda c: c.position)
            ],
        }
    _atomic_write_json(path, {"format_version": FORMAT_VERSION, "simulated": True, "catalogs": catalogs})


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class MockMetadataProvider:
    """[Simulated] `MetadataProvider` backed by a local JSON snapshot.

    The file is re-read on every call, so separate processes (e.g. the publisher and
    the sync job) see each other's changes. Not designed for concurrent writers.
    """

    def __init__(self, snapshot_path: Path, clock: Clock = utc_now) -> None:
        self._path = Path(snapshot_path)
        self._clock = clock
        if not self._path.is_file():
            raise FileNotFoundError(
                f"mock Unity Catalog snapshot not found: {self._path} "
                "(create it with: python -m scripts.metadata.init_mock_uc)")

    # ------------------------------------------------------------------ reads

    def list_catalogs(self) -> list[str]:
        return sorted(self._load()["catalogs"])

    def list_schemas(self, catalog: str) -> list[str]:
        return sorted(self._catalog(self._load(), catalog)["schemas"])

    def list_tables(self, catalog: str, schema: str) -> list[TableMetadata]:
        tables = self._schema(self._load(), catalog, schema)["tables"]
        return [self._to_table(catalog, schema, name, tables[name]) for name in sorted(tables)]

    def get_table(self, catalog: str, schema: str, table: str) -> TableMetadata | None:
        validate_identifier(table)
        raw = self._schema(self._load(), catalog, schema)["tables"].get(table)
        return None if raw is None else self._to_table(catalog, schema, table, raw)

    # ------------------------------------------------------------------ writes

    def set_table_comment(self, catalog: str, schema: str, table: str, comment: str) -> None:
        _check_comment(comment)
        data = self._load()
        raw = self._table(data, catalog, schema, table)
        raw["comment"] = comment
        raw["last_altered"] = _to_iso(self._clock())
        _atomic_write_json(self._path, data)

    def set_column_comment(self, catalog: str, schema: str, table: str, column: str, comment: str) -> None:
        _check_comment(comment)
        validate_identifier(column)
        data = self._load()
        raw = self._table(data, catalog, schema, table)
        col = next((c for c in raw["columns"] if c["name"] == column), None)
        if col is None:
            raise ObjectNotFoundError("COLUMN", f"{catalog}.{schema}.{table}.{column}")
        col["comment"] = comment
        raw["last_altered"] = _to_iso(self._clock())   # as in UC, a column comment alters the table
        _atomic_write_json(self._path, data)

    # ------------------------------------------------------------------ helpers

    def _load(self) -> dict[str, Any]:
        with open(self._path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("format_version") != FORMAT_VERSION:
            raise ValueError(f"unsupported snapshot format_version: {data.get('format_version')!r}")
        return data

    @staticmethod
    def _catalog(data: dict[str, Any], catalog: str) -> dict[str, Any]:
        validate_identifier(catalog)
        if catalog not in data["catalogs"]:
            raise ObjectNotFoundError("CATALOG", catalog)
        return data["catalogs"][catalog]

    def _schema(self, data: dict[str, Any], catalog: str, schema: str) -> dict[str, Any]:
        validate_identifier(schema)
        schemas = self._catalog(data, catalog)["schemas"]
        if schema not in schemas:
            raise ObjectNotFoundError("SCHEMA", f"{catalog}.{schema}")
        return schemas[schema]

    def _table(self, data: dict[str, Any], catalog: str, schema: str, table: str) -> dict[str, Any]:
        validate_identifier(table)
        tables = self._schema(data, catalog, schema)["tables"]
        if table not in tables:
            raise ObjectNotFoundError("TABLE", f"{catalog}.{schema}.{table}")
        return tables[table]

    @staticmethod
    def _to_table(catalog: str, schema: str, name: str, raw: dict[str, Any]) -> TableMetadata:
        return TableMetadata(
            catalog=catalog,
            schema=schema,
            name=name,
            table_type=raw["table_type"],
            comment=raw["comment"],
            columns=tuple(
                ColumnMetadata(c["name"], c["data_type"], c["nullable"], i, c["comment"])
                for i, c in enumerate(raw["columns"], start=1)
            ),
            last_altered=datetime.fromisoformat(raw["last_altered"]),
        )


def _check_comment(comment: str) -> None:
    if not isinstance(comment, str):
        raise TypeError(f"comment must be a string, got {type(comment).__name__}")
