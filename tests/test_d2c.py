import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from analytics_core import demo  # noqa: E402
from d2c_analytics import cli  # noqa: E402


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
