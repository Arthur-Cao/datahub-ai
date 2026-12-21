"""Dataset E: valid and invalid data dictionary files plus their expected validation results.

Each case is an .xlsx file in the same format as data_dictionary.xlsx. expected_results.json
lists, for every file, the errors the Phase 2 validator must report (sheet, Excel row,
field, error code) and, for valid files, the expected change type of every row.

Baseline assumption: the "current" Unity Catalog comment of every object equals its
definition in catalog_spec (i.e. the gold dictionary has already been published).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .catalog_spec import CATALOG_NAME, get_table
from .common import COLUMN_FIELDS, COLUMNS_SHEET, TABLE_FIELDS, TABLES_SHEET, write_json, write_xlsx

ERROR_CODES = {
    "MISSING_SHEET": "A required worksheet (tables or columns) is missing.",
    "MISSING_REQUIRED_HEADER": "A required column header is missing from a worksheet.",
    "REQUIRED_FIELD_MISSING": "A required field is empty or whitespace only.",
    "MISSING_BUSINESS_DEFINITION": "business_definition is empty or whitespace only.",
    "INVALID_IDENTIFIER": "Catalog, schema, table or column name contains characters other than "
                          "letters, digits and underscores (after trimming and lower-casing).",
    "CATALOG_NOT_FOUND": "The catalog does not exist in Unity Catalog.",
    "SCHEMA_NOT_FOUND": "The schema does not exist in the catalog.",
    "TABLE_NOT_FOUND": "The table does not exist in the schema.",
    "COLUMN_NOT_FOUND": "The column does not exist in the table.",
    "DUPLICATE_RECORD": "The same object appears more than once in a sheet (identifiers compared after "
                        "trimming and lower-casing). Reported on every occurrence after the first.",
    "INVALID_DATA_TYPE": "data_type is not a valid Databricks data type.",
    "DATA_TYPE_MISMATCH": "data_type is valid but differs from the column's actual data type.",
    "INVALID_SENSITIVITY_CLASSIFICATION": "sensitivity_classification is not PUBLIC, INTERNAL, CONFIDENTIAL or RESTRICTED.",
    "INVALID_NULLABLE_VALUE": "nullable is not YES or NO.",
}

CHANGE_TYPES = {
    "MODIFIED": "Definition differs from the current Unity Catalog comment; a change request will be created.",
    "UNCHANGED": "Definition equals the current comment; the row is skipped (not an error).",
}

VALIDATION_RULES = [
    "Identifiers are trimmed and lower-cased before validation; data types are upper-cased and spaces removed.",
    "Completely blank rows are ignored and produce no error.",
    "Row numbers are Excel row numbers: the header is row 1, the first data row is row 2.",
    "Existence checks are skipped for a row whose identifiers are missing or invalid.",
    "When an object does not exist, only the first missing level is reported "
    "(CATALOG_NOT_FOUND, then SCHEMA_NOT_FOUND, then TABLE_NOT_FOUND, then COLUMN_NOT_FOUND).",
    "File-level errors (MISSING_SHEET, MISSING_REQUIRED_HEADER) stop row-level validation of that sheet.",
]


def t_row(schema: str, table: str, **overrides) -> dict:
    t = get_table(schema, table)
    row = {
        "catalog_name": CATALOG_NAME, "schema_name": schema, "table_name": table,
        "business_name": t.business_name, "business_definition": t.definition, "data_domain": t.domain,
        "data_owner": t.owner, "sensitivity_classification": t.sensitivity,
    }
    row.update(overrides)
    return row


def c_row(schema: str, table: str, column: str, **overrides) -> dict:
    c = get_table(schema, table).column(column)
    row = {
        "catalog_name": CATALOG_NAME, "schema_name": schema, "table_name": table, "column_name": column,
        "data_type": c.data_type, "business_name": c.business_name, "business_definition": c.definition,
        "sensitivity_classification": c.sensitivity, "nullable": "YES" if c.nullable else "NO",
    }
    row.update(overrides)
    return row


def raw_c_row(schema, table, column, data_type="STRING", definition="Fictional definition.", **overrides) -> dict:
    """A column row for an object that is NOT in the spec (used for negative cases)."""
    row = {
        "catalog_name": CATALOG_NAME, "schema_name": schema, "table_name": table, "column_name": column,
        "data_type": data_type, "business_name": "Test Field", "business_definition": definition,
        "sensitivity_classification": "INTERNAL", "nullable": "YES",
    }
    row.update(overrides)
    return row


BLANK_TABLE_ROW = {f: None for f in TABLE_FIELDS}
BLANK_COLUMN_ROW = {f: None for f in COLUMN_FIELDS}


class Case:
    def __init__(self, file: str, scenarios: list[str], description: str):
        self.file = file
        self.scenarios = scenarios
        self.description = description
        self.tables: list[dict] = []
        self.columns: list[dict] = []
        self.errors: list[dict] = []
        self.changes: list[dict] = []
        self.sheets_override: dict[str, pd.DataFrame] | None = None

    def _add(self, rows, sheet, row, errors, change):
        rows.append(row)
        excel_row = len(rows) + 1
        for field, code in errors:
            self.errors.append({"sheet": sheet, "row": excel_row, "field": field, "code": code})
        if change:
            obj = ".".join(str(row[k]) for k in ("catalog_name", "schema_name", "table_name", "column_name") if k in row)
            self.changes.append({"sheet": sheet, "row": excel_row, "object": obj, "change_type": change})

    def table(self, row, *errors, change=None):
        self._add(self.tables, TABLES_SHEET, row, errors, change)
        return self

    def column(self, row, *errors, change=None):
        self._add(self.columns, COLUMNS_SHEET, row, errors, change)
        return self

    def sheets(self) -> dict[str, pd.DataFrame]:
        if self.sheets_override is not None:
            return self.sheets_override
        return {
            TABLES_SHEET: pd.DataFrame(self.tables, columns=TABLE_FIELDS),
            COLUMNS_SHEET: pd.DataFrame(self.columns, columns=COLUMN_FIELDS),
        }

    def expected(self) -> dict:
        valid = not self.errors
        return {
            "file": self.file,
            "scenarios": self.scenarios,
            "description": self.description,
            "expected_valid": valid,
            "expected_errors": self.errors,
            "expected_changes": self.changes if valid else None,
        }


def build_cases() -> list[Case]:
    cases: list[Case] = []

    # ---- valid: modified comments
    c = Case("valid_modified_comments.xlsx", ["modified_comments"],
             "All rows are valid and every definition differs from the current comment.")
    c.table(t_row("sales", "customer_order", business_definition=(
        "Header-level record of every customer order with status, channel and totals. "
        "One row per order, including cancelled orders.")), change="MODIFIED")
    c.column(c_row("sales", "customer_order", "order_amount", business_definition=(
        "Final amount the customer pays for the order (subtotal - discounts + tax + shipping fee), "
        "in the order currency.")), change="MODIFIED")
    c.column(c_row("sales", "customer_order", "order_status", business_definition=(
        "Latest fulfilment status of the order. Allowed values: PENDING, PAID, SHIPPED, DELIVERED, "
        "CANCELLED, RETURNED.")), change="MODIFIED")
    c.column(c_row("sales", "customer_order", "sales_channel", business_definition=(
        "Channel used to place the order: WEB, MOBILE_APP or MARKETPLACE (third-party platforms).")),
        change="MODIFIED")
    cases.append(c)

    # ---- valid: unchanged comments
    c = Case("valid_unchanged_comments.xlsx", ["unchanged_comments"],
             "All rows are valid and identical to the current comments, so every row is UNCHANGED.")
    pc = get_table("product", "product_category")
    c.table(t_row("product", "product_category"), change="UNCHANGED")
    for col in pc.columns:
        c.column(c_row("product", "product_category", col.name), change="UNCHANGED")
    cases.append(c)

    # ---- valid: single quotes
    c = Case("valid_single_quotes.xlsx", ["single_quotes", "modified_comments"],
             "Definitions contain single quotes. They are valid; the publisher must escape them "
             "with a backslash (' becomes \\', and \\ becomes \\\\) before building COMMENT statements. "
             "Doubling the quote ('') is wrong in Databricks SQL: adjacent literals are concatenated "
             "and the quote is silently lost.")
    c.table(t_row("sales", "refund_history", business_definition=(
        "History of each customer's refund requests, including reason, amount and the refund's status.")),
        change="MODIFIED")
    c.column(c_row("customer", "customer_info", "loyalty_tier", business_definition=(
        "Customer's current loyalty tier; 'PLATINUM' is the highest tier and 'BRONZE' the entry tier.")),
        change="MODIFIED")
    c.column(c_row("sales", "refund_history", "refund_reason_description", business_definition=(
        "Free-text reason, e.g. 'Item arrived damaged'. The customer's own words are kept as entered.")),
        change="MODIFIED")
    c.column(c_row("sales", "refund_history", "refund_method", business_definition=(
        "How the money is returned: 'ORIGINAL_PAYMENT', 'STORE_CREDIT' or 'BANK_TRANSFER'.")),
        change="MODIFIED")
    cases.append(c)

    # ---- valid: special characters in definitions
    c = Case("valid_special_characters.xlsx", ["special_characters", "modified_comments"],
             "Definitions contain symbols, Unicode, a backslash, a line break and SQL-like text. All are "
             "valid business text and must be stored literally, never executed.")
    c.column(c_row("sales", "customer_order", "tax_amount", business_definition=(
        "Sales tax (≥ 0.00) on the order — includes 9% GST & service charges; see <Tax Policy>.")),
        change="MODIFIED")
    c.column(c_row("finance", "financial_summary", "gross_margin_pct", business_definition=(
        "Gross margin as a percentage (0-100 %). The value \"N/A\" is never used.")), change="MODIFIED")
    c.column(c_row("inventory", "stock_movement", "reference_id", business_definition=(
        "Source document identifier. Legacy exports use a backslash separator, e.g. PO\\2026\\0001.")),
        change="MODIFIED")
    c.column(c_row("finance", "payment_history", "failure_reason", business_definition=(
        "Gateway failure reason; DROP TABLE payment_history; -- text like this must be stored as plain text.")),
        change="MODIFIED")
    c.column(c_row("product", "product_info", "product_description", business_definition=(
        "Marketing description of the product.\nSupports Unicode such as café, naïve and 中文.")),
        change="MODIFIED")
    cases.append(c)

    # ---- invalid: special characters in identifiers
    c = Case("invalid_special_characters_in_identifiers.xlsx", ["special_characters"],
             "Object names containing spaces, hyphens or SQL fragments are rejected as INVALID_IDENTIFIER.")
    c.column(c_row("sales", "customer_order", "order_amount"))
    c.column(c_row("sales", "customer_order", "order_amount", column_name="order-amount"),
             ("column_name", "INVALID_IDENTIFIER"))
    c.column(c_row("sales", "customer_order", "order_status", table_name="customer order"),
             ("table_name", "INVALID_IDENTIFIER"))
    c.column(c_row("sales", "customer_order", "order_date", column_name="order_date; DROP TABLE customer_order"),
             ("column_name", "INVALID_IDENTIFIER"))
    c.table(t_row("sales", "customer_order", schema_name="sales$"), ("schema_name", "INVALID_IDENTIFIER"))
    cases.append(c)

    # ---- invalid: non-existent tables / schema / catalog
    c = Case("invalid_nonexistent_tables.xlsx", ["non_existent_tables"],
             "References to a catalog, schema or table that does not exist.")
    c.table(t_row("customer", "customer_info"))
    c.table(t_row("customer", "customer_info", table_name="customer_loyalty"), ("table_name", "TABLE_NOT_FOUND"))
    c.table(t_row("sales", "customer_order", catalog_name="ecommerce_prod"), ("catalog_name", "CATALOG_NOT_FOUND"))
    c.column(raw_c_row("sales", "order_header", "order_id", data_type="BIGINT"), ("table_name", "TABLE_NOT_FOUND"))
    c.column(raw_c_row("marketing", "campaign", "campaign_id", data_type="BIGINT"), ("schema_name", "SCHEMA_NOT_FOUND"))
    c.column(c_row("sales", "order_details", "quantity"))
    cases.append(c)

    # ---- invalid: non-existent columns
    c = Case("invalid_nonexistent_columns.xlsx", ["non_existent_columns"],
             "Columns that do not exist in otherwise valid tables.")
    c.column(c_row("customer", "customer_info", "customer_code"))
    c.column(raw_c_row("customer", "customer_info", "customer_nickname"), ("column_name", "COLUMN_NOT_FOUND"))
    c.column(raw_c_row("sales", "customer_order", "order_total", data_type="DECIMAL(18,2)"),
             ("column_name", "COLUMN_NOT_FOUND"))
    c.column(c_row("sales", "customer_order", "order_number"))
    cases.append(c)

    # ---- invalid: duplicates
    c = Case("invalid_duplicate_records.xlsx", ["duplicate_records"],
             "The same table or column appears more than once, including a variant that differs only by case "
             "and surrounding spaces.")
    c.table(t_row("finance", "payment_history"))
    c.table(t_row("finance", "payment_history", business_definition="Payments made by customers."),
            ("table_name", "DUPLICATE_RECORD"))
    c.column(c_row("finance", "payment_history", "payment_amount"))
    c.column(c_row("finance", "payment_history", "payment_status"))
    c.column(c_row("finance", "payment_history", "payment_amount"), ("column_name", "DUPLICATE_RECORD"))
    c.column(c_row("finance", "payment_history", "payment_status", column_name=" Payment_Status "),
             ("column_name", "DUPLICATE_RECORD"))
    cases.append(c)

    # ---- invalid: missing definitions
    c = Case("invalid_missing_definitions.xlsx", ["missing_business_definitions"],
             "business_definition is empty or whitespace only.")
    c.table(t_row("product", "product_info", business_definition=None),
            ("business_definition", "MISSING_BUSINESS_DEFINITION"))
    c.column(c_row("product", "product_info", "sku"))
    c.column(c_row("product", "product_info", "brand_name", business_definition=None),
             ("business_definition", "MISSING_BUSINESS_DEFINITION"))
    c.column(c_row("product", "product_info", "list_price", business_definition="   "),
             ("business_definition", "MISSING_BUSINESS_DEFINITION"))
    cases.append(c)

    # ---- invalid: data types
    c = Case("invalid_data_types.xlsx", ["invalid_data_types"],
             "Non-Databricks data types, an out-of-range DECIMAL precision and a type that does not match the "
             "actual column. Lower-case or spaced variants of the correct type are valid.")
    c.column(c_row("customer", "customer_info", "email_address", data_type="VARCHAR2(50)"),
             ("data_type", "INVALID_DATA_TYPE"))
    c.column(c_row("sales", "order_details", "quantity", data_type="NUMBER"), ("data_type", "INVALID_DATA_TYPE"))
    c.column(c_row("sales", "order_details", "unit_price", data_type="DECIMAL(40,2)"),
             ("data_type", "INVALID_DATA_TYPE"))
    c.column(c_row("customer", "customer_info", "customer_code", data_type="INT"), ("data_type", "DATA_TYPE_MISMATCH"))
    c.column(c_row("product", "product_info", "product_name", data_type="string"))
    c.column(c_row("product", "product_info", "list_price", data_type="decimal(18, 2)"))
    cases.append(c)

    # ---- invalid: empty values
    c = Case("invalid_empty_values.xlsx", ["empty_values"],
             "Required fields left empty, invalid enumerated values and a fully blank row (which is ignored).")
    c.table(t_row("logistics", "warehouse_info", data_owner=None), ("data_owner", "REQUIRED_FIELD_MISSING"))
    c.table(t_row("logistics", "shipment_details", sensitivity_classification="SECRET"),
            ("sensitivity_classification", "INVALID_SENSITIVITY_CLASSIFICATION"))
    c.column(c_row("logistics", "warehouse_info", "warehouse_code", schema_name=None),
             ("schema_name", "REQUIRED_FIELD_MISSING"))
    c.column(c_row("logistics", "warehouse_info", "warehouse_name", table_name="   "),
             ("table_name", "REQUIRED_FIELD_MISSING"))
    c.column(dict(BLANK_COLUMN_ROW))
    c.column(c_row("logistics", "warehouse_info", "city", data_type=None), ("data_type", "REQUIRED_FIELD_MISSING"))
    c.column(c_row("logistics", "warehouse_info", "country_code", nullable=None), ("nullable", "REQUIRED_FIELD_MISSING"))
    c.column(c_row("logistics", "warehouse_info", "latitude", nullable="MAYBE"), ("nullable", "INVALID_NULLABLE_VALUE"))
    c.column(c_row("logistics", "warehouse_info", "longitude"))
    cases.append(c)

    # ---- invalid: file structure
    c = Case("invalid_missing_sheet.xlsx", ["file_format"], "The columns worksheet is missing.")
    c.sheets_override = {TABLES_SHEET: pd.DataFrame([t_row("sales", "customer_order")], columns=TABLE_FIELDS)}
    c.errors.append({"sheet": COLUMNS_SHEET, "row": None, "field": None, "code": "MISSING_SHEET"})
    cases.append(c)

    c = Case("invalid_missing_header.xlsx", ["file_format"],
             "The columns worksheet has no business_definition header.")
    fields = [f for f in COLUMN_FIELDS if f != "business_definition"]
    c.sheets_override = {
        TABLES_SHEET: pd.DataFrame([t_row("sales", "customer_order")], columns=TABLE_FIELDS),
        COLUMNS_SHEET: pd.DataFrame([c_row("sales", "customer_order", "order_amount")], columns=fields),
    }
    c.errors.append({"sheet": COLUMNS_SHEET, "row": 1, "field": "business_definition", "code": "MISSING_REQUIRED_HEADER"})
    cases.append(c)

    return cases


def generate(output_dir: Path) -> Path:
    case_dir = output_dir / "validation_cases"
    cases = build_cases()
    for case in cases:
        write_xlsx(case.sheets(), case_dir / case.file)
    manifest_path = case_dir / "expected_results.json"
    write_json({
        "baseline": "Current Unity Catalog comments are assumed to equal the definitions in "
                    "scripts/synthetic_data/catalog_spec.py.",
        "rules": VALIDATION_RULES,
        "error_codes": ERROR_CODES,
        "change_types": CHANGE_TYPES,
        "cases": [case.expected() for case in cases],
    }, manifest_path)
    return manifest_path
