"""Create the [Simulated] mock Unity Catalog snapshot from `catalog_spec`.

Default state ("baseline"): every table and column comment equals its business
definition in the spec. This is the baseline assumed by the validation cases
(sample_data/validation_cases/expected_results.json), so UNCHANGED rows behave as expected.

With --empty, comments are null: the state of a real workspace right after running
databricks/sql/02_create_tables.sql, before the first governed publish.

Usage (from the repository root):
    python -m scripts.metadata.init_mock_uc            # baseline comments
    python -m scripts.metadata.init_mock_uc --empty    # no comments
    python -m scripts.metadata.init_mock_uc --force    # overwrite an existing snapshot
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC
from pathlib import Path

from datahub_ai.metadata.mock_provider import write_snapshot
from datahub_ai.metadata.models import ColumnMetadata, TableMetadata
from scripts.synthetic_data.catalog_spec import CATALOG_NAME, TABLES, TableSpec
from scripts.synthetic_data.common import REFERENCE_TIME

DEFAULT_SNAPSHOT_PATH = Path("local_data/mock_uc/unity_catalog.json")


def tables_from_spec(with_comments: bool = True, catalog: str = CATALOG_NAME,
                     tables: tuple[TableSpec, ...] = TABLES) -> list[TableMetadata]:
    """Translate the catalog spec into provider-independent metadata records."""
    created = REFERENCE_TIME.replace(tzinfo=UTC)
    return [
        TableMetadata(
            catalog=catalog,
            schema=t.schema,
            name=t.name,
            table_type="MANAGED",
            comment=t.definition if with_comments else None,
            columns=tuple(
                ColumnMetadata(c.name, c.data_type, c.nullable, i, c.definition if with_comments else None)
                for i, c in enumerate(t.columns, start=1)
            ),
            last_altered=created,
        )
        for t in tables
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--path", type=Path, default=DEFAULT_SNAPSHOT_PATH, help="snapshot file to create")
    parser.add_argument("--empty", action="store_true", help="create tables without comments")
    parser.add_argument("--force", action="store_true", help="overwrite an existing snapshot")
    args = parser.parse_args()

    if args.path.exists() and not args.force:
        print(f"{args.path} already exists; use --force to overwrite it.", file=sys.stderr)
        return 1
    tables = tables_from_spec(with_comments=not args.empty)
    write_snapshot(args.path, tables)
    state = "without comments" if args.empty else "with baseline comments from catalog_spec"
    print(f"[Simulated] mock Unity Catalog written to {args.path.as_posix()}: "
          f"{len(tables)} tables, {sum(len(t.columns) for t in tables)} columns, {state}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
