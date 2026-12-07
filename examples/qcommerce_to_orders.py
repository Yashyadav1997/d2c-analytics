"""Convert Kaggle's "India Q-Commerce Orders Dataset (2015-2025)" (synthetic, MIT) into
orders.csv / costs.csv for d2c-analytics.

IMPORTANT: written from the dataset page's feature list, not from the file. The page names
fields such as Order ID, Order Date & Time, Customer ID, Revenue, Profit, Discount, Order Status
but does not give exact headers. So this script (1) matches headers loosely, (2) prints the
mapping it chose, and (3) stops with the real header list if something required is missing.
Override any guess with --col key=Header, e.g. --col revenue="Total Revenue".

Assumptions, all printed on every run:
  * Revenue is already net of discount; discount is written as 0.
  * cogs = Revenue - Profit when a Profit column exists, else --cogs-pct of revenue.
  * Marketing spend is not in the data. --monthly-media writes a flat assumed budget; the CAC
    that results is that assumption divided by new customers, not a finding.
The file has 10M+ rows; it is streamed, and --from-year / --max-rows keep demos quick.
Standard library only.
"""
import argparse, csv, hashlib, os, re, sys
from collections import Counter
from datetime import datetime

ALIASES = {
    "order_id": ["orderid", "order_id", "ordernumber"],
    "customer_id": ["customerid", "customer_id", "userid", "user_id"],
    "date": ["orderdatetime", "orderdate", "order_date", "datetime", "date", "orderdate&time", "ordertimestamp", "timestamp"],
    "revenue": ["revenue", "totalrevenue", "ordervalue", "totalamount", "sellingprice_total", "amount"],
    "profit": ["profit", "grossprofit", "margin"],
    "status": ["orderstatus", "status", "order_status"],
}
FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M", "%d-%m-%Y", "%d/%m/%Y")


def norm(h):
    return re.sub(r"[^a-z0-9_&]", "", h.lower().strip())


def parse_dt(s):
    s = s.strip().split(".")[0]
    for f in FORMATS:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    raise ValueError(s)


