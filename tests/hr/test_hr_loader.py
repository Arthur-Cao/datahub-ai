"""HR hierarchy file validation (Phase 10a, ADR-040): no database needed."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from datahub_ai.hr import read_hr_csv
from datahub_ai.hr.loader import COLUMNS

SAMPLE = Path(__file__).resolve().parents[2] / "sample_data" / "hr_employees.csv"


def _write(tmp_path: Path, rows: list[dict]) -> Path:
    path = tmp_path / "hr.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({"full_name": "A B", "email": "a@example.com", "department": "D", "job_title": "T",
                        "user_id": "", "is_department_head": "False", **r})
    return path


def test_reads_the_sample_hierarchy():
    rows = read_hr_csv(SAMPLE)
    assert len(rows) == 51
    ceo = next(r for r in rows if r["reports_to"] is None)
    assert ceo["employee_id"] == "E000" and ceo["user_id"] is None and ceo["is_department_head"] is True


@pytest.mark.parametrize("rows, message", [
    ([{"employee_id": "E000"}, {"employee_id": "E001", "reports_to": "E000"}, {"employee_id": "E001", "reports_to": "E000"}],
     "duplicate employee_id"),
    ([{"employee_id": "E000"}, {"employee_id": "E001", "reports_to": "E999"}], "unknown employees"),
    ([{"employee_id": "E000"}, {"employee_id": "E001"}], "exactly one root"),
    ([{"employee_id": "E000"}, {"employee_id": "E001", "reports_to": "E002"}, {"employee_id": "E002", "reports_to": "E001"}],
     "reporting cycle"),
    ([{"employee_id": "E000", "user_id": "U001"}, {"employee_id": "E001", "reports_to": "E000", "user_id": "U001"}],
     "more than one employee"),
    ([{"employee_id": "E000", "is_department_head": "maybe"}], "True or False"),
])
def test_rejects_an_invalid_hierarchy(tmp_path, rows, message):
    with pytest.raises(ValueError, match=message):
        read_hr_csv(_write(tmp_path, rows))
