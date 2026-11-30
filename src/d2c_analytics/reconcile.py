"""Reconcile an analytics purchase export with the finance ledger, itemising every gap.

The two files are joined on transaction id. Every analytics row lands in exactly one bucket and every
ledger order is either matched or untracked, so the waterfall sums exactly:

    analytics total = ledger total
                      - ledger orders never seen in analytics        (untracked)
                      +/- value differences on matched orders
                      + analytics ids not in the ledger              (phantom)
                      + repeat copies of a transaction id            (duplicates)
                      + purchase rows with no transaction id         (unmatched)

A small net gap does not mean the data is right: if the pieces are large and of opposite sign they
cancel. The report says so when that happens.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .schema import DataError, parse_money, read_table

PURCHASE_NAMES = {"purchase"}


def money_with_flag(text: str):
    """(value, had_thousands_separator). A formatted string is legitimate but worth counting."""
    return parse_money(text), "," in text


@dataclass
class Waterfall:
    ledger_total: float
    untracked_total: float
    untracked_n: int
    value_difference: float
    value_mismatch_n: int
    phantom_total: float
    phantom_n: int
    duplicate_total: float
    duplicate_n: int
    unmatched_total: float
    unmatched_n: int
    analytics_total: float
    ignored_rows: int
    variant_rows: dict = field(default_factory=dict)      # unrecognised names that look like purchases
    formatted_value_rows: int = 0
    examples: dict = field(default_factory=dict)

    @property
    def net_gap(self) -> float:
        return self.analytics_total - self.ledger_total

    @property
    def components(self) -> list[tuple[str, float]]:
        return [("untracked in analytics", -self.untracked_total), ("value differences on matched orders", self.value_difference),
                ("analytics ids not in ledger", self.phantom_total), ("duplicate transaction ids", self.duplicate_total),
                ("purchase rows with no id", self.unmatched_total)]

    @property
    def offsetting(self) -> bool:
        """True when components are large against the net gap, i.e. errors cancelling."""
        gross = sum(abs(v) for _, v in self.components)
        return gross > 0 and abs(self.net_gap) < 0.25 * gross

    def check(self) -> float:
        """Residual of the waterfall identity; should be zero to rounding."""
        return self.ledger_total + sum(v for _, v in self.components) - self.analytics_total


def load_analytics(path):
    return read_table(path, required={"value": money_with_flag},
                      optional={"transaction_id": str.strip, "event_name": str})


def load_ledger(path):
    rows = read_table(path, required={"order_id": str.strip, "net_revenue": parse_money})
    seen, dupes = set(), []
    for r in rows:
        if r["order_id"] in seen:
            dupes.append(r["order_id"])
        seen.add(r["order_id"])
    if dupes:
        raise DataError(f"ledger: {len(set(dupes))} order_id value(s) appear more than once, for example {sorted(set(dupes))[:5]}")
    return rows


def reconcile(analytics: list[dict], ledger: list[dict], tolerance: float = 0.005) -> Waterfall:
    led = {r["order_id"]: r["net_revenue"] for r in ledger}
    ledger_total = sum(led.values())

    counted, ignored, variants, formatted = [], 0, defaultdict(int), 0
    for r in analytics:
        name = r.get("event_name")
        if name is not None and name.strip().lower() not in PURCHASE_NAMES:
            ignored += 1
            if "purchase" in name.strip().lower() or "order" in name.strip().lower():
                variants[name] += 1
            continue
        counted.append(r)
        formatted += r["value"][1]

    by_id: dict[str, list[float]] = defaultdict(list)
    unmatched_total, unmatched_n = 0.0, 0
    for r in counted:
        tid = r.get("transaction_id") or ""
        v = r["value"][0]
        if not tid:
            unmatched_total += v
            unmatched_n += 1
        else:
            by_id[tid].append(v)

    duplicate_total = sum(sum(vs[1:]) for vs in by_id.values())
    duplicate_n = sum(len(vs) - 1 for vs in by_id.values())
    phantom_total = phantom_n = 0
    matched_diff, mismatch_n = 0.0, 0
    mismatches = []
    for tid, vs in by_id.items():
        first = vs[0]
        if tid not in led:
            phantom_total += first
            phantom_n += 1
        else:
            diff = first - led[tid]
            matched_diff += diff
            if abs(diff) > tolerance * max(led[tid], 1e-9):
                mismatch_n += 1
                mismatches.append((tid, led[tid], first))
    untracked = {t: v for t, v in led.items() if t not in by_id}
    analytics_total = sum(r["value"][0] for r in counted)
    examples = {"untracked": sorted(untracked)[:5], "phantom": sorted(t for t in by_id if t not in led)[:5],
                "duplicates": sorted(t for t, vs in by_id.items() if len(vs) > 1)[:5], "mismatches": mismatches[:5]}
    return Waterfall(
        ledger_total=ledger_total, untracked_total=sum(untracked.values()), untracked_n=len(untracked),
        value_difference=matched_diff, value_mismatch_n=mismatch_n,
        phantom_total=phantom_total, phantom_n=phantom_n,
        duplicate_total=duplicate_total, duplicate_n=duplicate_n,
        unmatched_total=unmatched_total, unmatched_n=unmatched_n,
        analytics_total=analytics_total, ignored_rows=ignored, variant_rows=dict(variants),
        formatted_value_rows=formatted, examples=examples)
