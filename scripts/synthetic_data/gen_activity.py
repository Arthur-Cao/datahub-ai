"""Dataset C: ~10,000 user interaction events generated from a behavioural model.

Model (why it is not purely random):
  1. Department -> domain affinity: Finance users mostly look at finance tables, etc.
  2. Global table popularity: some tables (customer_info, customer_order) are hot.
  3. Personal taste: each user's preferences are a Dirichlet perturbation of the
     department profile plus two "favourite" tables. Users in the same department
     are similar but not identical, and popular tables create cross-department
     overlap -- exactly what collaborative filtering needs.
  4. Sessions: SEARCH -> VIEW_TABLE -> VIEW_COLUMN*, sometimes a second related table,
     sometimes starting from CLICK_RECOMMENDATION.
  5. Permissions: Business Users never view RESTRICTED columns (see DECISIONS.md).
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .catalog_spec import CATALOG_NAME, TABLES, TableSpec
from .common import (ACTIVITY_WINDOW_DAYS, REFERENCE_TIME, STREAM_ACTIVITY, business_hours_timestamp, iso_utc,
                     make_rng, random_past_day, write_csv)

TARGET_EVENTS = 10_000

ACTIVITY_COLUMNS = [
    "event_id", "user_id", "catalog_name", "schema_name", "table_name", "column_name",
    "action_type", "search_keyword", "event_timestamp",
]

_EVEN = {s: 1 / 6 for s in ("customer", "sales", "finance", "product", "inventory", "logistics")}

DEPARTMENT_DOMAIN_AFFINITY: dict[str, dict[str, float]] = {
    "Finance":          {"finance": 0.55, "sales": 0.20, "customer": 0.08, "product": 0.07, "inventory": 0.05, "logistics": 0.05},
    "Marketing":        {"customer": 0.45, "sales": 0.30, "product": 0.15, "finance": 0.04, "inventory": 0.02, "logistics": 0.04},
    "Sales":            {"sales": 0.45, "customer": 0.25, "product": 0.15, "finance": 0.08, "inventory": 0.04, "logistics": 0.03},
    "Customer Service": {"customer": 0.35, "sales": 0.30, "logistics": 0.25, "finance": 0.05, "product": 0.03, "inventory": 0.02},
    "Logistics":        {"logistics": 0.55, "inventory": 0.20, "sales": 0.15, "customer": 0.05, "product": 0.03, "finance": 0.02},
    "Supply Chain":     {"inventory": 0.45, "logistics": 0.25, "product": 0.20, "sales": 0.05, "finance": 0.03, "customer": 0.02},
    "Product":          {"product": 0.45, "sales": 0.25, "inventory": 0.15, "customer": 0.10, "finance": 0.03, "logistics": 0.02},
    "Data & Analytics": _EVEN,
    "Data Governance":  _EVEN,
    "IT":               _EVEN,
}

TABLE_POPULARITY: dict[str, float] = {
    "customer_info": 1.0, "customer_address": 0.5, "customer_preferences": 0.4,
    "customer_order": 1.0, "order_details": 0.7, "refund_history": 0.6,
    "payment_history": 0.9, "invoice_details": 0.7, "financial_summary": 0.6,
    "product_info": 0.9, "product_category": 0.4,
    "inventory_balance": 0.8, "stock_movement": 0.5,
    "delivery_tracking": 0.6, "warehouse_info": 0.4, "shipment_details": 0.7,
}

ROLE_ACTIVITY_LEVEL = {"Business User": 1.0, "Data Engineer": 1.3, "Data Governance Officer": 0.8, "Administrator": 0.3}

DIRICHLET_CONCENTRATION = 40.0  # higher = users closer to their department profile
FAVOURITE_BOOST = 3.0
AUDIT_COLUMNS = {"created_at", "updated_at"}


def department_table_profile(department: str) -> np.ndarray:
    affinity = DEPARTMENT_DOMAIN_AFFINITY[department]
    weights = np.zeros(len(TABLES))
    for schema, share in affinity.items():
        idx = [i for i, t in enumerate(TABLES) if t.schema == schema]
        pop = np.array([TABLE_POPULARITY[TABLES[i].name] for i in idx])
        weights[idx] = share * pop / pop.sum()
    return weights / weights.sum()


def user_table_preferences(rng: np.random.Generator, department: str) -> np.ndarray:
    base = department_table_profile(department)
    prefs = rng.dirichlet(DIRICHLET_CONCENTRATION * base + 0.05)
    favourites = rng.choice(len(TABLES), size=2, replace=False, p=base)
    prefs[favourites] *= FAVOURITE_BOOST
    return prefs / prefs.sum()


def _search_keyword(rng: np.random.Generator, table: TableSpec, visible_columns) -> str:
    if rng.random() < 0.7:
        return str(rng.choice(table.search_terms))
    return str(rng.choice([c.business_name for c in visible_columns])).lower()


def generate_activity(seed: int, users: pd.DataFrame) -> pd.DataFrame:
    rng = make_rng(seed, STREAM_ACTIVITY)

    user_ids = users["user_id"].tolist()
    roles = dict(zip(users["user_id"], users["role"]))
    prefs = {u: user_table_preferences(rng, d) for u, d in zip(users["user_id"], users["department"])}
    activity = np.array([ROLE_ACTIVITY_LEVEL[roles[u]] * rng.lognormal(0.0, 0.5) for u in user_ids])
    activity /= activity.sum()

    def visible_columns(user_id: str, table: TableSpec):
        cols = [c for c in table.columns if c.name not in AUDIT_COLUMNS]
        if roles[user_id] == "Business User":
            cols = [c for c in cols if c.sensitivity != "RESTRICTED"]
        return cols

    events: list[dict] = []

    def add(user_id, ts, action, table=None, column=None, keyword=None):
        if ts >= REFERENCE_TIME:  # a late-night session can run past "now": drop events in the future
            return
        events.append({
            "user_id": user_id,
            "catalog_name": CATALOG_NAME if table else None,
            "schema_name": table.schema if table else None,
            "table_name": table.name if table else None,
            "column_name": column,
            "action_type": action,
            "search_keyword": keyword,
            "_ts": ts,
        })

    def view_table(user_id, ts, table):
        add(user_id, ts, "VIEW_TABLE", table)
        cols = visible_columns(user_id, table)
        n_cols = min(int(rng.poisson(1.5)), len(cols))
        for c_idx in rng.choice(len(cols), size=n_cols, replace=False):
            ts += timedelta(seconds=int(rng.integers(5, 60)))
            add(user_id, ts, "VIEW_COLUMN", table, cols[c_idx].name)
        return ts

    while len(events) < TARGET_EVENTS:
        user_id = user_ids[int(rng.choice(len(user_ids), p=activity))]
        ts = business_hours_timestamp(rng, random_past_day(rng, ACTIVITY_WINDOW_DAYS))
        table = TABLES[int(rng.choice(len(TABLES), p=prefs[user_id]))]

        entry = rng.random()
        if entry < 0.55:
            add(user_id, ts, "SEARCH", keyword=_search_keyword(rng, table, visible_columns(user_id, table)))
            if rng.random() < 0.85:
                ts = view_table(user_id, ts + timedelta(seconds=int(rng.integers(3, 30))), table)
        elif entry < 0.63:
            add(user_id, ts, "CLICK_RECOMMENDATION", table)
            ts = view_table(user_id, ts + timedelta(seconds=int(rng.integers(1, 5))), table)
        else:
            ts = view_table(user_id, ts, table)

        if rng.random() < 0.35:  # continue browsing a related table
            second = TABLES[int(rng.choice(len(TABLES), p=prefs[user_id]))]
            ts = view_table(user_id, ts + timedelta(seconds=int(rng.integers(10, 120))), second)

    df = pd.DataFrame(events)
    df = df.sort_values(["_ts", "user_id"], kind="stable").reset_index(drop=True)
    df["event_timestamp"] = df["_ts"].map(iso_utc)
    df["event_id"] = [f"E{i:06d}" for i in range(1, len(df) + 1)]
    return df[ACTIVITY_COLUMNS]


def generate(seed: int, users: pd.DataFrame, output_dir: Path) -> Path:
    path = output_dir / "user_activity.csv"
    write_csv(generate_activity(seed, users), path)
    return path
