"""Command line: d2c-analytics {demo,unit-economics,reconcile}."""

from __future__ import annotations

import argparse
import sys
from datetime import date

from . import __version__
from analytics_core.demo import generate
from analytics_core.economics import COST_CATEGORIES, cohort_curves, monthly_economics, pooled_payback, validate_orders
from analytics_core.reconcile import load_analytics, load_ledger, reconcile
from analytics_core.render import dump_json, render_economics, render_reconciliation
from analytics_core.schema import DataError, parse_date, parse_money, parse_month, read_table, require_unique


def load_orders(path):
    rows = read_table(path, required={"order_id": str.strip, "customer_id": str.strip, "order_date": parse_date,
                                      "gross_value": parse_money, "discount": parse_money, "cogs": parse_money,
                                      "status": lambda s: s.strip().lower()})
    require_unique(rows, "order_id", "orders")
    validate_orders(rows)
    return rows


def load_costs(path):
    rows = read_table(path, required={"month": parse_month, "category": lambda s: s.strip().lower(), "amount": parse_money})
    for i, r in enumerate(rows, start=2):
        if r["category"] not in COST_CATEGORIES:
            r["category"] = "other"
    return rows


def cmd_unit_economics(a) -> int:
    orders, costs = load_orders(a.orders), load_costs(a.costs)
    rows = monthly_economics(orders, costs, window=a.window)
    cohorts = cohort_curves(orders)
    loaded = {r.month: r.loaded_cac for r in rows}
    ages, curve, cac, payback = pooled_payback(cohorts, loaded)
    text, payload = render_economics(rows, cohorts, ages, curve, cac, payback, currency=a.currency, window=a.window)
    print(dump_json(payload) if a.format == "json" else text)
    return 0


def cmd_reconcile(a) -> int:
    wf = reconcile(load_analytics(a.analytics), load_ledger(a.ledger), tolerance=a.tolerance)
    text, payload = render_reconciliation(wf, currency=a.currency)
    print(dump_json(payload) if a.format == "json" else text)
    return 0


def cmd_demo(a) -> int:
    truth = generate(a.out, seed=a.seed)
    print(f"Wrote orders.csv, costs.csv, analytics.csv and ledger.csv to {a.out} (invented data, seed {a.seed}).")
    print("Try:")
    print(f"  d2c-analytics unit-economics --orders {a.out}/orders.csv --costs {a.out}/costs.csv")
    print(f"  d2c-analytics reconcile --analytics {a.out}/analytics.csv --ledger {a.out}/ledger.csv")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="d2c-analytics", description="Profit and reconciliation checks from CSV exports. Runs locally; nothing is uploaded.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    ue = sub.add_parser("unit-economics", help="CAC, margin, break-even ROAS and cohort payback from orders and costs")
    ue.add_argument("--orders", required=True)
    ue.add_argument("--costs", required=True)
    ue.add_argument("--window", type=int, default=1, help="months of costs/customers to match (default 1)")
    ue.add_argument("--currency", default="", help="prefix for money, for example 'Rs '")
    ue.add_argument("--format", choices=["text", "json"], default="text")
    ue.set_defaults(func=cmd_unit_economics)
    rc = sub.add_parser("reconcile", help="itemised waterfall between the finance ledger and an analytics purchase export")
    rc.add_argument("--analytics", required=True)
    rc.add_argument("--ledger", required=True)
    rc.add_argument("--tolerance", type=float, default=0.005, help="relative difference treated as a value mismatch")
    rc.add_argument("--currency", default="")
    rc.add_argument("--format", choices=["text", "json"], default="text")
    rc.set_defaults(func=cmd_reconcile)
    dm = sub.add_parser("demo", help="write invented sample files to try the commands")
    dm.add_argument("--out", default="demo-data")
    dm.add_argument("--seed", type=int, default=42)
    dm.set_defaults(func=cmd_demo)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except DataError as exc:
        print(f"Input problem:\n{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
