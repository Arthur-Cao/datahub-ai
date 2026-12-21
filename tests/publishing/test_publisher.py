"""Publisher behaviour on the [Simulated] mock Unity Catalog."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from datahub_ai.ingestion import Change, validate_dictionary
from datahub_ai.metadata import MockMetadataProvider, TransientProviderError
from datahub_ai.publishing import Publisher, PublishStatus, append_run_log

CASES_DIR = Path(__file__).resolve().parents[2] / "sample_data" / "validation_cases"
FIXED = datetime(2026, 12, 21, tzinfo=UTC)


class FlakyProvider:
    """Wraps a provider and raises TransientProviderError for the first `failures` calls of `method`."""

    def __init__(self, inner, method: str, failures: int, error: type[Exception] = TransientProviderError):
        self._inner, self._method, self.remaining, self._error = inner, method, failures, error
        self.calls = 0

    def __getattr__(self, name):
        target = getattr(self._inner, name)
        if name != self._method:
            return target

        def wrapped(*args, **kwargs):
            self.calls += 1
            if self.remaining > 0:
                self.remaining -= 1
                raise self._error("warehouse is starting")
            return target(*args, **kwargs)
        return wrapped


def make_publisher(provider, **kwargs) -> tuple[Publisher, list[float]]:
    sleeps: list[float] = []
    return Publisher(provider, sleep=sleeps.append, clock=lambda: FIXED, **kwargs), sleeps


def changes_for(file: str, provider) -> list[Change]:
    result = validate_dictionary(CASES_DIR / file, provider)
    assert result.is_valid
    return result.changes


def column_comment(provider, full_name: str) -> str | None:
    catalog, schema, table, column = full_name.split(".")
    return provider.get_table(catalog, schema, table).column(column).comment


# --------------------------------------------------------------------------- core behaviour

def test_publish_writes_modified_and_skips_unchanged(baseline_provider):
    changes = changes_for("valid_modified_comments.xlsx", baseline_provider)
    publisher, _ = make_publisher(baseline_provider)
    report = publisher.publish(changes, run_id="r1")
    assert report.ok and report.counts == {"PUBLISHED": 4}
    for c in changes:
        current = (column_comment(baseline_provider, c.full_name) if c.column
                   else baseline_provider.get_table(c.catalog, c.schema, c.table).comment)
        assert current == c.new_comment


def test_publishing_twice_is_idempotent(baseline_provider):
    changes = changes_for("valid_modified_comments.xlsx", baseline_provider)
    publisher, _ = make_publisher(baseline_provider)
    publisher.publish(changes)
    second = publisher.publish(changes)
    assert second.ok and second.counts == {"SKIPPED_UNCHANGED": 4}


def test_unchanged_rows_cause_no_provider_calls(baseline_provider):
    changes = changes_for("valid_unchanged_comments.xlsx", baseline_provider)
    spy = FlakyProvider(baseline_provider, "get_table", failures=0)
    report = make_publisher(spy)[0].publish(changes)
    assert report.counts == {"SKIPPED_UNCHANGED": len(changes)} and spy.calls == 0


@pytest.mark.parametrize("file", ["valid_single_quotes.xlsx", "valid_special_characters.xlsx"])
def test_tricky_definitions_are_stored_verbatim(file, baseline_provider):
    changes = changes_for(file, baseline_provider)
    report = make_publisher(baseline_provider)[0].publish(changes)
    assert report.ok
    for c in changes:
        stored = (column_comment(baseline_provider, c.full_name) if c.column
                  else baseline_provider.get_table(c.catalog, c.schema, c.table).comment)
        assert stored == c.new_comment
    assert baseline_provider.get_table("ecommerce_dev", "finance", "payment_history") is not None


def test_dry_run_changes_nothing_and_previews_sql(baseline_provider, baseline_snapshot):
    before = baseline_snapshot.read_bytes()
    changes = changes_for("valid_single_quotes.xlsx", baseline_provider)
    report = make_publisher(baseline_provider)[0].publish(changes, dry_run=True)
    assert report.dry_run and report.counts == {"WOULD_PUBLISH": 4}
    assert baseline_snapshot.read_bytes() == before
    assert all(i.sql.startswith(("COMMENT ON TABLE", "ALTER TABLE")) for i in report.items)
    assert any(r"customer\'s" in i.sql for i in report.items)


def test_conflict_when_comment_changed_after_preview(baseline_provider):
    changes = changes_for("valid_modified_comments.xlsx", baseline_provider)
    target = next(c for c in changes if c.column == "order_status")
    baseline_provider.set_column_comment("ecommerce_dev", "sales", "customer_order", "order_status", "Edited by someone else.")
    report = make_publisher(baseline_provider)[0].publish(changes)
    by_name = {i.full_name: i for i in report.items}
    assert by_name[target.full_name].status == PublishStatus.CONFLICT
    assert column_comment(baseline_provider, target.full_name) == "Edited by someone else."   # not overwritten
    assert report.counts == {"PUBLISHED": 3, "CONFLICT": 1} and not report.ok


# --------------------------------------------------------------------------- retries and failures

def test_transient_errors_are_retried_with_backoff(baseline_provider):
    changes = changes_for("valid_modified_comments.xlsx", baseline_provider)[:1]
    flaky = FlakyProvider(baseline_provider, "set_table_comment", failures=2)
    publisher, sleeps = make_publisher(flaky, max_attempts=3, base_delay_s=0.5)
    item = publisher.publish(changes).items[0]
    assert item.status == PublishStatus.PUBLISHED and item.attempts == 1 + 3   # 1 read + 3 write attempts
    assert sleeps == [0.5, 1.0]


def test_retries_exhausted_fails_the_item_but_not_the_run(baseline_provider):
    changes = changes_for("valid_modified_comments.xlsx", baseline_provider)
    flaky = FlakyProvider(baseline_provider, "set_table_comment", failures=99)
    report = make_publisher(flaky, max_attempts=3)[0].publish(changes)
    table_item = next(i for i in report.items if i.object_type == "TABLE")
    assert table_item.status == PublishStatus.FAILED and "after retries" in table_item.error
    assert report.counts == {"FAILED": 1, "PUBLISHED": 3} and not report.ok
    # a re-run after the outage finishes the remaining work and skips what is already done
    rerun = make_publisher(baseline_provider)[0].publish(changes)
    assert rerun.counts == {"PUBLISHED": 1, "SKIPPED_UNCHANGED": 3}


def test_non_transient_errors_are_not_retried(baseline_provider):
    changes = changes_for("valid_modified_comments.xlsx", baseline_provider)[:1]
    flaky = FlakyProvider(baseline_provider, "set_table_comment", failures=1, error=PermissionError)
    publisher, sleeps = make_publisher(flaky)
    item = publisher.publish(changes).items[0]
    assert item.status == PublishStatus.FAILED and "PermissionError" in item.error
    assert flaky.calls == 1 and sleeps == []


def test_missing_object_fails_cleanly(baseline_provider):
    change = replace(changes_for("valid_modified_comments.xlsx", baseline_provider)[1], column="no_such_column")
    item = make_publisher(baseline_provider)[0].publish([change]).items[0]
    assert item.status == PublishStatus.FAILED and "COLUMN not found" in item.error


def test_invalid_identifier_in_a_change_fails_that_item_only(baseline_provider):
    good = changes_for("valid_modified_comments.xlsx", baseline_provider)
    bad = replace(good[0], table="customer_order`; DROP TABLE x")
    report = make_publisher(baseline_provider)[0].publish([bad, *good])
    assert report.items[0].status == PublishStatus.FAILED and report.items[0].sql == ""
    assert report.counts == {"FAILED": 1, "PUBLISHED": 4}


def test_max_attempts_must_be_positive(baseline_provider):
    with pytest.raises(ValueError):
        Publisher(baseline_provider, max_attempts=0)


# --------------------------------------------------------------------------- run log

def test_run_log_is_json_lines_without_comment_text(baseline_provider, tmp_path):
    changes = changes_for("valid_single_quotes.xlsx", baseline_provider)
    publisher, _ = make_publisher(baseline_provider)
    log_path = tmp_path / "logs" / "publish_runs.jsonl"
    append_run_log(log_path, publisher.publish(changes, run_id="a"))
    append_run_log(log_path, publisher.publish(changes, run_id="b"))
    lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert [r["run_id"] for r in lines] == ["a", "b"]
    assert lines[0]["counts"] == {"PUBLISHED": 4} and lines[1]["counts"] == {"SKIPPED_UNCHANGED": 4}
    assert "PLATINUM" not in log_path.read_text(encoding="utf-8")


def test_publish_against_fresh_catalog_fills_every_comment(empty_snapshot):
    provider = MockMetadataProvider(empty_snapshot)
    result = validate_dictionary(CASES_DIR.parent / "data_dictionary.xlsx", provider)
    report = make_publisher(provider)[0].publish(result.changes)
    assert report.counts == {"PUBLISHED": 249}
    for schema in provider.list_schemas("ecommerce_dev"):
        for t in provider.list_tables("ecommerce_dev", schema):
            assert t.comment and all(c.comment for c in t.columns)
