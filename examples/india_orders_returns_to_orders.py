"""Convert Kaggle's "India E-commerce Orders & Returns 2024-2026" (synthetic, CC0) into
orders.csv / costs.csv for d2c-analytics. Written against the real header list of
india_ecommerce_orders_returns.csv (56 columns, one row per ITEM).

How rows become orders
  * Items are grouped by order_id. Order-level fields (order_value, coupon_discount,
    order_status, customer_id, order_datetime) are read once per order.
  * Gross value: on orders that used a coupon, the script tests (a) whether order_value equals
    sum(item_total) or sum(item_total) - coupon, and (b) whether amount_paid equals
    order_value + fees or order_value - coupon + fees. It prints both tests and picks the
    matching rule. If amount_paid shows the coupon is deducted there but not in order_value,
    gross = order_value and discount = coupon. If it cannot tell, discount is 0 and it says so.
  * Refunds: refund_amount is netted off delivered orders (partial returns). An order whose
    items are all is_returned becomes status "returned".
  * Status words are matched loosely (cancel/rto/refus -> cancelled; return -> returned;
    deliver -> delivered). Values that match nothing are listed and skipped; fix with
    --status-map "partially returned=delivered".
  * Cost of goods and marketing spend are NOT in the file. --cogs-pct and --monthly-media are
    assumptions you supply; any CAC printed is your budget divided by new customers.
  * signup_date can precede the data window, which makes old customers look new in the first
    months. The script counts them; --signup-from YYYY-MM-DD keeps only newer customers.
Standard library only.
"""
import argparse, csv, hashlib, os, sys
from collections import Counter, defaultdict
from datetime import datetime

