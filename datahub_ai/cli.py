"""Command-line entry point: validate and publish data dictionary files.

Usage (from the repository root):
    python -m datahub_ai validate <file.xlsx> [--json]
    python -m datahub_ai publish  <file.xlsx> [--apply] [--json]

`publish` is a dry run unless --apply is given. Only the [Simulated] mock provider exists:
--apply writes to the local mock Unity Catalog and stands in for an approved change request
until the approval workflow is built (Phase 5).

Exit codes: 0 = valid / all items succeeded, 1 = validation errors or failed/conflicting items,
2 = configuration problem.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from datahub_ai.ingestion import ValidationResult, validate_dictionary
from datahub_ai.metadata import MockMetadataProvider
from datahub_ai.publishing import Publisher, PublishReport, append_run_log

DEFAULT_MOCK_SNAPSHOT = Path("local_data/mock_uc/unity_catalog.json")
DEFAULT_RUN_LOG = Path("local_data/logs/publish_runs.jsonl")


class ConfigError(Exception):
    pass


def make_provider(mock_snapshot: Path) -> MockMetadataProvider:
    kind = os.environ.get("METADATA_PROVIDER", "mock").strip().lower()
    if kind != "mock":
        raise ConfigError(f"METADATA_PROVIDER={kind!r} is not implemented; only 'mock' (simulated) is available")
    try:
        return MockMetadataProvider(mock_snapshot)
    except FileNotFoundError as e:
        raise ConfigError(str(e)) from e


def _validation_dict(file: Path, result: ValidationResult) -> dict:
    return {
        "file": file.name,
        "valid": result.is_valid,
        "errors": [{"sheet": e.sheet, "row": e.row, "field": e.field, "code": e.code, "message": e.message}
                   for e in result.errors],
        "changes": None if result.changes is None else [
            {"sheet": c.sheet, "row": c.row, "object_type": c.object_type, "object": c.full_name,
             "change_type": c.change_type, "current_comment": c.current_comment, "new_comment": c.new_comment}
            for c in result.changes
        ],
    }


def _print_validation(file: Path, result: ValidationResult) -> None:
    if not result.is_valid:
        print(f"INVALID: {file.name} - {len(result.errors)} error(s)")
        for e in sorted(result.errors, key=lambda e: (e.sheet, e.row or 0, e.field or "")):
            where = f"{e.sheet}!row {e.row}" if e.row else (e.sheet or "file")
            print(f"  {where:<16} {e.field or '':<28} {e.code:<36} {e.message}")
        return
    modified = [c for c in result.changes if c.change_type == "MODIFIED"]
    print(f"VALID: {file.name} - {len(result.changes)} row(s): "
          f"{len(modified)} MODIFIED, {len(result.changes) - len(modified)} UNCHANGED")
    for c in modified:
        print(f"  MODIFIED  {c.full_name}")


def _print_report(report: PublishReport, show_sql: bool) -> None:
    mode = "DRY RUN (nothing written)" if report.dry_run else "APPLIED to the [Simulated] mock Unity Catalog"
    print(f"Publish run {report.run_id}: {mode}")
    for i in report.items:
        print(f"  {i.status.value:<18} {i.full_name}" + (f"  ({i.error})" if i.error else ""))
        if show_sql and i.sql and i.status.value in ("WOULD_PUBLISH", "PUBLISHED"):
            print(f"      {i.sql}")
    print(f"  Summary: {report.counts}")


def cmd_validate(args: argparse.Namespace) -> int:
    result = validate_dictionary(args.file, make_provider(args.mock_snapshot))
    if args.json:
        print(json.dumps(_validation_dict(args.file, result), ensure_ascii=False, indent=2))
    else:
        _print_validation(args.file, result)
    return 0 if result.is_valid else 1


def cmd_publish(args: argparse.Namespace) -> int:
    provider = make_provider(args.mock_snapshot)
    result = validate_dictionary(args.file, provider)
    if not result.is_valid:
        if args.json:
            print(json.dumps({"validation": _validation_dict(args.file, result), "publish": None},
                             ensure_ascii=False, indent=2))
        else:
            _print_validation(args.file, result)
            print("Nothing published: fix the validation errors first.")
        return 1

    report = Publisher(provider).publish(result.changes, dry_run=not args.apply)
    append_run_log(args.run_log, report)
    if args.json:
        print(json.dumps({"validation": _validation_dict(args.file, result), "publish": report.to_dict()},
                         ensure_ascii=False, indent=2))
    else:
        _print_validation(args.file, result)
        _print_report(report, show_sql=not args.apply)
        if args.apply:
            print("Note: --apply bypasses the approval workflow (planned, Phase 5); mock provider only.")
    return 0 if report.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m datahub_ai", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mock-snapshot", type=Path, default=DEFAULT_MOCK_SNAPSHOT,
                        help=f"mock Unity Catalog file (default: {DEFAULT_MOCK_SNAPSHOT.as_posix()})")
    parser.add_argument("-v", "--verbose", action="store_true", help="log every step")
    sub = parser.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate a data dictionary and preview changes")
    v.add_argument("file", type=Path)
    v.add_argument("--json", action="store_true", help="machine-readable output")
    v.set_defaults(func=cmd_validate)

    p = sub.add_parser("publish", help="publish MODIFIED definitions (dry run unless --apply)")
    p.add_argument("file", type=Path)
    p.add_argument("--apply", action="store_true", help="write to the mock Unity Catalog")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--run-log", type=Path, default=DEFAULT_RUN_LOG, help="JSON-lines run log")
    p.set_defaults(func=cmd_publish)
    return parser


def _force_utf8_output() -> None:
    """Always emit UTF-8, so callers (e.g. the Node API reading a pipe) never depend on the Windows locale."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _force_utf8_output()
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        return 2
