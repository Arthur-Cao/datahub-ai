"""Validate a data dictionary and compute the change preview against Unity Catalog.

Rules (identical to sample_data/validation_cases/expected_results.json):
1. Identifiers are trimmed and lower-cased; data types are upper-cased with spaces removed.
2. Completely blank rows are ignored.
3. Row numbers are Excel row numbers (header = row 1).
4. Existence checks are skipped for a row whose identifiers are missing or invalid.
5. Only the first missing level is reported (catalog, then schema, then table, then column).
6. File-level errors (missing sheet, missing header) stop row-level validation of that sheet.

The change preview is produced only for a fully valid file: each row is MODIFIED when its
definition differs from the current comment, otherwise UNCHANGED.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from datahub_ai.metadata.identifiers import InvalidIdentifierError, normalize_identifier, validate_identifier
from datahub_ai.metadata.models import TableMetadata
from datahub_ai.metadata.provider import MetadataProvider

from .data_types import canonical_data_type, same_data_type
from .reader import DictionaryFileError, SheetData, read_dictionary

TABLES_SHEET = "tables"
COLUMNS_SHEET = "columns"
TABLE_FIELDS = (
    "catalog_name", "schema_name", "table_name", "business_name", "business_definition",
    "data_domain", "data_owner", "sensitivity_classification",
)
COLUMN_FIELDS = (
    "catalog_name", "schema_name", "table_name", "column_name", "data_type", "business_name",
    "business_definition", "sensitivity_classification", "nullable",
)
SENSITIVITY_LEVELS = ("PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED")
NULLABLE_VALUES = ("YES", "NO")

ChangeType = Literal["MODIFIED", "UNCHANGED"]
ObjectType = Literal["TABLE", "COLUMN"]


@dataclass(frozen=True)
class ValidationError:
    sheet: str
    row: int | None
    field: str | None
    code: str
    message: str


@dataclass(frozen=True)
class Change:
    sheet: str
    row: int
    object_type: ObjectType
    catalog: str
    schema: str
    table: str
    column: str | None
    new_comment: str
    current_comment: str | None
    change_type: ChangeType
    # Business attributes from the same row (stored as governed definitions, Phase 3).
    business_name: str | None = None
    sensitivity: str | None = None
    data_domain: str | None = None      # tables only
    data_owner: str | None = None       # tables only

    @property
    def full_name(self) -> str:
        parts = [self.catalog, self.schema, self.table] + ([self.column] if self.column else [])
        return ".".join(parts)


@dataclass
class ValidationResult:
    errors: list[ValidationError] = field(default_factory=list)
    changes: list[Change] | None = None     # None when the file is invalid

    @property
    def is_valid(self) -> bool:
        return not self.errors


class _CatalogLookup:
    """Caches provider reads for one validation run (the mock re-reads its file on every call)."""

    def __init__(self, provider: MetadataProvider) -> None:
        self._p = provider
        self._catalogs: set[str] | None = None
        self._schemas: dict[str, set[str]] = {}
        self._tables: dict[tuple[str, str, str], TableMetadata | None] = {}

    def catalogs(self) -> set[str]:
        if self._catalogs is None:
            self._catalogs = set(self._p.list_catalogs())
        return self._catalogs

    def schemas(self, catalog: str) -> set[str]:
        if catalog not in self._schemas:
            self._schemas[catalog] = set(self._p.list_schemas(catalog))
        return self._schemas[catalog]

    def table(self, catalog: str, schema: str, table: str) -> TableMetadata | None:
        key = (catalog, schema, table)
        if key not in self._tables:
            self._tables[key] = self._p.get_table(catalog, schema, table)
        return self._tables[key]


def _blank(v: str | None) -> bool:
    return v is None or not v.strip()


def _validate_sheet(sheet: SheetData, is_columns: bool, lookup: _CatalogLookup,
                    result: ValidationResult) -> list[Change]:
    fields = COLUMN_FIELDS if is_columns else TABLE_FIELDS
    id_fields = ("catalog_name", "schema_name", "table_name") + (("column_name",) if is_columns else ())
    sheet_name = sheet.name

    def err(row: int | None, fld: str | None, code: str, message: str) -> None:
        result.errors.append(ValidationError(sheet_name, row, fld, code, message))

    missing_headers = [f for f in fields if f not in sheet.headers]
    for f in missing_headers:
        err(1, f, "MISSING_REQUIRED_HEADER", f"required header '{f}' is missing")
    if missing_headers:
        return []

    changes: list[Change] = []
    seen: set[tuple[str, ...]] = set()
    for row, values in sheet.rows:
        errors_before = len(result.errors)

        # 1. required fields
        for f in fields:
            if _blank(values.get(f)):
                if f == "business_definition":
                    err(row, f, "MISSING_BUSINESS_DEFINITION", "business_definition is empty")
                else:
                    err(row, f, "REQUIRED_FIELD_MISSING", f"{f} is empty")

        # 2. identifiers
        ids: dict[str, str] = {}
        for f in id_fields:
            raw = values.get(f)
            if _blank(raw):
                continue
            name = normalize_identifier(raw)
            try:
                ids[f] = validate_identifier(name)
            except InvalidIdentifierError:
                err(row, f, "INVALID_IDENTIFIER", f"{f} {raw.strip()!r} is not a valid identifier")
        ids_ok = len(ids) == len(id_fields)

        # 3. enumerations and data type
        sens = values.get("sensitivity_classification")
        if not _blank(sens) and sens.strip().upper() not in SENSITIVITY_LEVELS:
            err(row, "sensitivity_classification", "INVALID_SENSITIVITY_CLASSIFICATION",
                f"sensitivity_classification {sens.strip()!r} is not one of {', '.join(SENSITIVITY_LEVELS)}")
        data_type = values.get("data_type") if is_columns else None
        type_ok = False
        if is_columns:
            nullable = values.get("nullable")
            if not _blank(nullable) and nullable.strip().upper() not in NULLABLE_VALUES:
                err(row, "nullable", "INVALID_NULLABLE_VALUE", f"nullable {nullable.strip()!r} is not YES or NO")
            if not _blank(data_type):
                type_ok = canonical_data_type(data_type) is not None
                if not type_ok:
                    err(row, "data_type", "INVALID_DATA_TYPE", f"{data_type.strip()!r} is not a supported Databricks type")

        if not ids_ok:
            continue

        # 4. duplicates
        key = tuple(ids[f] for f in id_fields)
        dup_field = id_fields[-1]
        if key in seen:
            err(row, dup_field, "DUPLICATE_RECORD", f"{'.'.join(key)} appears more than once in this sheet")
        seen.add(key)

        # 5. existence (first missing level only)
        catalog, schema, table = ids["catalog_name"], ids["schema_name"], ids["table_name"]
        column_name = ids.get("column_name")
        if catalog not in lookup.catalogs():
            err(row, "catalog_name", "CATALOG_NOT_FOUND", f"catalog {catalog} does not exist")
            continue
        if schema not in lookup.schemas(catalog):
            err(row, "schema_name", "SCHEMA_NOT_FOUND", f"schema {catalog}.{schema} does not exist")
            continue
        tbl = lookup.table(catalog, schema, table)
        if tbl is None:
            err(row, "table_name", "TABLE_NOT_FOUND", f"table {catalog}.{schema}.{table} does not exist")
            continue
        col = tbl.column(column_name) if column_name else None
        if column_name and col is None:
            err(row, "column_name", "COLUMN_NOT_FOUND", f"column {tbl.full_name}.{column_name} does not exist")
            continue

        # 6. declared type vs actual type
        if col is not None and type_ok and not same_data_type(data_type, col.data_type):
            err(row, "data_type", "DATA_TYPE_MISMATCH",
                f"declared {data_type.strip()!r} but the column is {col.data_type}")

        # 7. change preview for a clean row
        if len(result.errors) == errors_before:
            definition = values["business_definition"].strip()
            current = col.comment if col is not None else tbl.comment
            changes.append(Change(
                sheet=sheet_name, row=row, object_type="COLUMN" if column_name else "TABLE",
                catalog=catalog, schema=schema, table=table, column=column_name,
                new_comment=definition, current_comment=current,
                change_type="UNCHANGED" if definition == current else "MODIFIED",
                business_name=values["business_name"].strip(),
                sensitivity=values["sensitivity_classification"].strip().upper(),
                data_domain=None if is_columns else values["data_domain"].strip(),
                data_owner=None if is_columns else values["data_owner"].strip(),
            ))
    return changes


def validate_sheets(sheets: dict[str, SheetData], provider: MetadataProvider) -> ValidationResult:
    result = ValidationResult()
    lookup = _CatalogLookup(provider)
    changes: list[Change] = []
    for name, is_columns in ((TABLES_SHEET, False), (COLUMNS_SHEET, True)):
        sheet = sheets.get(name)
        if sheet is None:
            result.errors.append(ValidationError(name, None, None, "MISSING_SHEET", f"worksheet '{name}' is missing"))
            continue
        changes += _validate_sheet(sheet, is_columns, lookup, result)
    result.changes = changes if result.is_valid else None
    return result


def validate_dictionary(path: Path, provider: MetadataProvider) -> ValidationResult:
    """Validate an Excel data dictionary file. A file that cannot be opened yields one INVALID_FILE error."""
    try:
        sheets = read_dictionary(path, (TABLES_SHEET, COLUMNS_SHEET))
    except DictionaryFileError as e:
        return ValidationResult(errors=[ValidationError("", None, None, "INVALID_FILE", str(e))])
    return validate_sheets(sheets, provider)
