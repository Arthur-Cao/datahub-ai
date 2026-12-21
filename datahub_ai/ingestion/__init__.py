"""Data dictionary ingestion: read the Excel template, validate it, compute the change preview."""

from .reader import DictionaryFileError, SheetData, read_dictionary
from .validator import Change, ValidationError, ValidationResult, validate_dictionary, validate_sheets

__all__ = [
    "Change", "DictionaryFileError", "SheetData", "ValidationError", "ValidationResult",
    "read_dictionary", "validate_dictionary", "validate_sheets",
]
