"""Convert the public UCI "Online Retail" transaction file into orders.csv / costs.csv
for d2c-analytics.

The source is real (a UK online gift retailer, Dec 2010 - Dec 2011) but it is a
transaction log, not a marketing dataset. It has no cost of goods, no discounts and
no marketing spend. This script therefore needs two ASSUMPTIONS from you, and every
number that depends on them inherits them:

  --cogs-pct      share of revenue assumed to be cost of goods (default 0.60)
  --monthly-media a flat monthly acquisition budget (default 0 = write no costs.csv)

With a flat budget, "loaded CAC" is simply budget / new customers. That shows the
mechanics of the tool; it says nothing about what this retailer really spent.

Usage:
  python3 online_retail_to_orders.py Online_Retail.csv --out retail-data \
      --cogs-pct 0.6 --monthly-media 15000

Save the Excel file as CSV first (the UCI download is .xlsx).
Standard library only.
"""
import argparse, csv, hashlib, os, sys
from collections import defaultdict
from datetime import datetime

FORMATS = ("%m/%d/%Y %H:%M", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def parse_dt(s):
    s = s.strip()
    for f in FORMATS:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    raise ValueError(f"unrecognised date {s!r}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--out", default="retail-data")
    ap.add_argument("--cogs-pct", type=float, default=0.60)
    ap.add_argument("--monthly-media", type=float, default=0.0)
    a = ap.parse_args(argv)
    if not 0 <= a.cogs_pct < 1:
        sys.exit("--cogs-pct must be in [0, 1)")

    inv = {}                      # invoice -> [customer, date, gross]
    skipped = defaultdict(int)
    with open(a.source, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            no = (row.get("InvoiceNo") or "").strip()
            if no.upper().startswith("C"):
                skipped["credit notes (invoice starts with C)"] += 1
                continue
            cust = (row.get("CustomerID") or "").strip()
            if not cust:
                skipped["lines with no CustomerID"] += 1
                continue
            try:
                qty, price = float(row["Quantity"]), float(row["UnitPrice"])
                when = parse_dt(row["InvoiceDate"])
            except (ValueError, KeyError):
                skipped["unparseable lines"] += 1
                continue
            if qty <= 0 or price <= 0:
                skipped["zero or negative quantity/price lines"] += 1
                continue
            cust = cust[:-2] if cust.endswith(".0") else cust
            rec = inv.setdefault(no, [cust, when, 0.0])
            rec[2] += qty * price
            rec[1] = min(rec[1], when)

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "orders.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "customer_id", "order_date", "gross_value", "discount", "cogs", "status"])
        for no, (cust, when, gross) in sorted(inv.items(), key=lambda kv: kv[1][1]):
            hashed = hashlib.sha256(("retail-" + cust).encode()).hexdigest()[:12]
            w.writerow([no, hashed, when.strftime("%Y-%m-%d"), f"{gross:.2f}", "0.00",
                        f"{gross * a.cogs_pct:.2f}", "delivered"])
    months = sorted({r[1].strftime("%Y-%m") for r in inv.values()})
    if a.monthly_media > 0:
        with open(os.path.join(a.out, "costs.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["month", "category", "amount"])
            for m in months:
                w.writerow([m, "media", f"{a.monthly_media:.2f}"])
    print(f"{len(inv)} orders from {len({r[0] for r in inv.values()})} customers, {months[0]} to {months[-1]} -> {a.out}/")
    for k, v in skipped.items():
        print(f"  skipped {v} {k}")
    print(f"  ASSUMED cogs = {a.cogs_pct:.0%} of revenue; discounts = 0; every order treated as delivered.")
    if a.monthly_media > 0:
        print(f"  ASSUMED flat media budget {a.monthly_media:,.0f} per month. Resulting CAC reflects this input, not real spend.")
    else:
        print("  No costs.csv written (pass --monthly-media to illustrate unit economics).")


if __name__ == "__main__":
    main()
