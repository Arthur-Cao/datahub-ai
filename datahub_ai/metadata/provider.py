"""The `MetadataProvider` interface (ADR-005).

Publishing (Phase 2) and sync (Phase 3) depend only on this interface, so they run
unchanged against the mock simulation or, later, a real Databricks workspace.

Contract for every implementation:
* all names are validated with `validate_identifier` (no normalisation);
* a missing object raises `ObjectNotFoundError` naming the first missing level;
* comments are stored literally -- an implementation that talks to Databricks must
  build SQL only with `qualified_name` and `escape_string_literal`.
"""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from .models import TableMetadata

ObjectLevel = Literal["CATALOG", "SCHEMA", "TABLE", "COLUMN"]


class MetadataProviderError(Exception):
    """Base class for provider errors."""


class TransientProviderError(MetadataProviderError):
    """A temporary failure (timeout, throttling, warehouse starting) that is safe to retry."""


class ObjectNotFoundError(MetadataProviderError):
    """The requested catalog, schema, table or column does not exist."""

    def __init__(self, level: ObjectLevel, full_name: str) -> None:
        super().__init__(f"{level} not found: {full_name}")
        self.level = level
        self.full_name = full_name


@runtime_checkable
class MetadataProvider(Protocol):
    def list_catalogs(self) -> list[str]:
        """Names of all catalogs, sorted."""
        ...

    def list_schemas(self, catalog: str) -> list[str]:
        """Names of all schemas in `catalog`, sorted."""
        ...

    def list_tables(self, catalog: str, schema: str) -> list[TableMetadata]:
        """All tables in `schema` (with columns), sorted by name."""
        ...

    def get_table(self, catalog: str, schema: str, table: str) -> TableMetadata | None:
        """One table with its columns, or None if the table does not exist.

        A missing catalog or schema still raises `ObjectNotFoundError`, so callers can
        report the first missing level.
        """
        ...

    def set_table_comment(self, catalog: str, schema: str, table: str, comment: str) -> None:
        """Equivalent of COMMENT ON TABLE ... IS '<comment>'."""
        ...

    def set_column_comment(self, catalog: str, schema: str, table: str, column: str, comment: str) -> None:
        """Equivalent of COMMENT ON COLUMN ... IS '<comment>'."""
        ...
