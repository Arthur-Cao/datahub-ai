"""Unit tests for the workbook reader, data types and edge cases not covered by the validation cases."""

from __future__ import annotations

import pytest
from openpyxl import Workbook

from datahub_ai.ingestion import read_dictionary, validate_dictionary
from datahub_ai.ingestion import reader as reader_module
from datahub_ai.ingestion.data_types import canonical_data_type, same_data_type
from datahub_ai.ingestion.validator import COLUMN_FIELDS, TABLE_FIELDS

GOOD_TABLE = ["ecommerce_dev", "sales", "customer_order", "Customer Order", "New text.", "Sales",
              "Sales Analytics Team", "INTERNAL"]
GOOD_COLUMN = ["ecommerce_dev", "sales", "customer_order", "order_id", "BIGINT", "Order ID", "New text.",
               "INTERNAL", "NO"]


def make_workbook(path, tables=None, columns=None, extra_sheet=False, table_title="tables"):
    wb = Workbook()
    wb.remove(wb.active)
    if tables is not None:
        ws = wb.create_sheet(table_title)
        for r in tables:
            ws.append(r)
    if columns is not None:
        ws = wb.create_sheet("columns")
        for r in columns:
            ws.append(r)
    if extra_sheet:
        wb.create_sheet("instructions").append(["ignored"])
    wb.save(path)
    return path


# --------------------------------------------------------------------------- data types

@pytest.mark.parametrize("raw, canonical", [
    # rule 1: data types are upper-cased and spaces removed, so " Big Int " is BIGINT
    ("string", "STRING"), (" Big Int ", "BIGINT"), ("bigint", "BIGINT"), ("integer", "INT"),
    ("decimal(18, 2)", "DECIMAL(18,2)"), ("DECIMAL", "DECIMAL(10,0)"), ("numeric(5,2)", "DECIMAL(5,2)"),
    ("DECIMAL(38,38)", "DECIMAL(38,38)"), ("DECIMAL(40,2)", None), ("DECIMAL(5,6)", None), ("DECIMAL(0,0)", None),
    ("VARCHAR(50)", "VARCHAR(50)"), ("VARCHAR", None), ("VARCHAR2(50)", None), ("NUMBER", None),
    ("ARRAY<STRING>", None), ("timestamp_ntz", "TIMESTAMP_NTZ"), ("", None),
])
def test_canonical_data_type(raw, canonical):
    assert canonical_data_type(raw) == canonical


def test_same_data_type():
    assert same_data_type("integer", "INT")
    assert same_data_type("decimal(18, 2)", "DECIMAL(18,2)")
    assert not same_data_type("DECIMAL(18,2)", "DECIMAL(18,3)")
    assert not same_data_type("NUMBER", "NUMBER")       # invalid types are never "the same"


# --------------------------------------------------------------------------- reader

def test_reader_keeps_excel_row_numbers_and_skips_blank_rows(tmp_path):
    path = make_workbook(tmp_path / "d.xlsx",
                         tables=[TABLE_FIELDS, GOOD_TABLE, [None] * 8, ["  "] + [None] * 7, GOOD_TABLE],
                         columns=[COLUMN_FIELDS], extra_sheet=True)
    sheets = read_dictionary(path, ("tables", "columns"))
    assert [r for r, _ in sheets["tables"].rows] == [2, 5]
    assert sheets["columns"].rows == ()


def test_reader_matches_sheet_names_case_insensitively_and_normalises_headers(tmp_path):
    headers = [f"  {h.upper()} " for h in TABLE_FIELDS]
    path = make_workbook(tmp_path / "d.xlsx", tables=[headers, GOOD_TABLE], columns=[COLUMN_FIELDS],
                         table_title=" Tables ")
    sheets = read_dictionary(path, ("tables", "columns"))
    assert sheets["tables"].headers == TABLE_FIELDS
    assert sheets["tables"].rows[0][1]["table_name"] == "customer_order"


