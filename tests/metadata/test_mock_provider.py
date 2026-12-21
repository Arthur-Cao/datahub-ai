"""Unit tests for the [Simulated] mock Unity Catalog provider."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from datahub_ai.metadata import (InvalidIdentifierError, MetadataProvider, MockMetadataProvider,
                                 ObjectNotFoundError)
from datahub_ai.metadata.mock_provider import write_snapshot
from scripts.metadata.init_mock_uc import tables_from_spec
from scripts.synthetic_data.catalog_spec import CATALOG_NAME, TABLES, get_table

T0 = datetime(2026, 12, 1, tzinfo=UTC)


class FakeClock:
    """Deterministic clock: each call returns a time one minute later than the previous one."""

    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


@pytest.fixture
def snapshot(tmp_path) -> Path:
    path = tmp_path / "uc.json"
    write_snapshot(path, tables_from_spec(with_comments=True))
    return path


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def provider(snapshot, clock) -> MockMetadataProvider:
    return MockMetadataProvider(snapshot, clock=clock)


# --------------------------------------------------------------------------- interface + reads

def test_mock_implements_the_interface(provider):
    assert isinstance(provider, MetadataProvider)


def test_lists_match_the_spec(provider):
    assert provider.list_catalogs() == [CATALOG_NAME]
    assert provider.list_schemas(CATALOG_NAME) == sorted({t.schema for t in TABLES})
    for schema in provider.list_schemas(CATALOG_NAME):
        listed = [t.name for t in provider.list_tables(CATALOG_NAME, schema)]
        assert listed == sorted(t.name for t in TABLES if t.schema == schema)


def test_get_table_returns_columns_in_order_with_baseline_comments(provider):
    spec = get_table("sales", "customer_order")
    t = provider.get_table(CATALOG_NAME, "sales", "customer_order")
    assert t is not None and t.full_name == "ecommerce_dev.sales.customer_order"
    assert t.comment == spec.definition
    assert [(c.name, c.data_type, c.nullable, c.position, c.comment) for c in t.columns] == [
        (c.name, c.data_type, c.nullable, i, c.definition) for i, c in enumerate(spec.columns, start=1)]


def test_empty_snapshot_has_no_comments(tmp_path):
    path = tmp_path / "empty.json"
    write_snapshot(path, tables_from_spec(with_comments=False))
    p = MockMetadataProvider(path)
    for schema in p.list_schemas(CATALOG_NAME):
        for t in p.list_tables(CATALOG_NAME, schema):
            assert t.comment is None and all(c.comment is None for c in t.columns)


def test_missing_table_returns_none(provider):
    assert provider.get_table(CATALOG_NAME, "sales", "no_such_table") is None


@pytest.mark.parametrize("call, level", [
    (lambda p: p.list_schemas("no_catalog"), "CATALOG"),
    (lambda p: p.list_tables(CATALOG_NAME, "no_schema"), "SCHEMA"),
    (lambda p: p.get_table("no_catalog", "sales", "customer_order"), "CATALOG"),
    (lambda p: p.get_table(CATALOG_NAME, "no_schema", "customer_order"), "SCHEMA"),
    (lambda p: p.set_table_comment(CATALOG_NAME, "sales", "no_table", "x"), "TABLE"),
    (lambda p: p.set_column_comment(CATALOG_NAME, "sales", "customer_order", "no_column", "x"), "COLUMN"),
])
def test_first_missing_level_is_reported(provider, call, level):
    with pytest.raises(ObjectNotFoundError) as err:
        call(provider)
    assert err.value.level == level


@pytest.mark.parametrize("call", [
    lambda p: p.list_schemas("Ecommerce_Dev"),
    lambda p: p.get_table(CATALOG_NAME, "sales", "customer_order; DROP TABLE x"),
    lambda p: p.set_table_comment(CATALOG_NAME, "sales", "customer-order", "x"),
    lambda p: p.set_column_comment(CATALOG_NAME, "sales", "customer_order", "order amount", "x"),
])
def test_unsafe_identifiers_are_rejected(provider, call):
    with pytest.raises(InvalidIdentifierError):
        call(provider)


def test_missing_snapshot_file_gives_a_helpful_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="init_mock_uc"):
        MockMetadataProvider(tmp_path / "missing.json")


# --------------------------------------------------------------------------- writes

def test_set_table_comment_persists_and_updates_last_altered(provider, snapshot, clock):
    provider.set_table_comment(CATALOG_NAME, "sales", "customer_order", "New definition.")
    t = MockMetadataProvider(snapshot).get_table(CATALOG_NAME, "sales", "customer_order")  # fresh instance
    assert t.comment == "New definition."
    assert t.last_altered == clock.now
    other = provider.get_table(CATALOG_NAME, "sales", "order_details")
    assert other.last_altered < clock.now   # untouched tables keep their timestamp


def test_set_column_comment_changes_only_that_column(provider, clock):
    before = provider.get_table(CATALOG_NAME, "sales", "customer_order")
    provider.set_column_comment(CATALOG_NAME, "sales", "customer_order", "order_amount", "Total payable.")
    after = provider.get_table(CATALOG_NAME, "sales", "customer_order")
    assert after.column("order_amount").comment == "Total payable."
    assert after.comment == before.comment
    for b, a in zip(before.columns, after.columns, strict=True):
        if b.name != "order_amount":
            assert a == b
    assert after.last_altered == clock.now   # a column comment alters the table, as in UC


@pytest.mark.parametrize("text", [
    "Customer's tier; 'PLATINUM' is highest.",
    "PO\\2026\\0001 — ≥ 0.00 & <tag> \"quoted\"",
    "Line one\nLine two",
    "'; DROP TABLE ecommerce_dev.sales.customer_order; --",
    "",
])
def test_comments_are_stored_literally(provider, text):
    provider.set_column_comment(CATALOG_NAME, "sales", "refund_history", "refund_method", text)
    assert provider.get_table(CATALOG_NAME, "sales", "refund_history").column("refund_method").comment == text
    assert provider.get_table(CATALOG_NAME, "sales", "customer_order") is not None   # nothing "executed"


def test_setting_the_same_comment_twice_is_idempotent(provider):
    for _ in range(2):
        provider.set_table_comment(CATALOG_NAME, "product", "product_info", "Same text.")
    assert provider.get_table(CATALOG_NAME, "product", "product_info").comment == "Same text."


def test_non_string_comment_is_rejected(provider):
    with pytest.raises(TypeError):
        provider.set_table_comment(CATALOG_NAME, "sales", "customer_order", None)  # type: ignore[arg-type]


def test_failed_write_leaves_snapshot_unchanged(provider, snapshot, monkeypatch):
    original = snapshot.read_bytes()

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("datahub_ai.metadata.mock_provider.os.replace", boom)
    with pytest.raises(OSError):
        provider.set_table_comment(CATALOG_NAME, "sales", "customer_order", "Never saved.")
    assert snapshot.read_bytes() == original
    assert [p.name for p in snapshot.parent.iterdir()] == [snapshot.name]   # temp file cleaned up


# --------------------------------------------------------------------------- snapshot format

def test_snapshot_is_marked_simulated_and_versioned(snapshot):
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    assert data["simulated"] is True and data["format_version"] == 1


def test_unsupported_format_version_is_rejected(snapshot):
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    data["format_version"] = 99
    snapshot.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="format_version"):
        MockMetadataProvider(snapshot).list_catalogs()


def test_write_snapshot_rejects_bad_input(tmp_path):
    tables = tables_from_spec()
    with pytest.raises(ValueError, match="duplicate"):
        write_snapshot(tmp_path / "dup.json", [tables[0], tables[0]])
    naive = tables[0].__class__(**{**tables[0].__dict__, "last_altered": datetime(2026, 1, 1)})
    with pytest.raises(ValueError, match="timezone"):
        write_snapshot(tmp_path / "naive.json", [naive])