NEED = ["order_id", "order_datetime", "customer_id", "order_value", "coupon_discount", "item_total",
        "order_status", "is_returned", "refund_amount"]


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def map_status(raw, over):
    r = raw.strip().lower()
    if r in over:
        return over[r]
    if any(w in r for w in ("cancel", "rto", "refus", "undeliver")):
        return "cancelled"
    if "return" in r:
        return "returned"
    if "deliver" in r or "complete" in r:
        return "delivered"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--out", default="in-data")
    ap.add_argument("--cogs-pct", type=float, default=0.70)
    ap.add_argument("--monthly-media", type=float, default=0.0)
    ap.add_argument("--signup-from", help="keep only customers whose signup_date is on/after this date")
    ap.add_argument("--status-map", action="append", default=[], metavar="raw=delivered|cancelled|returned")
    a = ap.parse_args(argv)
    over = {k.strip().lower(): v for k, v in (kv.split("=", 1) for kv in a.status_map)}

    orders = {}
    with open(a.source, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        miss = [c for c in NEED if c not in (rd.fieldnames or [])]
        if miss:
            sys.exit(f"Missing columns {miss}. Headers are: {rd.fieldnames}")
        has_signup = "signup_date" in rd.fieldnames
        for r in rd:
            o = orders.get(r["order_id"])
            if o is None:
                o = orders[r["order_id"]] = dict(cust=r["customer_id"].strip(), dt=r["order_datetime"][:19],
                    ov=f(r["order_value"]), coupon=f(r["coupon_discount"]), st=r["order_status"],
                    paid=f(r.get("amount_paid")), fees=f(r.get("shipping_fee")) + f(r.get("cod_fee")),
                    sig=(r.get("signup_date") or "")[:10] if has_signup else "", items=0, ret=0, it=0.0, refund=0.0)
            o["items"] += 1
            o["it"] += f(r["item_total"])
            o["refund"] += f(r["refund_amount"])
            if r["is_returned"].strip().lower() in ("true", "1", "1.0"):
                o["ret"] += 1

    # which gross rule matches the file? Two tests on orders that used a coupon.
    ca = cb = ma = mb = 0
    for o in orders.values():
        if o["coupon"] > 0:
            ca += abs(o["ov"] - o["it"]) < 1
            cb += abs(o["ov"] - (o["it"] - o["coupon"])) < 1
            ma += abs(o["paid"] - (o["ov"] + o["fees"])) < 1.5            # coupon NOT deducted from amount_paid
            mb += abs(o["paid"] - (o["ov"] - o["coupon"] + o["fees"])) < 1.5  # coupon deducted from amount_paid
    n_cp = sum(1 for o in orders.values() if o["coupon"] > 0)
    if n_cp and cb > ca:
        rule = "gross = sum(item_total), discount = coupon_discount"
    elif n_cp and mb > ma:
        rule = "gross = order_value (before coupon), discount = coupon_discount"
    elif n_cp and ma > mb:
        rule = "gross = order_value (taken as net of coupon), discount = 0"
    else:
        rule = "gross = order_value, discount = 0 (could not tell whether the coupon is already deducted)"
    print(f"Coupon orders: {n_cp}. order_value == sum(item_total): {ca}; == sum(item_total) - coupon: {cb}. "
          f"amount_paid == order_value + fees: {ma}; == order_value - coupon + fees: {mb}. Rule used: {rule}")

    seen, skipped, rows = Counter(), Counter(), []
    pre = 0
    for oid, o in orders.items():
        seen[o["st"]] += 1
        st = map_status(o["st"], over)
        if st is None:
            skipped[f"order_status {o['st']!r} not understood"] += 1
            continue
        if a.signup_from and o["sig"] and o["sig"] < a.signup_from:
            skipped["customer signed up before --signup-from"] += 1
            continue
        try:
            when = datetime.strptime(o["dt"], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            skipped["unparseable date"] += 1
            continue
        if o["sig"] and o["sig"] < "2024-01-01":
            pre += 1
        if rule.startswith("gross = sum"):
            gross, disc = o["it"], o["coupon"]
        elif "before coupon" in rule:
            gross, disc = o["ov"], o["coupon"]
        else:
            gross, disc = o["ov"], 0.0
        if st == "delivered" and o["items"] and o["ret"] == o["items"]:
            st = "returned"
        elif st == "delivered":
            gross = max(gross - o["refund"], 0.0)
        disc = min(disc, gross)
        rows.append((oid, o["cust"], when, gross, disc, gross * a.cogs_pct, st))

    os.makedirs(a.out, exist_ok=True)
    rows.sort(key=lambda t: t[2])
    with open(os.path.join(a.out, "orders.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "customer_id", "order_date", "gross_value", "discount", "cogs", "status"])
        for oid, cust, when, g, d, c, st in rows:
            w.writerow([oid, hashlib.sha256(("in-" + cust).encode()).hexdigest()[:12], when.strftime("%Y-%m-%d"),
                        f"{g:.2f}", f"{d:.2f}", f"{c:.2f}", st])
    months = sorted({r[2].strftime("%Y-%m") for r in rows})
    custs = {r[1] for r in rows}
    if a.monthly_media > 0 and months:
        with open(os.path.join(a.out, "costs.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["month", "category", "amount"])
            for m in months:
                w.writerow([m, "media", f"{a.monthly_media:.2f}"])
    print(f"{len(rows)} orders, {len(custs)} customers, {months[0]} to {months[-1]} -> {a.out}/")
    print("  order_status values:", dict(seen.most_common()))
    print("  resulting statuses:", dict(Counter(r[6] for r in rows)))
    for k, v in skipped.items():
        print(f"  skipped {v}: {k}")
    if pre:
        print(f"  WARNING: {pre} orders belong to customers who signed up before 2024; they can look 'new' in the first months. Use --signup-from 2024-01-01 to drop them.")
    print(f"  ASSUMED: cogs = {a.cogs_pct:.0%} of gross order value, i.e. before any coupon (no cost data in the file). Rule for gross/discount: {rule}.")
    if a.monthly_media > 0:
        avg_new = len(custs) / max(len(months), 1)
        print(f"  ASSUMED flat media budget {a.monthly_media:,.0f}/month. Roughly {avg_new:,.0f} new customers/month on average, "
              f"so the CAC the tool prints is about {a.monthly_media/avg_new:,.0f}: a consequence of your input, not a finding.")


if __name__ == "__main__":
    main()
