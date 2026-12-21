"""Dataset D: ~100 metadata change requests across all workflow states.

Consistency rules enforced here (and tested):
  * requesters are Business Users or Data Engineers; approvers are Data Governance Officers;
  * DRAFT has no submitted_at; DRAFT and PENDING_APPROVAL have no approver or review;
  * reviewed_at is always after submitted_at;
  * current_definition is the definition currently in the catalog spec;
  * each request targets a different object (at most one open request per object).
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .catalog_spec import CATALOG_NAME, TABLES
from .common import STREAM_APPROVALS, business_hours_timestamp, iso_utc, make_rng, random_past_day, write_csv
from .gen_activity import DEPARTMENT_DOMAIN_AFFINITY

STATUS_COUNTS = {
    "DRAFT": 7,
    "PENDING_APPROVAL": 25,
    "APPROVED": 15,
    "REJECTED": 15,
    "PUBLISHED": 30,
    "PUBLISH_FAILED": 8,
}
REVIEWED_STATUSES = {"APPROVED", "REJECTED", "PUBLISHED", "PUBLISH_FAILED"}
TABLE_LEVEL_SHARE = 0.15

APPROVAL_COLUMNS = [
    "request_id", "requester_id", "catalog_name", "schema_name", "table_name", "column_name",
    "current_definition", "proposed_definition", "request_status", "approver_id",
    "submitted_at", "reviewed_at", "approval_comments",
]

IMPROVEMENTS = [
    "{d} Maintained by the {owner}.",
    "{d} Refer to the {domain} business glossary for the list of allowed values.",
    "{d} Populated daily by the {domain} ingestion pipeline.",
    "{d} Confirmed with the {owner}; use this field for {domain_lower} reporting.",
    "{d} Owner's note: definition reviewed during the quarterly metadata review.",
    "{d} Historical records before 2024 may be incomplete.",
]
VAGUE_PROPOSALS = [
    "TBD",
    "Same as source system.",
    "{business_name}.",
    "Data field used by the business.",
    "To be confirmed by IT.",
    "Info about {domain_lower}.",
]
APPROVE_COMMENTS = [
    "Approved: clear and consistent with the {domain} glossary.",
    "Approved after confirming with the {owner}.",
    "Approved. Wording aligned with existing definitions.",
    "Approved: adds useful context for business users.",
]
REJECT_COMMENTS = [
    "Rejected: definition is too vague to help business users.",
    "Rejected: proposed text repeats the object name and adds no business meaning.",
    "Rejected: please describe what the field represents and how it is populated.",
    "Rejected: placeholder text is not allowed in published metadata.",
]


def _pick_requester(rng, users: pd.DataFrame, schema: str) -> str:
    candidates = users[users["role"].isin(["Business User", "Data Engineer"])]
    weights = np.array([
        DEPARTMENT_DOMAIN_AFFINITY[d][schema] if r == "Business User" else 0.15
        for d, r in zip(candidates["department"], candidates["role"])
    ])
    return candidates["user_id"].iloc[int(rng.choice(len(candidates), p=weights / weights.sum()))]


def generate_approvals(seed: int, users: pd.DataFrame) -> pd.DataFrame:
    rng = make_rng(seed, STREAM_APPROVALS)
    total = sum(STATUS_COUNTS.values())
    n_tables = round(total * TABLE_LEVEL_SHARE)

    table_objects = [(t, None) for t in TABLES]
    column_objects = [(t, c) for t in TABLES for c in t.columns if c.name not in {"created_at", "updated_at"}]
    targets = [table_objects[i] for i in rng.choice(len(table_objects), size=n_tables, replace=False)]
    targets += [column_objects[i] for i in rng.choice(len(column_objects), size=total - n_tables, replace=False)]
    rng.shuffle(targets)

    statuses = [s for s, n in STATUS_COUNTS.items() for _ in range(n)]
    rng.shuffle(statuses)
    approvers = users.loc[users["role"] == "Data Governance Officer", "user_id"].tolist()

    rows = []
    for (table, column), status in zip(targets, statuses):
        current = column.definition if column else table.definition
        fmt = {
            "d": current, "owner": table.owner, "domain": table.domain, "domain_lower": table.domain.lower(),
            "business_name": column.business_name if column else table.business_name,
        }
        template_pool = VAGUE_PROPOSALS if status == "REJECTED" else IMPROVEMENTS
        proposed = str(rng.choice(template_pool)).format(**fmt)

        submitted = business_hours_timestamp(rng, random_past_day(rng, 120, min_days=2))
        reviewed = approver = comment = None
        if status in REVIEWED_STATUSES:
            reviewed = submitted + timedelta(hours=int(rng.integers(1, 96)), minutes=int(rng.integers(0, 60)))
            approver = str(rng.choice(approvers))
            pool = REJECT_COMMENTS if status == "REJECTED" else APPROVE_COMMENTS
            comment = str(rng.choice(pool)).format(**fmt)

        rows.append({
            "requester_id": _pick_requester(rng, users, table.schema),
            "catalog_name": CATALOG_NAME,
            "schema_name": table.schema,
            "table_name": table.name,
            "column_name": column.name if column else None,
            "current_definition": current,
            "proposed_definition": proposed,
            "request_status": status,
            "approver_id": approver,
            "_submitted": submitted,
            "submitted_at": None if status == "DRAFT" else iso_utc(submitted),
            "reviewed_at": iso_utc(reviewed) if reviewed else None,
            "approval_comments": comment,
        })

    df = pd.DataFrame(rows)
    df = df.sort_values(["_submitted", "table_name"], kind="stable").reset_index(drop=True)
    df["request_id"] = [f"CR-{i:04d}" for i in range(1, len(df) + 1)]
    return df[APPROVAL_COLUMNS]


def generate(seed: int, users: pd.DataFrame, output_dir: Path) -> Path:
    path = output_dir / "approval_requests.csv"
    write_csv(generate_approvals(seed, users), path)
    return path
