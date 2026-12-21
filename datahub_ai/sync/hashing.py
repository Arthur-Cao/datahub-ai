"""Content hashes for change detection (like a row hash in an SCD merge).

The hash covers exactly the fields the sync stores. `last_altered` is deliberately excluded: it is a
*signal* that something may have changed (used for incremental candidate selection), not content.
Column hashes do not include the table, and the table hash does not include its columns: each level
is compared on its own.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from datahub_ai.metadata.models import ColumnMetadata, TableMetadata


def _sha256(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def table_hash(t: TableMetadata) -> str:
    return _sha256({"table_type": t.table_type, "comment": t.comment})


def column_hash(c: ColumnMetadata) -> str:
    return _sha256({"position": c.position, "data_type": c.data_type, "nullable": c.nullable, "comment": c.comment})
