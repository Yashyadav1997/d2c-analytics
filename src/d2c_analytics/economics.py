"""Unit economics from an orders export and a cost export.

Definitions (stated once, used everywhere):
  revenue            gross_value - discount, on DELIVERED orders only
  gross profit       revenue - cogs, on delivered orders
  new customer       a customer on the month of their first delivered order
  loaded CAC         all acquisition-related costs / new customers (not orders, not platform conversions)
  platform-style CAC media spend only / new customers (what an ad dashboard would suggest)

Two choices worth knowing about:
  * Costs and new customers are matched within a window of months (default 1). Costs lead customers,
    so a trailing window (for example 3) smooths launches and campaigns.
  * Cohort payback is read from observed cumulative gross profit per customer, not from a formula
    that assumes a steady repeat rate. A cohort age is only reported if every cohort that contributes
    to it had a full month of observation at that age.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .schema import DataError

ORDER_STATUSES = {"delivered", "cancelled", "returned"}
COST_CATEGORIES = {"media", "agency", "creative", "tools", "team", "other"}


def month_of(d) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_index(m: str) -> int:
    return int(m[:4]) * 12 + int(m[5:]) - 1


def month_from_index(i: int) -> str:
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def net_revenue(o: dict) -> float:
    return o["gross_value"] - o["discount"]


def gross_profit(o: dict) -> float:
    return net_revenue(o) - o["cogs"]


def validate_orders(orders: list[dict]) -> None:
    bad = []
    for i, o in enumerate(orders, start=2):
        if o["status"] not in ORDER_STATUSES:
            bad.append(f"orders row {i}: status {o['status']!r} is not one of {sorted(ORDER_STATUSES)}")
        if o["discount"] > o["gross_value"]:
            bad.append(f"orders row {i}: discount exceeds gross_value")
        if len(bad) >= 25:
            break
    if bad:
        raise DataError("\n".join(bad))


def first_delivered(orders: list[dict]) -> dict:
    """customer_id -> date of first delivered order."""
    first = {}
    for o in orders:
        if o["status"] == "delivered" and (o["customer_id"] not in first or o["order_date"] < first[o["customer_id"]]):
            first[o["customer_id"]] = o["order_date"]
    return first


@dataclass
class MonthRow:
    month: str
    new_customers: int
    media: float
    other_costs: float
    platform_cac: float | None
    loaded_cac: float | None
    revenue: float
    gross_profit: float
    gross_margin: float | None
    break_even_roas: float | None
    first_order_gp_per_new_customer: float | None


def monthly_economics(orders: list[dict], costs: list[dict], window: int = 1) -> list[MonthRow]:
    if window < 1:
        raise DataError("window must be at least 1 month")
    first = first_delivered(orders)
    new_by_month: dict[str, int] = defaultdict(int)
    for d in first.values():
        new_by_month[month_of(d)] += 1
    rev, gp = defaultdict(float), defaultdict(float)
    first_gp: dict[str, float] = defaultdict(float)
    for o in orders:
        if o["status"] != "delivered":
            continue
        m = month_of(o["order_date"])
        rev[m] += net_revenue(o)
        gp[m] += gross_profit(o)
        if o["order_date"] == first[o["customer_id"]]:
            first_gp[m] += gross_profit(o)       # a customer's first-day orders count as first order
    media, other = defaultdict(float), defaultdict(float)
    for c in costs:
        (media if c["category"] == "media" else other)[c["month"]] += c["amount"]
    cost_months = {c["month"] for c in costs}
    months = sorted(set(rev) | set(media) | set(other))
    rows = []
    for m in months:
        idx = month_index(m)
        win = [month_from_index(idx - k) for k in range(window)]
        new_w = sum(new_by_month.get(w, 0) for w in win)
        media_w = sum(media.get(w, 0.0) for w in win)
        other_w = sum(other.get(w, 0.0) for w in win)
        gm = gp[m] / rev[m] if rev.get(m) else None
        rows.append(MonthRow(
            month=m, new_customers=new_by_month.get(m, 0), media=media.get(m, 0.0), other_costs=other.get(m, 0.0),
            # No cost rows for the month means unknown cost, not zero cost: never report a CAC of 0.
            platform_cac=media_w / new_w if new_w and m in cost_months else None,
            loaded_cac=(media_w + other_w) / new_w if new_w and m in cost_months else None,
            revenue=rev.get(m, 0.0), gross_profit=gp.get(m, 0.0), gross_margin=gm,
            break_even_roas=(1 / gm) if gm and gm > 0 else None,
            first_order_gp_per_new_customer=first_gp[m] / new_by_month[m] if new_by_month.get(m) else None,
        ))
    return rows


def cohort_curves(orders: list[dict], data_end_month: str | None = None):
    """Per acquisition month: customers and cumulative gross profit per customer by age in months.

    Returns {cohort_month: (n_customers, [cum_gp_per_customer at age 0, 1, ...])}; ages that extend
    past the last fully observed month are omitted. `data_end_month` is the last month that is complete
    in the export (default: the month before the latest order date, since the last month may be partial).
    """
    first = first_delivered(orders)
    last_date = max(o["order_date"] for o in orders)
    last_complete = data_end_month or month_from_index(month_index(month_of(last_date)) - 1)
    cohort_of = {c: month_of(d) for c, d in first.items()}
    members = defaultdict(int)
    for m in cohort_of.values():
        members[m] += 1
    gp_by_age: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    for o in orders:
        if o["status"] != "delivered":
            continue
        cm = cohort_of[o["customer_id"]]
        age = month_index(month_of(o["order_date"])) - month_index(cm)
        gp_by_age[cm][age] += gross_profit(o)
    out = {}
    for cm, n in members.items():
        max_age = month_index(last_complete) - month_index(cm)
        if max_age < 0:
            continue
        cum, curve = 0.0, []
        for age in range(max_age + 1):
            cum += gp_by_age[cm].get(age, 0.0)
            curve.append(cum / n)
        out[cm] = (n, curve)
    return out


def pooled_payback(cohorts: dict, loaded_cac_by_cohort: dict[str, float | None], max_age: int = 12):
    """Pool cohorts that were observable at each age; return (ages, cumulative GP per customer, weighted CAC,
    payback month or None). Payback is interpolated between months; None means not repaid inside the window."""
    ages, curve = [], []
    for age in range(max_age + 1):
        num = den = 0.0
        for cm, (n, c) in cohorts.items():
            if len(c) > age:
                num += c[age] * n
                den += n
        if den == 0:
            break
        ages.append(age)
        curve.append(num / den)
    cac_num = cac_den = 0.0
    for cm, (n, c) in cohorts.items():
        cac = loaded_cac_by_cohort.get(cm)
        if cac is not None:
            cac_num += cac * n
            cac_den += n
    cac = cac_num / cac_den if cac_den else None
    payback = None
    if cac is not None:
        prev = 0.0
        for age, v in zip(ages, curve):
            if v >= cac:
                payback = float(age) if age == 0 else (age - 1) + (cac - prev) / (v - prev)
                break
            prev = v
    return ages, curve, cac, payback


def cohort_count_at_age(cohorts: dict, age: int) -> int:
    return sum(n for n, c in cohorts.values() if len(c) > age)
