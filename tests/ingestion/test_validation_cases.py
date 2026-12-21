"""The validator must reproduce sample_data/validation_cases/expected_results.json exactly."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from datahub_ai.ingestion import validate_dictionary
from datahub_ai.ingestion.validator import COLUMN_FIELDS, TABLE_FIELDS
from scripts.synthetic_data import common
from scripts.synthetic_data.gen_validation_cases import ERROR_CODES

SAMPLE_DATA = Path(__file__).resolve().parents[2] / "sample_data"
VALIDATION_CASES = SAMPLE_DATA / "validation_cases"
MANIFEST = json.loads((VALIDATION_CASES / "expected_results.json").read_text(encoding="utf-8"))
CASES = MANIFEST["cases"]


def test_template_fields_match_the_generator():
    """The library defines the template contract; the synthetic data must follow it."""
    assert TABLE_FIELDS == tuple(common.TABLE_FIELDS)
    assert COLUMN_FIELDS == tuple(common.COLUMN_FIELDS)


@pytest.mark.parametrize("case", CASES, ids=[c["file"] for c in CASES])
def test_validation_case(case, baseline_provider):
    result = validate_dictionary(VALIDATION_CASES / case["file"], baseline_provider)

    actual_errors = Counter((e.sheet, e.row, e.field, e.code) for e in result.errors)
    expected_errors = Counter((e["sheet"], e["row"], e["field"], e["code"]) for e in case["expected_errors"])
    assert actual_errors == expected_errors
    assert result.is_valid == case["expected_valid"]

    if case["expected_changes"] is None:
        assert result.changes is None
    else:
        actual = [(c.sheet, c.row, c.full_name, c.change_type) for c in result.changes]
        expected = [(c["sheet"], c["row"], c["object"], c["change_type"]) for c in case["expected_changes"]]
        assert sorted(actual) == sorted(expected)


def test_every_reported_code_is_documented(baseline_provider):
    for case in CASES:
        for e in validate_dictionary(VALIDATION_CASES / case["file"], baseline_provider).errors:
            assert e.code in ERROR_CODES and e.message


def test_gold_dictionary_is_unchanged_against_baseline(baseline_provider):
    result = validate_dictionary(SAMPLE_DATA / "data_dictionary.xlsx", baseline_provider)
    assert result.is_valid, result.errors[:5]
    assert len(result.changes) == 16 + 233
    assert {c.change_type for c in result.changes} == {"UNCHANGED"}


def test_gold_dictionary_is_all_modified_against_empty_catalog(empty_provider):
    result = validate_dictionary(SAMPLE_DATA / "data_dictionary.xlsx", empty_provider)
    assert result.is_valid
    assert len(result.changes) == 249
    assert {c.change_type for c in result.changes} == {"MODIFIED"}
    assert all(c.current_comment is None for c in result.changes)
