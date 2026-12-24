"""Data quality tests for the Phase 0 synthetic datasets.

Run from the repository root:
    .venv\\Scripts\\python -m pytest tests/data -v
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from itertools import combinations
from pathlib import Path

import pandas as pd
import pytest

from scripts.synthetic_data.catalog_spec import (CATALOG_NAME, SENSITIVITY_LEVELS, TABLES, TABLES_BY_KEY,
                                                 get_table)
from scripts.synthetic_data.common import (ACTIVITY_WINDOW_DAYS, APP_ROLES, COLUMN_FIELDS, REFERENCE_TIME,
                                           TABLE_FIELDS)
from scripts.synthetic_data.generate_all import generate_all

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMITTED_DATA = REPO_ROOT / "sample_data"
SEED = 42

DATA_TYPE_PATTERN = re.compile(
    r"^(BIGINT|INT|SMALLINT|TINYINT|STRING|BOOLEAN|DATE|TIMESTAMP|DOUBLE|FLOAT|DECIMAL\((\d+),(\d+)\))$")
IDENTIFIER_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


def content_hash(path: Path) -> str:
    """SHA-256 of a file's content.

    An .xlsx is a zip archive, and the deflated bytes depend on the zlib build (CPython 3.14 on Windows ships
    zlib-ng, Linux uses system zlib), so identical workbooks can differ byte for byte between machines. For
    .xlsx files hash each entry's name, timestamp and decompressed bytes instead: any change to the data, a
    sheet or the document properties still changes the hash, the compressor does not.
    """
    if path.suffix != ".xlsx":
        return hashlib.sha256(path.read_bytes()).hexdigest()
    digest = hashlib.sha256()
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            digest.update(f"{info.filename}\0{info.date_time}\0".encode("utf-8"))
            digest.update(archive.read(info.filename))
    return digest.hexdigest()


def file_hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): content_hash(p)
        for p in sorted(root.rglob("*")) if p.is_file()
    }


@pytest.fixture(scope="session")
def generated(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("run1")
    generate_all(SEED, out)
    return out


@pytest.fixture(scope="session")
def users(generated) -> pd.DataFrame:
    return pd.read_csv(generated / "users.csv")


@pytest.fixture(scope="session")
def activity(generated) -> pd.DataFrame:
    return pd.read_csv(generated / "user_activity.csv")


@pytest.fixture(scope="session")
def approvals(generated) -> pd.DataFrame:
    return pd.read_csv(generated / "approval_requests.csv")


@pytest.fixture(scope="session")
def hr(generated) -> pd.DataFrame:
    return pd.read_csv(generated / "hr_employees.csv", dtype=str, keep_default_na=False)


# --------------------------------------------------------------------------- reproducibility

def test_same_seed_produces_identical_files(generated, tmp_path):
    generate_all(SEED, tmp_path)
    assert file_hashes(generated) == file_hashes(tmp_path)


def test_different_seed_produces_different_activity(generated, tmp_path):
    generate_all(SEED + 1, tmp_path)
    assert file_hashes(generated)["user_activity.csv"] != file_hashes(tmp_path)["user_activity.csv"]


def test_committed_sample_data_is_up_to_date(generated):
    assert COMMITTED_DATA.exists(), "run the generator to create sample_data/"
    assert file_hashes(COMMITTED_DATA) == file_hashes(generated), \
        "sample_data/ is stale: re-run python -m scripts.synthetic_data.generate_all --seed 42"


# --------------------------------------------------------------------------- catalog spec

def test_catalog_has_required_tables():
    expected = {
        "customer": {"customer_info", "customer_address", "customer_preferences"},
        "sales": {"customer_order", "order_details", "refund_history"},
        "finance": {"payment_history", "invoice_details", "financial_summary"},
        "product": {"product_info", "product_category"},
        "inventory": {"inventory_balance", "stock_movement"},
        "logistics": {"delivery_tracking", "warehouse_info", "shipment_details"},
    }
    actual: dict[str, set[str]] = {}
    for t in TABLES:
        actual.setdefault(t.schema, set()).add(t.name)
    assert actual == expected


@pytest.mark.parametrize("table", TABLES, ids=lambda t: t.full_name)
def test_table_spec_is_well_formed(table):
    assert 10 <= len(table.columns) <= 20
    names = [c.name for c in table.columns]
    assert len(names) == len(set(names)), "duplicate column names"
    assert sum(c.primary_key for c in table.columns) == 1, "exactly one primary key"
    assert table.definition.strip() and table.business_name.strip()
    for c in table.columns:
        assert IDENTIFIER_PATTERN.match(c.name), c.name
        assert DATA_TYPE_PATTERN.match(c.data_type), f"{c.name}: {c.data_type}"
        assert c.sensitivity in SENSITIVITY_LEVELS
        assert c.definition.strip() and c.business_name.strip()
        if c.primary_key:
            assert not c.nullable


def test_foreign_keys_reference_existing_primary_keys():
    for t in TABLES:
        for c in t.columns:
            if c.foreign_key:
                schema, table, column = c.foreign_key.split(".")
                target = TABLES_BY_KEY[(schema, table)].column(column)
                assert target.primary_key, f"{t.full_name}.{c.name} -> {c.foreign_key} is not a PK"
                assert target.data_type == c.data_type


# --------------------------------------------------------------------------- A: data dictionary

def test_data_dictionary_structure(generated):
    sheets = pd.read_excel(generated / "data_dictionary.xlsx", sheet_name=None)
    assert {"tables", "columns"} <= set(sheets)
    assert list(sheets["tables"].columns) == TABLE_FIELDS
    assert list(sheets["columns"].columns) == COLUMN_FIELDS
    assert len(sheets["tables"]) == len(TABLES)
    assert len(sheets["columns"]) == sum(len(t.columns) for t in TABLES)
    assert sheets["tables"].notna().all().all()
    assert sheets["columns"].notna().all().all()
    assert set(sheets["columns"]["nullable"]) == {"YES", "NO"}


# --------------------------------------------------------------------------- B: users

def test_users(users):
    assert len(users) == 50
    assert users["user_id"].is_unique and users["username"].is_unique and users["email"].is_unique
    assert set(users["role"]) == set(APP_ROLES)
    assert users["email"].str.endswith("@datahub-demo.example.com").all()
    assert (users.loc[users["role"] == "Data Governance Officer", "department"] == "Data Governance").all()
    assert (pd.to_datetime(users["created_at"]) < pd.Timestamp(REFERENCE_TIME, tz="UTC")).all()


# --------------------------------------------------------------------------- C: user activity

def test_activity_volume_and_actions(activity):
    assert 9_500 <= len(activity) <= 10_500
    assert activity["event_id"].is_unique
    assert set(activity["action_type"]) == {"SEARCH", "VIEW_TABLE", "VIEW_COLUMN", "CLICK_RECOMMENDATION"}


def test_activity_references_exist(activity, users):
    assert set(activity["user_id"]) <= set(users["user_id"])
    searches = activity[activity["action_type"] == "SEARCH"]
    assert searches["search_keyword"].notna().all() and searches["table_name"].isna().all()
    others = activity[activity["action_type"] != "SEARCH"]
    assert (others["catalog_name"] == CATALOG_NAME).all()
    for schema, table in others[["schema_name", "table_name"]].drop_duplicates().itertuples(index=False):
        assert (schema, table) in TABLES_BY_KEY
    col_views = activity[activity["action_type"] == "VIEW_COLUMN"]
    assert col_views["column_name"].notna().all()
    for schema, table, column in col_views[["schema_name", "table_name", "column_name"]].drop_duplicates() \
            .itertuples(index=False):
        get_table(schema, table).column(column)  # raises KeyError if the column does not exist


def test_activity_timestamps_within_window(activity):
    ts = pd.to_datetime(activity["event_timestamp"])
    ref = pd.Timestamp(REFERENCE_TIME, tz="UTC")
    assert ts.max() < ref
    assert ts.min() >= ref - pd.Timedelta(days=ACTIVITY_WINDOW_DAYS + 1)
    assert ts.is_monotonic_increasing


def test_business_users_never_view_restricted_columns(activity, users):
    business_users = set(users.loc[users["role"] == "Business User", "user_id"])
    views = activity[(activity["action_type"] == "VIEW_COLUMN") & activity["user_id"].isin(business_users)]
    for schema, table, column in views[["schema_name", "table_name", "column_name"]].itertuples(index=False):
        assert get_table(schema, table).column(column).sensitivity != "RESTRICTED"


def _domain_share(activity, users, department, schemas):
    df = activity[activity["table_name"].notna()].merge(users[["user_id", "department"]], on="user_id")
    dept = df[df["department"] == department]
    return dept["schema_name"].isin(schemas).mean(), df["schema_name"].isin(schemas).mean()


def test_finance_users_prefer_finance_tables(activity, users):
    dept_share, overall_share = _domain_share(activity, users, "Finance", ["finance"])
    assert dept_share > 2 * overall_share


def test_marketing_users_prefer_customer_and_sales_tables(activity, users):
    dept_share, overall_share = _domain_share(activity, users, "Marketing", ["customer", "sales"])
    assert dept_share > 1.3 * overall_share


def test_users_have_overlapping_interests(activity, users):
    """Collaborative filtering needs overlap: same-department users share more tables than random pairs."""
    viewed = activity[activity["action_type"] == "VIEW_TABLE"].groupby("user_id")["table_name"].apply(set)
    dept = users.set_index("user_id")["department"]

    def jaccard(a, b):
        return len(a & b) / len(a | b)

    same, diff = [], []
    for u1, u2 in combinations(viewed.index, 2):
        (same if dept[u1] == dept[u2] else diff).append(jaccard(viewed[u1], viewed[u2]))
    assert sum(diff) / len(diff) > 0.1, "some cross-department overlap"
    assert sum(same) / len(same) > sum(diff) / len(diff), "stronger overlap within a department"


# --------------------------------------------------------------------------- D: approval requests

def test_approval_requests(approvals, users):
    assert len(approvals) == 100
    assert approvals["request_id"].is_unique
    statuses = {"DRAFT", "PENDING_APPROVAL", "APPROVED", "REJECTED", "PUBLISHED", "PUBLISH_FAILED"}
    assert set(approvals["request_status"]) == statuses

    role = users.set_index("user_id")["role"]
    assert approvals["requester_id"].map(role).isin(["Business User", "Data Engineer"]).all()

    reviewed = approvals[approvals["request_status"].isin(["APPROVED", "REJECTED", "PUBLISHED", "PUBLISH_FAILED"])]
    assert (reviewed["approver_id"].map(role) == "Data Governance Officer").all()
    assert reviewed["approval_comments"].notna().all()
    assert (pd.to_datetime(reviewed["reviewed_at"]) > pd.to_datetime(reviewed["submitted_at"])).all()

    open_ = approvals[approvals["request_status"].isin(["DRAFT", "PENDING_APPROVAL"])]
    assert open_["approver_id"].isna().all() and open_["reviewed_at"].isna().all()
    assert approvals.loc[approvals["request_status"] == "DRAFT", "submitted_at"].isna().all()
    assert approvals.loc[approvals["request_status"] != "DRAFT", "submitted_at"].notna().all()

    objects = approvals[["schema_name", "table_name", "column_name"]].fillna("")
    assert not objects.duplicated().any(), "at most one request per object"


def test_approval_definitions_match_spec(approvals):
    for row in approvals.itertuples(index=False):
        table = get_table(row.schema_name, row.table_name)
        current = table.definition if pd.isna(row.column_name) else table.column(row.column_name).definition
        assert row.current_definition == current
        assert row.proposed_definition != row.current_definition


# --------------------------------------------------------------------------- E: validation cases

REQUIRED_SCENARIOS = {
    "non_existent_tables", "non_existent_columns", "duplicate_records", "missing_business_definitions",
    "invalid_data_types", "special_characters", "single_quotes", "empty_values",
    "unchanged_comments", "modified_comments",
}


def test_validation_cases_cover_all_scenarios(generated):
    manifest = json.loads((generated / "validation_cases" / "expected_results.json").read_text(encoding="utf-8"))
    covered = {s for case in manifest["cases"] for s in case["scenarios"]}
    assert REQUIRED_SCENARIOS <= covered
    assert any(c["expected_valid"] for c in manifest["cases"])
    assert any(not c["expected_valid"] for c in manifest["cases"])


def test_validation_case_files_match_manifest(generated):
    case_dir = generated / "validation_cases"
    manifest = json.loads((case_dir / "expected_results.json").read_text(encoding="utf-8"))
    for case in manifest["cases"]:
        sheets = pd.read_excel(case_dir / case["file"], sheet_name=None)
        if case["expected_valid"]:
            assert case["expected_errors"] == [] and case["expected_changes"]
        else:
            assert case["expected_errors"], case["file"]
        for err in case["expected_errors"]:
            assert err["code"] in manifest["error_codes"]
            if err["row"] is not None and err["row"] > 1:
                assert err["row"] <= len(sheets[err["sheet"]]) + 1, f"{case['file']}: row out of range"


# --------------------------------------------------------------------------- F: RAG evaluation set

def test_rag_eval_dataset(generated):
    lines = (generated / "rag_eval" / "rag_eval_questions.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert len(records) >= 50
    assert len({r["question_id"] for r in records}) == len(records)

    types = pd.Series([r["question_type"] for r in records]).value_counts()
    for qtype in ["exact_keyword", "semantic", "cross_domain", "ambiguous", "no_answer", "restricted"]:
        assert types.get(qtype, 0) >= 5, qtype

    for r in records:
        for ref in r["expected_tables"]:
            get_table(*ref.split("."))
        for ref in r["expected_columns"]:
            schema, table, column = ref.split(".")
            assert f"{schema}.{table}" in r["expected_tables"], f"{r['question_id']}: column table not listed"
            col = get_table(schema, table).column(column)
            assert r["reference_definitions"][ref] == col.definition
            if r["asking_role"] == "Business User" and r["expected_behaviour"] != "RESTRICTED":
                assert col.sensitivity != "RESTRICTED", f"{r['question_id']}: BU answer cites restricted column"
        if r["expected_behaviour"] == "NO_ANSWER":
            assert not r["expected_tables"] and not r["expected_columns"]
        if r["expected_behaviour"] == "RESTRICTED":
            assert r["asking_role"] == "Business User"
            assert any(get_table(*c.split(".")[:2]).column(c.split(".")[2]).sensitivity == "RESTRICTED"
                       for c in r["expected_columns"])



# --------------------------------------------------------------------------- G: HR hierarchy (Phase 10a)

def _nearest_head_above(hr: pd.DataFrame, employee: str) -> str | None:
    by_id = hr.set_index("employee_id")
    manager, seen = by_id.at[employee, "reports_to"], {employee}
    while manager:
        assert manager not in seen, f"reporting cycle at {manager}"
        seen.add(manager)
        if by_id.at[manager, "is_department_head"] == "True":
            return manager
        manager = by_id.at[manager, "reports_to"]
    return None


def test_hr_covers_every_user_once_under_one_root(hr, users):
    people = hr[hr["user_id"] != ""]
    assert sorted(people["user_id"]) == sorted(users["user_id"])
    assert hr["employee_id"].is_unique
    roots = hr[hr["reports_to"] == ""]
    assert list(roots["employee_id"]) == ["E000"] and roots["user_id"].iloc[0] == ""   # the CEO has no account
    assert set(hr["reports_to"]) - {""} <= set(hr["employee_id"])
    merged = people.merge(users, on="user_id", suffixes=("", "_user"))
    assert (merged["email"] == merged["email_user"]).all() and (merged["department"] == merged["department_user"]).all()


def test_hr_has_one_head_per_department_and_everyone_finds_a_head(hr, users):
    heads = hr[(hr["is_department_head"] == "True") & (hr["user_id"] != "")]
    assert sorted(heads["department"]) == sorted(users["department"].unique())
    for employee in hr.loc[hr["user_id"] != "", "employee_id"]:
        head = _nearest_head_above(hr, employee)
        assert head is not None and head != employee


def test_hr_examples_used_by_the_tests(hr):
    by_user = hr.set_index("user_id")
    assert _nearest_head_above(hr, by_user.at["U005", "employee_id"]) == "E047"      # robert -> lead -> head of Sales
    assert by_user.at["U005", "reports_to"] == "E046"                               # via the team lead
    assert _nearest_head_above(hr, by_user.at["U045", "employee_id"]) == "E049"      # Logistics head -> Supply Chain
    assert _nearest_head_above(hr, by_user.at["U047", "employee_id"]) == "E000"      # Sales head -> CEO (top)
