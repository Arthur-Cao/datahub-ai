"""Unity Catalog metadata access.

`MetadataProvider` is the interface; `MockMetadataProvider` is a local, file-based
**simulation** of Unity Catalog. A real Databricks provider is planned, not implemented.
"""

from .identifiers import (InvalidIdentifierError, escape_string_literal, normalize_identifier,
                          quote_identifier, qualified_name, validate_identifier)
from .mock_provider import MockMetadataProvider
from .models import ColumnMetadata, TableMetadata
from .provider import MetadataProvider, MetadataProviderError, ObjectNotFoundError, TransientProviderError

__all__ = [
    "ColumnMetadata", "InvalidIdentifierError", "MetadataProvider", "MetadataProviderError",
    "MockMetadataProvider", "ObjectNotFoundError", "TableMetadata", "TransientProviderError", "escape_string_literal",
    "normalize_identifier", "qualified_name", "quote_identifier", "validate_identifier",
]