def map_status(raw, overrides):
    r = raw.strip().lower()
    if r in overrides:
        return overrides[r]
    if "cancel" in r:
        return "cancelled"
    if "return" in r or "refund" in r:
        return "returned"
    if "deliver" in r or "complete" in r or "fulfil" in r:
        return "delivered"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="CSV file from the Kaggle download")
    ap.add_argument("--out", default="qc-data")
    ap.add_argument("--col", action="append", default=[], metavar="key=Header",
                    help="override: order_id, customer_id, date, revenue, profit, status")
    ap.add_argument("--status-map", action="append", default=[], metavar="raw=delivered|cancelled|returned")
    ap.add_argument("--cogs-pct", type=float, default=0.70, help="used only when there is no profit column")
    ap.add_argument("--monthly-media", type=float, default=0.0)
    ap.add_argument("--from-year", type=int)
    ap.add_argument("--to-year", type=int)
    ap.add_argument("--max-rows", type=int)
    ap.add_argument("--inspect", action="store_true",
                    help="print each column with an example value and distinct count (first 200k rows), then stop")
    ap.add_argument("--allow-few-customers", action="store_true",
                    help="skip the check that stops runs where the customer column is not really a customer id")
    a = ap.parse_args(argv)

    over = dict(kv.split("=", 1) for kv in a.col)
    smap = {k.strip().lower(): v for k, v in (kv.split("=", 1) for kv in a.status_map)}
    with open(a.source, newline="", encoding="utf-8-sig") as fh:
        rd = csv.reader(fh)
        header = next(rd)
        if a.inspect:
            first, seen = None, [set() for _ in header]
            for n, row in enumerate(rd):
                if n >= 200000:
                    break
                first = first or row
                for i, v in enumerate(row[:len(header)]):
                    if len(seen[i]) < 100001:
                        seen[i].add(v)
            print(f"{'#':>3} {'column':32} {'distinct (first 200k rows)':>27}  example")
            for i, h in enumerate(header):
                d = len(seen[i])
                print(f"{i:>3} {h:32} {('>100000' if d > 100000 else d):>27}  {first[i] if first else ''}")
            print("\nA customer id column should have many distinct values (thousands or more), not a handful.")
            return
        by_norm = {norm(h): h for h in header}
        pick = {}
        for key, names in ALIASES.items():
            if key in over:
                pick[key] = over[key]
            else:
                pick[key] = next((by_norm[n] for n in names if n in by_norm), None)
        missing = [k for k in ("order_id", "customer_id", "date", "revenue") if not pick[k]]
        print("Column mapping:", {k: v for k, v in pick.items()})
        if missing:
            sys.exit(f"Could not find {missing}. The file's headers are:\n  {header}\nRe-run with --col key=Header.")
        idx = {k: header.index(v) for k, v in pick.items() if v}
        orders, skipped, statuses = {}, Counter(), Counter()
        for n, row in enumerate(rd, start=1):
            if a.max_rows and n > a.max_rows:
                break
            try:
                when = parse_dt(row[idx["date"]])
                rev = float(row[idx["revenue"]])
            except (ValueError, IndexError):
                skipped["unparseable date/revenue"] += 1
                continue
            if (a.from_year and when.year < a.from_year) or (a.to_year and when.year > a.to_year):
                continue
            if "status" in idx:
                st = map_status(row[idx["status"]], smap)
                statuses[row[idx["status"]]] += 1
                if st is None:
                    skipped["status not understood (use --status-map)"] += 1
                    continue
            else:
                st = "delivered"
            if rev < 0:
                skipped["negative revenue"] += 1
                continue
            profit = None
            if "profit" in idx:
                try:
                    profit = float(row[idx["profit"]])
                except ValueError:
                    pass
            cogs = max(rev - profit, 0.0) if profit is not None else rev * a.cogs_pct
            oid = row[idx["order_id"]].strip()
            if oid in orders:
                skipped["repeated order id (first kept)"] += 1
                continue
            orders[oid] = (row[idx["customer_id"]].strip(), when, rev, cogs, st)

    n_cust = len({v[0] for v in orders.values()})
    if not a.allow_few_customers and orders and (n_cust < 50 or n_cust / len(orders) < 0.005):
        sys.exit(f"Stopping: {len(orders)} orders but only {n_cust} distinct values in the customer column "
                 f"({pick['customer_id']!r}). That is not a customer id, and cohort/CAC results would be meaningless.\n"
                 "Run with --inspect to see every column, then pass --col customer_id=<real column>.\n"
                 "If the file has no customer id at all, this tool cannot compute payback from it.")
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "orders.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "customer_id", "order_date", "gross_value", "discount", "cogs", "status"])
        for oid, (cust, when, rev, cogs, st) in sorted(orders.items(), key=lambda kv: kv[1][1]):
            h = hashlib.sha256(("qc-" + cust).encode()).hexdigest()[:12]
            w.writerow([oid, h, when.strftime("%Y-%m-%d"), f"{rev:.2f}", "0.00", f"{cogs:.2f}", st])
    months = sorted({v[1].strftime("%Y-%m") for v in orders.values()})
    if a.monthly_media > 0 and months:
        with open(os.path.join(a.out, "costs.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["month", "category", "amount"])
            for m in months:
                w.writerow([m, "media", f"{a.monthly_media:.2f}"])
    print(f"{len(orders)} orders, {len({v[0] for v in orders.values()})} customers, {months[0] if months else '-'} to {months[-1] if months else '-'} -> {a.out}/")
    if statuses:
        print("  status values seen:", dict(statuses.most_common(8)))
    for k, v in skipped.items():
        print(f"  skipped {v}: {k}")
    print("  ASSUMED: revenue is net of discount (discount written as 0);",
          "cogs = revenue - profit." if "profit" in idx else f"cogs = {a.cogs_pct:.0%} of revenue.")
    if a.monthly_media > 0:
        print(f"  ASSUMED flat media budget {a.monthly_media:,.0f}/month; CAC reflects this input, not real spend.")


if __name__ == "__main__":
    main()
