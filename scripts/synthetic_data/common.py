"""Shared constants and deterministic file writers for synthetic data generation.

Reproducibility rule: the same seed must produce byte-identical files. Two things
normally break this and are handled here:
  * "now" -- every generator uses the fixed REFERENCE_TIME instead of the clock;
  * .xlsx files -- an .xlsx is a zip archive whose entries and docProps carry the
    current time, so the archive is rewritten with fixed timestamps and the line
    breaks in its XML entries are normalised to LF (openpyxl writes CRLF on Windows).
The deflated bytes of an .xlsx still depend on the zlib build (zlib-ng in CPython 3.14
on Windows, system zlib on Linux), so .xlsx files are byte-identical only on the same
build; tests compare their decompressed entries (tests/data/test_synthetic_data.py).
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

# Fixed "current time" of the synthetic world (UTC). Never use datetime.now() in generators.
REFERENCE_TIME = datetime(2026, 12, 1, 0, 0, 0)
ACTIVITY_WINDOW_DAYS = 180

DEFAULT_SEED = 42

# Each generator gets an independent random stream derived from the master seed, so
# changing one generator does not change the output of the others.
STREAM_USERS = 1
STREAM_ACTIVITY = 2
STREAM_APPROVALS = 3

APP_ROLES = ("Business User", "Data Engineer", "Data Governance Officer", "Administrator")

TABLE_FIELDS = [
    "catalog_name", "schema_name", "table_name", "business_name", "business_definition",
    "data_domain", "data_owner", "sensitivity_classification",
]
COLUMN_FIELDS = [
    "catalog_name", "schema_name", "table_name", "column_name", "data_type", "business_name",
    "business_definition", "sensitivity_classification", "nullable",
]
TABLES_SHEET = "tables"
COLUMNS_SHEET = "columns"

_FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
_FIXED_DOC_TIME = "2026-12-01T00:00:00Z"


def make_rng(seed: int, stream: int) -> np.random.Generator:
    return np.random.default_rng([seed, stream])


def iso_utc(ts: datetime) -> str:
    """Format a naive UTC datetime as ISO-8601 with a Z suffix (PostgreSQL-friendly)."""
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def business_hours_timestamp(rng: np.random.Generator, day: datetime) -> datetime:
    """Random time on `day`, concentrated in office hours (08:00-19:00)."""
    hour = int(rng.choice(np.arange(24), p=_HOUR_WEIGHTS))
    return day.replace(hour=hour, minute=int(rng.integers(0, 60)), second=int(rng.integers(0, 60)))


_raw_hours = np.array([0.2] * 7 + [1, 3, 5, 5, 4, 3, 4, 5, 5, 4, 3, 2] + [0.6] * 5, dtype=float)
_HOUR_WEIGHTS = _raw_hours / _raw_hours.sum()


def random_past_day(rng: np.random.Generator, max_days: int, min_days: int = 1,
                    weekday_bias: float = 0.8) -> datetime:
    """A day within [REFERENCE_TIME - max_days, REFERENCE_TIME - min_days], favouring weekdays."""
    while True:
        day = REFERENCE_TIME - timedelta(days=int(rng.integers(min_days, max_days + 1)))
        if day.weekday() < 5 or rng.random() > weekday_bias:
            return day


# --------------------------------------------------------------------------- writers

def write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, lineterminator="\n", encoding="utf-8")


def write_jsonl(records: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def write_json(obj: object, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def write_xlsx(sheets: dict[str, pd.DataFrame], path: Path) -> None:
    """Write DataFrames to an .xlsx file deterministically (no clock-dependent bytes)."""
    wb = Workbook()
    wb.remove(wb.active)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F4E78")

    for sheet_name, df in sheets.items():
        ws = wb.create_sheet(sheet_name)
        ws.append(list(df.columns))
        for row in df.itertuples(index=False):
            ws.append([None if (v is None or (isinstance(v, float) and np.isnan(v))) else v for v in row])
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
        ws.freeze_panes = "A2"
        for idx, column in enumerate(df.columns, start=1):
            longest = max([len(str(column))] + [len(str(v)) for v in df[column].head(200) if v is not None])
            ws.column_dimensions[ws.cell(1, idx).column_letter].width = min(max(12, longest + 2), 80)

    wb.properties.creator = "DataHub AI synthetic data generator"
    wb.properties.lastModifiedBy = "DataHub AI synthetic data generator"
    wb.properties.created = REFERENCE_TIME
    wb.properties.modified = REFERENCE_TIME

    buffer = io.BytesIO()
    wb.save(buffer)
    path.parent.mkdir(parents=True, exist_ok=True)
    _rewrite_zip_deterministically(buffer.getvalue(), path)


def _rewrite_zip_deterministically(data: bytes, path: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as src, \
            zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            content = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                text = content.decode("utf-8")
                for tag in ("dcterms:created", "dcterms:modified"):
                    text = re.sub(rf"(<{tag}[^>]*>)[^<]*(</{tag}>)", rf"\g<1>{_FIXED_DOC_TIME}\g<2>", text)
                content = text.encode("utf-8")
            if info.filename.endswith(".xml"):
                # openpyxl on Windows writes a line break inside a cell value as CRLF, on Linux as LF. XML parsers
                # read both as LF (XML 1.0 end-of-line handling), so normalising changes no value, only the bytes.
                content = content.replace(b"\r\n", b"\n")
            entry = zipfile.ZipInfo(info.filename, date_time=_FIXED_ZIP_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            dst.writestr(entry, content)
