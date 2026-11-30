"""Plain-text and JSON rendering of results, with warnings stated next to the numbers they qualify."""

from __future__ import annotations

import json
from dataclasses import asdict

from .economics import cohort_count_at_age
from .reconcile import Waterfall

MIN_NEW_CUSTOMERS = 30
MIN_COHORT_CUSTOMERS = 100


def money(x, cur="") -> str:
    return "n/a" if x is None else f"{cur}{x:,.0f}"


def render_economics(rows, cohorts, ages, curve, cac, payback, currency="", window=1) -> tuple[str, dict]:
    warnings = []
    lines = [f"Monthly unit economics (costs and new customers matched over a {window}-month window)", ""]
    head = f"{'month':8s} {'new cust.':>9s} {'platform CAC':>13s} {'loaded CAC':>11s} {'gross margin':>13s} {'break-even ROAS':>16s} {'1st-order GP':>13s}"
    lines += [head, "-" * len(head)]
    for r in rows:
        gm = "n/a" if r.gross_margin is None else f"{r.gross_margin:.1%}"
        be = "n/a" if r.break_even_roas is None else f"{r.break_even_roas:.2f}x"
        lines.append(f"{r.month:8s} {r.new_customers:9d} {money(r.platform_cac, currency):>13s} {money(r.loaded_cac, currency):>11s} "
                     f"{gm:>13s} {be:>16s} {money(r.first_order_gp_per_new_customer, currency):>13s}")
        if 0 < r.new_customers < MIN_NEW_CUSTOMERS:
            warnings.append(f"{r.month}: only {r.new_customers} new customers, so its CAC is noisy")
        if r.gross_margin is not None and r.gross_margin <= 0:
            warnings.append(f"{r.month}: gross margin is not positive, so break-even ROAS is undefined")
    loaded = [r.loaded_cac for r in rows if r.loaded_cac is not None and r.platform_cac]
    if loaded:
        ratio = sum(r.loaded_cac for r in rows if r.loaded_cac and r.platform_cac) / sum(r.platform_cac for r in rows if r.loaded_cac and r.platform_cac)
        lines += ["", f"Loaded CAC averages {ratio:.2f}x the media-only figure across these months."]
    lines += ["", "Cohort payback (observed cumulative gross profit per customer, cohorts pooled)"]
    if not curve:
        lines.append("No cohort has a full month of observation yet.")
    else:
        lines.append(f"{'age (months)':>13s} {'cum. GP / customer':>19s} {'customers pooled':>17s}")
        for a, v in zip(ages, curve):
            n = cohort_count_at_age(cohorts, a)
            flag = "  (thin)" if n < MIN_COHORT_CUSTOMERS else ""
            lines.append(f"{a:13d} {money(v, currency):>19s} {n:17d}{flag}")
            if n < MIN_COHORT_CUSTOMERS:
                warnings.append(f"cohort age {a}: only {n} customers contribute")
        dips = [a for a in range(1, len(curve)) if curve[a] < curve[a - 1] - 1e-9]
        if dips:
            warnings.append("the pooled curve falls at age " + ", ".join(map(str, dips)) + ": a single cohort's cumulative profit cannot fall, "
                            "so this is a composition effect (different cohorts contribute at different ages); read late ages with care")
        if cac is None:
            lines.append("\nNo loaded CAC could be matched to these cohorts (check costs.csv months).")
        elif payback is None:
            lines.append(f"\nWeighted loaded CAC {money(cac, currency)}: not repaid within the {ages[-1]}-month window observed.")
        else:
            lines.append(f"\nWeighted loaded CAC {money(cac, currency)}: repaid after about {payback:.1f} months of gross profit.")
        lines.append("Only gross profit is counted; returns, support and fulfilment beyond COGS are not.")
    seen = set()
    warnings = [w for w in warnings if not (w in seen or seen.add(w))]
    if warnings:
        lines += ["", "Warnings"] + [f"  - {w}" for w in warnings]
    payload = {"months": [asdict(r) for r in rows], "cohort_age": ages, "cumulative_gp_per_customer": curve,
               "weighted_loaded_cac": cac, "payback_months": payback, "warnings": warnings}
    return "\n".join(lines), payload


def render_reconciliation(w: Waterfall, currency="") -> tuple[str, dict]:
    lines = ["Ledger-to-analytics reconciliation", ""]
    def row(label, value, n=None, sign=True):
        extra = f"   ({n:,} rows)" if n is not None else ""
        v = f"{value:+,.0f}" if sign else f"{value:,.0f}"
        lines.append(f"  {label:44s} {currency}{v:>14s}{extra}")
    row("Ledger revenue (finance)", w.ledger_total, sign=False)
    row("less: ledger orders not seen in analytics", -w.untracked_total, w.untracked_n)
    row("value differences on matched orders", w.value_difference, w.value_mismatch_n)
    row("plus: analytics ids not in the ledger", w.phantom_total, w.phantom_n)
    row("plus: repeat copies of a transaction id", w.duplicate_total, w.duplicate_n)
    row("plus: purchase rows with no transaction id", w.unmatched_total, w.unmatched_n)
    row("= Analytics revenue", w.analytics_total, sign=False)
    lines += ["", f"Net gap: analytics is {w.net_gap:+,.0f} ({w.net_gap / w.ledger_total:+.1%}) against the ledger."]
    notes = []
    if w.offsetting:
        gross = sum(abs(v) for _, v in w.components)
        notes.append(f"The components total {gross:,.0f} in absolute size against a net gap of {abs(w.net_gap):,.0f}: errors are cancelling. "
                     "A small net gap here is not evidence the data is right.")
    if w.variant_rows:
        listed = ", ".join(f"{k!r} x{v}" for k, v in sorted(w.variant_rows.items()))
        notes.append(f"Rows with event names that look like purchases but are not counted: {listed}. They may explain untracked orders.")
    if w.formatted_value_rows:
        notes.append(f"{w.formatted_value_rows:,} value(s) were written with thousands separators and were read as numbers; confirm the export is not mixing formats.")
    if w.ignored_rows:
        notes.append(f"{w.ignored_rows:,} row(s) with other event names were ignored.")
    if abs(w.check()) > 0.5:
        notes.append(f"Internal check failed: waterfall residual {w.check():,.2f}.")
    if w.examples.get("untracked"):
        notes.append(f"Example untracked order ids: {w.examples['untracked']}")
    if w.examples.get("phantom"):
        notes.append(f"Example analytics ids missing from the ledger: {w.examples['phantom']} (cancelled or returned orders firing a purchase event are a common cause).")
    if w.examples.get("duplicates"):
        notes.append(f"Example duplicated ids: {w.examples['duplicates']}")
    if notes:
        lines += ["", "Notes"] + [f"  - {n}" for n in notes]
    payload = {"ledger_total": w.ledger_total, "analytics_total": w.analytics_total, "net_gap": w.net_gap,
               "components": dict(w.components), "offsetting": w.offsetting, "notes": notes}
    return "\n".join(lines), payload


def dump_json(payload) -> str:
    return json.dumps(payload, indent=2, default=str)
