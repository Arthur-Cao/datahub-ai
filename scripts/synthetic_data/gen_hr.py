"""Dataset G: a fictional HR hierarchy for the 50 users (Phase 10a, ADR-040) -- who reports to whom.

Derived deterministically from users.csv (no randomness), so it never changes the users themselves:
  * a CEO (E000) without a portal account is the root of the hierarchy;
  * in every department the user with the highest user_id is the head of department;
  * departments with at least LEAD_MIN_SIZE people get a team lead (the next highest user_id) who reports to the
    head; the other members report to the lead, so finding a HOD walks up more than one level;
  * heads report to the CEO, except where DEPARTMENT_REPORTS_TO puts a department under another department's head
    (Logistics under Supply Chain), so a HOD's own request goes to the next head up.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .common import write_csv
from .gen_users import EMAIL_DOMAIN

HR_COLUMNS = ["employee_id", "user_id", "full_name", "email", "department", "job_title", "reports_to",
              "is_department_head"]

CEO_ID = "E000"
LEAD_MIN_SIZE = 5
# Department whose head reports to another department's head instead of the CEO.
DEPARTMENT_REPORTS_TO: dict[str, str] = {"Logistics": "Supply Chain"}


def employee_id(user_id: str) -> str:
    return f"E{user_id[1:]}"          # U005 -> E005


def full_name(username: str) -> str:
    return " ".join(part.capitalize() for part in username.split("."))


def generate_hr(users: pd.DataFrame) -> pd.DataFrame:
    rows = [{"employee_id": CEO_ID, "user_id": "", "full_name": "Morgan Hale", "email": f"ceo@{EMAIL_DOMAIN}",
             "department": "Executive", "job_title": "Chief Executive Officer", "reports_to": "",
             "is_department_head": True}]
    heads: dict[str, str] = {}
    members_by_dept = {dept: group.sort_values("user_id") for dept, group in users.groupby("department", sort=True)}
    for dept, group in members_by_dept.items():
        heads[dept] = employee_id(group["user_id"].iloc[-1])

    for dept, group in members_by_dept.items():
        ids = list(group["user_id"])
        head = ids[-1]
        lead = ids[-2] if len(ids) >= LEAD_MIN_SIZE else None
        for _, u in group.iterrows():
            uid = u["user_id"]
            if uid == head:
                title, manager, is_head = f"Head of {dept}", heads.get(DEPARTMENT_REPORTS_TO.get(dept, ""), CEO_ID), True
            elif uid == lead:
                title, manager, is_head = f"Team Lead, {dept}", employee_id(head), False
            else:
                title, manager, is_head = f"{u['role']}, {dept}", employee_id(lead or head), False
            rows.append({"employee_id": employee_id(uid), "user_id": uid, "full_name": full_name(u["username"]),
                         "email": u["email"], "department": dept, "job_title": title, "reports_to": manager,
                         "is_department_head": is_head})
    return pd.DataFrame(rows, columns=HR_COLUMNS).sort_values("employee_id", ignore_index=True)


def generate(users: pd.DataFrame, output_dir: Path) -> Path:
    path = output_dir / "hr_employees.csv"
    write_csv(generate_hr(users), path)
    return path
