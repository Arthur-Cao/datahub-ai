"""Dataset B: 50 fictional users across business departments and application roles."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pandas as pd
from faker import Faker

from .common import REFERENCE_TIME, STREAM_USERS, iso_utc, make_rng, write_csv

# (department, application role, number of users) -- 50 users in total.
DEPARTMENT_PLAN: list[tuple[str, str, int]] = [
    ("Finance", "Business User", 6),
    ("Marketing", "Business User", 6),
    ("Sales", "Business User", 5),
    ("Customer Service", "Business User", 4),
    ("Logistics", "Business User", 4),
    ("Supply Chain", "Business User", 4),
    ("Product", "Business User", 3),
    ("Data & Analytics", "Data Engineer", 8),
    ("Data Governance", "Data Governance Officer", 6),
    ("IT", "Administrator", 4),
]

EMAIL_DOMAIN = "datahub-demo.example.com"  # example.com is reserved for documentation (RFC 2606)

USER_COLUMNS = ["user_id", "username", "department", "role", "email", "created_at"]


def generate_users(seed: int) -> pd.DataFrame:
    rng = make_rng(seed, STREAM_USERS)
    fake = Faker("en_US")
    fake.seed_instance(seed)

    slots = [(dept, role) for dept, role, n in DEPARTMENT_PLAN for _ in range(n)]
    order = rng.permutation(len(slots))  # interleave departments so user_id does not reveal department

    used_usernames: set[str] = set()
    rows = []
    for i, slot_index in enumerate(order, start=1):
        dept, role = slots[slot_index]
        first, last = fake.unique.first_name(), fake.unique.last_name()
        base = f"{re.sub(r'[^a-z]', '', first.lower())}.{re.sub(r'[^a-z]', '', last.lower())}"
        username = base
        suffix = 2
        while username in used_usernames:
            username = f"{base}{suffix}"
            suffix += 1
        used_usernames.add(username)

        created = REFERENCE_TIME - timedelta(days=int(rng.integers(200, 560)),
                                             hours=int(rng.integers(0, 24)), minutes=int(rng.integers(0, 60)))
        rows.append({
            "user_id": f"U{i:03d}",
            "username": username,
            "department": dept,
            "role": role,
            "email": f"{username}@{EMAIL_DOMAIN}",
            "created_at": iso_utc(created),
        })
    return pd.DataFrame(rows, columns=USER_COLUMNS)


def generate(seed: int, output_dir: Path) -> tuple[Path, pd.DataFrame]:
    users = generate_users(seed)
    path = output_dir / "users.csv"
    write_csv(users, path)
    return path, users
