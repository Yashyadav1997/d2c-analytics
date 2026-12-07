"""Discount, promo, cancellation and return profile for the Kaggle "India Q-Commerce Orders
Dataset (2015-2025)" yearly files (synthetic, MIT). Written against the real header list of
qcommerce_orders_2024.csv.

This file has NO customer id, so it cannot support CAC or cohort payback. What it can
support is order-level economics: how discounts, promo codes, platforms, city tiers, payment
modes and festive weeks relate to cancellations, returns and contribution per order.

Contribution = final_amount_rs on delivered orders - cogs_pct * order_amount_rs.
cogs_pct is an ASSUMPTION (the file has no cost data); change it and the margins move.
Streams the file; 2 million rows takes well under a minute. Standard library only.

  python3 qcommerce_profile.py qcommerce_orders_2024.csv [--cogs-pct 0.70] [--out report.md]
"""
import argparse, csv, sys
from collections import defaultdict

NEED = ["order_id", "month", "app", "city_tier", "payment_mode", "order_amount_rs", "discount_rs",
        "final_amount_rs", "order_status", "promo_code_used", "is_festive_season", "date"]


class Agg:
    __slots__ = ("n", "deliv", "canc", "ret", "list_amt", "disc", "final_deliv", "list_deliv")

    def __init__(self):
        self.n = self.deliv = self.canc = self.ret = 0
        self.list_amt = self.disc = self.final_deliv = self.list_deliv = 0.0

    def add(self, status, list_amt, disc, final):
        self.n += 1
        self.list_amt += list_amt
        self.disc += disc
        if status == "delivered":
            self.deliv += 1
            self.final_deliv += final
            self.list_deliv += list_amt
        elif status == "cancelled":
            self.canc += 1
        elif status == "returned":
            self.ret += 1


def table(title, rows, cogs, key_header):
    out = [f"\n{title}", f"{key_header:<22}{'orders':>10}{'avg disc %':>12}{'cancel %':>10}{'return %':>10}{'avg order':>11}{'contrib/order':>15}"]
    for k, a in rows:
        if a.n == 0:
            continue
        disc = 100 * a.disc / a.list_amt if a.list_amt else 0
        contrib = (a.final_deliv - cogs * a.list_deliv) / a.deliv if a.deliv else float("nan")
        out.append(f"{str(k)[:21]:<22}{a.n:>10,}{disc:>11.1f}%{100*a.canc/a.n:>9.1f}%{100*a.ret/a.n:>9.1f}%{a.list_amt/a.n:>11,.0f}{contrib:>15,.1f}")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--cogs-pct", type=float, default=0.70)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    keys = {k: defaultdict(Agg) for k in ("month", "app", "city_tier", "payment_mode", "promo", "festive")}
    tot = Agg()
    with open(a.source, newline="", encoding="utf-8-sig") as fh:
        rd = csv.DictReader(fh)
        miss = [c for c in NEED if c not in (rd.fieldnames or [])]
        if miss:
            sys.exit(f"Missing columns {miss}. Headers are: {rd.fieldnames}")
        bad = 0
        for r in rd:
            try:
                la, di, fi = float(r["order_amount_rs"]), float(r["discount_rs"] or 0), float(r["final_amount_rs"])
            except ValueError:
                bad += 1
                continue
            st = r["order_status"].strip().lower()
            tot.add(st, la, di, fi)
            keys["month"][r["month"].zfill(2)].add(st, la, di, fi)
            keys["app"][r["app"]].add(st, la, di, fi)
            keys["city_tier"][r["city_tier"]].add(st, la, di, fi)
            keys["payment_mode"][r["payment_mode"]].add(st, la, di, fi)
            keys["promo"][r["promo_code_used"].strip() or "(none)"].add(st, la, di, fi)
            keys["festive"]["festive" if r["is_festive_season"] in ("1", "1.0", "True", "true") else "regular"].add(st, la, di, fi)
    c = a.cogs_pct
    parts = [f"# Q-commerce order profile ({a.source})", "",
             f"{tot.n:,} orders; {tot.deliv:,} delivered, {tot.canc:,} cancelled, {tot.ret:,} returned. {bad} unreadable rows skipped.",
             f"Average discount {100*tot.disc/tot.list_amt:.1f}% of list value. ASSUMED cost of goods = {c:.0%} of list value (the file has no cost data).",
             "Contribution per order = delivered final amount - assumed COGS, averaged over delivered orders; delivery fees and all marketing are excluded."]
    parts.append(table("By month", sorted(keys["month"].items()), c, "month"))
    for k, h in (("festive", "season"), ("app", "app"), ("city_tier", "city tier"), ("payment_mode", "payment mode")):
        parts.append(table(f"By {h}", sorted(keys[k].items(), key=lambda kv: -kv[1].n), c, h))
    parts.append(table("By promo code", sorted(keys["promo"].items(), key=lambda kv: -kv[1].n), c, "promo"))
    parts.append("\nReading notes: the data is synthetic, so patterns reflect how it was generated, not real behaviour. "
                 "Cancelled and returned orders are counted in the order totals but contribute no revenue here; refund and reverse-logistics costs are not modelled. "
                 "Compare groups cautiously: a promo with a high discount and a low cancel rate is not shown to cause that rate.")
    text = "\n".join(parts)
    print(text)
    if a.out:
        open(a.out, "w").write(text + "\n")


if __name__ == "__main__":
    main()
