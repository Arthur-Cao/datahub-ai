"""Read a data dictionary workbook into plain rows with their Excel row numbers.

openpyxl is used directly instead of pandas: pandas infers types (e.g. turns
"NO" or blank cells into other values) and loses the original Excel row number,
which every validation error must report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS_PER_SHEET = 10_000


class DictionaryFileError(Exception):
    """The file cannot be read as a data dictionary workbook (not .xlsx, corrupt, too large)."""


@dataclass(frozen=True)
class SheetData:
    name: str
    headers: tuple[str, ...]                                   # trimmed, lower-cased, in sheet order
    rows: tuple[tuple[int, dict[str, str | None]], ...] = field(default=())  # (excel_row, {header: value})


def _cell_to_text(value: object) -> str | None:
    """Convert a cell value to text without guessing: None stays None, numbers keep their digits."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _is_blank(values: dict[str, str | None]) -> bool:
    return all(v is None or not v.strip() for v in values.values())


def read_dictionary(path: Path, sheet_names: tuple[str, ...]) -> dict[str, SheetData]:
    """Return the requested sheets that exist (matched case-insensitively), keyed by canonical name.

    Header row = Excel row 1. Completely blank rows are skipped but row numbering is preserved.
    """
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as e:
        raise DictionaryFileError(f"cannot read file: {e.strerror}") from e
    if size > MAX_FILE_BYTES:
        raise DictionaryFileError(f"file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")

    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except (InvalidFileException, BadZipFile, KeyError, OSError) as e:
        raise DictionaryFileError("file is not a valid .xlsx workbook") from e

    try:
        by_lower = {ws.title.strip().lower(): ws for ws in wb.worksheets}
        result: dict[str, SheetData] = {}
        for wanted in sheet_names:
            ws = by_lower.get(wanted.lower())
            if ws is None:
                continue
            rows_iter = ws.iter_rows(values_only=True)
            header_cells = next(rows_iter, ())
            headers = [(_cell_to_text(h) or "").strip().lower() for h in header_cells]
            rows = []
            for excel_row, cells in enumerate(rows_iter, start=2):
                if excel_row - 1 > MAX_ROWS_PER_SHEET:
                    raise DictionaryFileError(f"sheet {wanted!r} has more than {MAX_ROWS_PER_SHEET} rows")
                values: dict[str, str | None] = {}
                for h, v in zip(headers, cells):
                    if h and h not in values:                # first occurrence of a header wins
                        values[h] = _cell_to_text(v)
                if not _is_blank(values):
                    rows.append((excel_row, values))
            result[wanted] = SheetData(wanted, tuple(h for h in headers if h), tuple(rows))
        return result
    finally:
        wb.close()
