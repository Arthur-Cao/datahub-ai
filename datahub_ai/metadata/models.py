"""Provider-independent metadata records, shaped after Unity Catalog's information_schema."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ColumnMetadata:
    name: str
    data_type: str          # Databricks type name, e.g. BIGINT, STRING, DECIMAL(18,2)
    nullable: bool
    position: int           # 1-based ordinal position, as information_schema.columns.ordinal_position
    comment: str | None


@dataclass(frozen=True)
class TableMetadata:
    catalog: str
    schema: str
    name: str
    table_type: str         # MANAGED, EXTERNAL or VIEW
    comment: str | None
    columns: tuple[ColumnMetadata, ...]
    last_altered: datetime  # UTC; changes when the table or any column comment changes

    @property
    def full_name(self) -> str:
        return f"{self.catalog}.{self.schema}.{self.name}"

    def column(self, name: str) -> ColumnMetadata | None:
        return next((c for c in self.columns if c.name == name), None)
