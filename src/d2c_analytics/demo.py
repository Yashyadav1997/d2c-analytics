"""Generate seeded, invented sample exports with known defects, and return the true answers.

Nothing here resembles any real business. The point is that `reconcile` can be checked against
numbers the generator computed independently of it.
"""

from __future__ import annotations

import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

from .economics import month_from_index, month_index


def generate(out_dir: str | Path, seed: int = 42, months: int = 12, new_per_month: int = 600) -> dict:
    rng = random.Random(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    start = month_index("2025-07")
    end_date = date(2026, 6, 30)
    orders, oid = [], 0
    media_by_month: dict[str, float] = {}
    for mi in range(months):
        m = month_from_index(start + mi)
        n_new = max(40, int(rng.gauss(new_per_month, 60)))
        media_by_month[m] = round(n_new * rng.uniform(480, 560), 2)
        for c in range(n_new):
            cid = f"C{m[2:4]}{m[5:]}-{c:04d}"
            y, mo = int(m[:4]), int(m[5:])
            d0 = date(y, mo, rng.randint(1, 28))
            loyal = rng.random() < 0.35
            for k in range(0, 12):
                if k == 0:
                    d = d0
                else:
                    p = (0.26 if loyal else 0.04) * (0.85 ** (k - 1))
                    if rng.random() > p:
                        continue
                    d = d0 + timedelta(days=30 * k + rng.randint(-5, 5))
                if d > end_date:
                    break
                oid += 1
                gross = round(math.exp(rng.gauss(math.log(1150), 0.4)), 2)
                disc = round(gross * rng.choice([0, 0, 0, 0.05, 0.10, 0.20]), 2)
                r = rng.random()
                status = "cancelled" if r < 0.10 else ("returned" if r < 0.18 else "delivered")
                orders.append(dict(order_id=f"O{oid:06d}", customer_id=cid, order_date=d.isoformat(), gross_value=gross,
                                   discount=disc, cogs=round(gross * 0.48, 2), status=status))
    with (out / "orders.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(orders[0]))
        w.writeheader()
        w.writerows(orders)

    with (out / "costs.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["month", "category", "amount"])
        for m, media in media_by_month.items():
            w.writerow([m, "media", media])
            for cat, amt in (("agency", 150000), ("creative", 120000), ("tools", 30000), ("team", 50000)):
                w.writerow([m, cat, amt])

    delivered = [o for o in orders if o["status"] == "delivered"]
    ledger = {o["order_id"]: round(o["gross_value"] - o["discount"], 2) for o in delivered}
    with (out / "ledger.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "net_revenue"])
        for k, v in ledger.items():
            w.writerow([k, v])

    rows, truth = [], dict(duplicates=0.0, unmatched=0.0, phantom=0.0, value_diff=0.0, counted_ids=set())
    for o in delivered:
        tid, net = o["order_id"], ledger[o["order_id"]]
        if rng.random() > 0.78:                      # consent declined or blocked: never reaches analytics
            continue
        name = "purchase"
        r = rng.random()
        if r < 0.015:
            name = "purchase_complete"               # an unrecognised event name
        elif r < 0.035:
            name = "Purchase"                        # harmless casing variant
        value = net
        if rng.random() < 0.05:
            value = o["gross_value"]                 # tag sends the pre-discount value
        row_id = tid
        if rng.random() < 0.03:
            row_id = ""
        text = f"{value:,.2f}" if rng.random() < 0.02 else f"{value:.2f}"
        rows.append((row_id, text, name))
        if name.strip().lower() == "purchase":
            if row_id == "":
                truth["unmatched"] += value
            else:
                truth["counted_ids"].add(tid)
                truth["value_diff"] += value - net
                if rng.random() < 0.04:              # a double-firing confirmation page
                    for _ in range(rng.choice([1, 1, 2])):
                        rows.append((row_id, text, name))
                        truth["duplicates"] += float(text.replace(",", ""))
    for o in orders:
        if o["status"] == "cancelled" and rng.random() < 0.05:
            v = round(o["gross_value"] - o["discount"], 2)
            rows.append((o["order_id"], f"{v:.2f}", "purchase"))
            truth["phantom"] += v
    rng.shuffle(rows)
    with (out / "analytics.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["transaction_id", "value", "event_name"])
        for r in rows:
            w.writerow(r)
    truth["ledger_total"] = sum(ledger.values())
    truth["untracked"] = sum(v for k, v in ledger.items() if k not in truth["counted_ids"])
    return truth
