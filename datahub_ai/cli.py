"""Command-line entry point: validate, publish, store definitions and sync metadata.

Usage (from the repository root):
    python -m datahub_ai validate <file.xlsx> [--json]
    python -m datahub_ai publish  <file.xlsx> [--json]                   (preview only)
    python -m datahub_ai publish-approved [--limit N] [--no-sync] [--json]
    python -m datahub_ai publish-jobs enqueue-unsynced [--json]
    python -m datahub_ai db migrate
    python -m datahub_ai db create-api-role
    python -m datahub_ai definitions import <file.xlsx> [--json]
    python -m datahub_ai sync [--mode full|incremental] [--allow-mass-delete] [--json]
    python -m datahub_ai reconcile [--show STATUS ...] [--json]
    python -m datahub_ai users load <users.csv> [--reset-passwords] [--insecure-fast-hash]
    python -m datahub_ai users set-password <username> [--password-stdin]
    python -m datahub_ai hr load <hr_employees.csv> [--json]   # simulated HR feed (HOD hierarchy)
    python -m datahub_ai emails send [--limit N] [--json]      # queued e-mails -> local mail catcher (Mailpit)
    python -m datahub_ai change-requests load-sample <approval_requests.csv> [--json]
    python -m datahub_ai activity load-sample <user_activity.csv> [--no-shift] [--json]
    python -m datahub_ai activity purge [--older-than-days N] [--dry-run] [--json]
    python -m datahub_ai recommendations generate [--k 5] [--json]
    python -m datahub_ai recommendations evaluate [--holdout-days 30] [--validation-days 30] [--json]
    python -m datahub_ai rag index [--json]
    python -m datahub_ai rag model download|verify [--json]

`publish` only previews what a data dictionary would change (dry run). Unity Catalog comments are
written only by `publish-approved`, from approved governed definitions (ADR-030); only the
[Simulated] mock provider exists. `definitions import` is the bootstrap path into the governed
definitions; afterwards definitions change through approved change requests (ADR-029), and
`publish-jobs enqueue-unsynced` queues the definitions that were never published.
Database settings come from the environment or the git-ignored .env file. `users load` gives new
users the password in DEMO_USER_PASSWORD (from .env); passwords are never printed.
`activity purge` deletes behaviour events past the retention period (default 365 days).

Exit codes: 0 = success, 1 = validation errors / failed or aborted run / failed items,
2 = configuration or connection problem.
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from datahub_ai.activity import DEFAULT_RETENTION_DAYS, load_sample_activity, purge_activity
from datahub_ai.auth import (DEFAULT_COST, INSECURE_FAST_COST, check_password_policy, load_users, read_users_csv,
                             set_password)
from datahub_ai.db import (READONLY_GROUP, WORKFLOW_GROUP, DbConfigError, DbSettings, MigrationError, connect,
                           ensure_api_role, migrate)
from datahub_ai.definitions import import_definitions, record_rejected_import
from datahub_ai.hr import load_hr, read_hr_csv
from datahub_ai.notifications import EmailConfigError, MailSettings, SmtpSender, run_email_jobs
from datahub_ai.ingestion import ValidationResult, validate_dictionary
from datahub_ai.metadata import MockMetadataProvider
from datahub_ai.rag import MOCK_MODEL, EmbeddingConfigError, embedder_from_env, index_metadata
from datahub_ai.rag.local_model import LOCAL_MODEL, ModelNotAvailable, default_model_dir, download_model, verify_model
from datahub_ai.recommendations import DEFAULT_K, generate_recommendations, run_evaluation
from datahub_ai.publishing import Publisher, PublishReport, append_run_log, enqueue_unsynced, run_publish_jobs
from datahub_ai.sync import SYNC_STATUSES, Syncer, SyncMode, entries_with_status, status_summary
from datahub_ai.workflow import load_sample_requests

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
    if args.apply:
        raise ConfigError("`publish --apply` was retired in Phase 5c: Unity Catalog comments are published only from "
                          "approved definitions. Propose the change in the UI (or `definitions import` to bootstrap), "
                          "then run `publish-approved`.")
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

    report = Publisher(provider).publish(result.changes, dry_run=True)
    append_run_log(args.run_log, report)
    if args.json:
        print(json.dumps({"validation": _validation_dict(args.file, result), "publish": report.to_dict()},
                         ensure_ascii=False, indent=2))
    else:
        _print_validation(args.file, result)
        _print_report(report, show_sql=True)
    return 0 if report.ok else 1


def cmd_publish_approved(args: argparse.Namespace) -> int:
    provider = make_provider(args.mock_snapshot)
    settings = _db_settings()
    with connect(settings) as conn:
        report = run_publish_jobs(conn, provider, limit=args.limit)
    sync = None
    # Bring the uc_* tables (and the search view) up to date, so reconciliation shows IN_SYNC straight away.
    if report.results and not args.no_sync:
        sync = Syncer(provider, lambda: connect(settings), provider_name="mock").run(SyncMode.INCREMENTAL)
    if args.json:
        print(json.dumps({"publish": report.to_dict(), "sync": sync.to_dict() if sync else None},
                         ensure_ascii=False, indent=2))
    else:
        print(f"Publish approved definitions to the [Simulated] mock Unity Catalog: {len(report.results)} job(s)")
        for r in report.results:
            print(f"  {r.outcome.value:<18} {r.object_type:<7} {r.full_name} (v{r.definition_version})"
                  + (f"  ({r.error})" if r.error else ""))
        print(f"  Summary: {report.counts or 'nothing to publish'}")
        if sync:
            print(f"  Incremental sync run {sync.run_id}: {sync.status}")
    return 0 if report.ok and (sync is None or sync.ok) else 1


def cmd_publish_jobs_enqueue(args: argparse.Namespace) -> int:
    with connect(_db_settings()) as conn:
        created = enqueue_unsynced(conn)
    if args.json:
        print(json.dumps({"enqueued": [{"object_type": t, "object": n} for t, n in created]}, indent=2))
    else:
        tables = sum(1 for t, _ in created if t == "TABLE")
        print(f"Queued {len(created)} publish job(s): {tables} table(s), {len(created) - tables} column(s). "
              "Run `publish-approved` to publish them.")
    return 0


def _db_settings() -> DbSettings:
    try:
        return DbSettings.from_env()
    except DbConfigError as e:
        raise ConfigError(str(e)) from e


def cmd_db_migrate(args: argparse.Namespace) -> int:
    settings = _db_settings()
    with connect(settings) as conn:
        try:
            applied = migrate(conn)
        except MigrationError as e:
            print(f"Migration error: {e}", file=sys.stderr)
            return 1
    if applied:
        print(f"Applied {len(applied)} migration(s) to {settings.describe()}:")
        for m in applied:
            print(f"  {m.version:03d}_{m.name}")
    else:
        print(f"Database {settings.describe()} is up to date.")
    return 0


def cmd_db_create_api_role(args: argparse.Namespace) -> int:
    settings = _db_settings()
    user = os.environ.get("POSTGRES_API_USER", "").strip()
    password = os.environ.get("POSTGRES_API_PASSWORD", "")
    if not user or not password:
        raise ConfigError("POSTGRES_API_USER and POSTGRES_API_PASSWORD must be set (see .env.example)")
    with connect(settings) as conn:
        try:
            created = ensure_api_role(conn, user=user, password=password, dbname=settings.dbname,
                                      owner=settings.user)
        except ValueError as e:
            raise ConfigError(str(e)) from e
    print(f"{'Created' if created else 'Updated'} API role {user!r} "
          f"(member of {READONLY_GROUP} and {WORKFLOW_GROUP}, CONNECT on {settings.dbname}).")
    return 0


def cmd_users_load(args: argparse.Namespace) -> int:
    password = os.environ.get("DEMO_USER_PASSWORD", "")
    try:
        check_password_policy(password)
        users = read_users_csv(args.file)
    except ValueError as e:
        raise ConfigError(f"DEMO_USER_PASSWORD / users file: {e}") from e
    except FileNotFoundError as e:
        raise ConfigError(str(e)) from e
    cost = INSECURE_FAST_COST if args.insecure_fast_hash else DEFAULT_COST
    with connect(_db_settings()) as conn:
        report = load_users(conn, users, initial_password=password, cost=cost,
                            reset_passwords=args.reset_passwords)
    print(f"Users from {args.file.name}: {report.to_dict()}")
    if report.created or args.reset_passwords:
        print("New or reset accounts use the password in DEMO_USER_PASSWORD (.env).")
    if args.insecure_fast_hash:
        print("WARNING: --insecure-fast-hash used weak hashing parameters; for automated tests only.")
    return 0


def cmd_hr_load(args: argparse.Namespace) -> int:
    try:
        rows = read_hr_csv(args.file)
    except (ValueError, FileNotFoundError) as e:
        raise ConfigError(f"HR file: {e}") from e
    with connect(_db_settings()) as conn:
        try:
            report = load_hr(conn, rows)
        except psycopg.errors.ForeignKeyViolation as e:
            raise ConfigError("HR file refers to a user_id that is not loaded; run `users load` first") from e
    if args.json:
        print(json.dumps(report.to_dict()))
    else:
        print(f"HR hierarchy from {args.file.name}: {report.to_dict()}")
    return 0


def cmd_emails_send(args: argparse.Namespace) -> int:
    try:
        settings = MailSettings.from_env()
    except EmailConfigError as e:
        raise ConfigError(str(e)) from e
    with connect(_db_settings()) as conn:
        report = run_email_jobs(conn, SmtpSender(settings), settings, limit=args.limit)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(f"E-mails to the local mail catcher at {settings.smtp_host}:{settings.smtp_port}: "
              f"{len(report.results)} processed")
        for r in report.results:
            print(f"  {r.outcome.value:<16} e-mail {r.email_id} for request #{r.change_request_id} "
                  f"to {r.recipient_user_id}" + (f"  ({r.error})" if r.error else ""))
        print(f"  Summary: {report.counts or 'nothing to send'}")
    return 0 if report.ok else 1


def cmd_users_set_password(args: argparse.Namespace) -> int:
    if args.password_stdin:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8")
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass(f"New password for {args.username}: ")
        if getpass.getpass("Repeat: ") != password:
            raise ConfigError("the passwords do not match")
    with connect(_db_settings()) as conn:
        try:
            set_password(conn, args.username, password)
        except (ValueError, LookupError) as e:
            raise ConfigError(str(e)) from e
    print(f"Password set for {args.username}; lockout cleared and existing sessions revoked.")
    return 0


def cmd_change_requests_load_sample(args: argparse.Namespace) -> int:
    if not args.file.is_file():
        raise ConfigError(f"file not found: {args.file}")
    with connect(_db_settings()) as conn:
        report = load_sample_requests(conn, args.file)
    if args.json:
        print(json.dumps({**report.to_dict(), "skippedRows": [{"request": r, "reason": why}
                                                              for r, why in report.skipped]}, indent=2))
        return 0
    print(f"Sample change requests from {args.file.name}: {report.to_dict()}")
    for request, reason in report.skipped:
        print(f"  skipped {request}: {reason}")
    return 0


def cmd_activity_load_sample(args: argparse.Namespace) -> int:
    if not args.file.is_file():
        raise ConfigError(f"file not found: {args.file}")
    reference = None if args.no_shift else datetime.now(UTC)
    with connect(_db_settings()) as conn:
        try:
            report = load_sample_activity(conn, args.file, reference=reference)
        except ValueError as e:
            raise ConfigError(str(e)) from e
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    print(f"Sample activity from {args.file.name}: {report.loaded} event(s) loaded")
    if report.loaded:
        print(f"  timestamps shifted by {report.shift_days} day(s): "
              f"{report.first_event:%Y-%m-%d} .. {report.last_event:%Y-%m-%d}")
    for reason, n in report.skipped.items():
        print(f"  skipped {n:>6}: {reason}")
    return 0


def cmd_activity_purge(args: argparse.Namespace) -> int:
    with connect(_db_settings()) as conn:
        try:
            report = purge_activity(conn, args.older_than_days, dry_run=args.dry_run)
        except ValueError as e:
            raise ConfigError(str(e)) from e
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        verb = "would delete" if report.dry_run else "deleted"
        print(f"Activity older than {report.older_than_days} day(s) (before {report.cutoff:%Y-%m-%d %H:%M %Z}): "
              f"{verb} {report.events} event(s).")
    return 0


def cmd_recommendations_generate(args: argparse.Namespace) -> int:
    with connect(_db_settings()) as conn:
        try:
            report = generate_recommendations(conn, k=args.k)
        except ValueError as e:
            raise ConfigError(str(e)) from e
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0
    print(f"Recommendation run {report.run_id} (as of {report.as_of:%Y-%m-%d %H:%M %Z}): {report.recommendations} "
          f"recommendation(s) for {report.users} user(s), top {report.k}; {report.cold_start_users} cold-start user(s)")
    print(f"  served strategy: {report.strategy}"
          + (f" (content similarity from {report.embedding_model})" if report.embedding_model else ""))
    print(f"  by strategy: {report.by_strategy}")
    print(f"  by reason:   {report.by_reason}")
    return 0


def cmd_recommendations_evaluate(args: argparse.Namespace) -> int:
    with connect(_db_settings()) as conn:
        try:
            run_id, report = run_evaluation(conn, holdout_days=args.holdout_days,
                                            validation_days=args.validation_days)
        except ValueError as e:
            raise ConfigError(str(e)) from e
    if args.json:
        print(json.dumps({"runId": run_id, **report.to_dict()}, indent=2))
        return 0
    print(f"Evaluation run {run_id}: train before {report.cut:%Y-%m-%d %H:%M}, hold-out {report.holdout_days} day(s) "
          f"until {report.end:%Y-%m-%d %H:%M}")
    print(f"  {report.users_evaluated} user(s) evaluated, {report.relevant_items} relevant table(s) "
          f"({report.users_without_relevant} user(s) used only recently viewed tables), {report.tables} tables")
    if report.metrics:
        columns = list(next(iter(report.metrics.values())))
        print(f"  {'strategy':<11}" + "".join(f"{c:>13}" for c in columns))
        for strategy, row in report.metrics.items():
            print(f"  {strategy:<11}" + "".join(f"{row[c]:>13.3f}" for c in columns))
    sem = report.semantic
    if sem is None:
        print("  SEMANTIC / HYBRID_SEM skipped: no table embeddings (run `python -m datahub_ai rag index`)")
    elif sem.get("validationUsers"):
        print(f"  semantic weight chosen on the validation window from {sem['validationStart'][:10]} "
              f"({sem['validationUsers']} users, embeddings {sem.get('embeddingModel')}): HYBRID precision@3 "
              f"{sem['hybridPrecision@3']:.3f}; HYBRID_SEM by weight {sem['grid']}; best w = {sem.get('bestWeight')}, "
              f"minimum gain {sem.get('minGain')} -> serve {sem['serve']}; hold-out HYBRID_SEM row uses w = {sem['holdoutWeight']}")
    return 0


def cmd_rag_model(args: argparse.Namespace) -> int:
    model_dir = default_model_dir()
    if args.model_command == "download":
        try:
            fetched = download_model(model_dir)
        except (OSError, ModelNotAvailable) as e:      # network errors are OSErrors (URLError)
            print(f"Model download failed: {e}", file=sys.stderr)
            return 1
        problems = verify_model(model_dir)
    else:
        fetched, problems = [], verify_model(model_dir)
    result = {"model": LOCAL_MODEL, "dir": str(model_dir), "downloaded": fetched, "problems": problems}
    if args.json:
        print(json.dumps(result, indent=2))
    elif problems:
        print(f"Model {LOCAL_MODEL} in {model_dir}: {'; '.join(problems)}", file=sys.stderr)
    else:
        print(f"Model {LOCAL_MODEL} in {model_dir}: OK (pinned checksums verified"
              + (f"; downloaded {', '.join(fetched)})" if fetched else ")"))
    return 1 if problems else 0


def cmd_rag_index(args: argparse.Namespace) -> int:
    try:
        model, embed = embedder_from_env()
    except EmbeddingConfigError as e:
        raise ConfigError(str(e)) from e
    with connect(_db_settings()) as conn:
        report = index_metadata(conn, model, embed)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        kind = "[Simulated] lexical embeddings" if report.model == MOCK_MODEL else "local sentence-embedding model"
        print(f"Metadata index ({report.model}, {kind}): {report.chunks} chunk(s) - "
              f"{report.inserted} inserted, {report.updated} re-embedded, {report.unchanged} unchanged, "
              f"{report.deleted} deleted" + ("; HNSW index rebuilt" if report.index_rebuilt else ""))
    return 0


def cmd_definitions_import(args: argparse.Namespace) -> int:
    result = validate_dictionary(args.file, make_provider(args.mock_snapshot))
    with connect(_db_settings()) as conn:
        if not result.is_valid:
            run_id = record_rejected_import(conn, file_name=args.file.name, error_count=len(result.errors))
            if args.json:
                print(json.dumps({"validation": _validation_dict(args.file, result), "import": None,
                                  "rejected_run_id": run_id}, ensure_ascii=False, indent=2))
            else:
                _print_validation(args.file, result)
                print(f"Nothing imported (run {run_id} recorded as REJECTED): fix the validation errors first.")
            return 1
        report = import_definitions(conn, result.changes, file_name=args.file.name)
    if args.json:
        print(json.dumps({"validation": _validation_dict(args.file, result), "import": report.to_dict()},
                         ensure_ascii=False, indent=2))
    else:
        print(f"Definition import run {report.run_id} ({report.source}): {args.file.name}")
        for i in report.items:
            if i.action != "UNCHANGED":
                print(f"  {i.action:<10} v{i.version:<3} {i.object_type:<7} {i.full_name}")
        print(f"  Summary: {report.counts}")
        print("Note: BASELINE_IMPORT is the bootstrap path and bypasses approval; "
              "run `publish-jobs enqueue-unsynced` to publish it.")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    provider = make_provider(args.mock_snapshot)
    settings = _db_settings()
    report = Syncer(provider, lambda: connect(settings), provider_name="mock").run(
        SyncMode(args.mode.upper()), allow_mass_delete=args.allow_mass_delete)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"Sync run {report.run_id} ({report.mode.value}, source: [Simulated] mock Unity Catalog): "
              f"{report.status}")
        if report.message:
            print(f"  {report.message}")
        for k, v in report.counts.items():
            print(f"  {k:<18} {v}")
        print(f"  watermark: {report.watermark_before} -> {report.watermark_after}")
    return 0 if report.ok else 1


def cmd_reconcile(args: argparse.Namespace) -> int:
    show = tuple(s.upper() for s in args.show) if args.show else tuple(s for s in SYNC_STATUSES if s != "IN_SYNC")
    bad = set(show) - set(SYNC_STATUSES)
    if bad:
        raise ConfigError(f"unknown status {', '.join(sorted(bad))}; choose from {', '.join(SYNC_STATUSES)}")
    with connect(_db_settings()) as conn:
        summary = status_summary(conn)
        entries = entries_with_status(conn, show, limit=args.limit)
    if args.json:
        print(json.dumps({"summary": summary, "entries": entries}, ensure_ascii=False, indent=2))
        return 0
    print(f"{'':<8}" + "".join(f"{s:>16}" for s in SYNC_STATUSES))
    for object_type, counts in summary.items():
        print(f"{object_type:<8}" + "".join(f"{counts[s]:>16}" for s in SYNC_STATUSES))
    if entries:
        print(f"\nEntries with status {', '.join(show)} (up to {args.limit} per object type):")
        for e in entries:
            print(f"  {e['sync_status']:<14} {e['object_type']:<7} {e['full_name']}")
    return 0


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

    p = sub.add_parser("publish", help="preview the UC comments a data dictionary would change (dry run)")
    p.add_argument("file", type=Path)
    p.add_argument("--apply", action="store_true", help=argparse.SUPPRESS)   # retired in Phase 5c: explains why
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--run-log", type=Path, default=DEFAULT_RUN_LOG, help="JSON-lines run log")
    p.set_defaults(func=cmd_publish)

    pa = sub.add_parser("publish-approved", help="publish approved definitions (pending publish jobs) to UC")
    pa.add_argument("--limit", type=int, default=1000, help="max jobs processed in this run")
    pa.add_argument("--no-sync", action="store_true", help="skip the incremental sync after publishing")
    pa.add_argument("--json", action="store_true", help="machine-readable output")
    pa.set_defaults(func=cmd_publish_approved)

    pj = sub.add_parser("publish-jobs", help="publish job queue").add_subparsers(dest="publish_jobs_command",
                                                                                 required=True)
    pe = pj.add_parser("enqueue-unsynced", help="queue jobs for definitions not yet in UC (NOT_PUBLISHED, DRIFTED)")
    pe.add_argument("--json", action="store_true", help="machine-readable output")
    pe.set_defaults(func=cmd_publish_jobs_enqueue)

    db = sub.add_parser("db", help="PostgreSQL schema management").add_subparsers(dest="db_command", required=True)
    db.add_parser("migrate", help="apply pending migrations from db/migrations").set_defaults(func=cmd_db_migrate)
    db.add_parser("create-api-role", help="create/update the API's least-privilege login role from .env"
                  ).set_defaults(func=cmd_db_create_api_role)

    u = sub.add_parser("users", help="user accounts (synthetic users)").add_subparsers(dest="users_command",
                                                                                     required=True)
    ul = u.add_parser("load", help="create/update users from a CSV (new users get DEMO_USER_PASSWORD)")
    ul.add_argument("file", type=Path)
    ul.add_argument("--reset-passwords", action="store_true", help="also reset existing users' passwords")
    ul.add_argument("--insecure-fast-hash", action="store_true", help=argparse.SUPPRESS)   # automated tests only
    ul.set_defaults(func=cmd_users_load)
    up = u.add_parser("set-password", help="set a user's password (prompted), clear lockout, revoke sessions")
    up.add_argument("username")
    up.add_argument("--password-stdin", action="store_true", help="read the password from the first stdin line")
    up.set_defaults(func=cmd_users_set_password)

    hr = sub.add_parser("hr", help="HR hierarchy for head-of-department approval (simulated HR feed)").add_subparsers(
        dest="hr_command", required=True)
    hl = hr.add_parser("load", help="replace the HR hierarchy from a CSV (validated; one transaction)")
    hl.add_argument("file", type=Path)
    hl.add_argument("--json", action="store_true", help="machine-readable output")
    hl.set_defaults(func=cmd_hr_load)

    em = sub.add_parser("emails", help="e-mail notifications (outbox; local mail catcher only)").add_subparsers(
        dest="emails_command", required=True)
    es = em.add_parser("send", help="send queued e-mails to the local mail catcher (Mailpit)")
    es.add_argument("--limit", type=int, default=100, help="at most this many e-mails (default 100)")
    es.add_argument("--json", action="store_true", help="machine-readable output")
    es.set_defaults(func=cmd_emails_send)

    cr = sub.add_parser("change-requests", help="governance change requests").add_subparsers(
        dest="change_requests_command", required=True)
    cl = cr.add_parser("load-sample", help="load the open (DRAFT/PENDING_APPROVAL) sample requests")
    cl.add_argument("file", type=Path)
    cl.add_argument("--json", action="store_true", help="machine-readable output")
    cl.set_defaults(func=cmd_change_requests_load_sample)

    a = sub.add_parser("activity", help="user behaviour events (Phase 6)").add_subparsers(
        dest="activity_command", required=True)
    al = a.add_parser("load-sample", help="load sample behaviour events (idempotent)")
    al.add_argument("file", type=Path)
    al.add_argument("--no-shift", action="store_true",
                    help="keep the original timestamps (default: move them so the last event is yesterday)")
    al.add_argument("--json", action="store_true", help="machine-readable output")
    al.set_defaults(func=cmd_activity_load_sample)
    ap = a.add_parser("purge", help="delete behaviour events older than the retention period")
    ap.add_argument("--older-than-days", type=int, default=DEFAULT_RETENTION_DAYS,
                    help=f"retention in days (default: {DEFAULT_RETENTION_DAYS})")
    ap.add_argument("--dry-run", action="store_true", help="only count the events that would be deleted")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.set_defaults(func=cmd_activity_purge)

    rc = sub.add_parser("recommendations", help="dataset recommendations (Phase 7)").add_subparsers(
        dest="recommendations_command", required=True)
    rg = rc.add_parser("generate", help="compute and store the top-K recommendations for every active user")
    rg.add_argument("--k", type=int, default=DEFAULT_K, help=f"recommendations per user (default {DEFAULT_K})")
    rg.add_argument("--json", action="store_true", help="machine-readable output")
    rg.set_defaults(func=cmd_recommendations_generate)
    rv = rc.add_parser("evaluate", help="offline evaluation with a time-based hold-out (Precision/Recall@K)")
    rv.add_argument("--holdout-days", type=int, default=30, help="days at the end used as the test window")
    rv.add_argument("--validation-days", type=int, default=30,
                    help="days before the hold-out used to choose the semantic weight (Phase 8b)")
    rv.add_argument("--json", action="store_true", help="machine-readable output")
    rv.set_defaults(func=cmd_recommendations_evaluate)

    rg_ = sub.add_parser("rag", help="metadata assistant index and model (Phase 8)").add_subparsers(
        dest="rag_command", required=True)
    ri = rg_.add_parser("index", help="build/refresh chunks and embeddings (incremental; deletes stale ones)")
    ri.add_argument("--json", action="store_true", help="machine-readable output")
    ri.set_defaults(func=cmd_rag_index)
    rm = rg_.add_parser("model", help="local embedding model files (Phase 8b)").add_subparsers(
        dest="model_command", required=True)
    for name, text in (("download", "download the pinned model files (~90 MB) and verify their checksums"),
                       ("verify", "check that the model files are present and match the pinned checksums")):
        mp = rm.add_parser(name, help=text)
        mp.add_argument("--json", action="store_true", help="machine-readable output")
        mp.set_defaults(func=cmd_rag_model)

    d = sub.add_parser("definitions", help="governed business definitions (master data)").add_subparsers(
        dest="definitions_command", required=True)
    di = d.add_parser("import", help="validate a data dictionary and store it as governed definitions")
    di.add_argument("file", type=Path)
    di.add_argument("--json", action="store_true", help="machine-readable output")
    di.set_defaults(func=cmd_definitions_import)

    s = sub.add_parser("sync", help="sync Unity Catalog structure into PostgreSQL")
    s.add_argument("--mode", choices=("full", "incremental"), default="incremental")
    s.add_argument("--allow-mass-delete", action="store_true",
                   help="allow a run that soft-deletes more than 20%% of the active tables")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    s.set_defaults(func=cmd_sync)

    r = sub.add_parser("reconcile", help="compare governed definitions with Unity Catalog comments")
    r.add_argument("--show", nargs="*", metavar="STATUS",
                   help=f"statuses to list (default: all but IN_SYNC); one of {', '.join(SYNC_STATUSES)}")
    r.add_argument("--limit", type=int, default=50, help="max entries listed per object type")
    r.add_argument("--json", action="store_true", help="machine-readable output")
    r.set_defaults(func=cmd_reconcile)
    return parser


def _force_utf8_output() -> None:
    """Always emit UTF-8, so callers (e.g. the Node API reading a pipe) never depend on the Windows locale."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _force_utf8_output()
    load_dotenv(override=False)    # real environment variables win over .env
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        return 2
    except psycopg.OperationalError as e:
        first_line = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        print(f"Cannot connect to PostgreSQL: {first_line}\n"
              "Is Docker Desktop running and the database started (docker compose up -d)?", file=sys.stderr)
        return 2
