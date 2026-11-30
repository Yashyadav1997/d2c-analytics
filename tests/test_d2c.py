import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from d2c_analytics import cli, demo, economics as E, reconcile as R, schema as S  # noqa: E402


def write(path, text):
    Path(path).write_text(text)
    return path


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_money_parsing(self):
        self.assertEqual(S.parse_money("1,299.50"), 1299.5)
        with self.assertRaises(ValueError):
            S.parse_money("-5")
        with self.assertRaises(ValueError):
            S.parse_money("abc")

    def test_month_parsing(self):
        self.assertEqual(S.parse_month("2026-03"), "2026-03")
        for bad in ("2026-13", "26-03", "2026/03", "March"):
            with self.assertRaises(ValueError):
                S.parse_month(bad)

    def test_missing_column_named(self):
        p = write(self.dir / "a.csv", "order_id,value\n1,2\n")
        with self.assertRaises(S.DataError) as cm:
            S.read_table(p, {"order_id": str, "net_revenue": S.parse_money})
        self.assertIn("net_revenue", str(cm.exception))

    def test_row_numbers_in_errors_and_all_reported(self):
        p = write(self.dir / "a.csv", "id,amt\na,1\nb,oops\nc,\nd,3\n")
        with self.assertRaises(S.DataError) as cm:
            S.read_table(p, {"id": str, "amt": S.parse_money})
        msg = str(cm.exception)
        self.assertIn("row 3", msg)
        self.assertIn("row 4", msg)
        self.assertNotIn("row 2", msg)

    def test_empty_file_rejected(self):
        p = write(self.dir / "a.csv", "id,amt\n")
        with self.assertRaises(S.DataError):
            S.read_table(p, {"id": str, "amt": S.parse_money})

    def test_missing_file(self):
        with self.assertRaises(S.DataError):
            S.read_table(self.dir / "nope.csv", {"id": str})

    def test_duplicates_detected(self):
        with self.assertRaises(S.DataError):
            S.require_unique([{"k": "a"}, {"k": "a"}], "k", "orders")


def order(oid, cid, d, gross=1000.0, disc=0.0, cogs=400.0, status="delivered"):
    return dict(order_id=oid, customer_id=cid, order_date=date.fromisoformat(d), gross_value=gross, discount=disc, cogs=cogs, status=status)


