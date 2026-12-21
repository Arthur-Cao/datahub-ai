"""Dataset A: the complete ("gold") business data dictionary as an Excel template."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .catalog_spec import CATALOG_NAME, SENSITIVITY_LEVELS, TABLES
from .common import COLUMN_FIELDS, COLUMNS_SHEET, TABLE_FIELDS, TABLES_SHEET, write_xlsx


def table_rows() -> list[dict]:
    return [
        {
            "catalog_name": CATALOG_NAME,
            "schema_name": t.schema,
            "table_name": t.name,
            "business_name": t.business_name,
            "business_definition": t.definition,
            "data_domain": t.domain,
            "data_owner": t.owner,
            "sensitivity_classification": t.sensitivity,
        }
        for t in TABLES
    ]


def column_rows() -> list[dict]:
    return [
        {
            "catalog_name": CATALOG_NAME,
            "schema_name": t.schema,
            "table_name": t.name,
            "column_name": c.name,
            "data_type": c.data_type,
            "business_name": c.business_name,
            "business_definition": c.definition,
            "sensitivity_classification": c.sensitivity,
            "nullable": "YES" if c.nullable else "NO",
        }
        for t in TABLES
        for c in t.columns
    ]


def instructions_frame() -> pd.DataFrame:
    rows = [
        ("tables sheet", "One row per table. All fields are required."),
        ("columns sheet", "One row per column. All fields are required."),
        ("catalog_name / schema_name / table_name / column_name",
         "Must match an existing Unity Catalog object (lower-case letters, digits and underscores)."),
        ("data_type", "Databricks data type, e.g. STRING, BIGINT, INT, DECIMAL(18,2), DATE, TIMESTAMP, BOOLEAN."),
        ("business_definition", "Plain-English meaning of the object. Published as the Unity Catalog COMMENT."),
        ("sensitivity_classification", "One of: " + ", ".join(SENSITIVITY_LEVELS) + "."),
        ("nullable", "YES or NO."),
        ("Approval", "Uploaded definitions are validated and must be approved by a Data Governance Officer "
                     "before they are published to Unity Catalog."),
    ]
    return pd.DataFrame(rows, columns=["field", "guidance"])


def generate(output_dir: Path) -> Path:
    path = output_dir / "data_dictionary.xlsx"
    write_xlsx(
        {
            TABLES_SHEET: pd.DataFrame(table_rows(), columns=TABLE_FIELDS),
            COLUMNS_SHEET: pd.DataFrame(column_rows(), columns=COLUMN_FIELDS),
            "instructions": instructions_frame(),
        },
        path,
    )
    return path