def test_reader_converts_cells_without_guessing(tmp_path):
    row = list(GOOD_COLUMN)
    row[8] = True          # a boolean typed into "nullable"
    row[6] = 12.0          # a number typed into "business_definition"
    path = make_workbook(tmp_path / "d.xlsx", tables=[TABLE_FIELDS], columns=[COLUMN_FIELDS, row])
    values = read_dictionary(path, ("columns",))["columns"].rows[0][1]
    assert values["nullable"] == "TRUE" and values["business_definition"] == "12"


@pytest.mark.parametrize("content", [b"not a zip file", b"PK\x03\x04broken"])
def test_non_xlsx_file_gives_invalid_file_error(tmp_path, baseline_provider, content):
    path = tmp_path / "fake.xlsx"
    path.write_bytes(content)
    result = validate_dictionary(path, baseline_provider)
    assert [e.code for e in result.errors] == ["INVALID_FILE"] and result.changes is None


def test_missing_file_gives_invalid_file_error(tmp_path, baseline_provider):
    result = validate_dictionary(tmp_path / "nope.xlsx", baseline_provider)
    assert [e.code for e in result.errors] == ["INVALID_FILE"]


def test_size_and_row_limits(tmp_path, baseline_provider, monkeypatch):
    path = make_workbook(tmp_path / "d.xlsx", tables=[TABLE_FIELDS, GOOD_TABLE, GOOD_TABLE], columns=[COLUMN_FIELDS])
    monkeypatch.setattr(reader_module, "MAX_ROWS_PER_SHEET", 1)
    assert [e.code for e in validate_dictionary(path, baseline_provider).errors] == ["INVALID_FILE"]
    monkeypatch.setattr(reader_module, "MAX_ROWS_PER_SHEET", 10_000)
    monkeypatch.setattr(reader_module, "MAX_FILE_BYTES", 10)
    assert "larger than" in validate_dictionary(path, baseline_provider).errors[0].message


# --------------------------------------------------------------------------- validator edge cases

def test_both_sheets_missing(tmp_path, baseline_provider):
    path = make_workbook(tmp_path / "d.xlsx", extra_sheet=True)
    codes = sorted((e.sheet, e.code) for e in validate_dictionary(path, baseline_provider).errors)
    assert codes == [("columns", "MISSING_SHEET"), ("tables", "MISSING_SHEET")]


def test_extra_columns_are_ignored_and_definition_is_trimmed(tmp_path, baseline_provider):
    path = make_workbook(tmp_path / "d.xlsx",
                         tables=[list(TABLE_FIELDS) + ["notes"], GOOD_TABLE[:4] + ["  New text.  "] + GOOD_TABLE[5:] + ["x"]],
                         columns=[COLUMN_FIELDS])
    result = validate_dictionary(path, baseline_provider)
    assert result.is_valid
    assert result.changes[0].new_comment == "New text." and result.changes[0].change_type == "MODIFIED"


def test_identifier_normalisation_in_change_preview(tmp_path, baseline_provider):
    row = list(GOOD_COLUMN)
    row[:4] = [" ECOMMERCE_DEV", "Sales ", "Customer_Order", " ORDER_ID "]
    path = make_workbook(tmp_path / "d.xlsx", tables=[TABLE_FIELDS], columns=[COLUMN_FIELDS, row])
    change = validate_dictionary(path, baseline_provider).changes[0]
    assert change.full_name == "ecommerce_dev.sales.customer_order.order_id"
    assert change.object_type == "COLUMN"


def test_one_row_can_have_several_errors(tmp_path, baseline_provider):
    row = list(GOOD_COLUMN)
    row[4], row[7], row[8] = "NUMBER", "SECRET", "MAYBE"
    path = make_workbook(tmp_path / "d.xlsx", tables=[TABLE_FIELDS], columns=[COLUMN_FIELDS, row])
    codes = sorted(e.code for e in validate_dictionary(path, baseline_provider).errors)
    assert codes == ["INVALID_DATA_TYPE", "INVALID_NULLABLE_VALUE", "INVALID_SENSITIVITY_CLASSIFICATION"]