class EconomicsTests(unittest.TestCase):
    def setUp(self):
        # Jan: A and B acquired; A reorders in Feb. Feb: C acquired. Cancelled/returned orders carry no revenue.
        self.orders = [
            order("1", "A", "2026-01-05", 1000, 100, 400), order("2", "B", "2026-01-10", 2000, 0, 800),
            order("3", "A", "2026-02-07", 1000, 0, 400), order("4", "C", "2026-02-15", 1000, 0, 400),
            order("5", "D", "2026-02-20", 900, 0, 300, status="cancelled"), order("6", "C", "2026-03-20", 1000, 0, 400),
        ]
        self.costs = [dict(month="2026-01", category="media", amount=1000.0), dict(month="2026-01", category="agency", amount=500.0),
                      dict(month="2026-02", category="media", amount=400.0), dict(month="2026-02", category="tools", amount=100.0)]

    def test_definitions(self):
        rows = {r.month: r for r in E.monthly_economics(self.orders, self.costs)}
        jan = rows["2026-01"]
        self.assertEqual(jan.new_customers, 2)
        self.assertEqual(jan.revenue, 900 + 2000)
        self.assertEqual(jan.gross_profit, 500 + 1200)
        self.assertAlmostEqual(jan.gross_margin, 1700 / 2900)
        self.assertAlmostEqual(jan.break_even_roas, 2900 / 1700)
        self.assertEqual(jan.platform_cac, 500.0)
        self.assertEqual(jan.loaded_cac, 750.0)
        self.assertEqual(rows["2026-02"].new_customers, 1)           # C only; the cancelled order D is not a customer

    def test_month_without_cost_rows_has_no_cac(self):
        orders = self.orders + [order("7", "E", "2026-04-02"), order("8", "F", "2026-04-09")]   # two new customers in April
        rows = {r.month: r for r in E.monthly_economics(orders, self.costs)}
        self.assertEqual(rows["2026-04"].new_customers, 2)
        self.assertIsNone(rows["2026-04"].loaded_cac)
        self.assertIsNone(rows["2026-04"].platform_cac)

    def test_cancelled_orders_excluded_from_revenue(self):
        rows = {r.month: r for r in E.monthly_economics(self.orders, self.costs)}
        self.assertEqual(rows["2026-02"].revenue, 2000)

    def test_trailing_window_pools_costs_and_customers(self):
        rows = {r.month: r for r in E.monthly_economics(self.orders, self.costs, window=2)}
        feb = rows["2026-02"]
        self.assertAlmostEqual(feb.loaded_cac, (1000 + 500 + 400 + 100) / 3)

    def test_cohort_curve_and_censoring(self):
        cohorts = E.cohort_curves(self.orders)                       # last order in March, so February is the last complete month
        n_jan, jan = cohorts["2026-01"]
        self.assertEqual(n_jan, 2)
        self.assertAlmostEqual(jan[0], (500 + 1200) / 2)
        self.assertAlmostEqual(jan[1], (500 + 1200 + 600) / 2)       # A's February order adds 600
        self.assertEqual(len(jan), 2)                                # ages 0 and 1; age 2 is incomplete
        self.assertEqual(len(cohorts["2026-02"][1]), 1)

    def test_payback_interpolates_and_reports_none(self):
        cohorts = {"2026-01": (2, [500.0, 800.0, 1100.0])}
        ages, curve, cac, pb = E.pooled_payback(cohorts, {"2026-01": 650.0})
        self.assertAlmostEqual(pb, 0 + (650 - 500) / (800 - 500) + 0)    # between age 0 and 1
        _, _, _, none = E.pooled_payback(cohorts, {"2026-01": 5000.0})
        self.assertIsNone(none)
        _, _, _, zero = E.pooled_payback(cohorts, {"2026-01": 100.0})
        self.assertEqual(zero, 0.0)

    def test_validate_orders(self):
        bad = [order("1", "A", "2026-01-01", 100, 150)]
        with self.assertRaises(S.DataError):
            E.validate_orders(bad)
        with self.assertRaises(S.DataError):
            E.validate_orders([order("1", "A", "2026-01-01", status="shipped")])


class ReconcileTests(unittest.TestCase):
    def rows(self, spec):
        out = []
        for tid, val, name in spec:
            out.append({"transaction_id": tid, "value": (float(val.replace(",", "")), "," in val), "event_name": name})
        return out

    def test_every_bucket(self):
        ledger = [{"order_id": k, "net_revenue": v} for k, v in {"A": 100.0, "B": 200.0, "C": 300.0, "D": 400.0}.items()]
        analytics = self.rows([("A", "100", "purchase"), ("A", "100", "purchase"),          # duplicate
                               ("B", "250", "purchase"),                                    # value difference +50
                               ("X", "70", "purchase"),                                     # phantom
                               ("", "40", "purchase"),                                      # no id
                               ("C", "300", "Purchase "),                                   # casing variant still counted
                               ("D", "400", "purchase_complete"),                           # not counted, so D is untracked
                               ("A", "5", "page_view")])
        w = R.reconcile(analytics, ledger)
        self.assertEqual(w.ledger_total, 1000)
        self.assertEqual(w.untracked_total, 400)
        self.assertEqual(w.value_difference, 50)
        self.assertEqual(w.phantom_total, 70)
        self.assertEqual(w.duplicate_total, 100)
        self.assertEqual(w.unmatched_total, 40)
        self.assertEqual(w.analytics_total, 100 + 100 + 250 + 70 + 40 + 300)
        self.assertAlmostEqual(w.check(), 0.0)
        self.assertEqual(w.variant_rows, {"purchase_complete": 1})
        self.assertEqual(w.ignored_rows, 2)

    def test_formatted_values_counted(self):
        w = R.reconcile(self.rows([("A", "1,000.00", "purchase")]), [{"order_id": "A", "net_revenue": 1000.0}])
        self.assertEqual(w.formatted_value_rows, 1)
        self.assertEqual(w.analytics_total, 1000)

    def test_offsetting_errors_flagged(self):
        # a 100 untracked order and a 100 phantom order: net gap zero, components large
        ledger = [{"order_id": "A", "net_revenue": 100.0}, {"order_id": "B", "net_revenue": 900.0}]
        analytics = self.rows([("B", "900", "purchase"), ("Z", "100", "purchase")])
        w = R.reconcile(analytics, ledger)
        self.assertEqual(w.net_gap, 0)
        self.assertTrue(w.offsetting)

    def test_clean_match_not_flagged(self):
        ledger = [{"order_id": "A", "net_revenue": 100.0}]
        w = R.reconcile(self.rows([("A", "100", "purchase")]), ledger)
        self.assertFalse(w.offsetting)
        self.assertEqual(w.net_gap, 0)


