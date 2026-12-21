"""Content hashes decide whether a synced row is written."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from datahub_ai.sync import column_hash, table_hash
from scripts.metadata.init_mock_uc import tables_from_spec

TABLE = tables_from_spec(with_comments=True)[0]
COLUMN = TABLE.columns[0]


def test_hash_is_stable_sha256_hex():
    assert table_hash(TABLE) == table_hash(replace(TABLE))
    assert len(table_hash(TABLE)) == 64 and int(table_hash(TABLE), 16) >= 0


def test_table_hash_changes_with_comment_and_type():
    assert table_hash(replace(TABLE, comment="other")) != table_hash(TABLE)
    assert table_hash(replace(TABLE, comment=None)) != table_hash(replace(TABLE, comment=""))
    assert table_hash(replace(TABLE, table_type="VIEW")) != table_hash(TABLE)


def test_table_hash_ignores_last_altered_and_columns():
    later = replace(TABLE, last_altered=TABLE.last_altered + timedelta(days=1))
    assert table_hash(later) == table_hash(TABLE)
    assert table_hash(replace(TABLE, columns=TABLE.columns[:1])) == table_hash(TABLE)


def test_column_hash_covers_every_synced_field():
    base = column_hash(COLUMN)
    for changed in (replace(COLUMN, comment="x"), replace(COLUMN, data_type="STRING"),
                    replace(COLUMN, nullable=not COLUMN.nullable), replace(COLUMN, position=COLUMN.position + 1)):
        assert column_hash(changed) != base


def test_unicode_comment_hashes_deterministically():
    t = replace(TABLE, comment="Café — 中文 \\ 'quoted'")
    assert table_hash(t) == table_hash(replace(t))
