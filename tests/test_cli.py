"""End-to-end tests of `python -m datahub_ai` (in-process, against a temporary mock Unity Catalog)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from datahub_ai.cli import main

REPO_ROOT = Path(__file__).resolve().parents[1]
CASES = REPO_ROOT / "sample_data" / "validation_cases"


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_validate_valid_file(capsys, baseline_snapshot):
    code, out, _ = run(capsys, "--mock-snapshot", str(baseline_snapshot), "validate",
                       str(CASES / "valid_modified_comments.xlsx"))
    assert code == 0 and "4 MODIFIED, 0 UNCHANGED" in out


def test_validate_invalid_file_json(capsys, baseline_snapshot):
    code, out, _ = run(capsys, "--mock-snapshot", str(baseline_snapshot), "validate", "--json",
                       str(CASES / "invalid_nonexistent_tables.xlsx"))
    data = json.loads(out)
    assert code == 1 and data["valid"] is False and data["changes"] is None
    assert {e["code"] for e in data["errors"]} == {"TABLE_NOT_FOUND", "CATALOG_NOT_FOUND", "SCHEMA_NOT_FOUND"}


def test_publish_is_a_dry_run_by_default(capsys, baseline_snapshot, tmp_path):
    before = baseline_snapshot.read_bytes()
    log = tmp_path / "runs.jsonl"
    code, out, _ = run(capsys, "--mock-snapshot", str(baseline_snapshot), "publish", "--run-log", str(log),
                       str(CASES / "valid_single_quotes.xlsx"))
    assert code == 0 and "DRY RUN" in out and r"customer\'s" in out
    assert baseline_snapshot.read_bytes() == before
    assert json.loads(log.read_text(encoding="utf-8"))["dry_run"] is True


def test_publish_preview_json_lists_would_publish(capsys, baseline_snapshot, tmp_path):
    code, out, _ = run(capsys, "--mock-snapshot", str(baseline_snapshot), "publish", "--json",
                       "--run-log", str(tmp_path / "runs.jsonl"), str(CASES / "valid_special_characters.xlsx"))
    assert code == 0 and json.loads(out)["publish"]["counts"] == {"WOULD_PUBLISH": 5}


def test_publish_apply_is_retired(capsys, baseline_snapshot, tmp_path):
    """Phase 5c: UC comments are written only from approved definitions, never straight from a file."""
    before = baseline_snapshot.read_bytes()
    code, _, err = run(capsys, "--mock-snapshot", str(baseline_snapshot), "publish", "--apply",
                       "--run-log", str(tmp_path / "runs.jsonl"), str(CASES / "valid_special_characters.xlsx"))
    assert code == 2 and "retired" in err and "publish-approved" in err
    assert baseline_snapshot.read_bytes() == before and not (tmp_path / "runs.jsonl").exists()


def test_publish_refuses_invalid_file(capsys, baseline_snapshot, tmp_path):
    before = baseline_snapshot.read_bytes()
    code, out, _ = run(capsys, "--mock-snapshot", str(baseline_snapshot), "publish",
                       "--run-log", str(tmp_path / "runs.jsonl"), str(CASES / "invalid_duplicate_records.xlsx"))
    assert code == 1 and "Nothing published" in out
    assert baseline_snapshot.read_bytes() == before and not (tmp_path / "runs.jsonl").exists()


def test_missing_snapshot_is_a_configuration_error(capsys, tmp_path):
    code, _, err = run(capsys, "--mock-snapshot", str(tmp_path / "none.json"), "validate",
                       str(CASES / "valid_modified_comments.xlsx"))
    assert code == 2 and "init_mock_uc" in err


def test_unknown_provider_is_a_configuration_error(capsys, baseline_snapshot, monkeypatch):
    monkeypatch.setenv("METADATA_PROVIDER", "databricks")
    code, _, err = run(capsys, "--mock-snapshot", str(baseline_snapshot), "validate",
                       str(CASES / "valid_modified_comments.xlsx"))
    assert code == 2 and "not implemented" in err


def test_module_entry_point_runs(baseline_snapshot):
    proc = subprocess.run([sys.executable, "-m", "datahub_ai", "--mock-snapshot", str(baseline_snapshot),
                           "validate", str(CASES / "valid_unchanged_comments.xlsx")],
                          cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "0 MODIFIED, 11 UNCHANGED" in proc.stdout


def test_output_is_utf8_even_with_a_legacy_console_encoding(baseline_snapshot):
    """Simulates a cp1252 Windows locale: non-ASCII definitions must still come out as UTF-8."""
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    proc = subprocess.run([sys.executable, "-m", "datahub_ai", "--mock-snapshot", str(baseline_snapshot),
                           "validate", "--json", str(CASES / "valid_special_characters.xlsx")],
                          cwd=REPO_ROOT, capture_output=True, timeout=60, env=env)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "中文" in proc.stdout.decode("utf-8")