class DemoTruthTests(unittest.TestCase):
    """The generator computes the true buckets independently; reconcile must reproduce them."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.truth = demo.generate(cls.tmp.name, seed=7, months=6, new_per_month=250)
        cls.wf = R.reconcile(R.load_analytics(Path(cls.tmp.name) / "analytics.csv"), R.load_ledger(Path(cls.tmp.name) / "ledger.csv"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_buckets_match_independent_truth(self):
        t, w = self.truth, self.wf
        self.assertAlmostEqual(w.ledger_total, t["ledger_total"], places=2)
        self.assertAlmostEqual(w.untracked_total, t["untracked"], places=2)
        self.assertAlmostEqual(w.duplicate_total, t["duplicates"], places=2)
        self.assertAlmostEqual(w.unmatched_total, t["unmatched"], places=2)
        self.assertAlmostEqual(w.phantom_total, t["phantom"], places=2)
        self.assertAlmostEqual(w.value_difference, t["value_diff"], places=2)

    def test_identity_holds(self):
        self.assertAlmostEqual(self.wf.check(), 0.0, places=2)

    def test_deterministic(self):
        with tempfile.TemporaryDirectory() as d2:
            demo.generate(d2, seed=7, months=6, new_per_month=250)
            self.assertEqual((Path(d2) / "ledger.csv").read_text(), (Path(self.tmp.name) / "ledger.csv").read_text())


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        demo.generate(cls.tmp.name, seed=3, months=6, new_per_month=200)
        cls.d = Path(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_unit_economics_text_and_json(self):
        code, out, _ = self.run_cli("unit-economics", "--orders", str(self.d / "orders.csv"), "--costs", str(self.d / "costs.csv"))
        self.assertEqual(code, 0)
        self.assertIn("loaded CAC", out)
        code, out, _ = self.run_cli("unit-economics", "--orders", str(self.d / "orders.csv"), "--costs", str(self.d / "costs.csv"), "--format", "json")
        payload = json.loads(out)
        self.assertIn("weighted_loaded_cac", payload)
        months = payload["months"]
        self.assertEqual(len(months), 12)                      # repeat orders continue after the last acquisition month
        self.assertTrue(all(m["new_customers"] > 0 for m in months[:6]))
        # CAC is undefined when there are no new customers or no cost rows for the month; it is never reported as 0
        # (late "new" customers are people whose earlier orders were cancelled: acquisition is the first DELIVERED order)
        self.assertTrue(all(m["loaded_cac"] is None or m["loaded_cac"] > 0 for m in months))
        self.assertTrue(all(m["loaded_cac"] is not None for m in months[:6]))
        self.assertTrue(all(m["loaded_cac"] is None for m in months[6:]))

    def test_reconcile_runs_and_identity_reported(self):
        code, out, _ = self.run_cli("reconcile", "--analytics", str(self.d / "analytics.csv"), "--ledger", str(self.d / "ledger.csv"))
        self.assertEqual(code, 0)
        self.assertIn("Analytics revenue", out)
        self.assertNotIn("Internal check failed", out)

    def test_bad_input_exits_2_with_row_numbers(self):
        bad = self.d / "bad_orders.csv"
        bad.write_text("order_id,customer_id,order_date,gross_value,discount,cogs,status\n1,A,2026-01-01,100,0,40,delivered\n2,B,not-a-date,100,0,40,delivered\n")
        code, _, err = self.run_cli("unit-economics", "--orders", str(bad), "--costs", str(self.d / "costs.csv"))
        self.assertEqual(code, 2)
        self.assertIn("row 3", err)

    def test_demo_command_writes_files(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = self.run_cli("demo", "--out", d)
            self.assertEqual(code, 0)
            self.assertTrue((Path(d) / "orders.csv").exists())


if __name__ == "__main__":
    unittest.main()
