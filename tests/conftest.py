"""Shared fixtures: fresh [Simulated] Unity Catalog snapshots for each test."""

from __future__ import annotations

from pathlib import Path

import pytest

from datahub_ai.metadata import MockMetadataProvider
from datahub_ai.metadata.mock_provider import write_snapshot
from scripts.metadata.init_mock_uc import tables_from_spec


@pytest.fixture
def baseline_snapshot(tmp_path) -> Path:
    """Mock UC whose comments equal the spec definitions (the validation-case baseline)."""
    path = tmp_path / "uc_baseline.json"
    write_snapshot(path, tables_from_spec(with_comments=True))
    return path


@pytest.fixture
def empty_snapshot(tmp_path) -> Path:
    """Mock UC without comments, like a freshly created workspace."""
    path = tmp_path / "uc_empty.json"
    write_snapshot(path, tables_from_spec(with_comments=False))
    return path


@pytest.fixture
def baseline_provider(baseline_snapshot) -> MockMetadataProvider:
    return MockMetadataProvider(baseline_snapshot)


@pytest.fixture
def empty_provider(empty_snapshot) -> MockMetadataProvider:
    return MockMetadataProvider(empty_snapshot)
