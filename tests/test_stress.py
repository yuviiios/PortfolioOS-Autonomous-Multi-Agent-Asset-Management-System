import csv
import tempfile
import unittest
from pathlib import Path

from portfolio_os.cli import default_policies
from portfolio_os.domain import Account, Order, Tick, policy_from_dict
from portfolio_os.execution import apply, exposures
from portfolio_os.ingest import generate_market, load_assets, load_market
from portfolio_os.simulation import simulate


ASSETS = Path(__file__).resolve().parents[1] / "data/sample/assets.json"


class StressTests(unittest.TestCase):
    def setUp(self):
        self.assets = load_assets(ASSETS)

    def test_flash_crash_and_zero_volume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            market_file = root / "market.csv"
            generate_market(market_file, self.assets, 25, 17)
            with market_file.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            crash_day = rows[10 * len(self.assets)]["date"]
            for row in rows:
                if row["date"] == crash_day:
                    if row["ticker"].startswith("EQ_"):
                        row["price_cents"] = str(round(int(row["price_cents"]) * 0.65))
                    if row["ticker"] == "BOND_A":
                        row["volume"] = "0"
            with market_file.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            report = simulate(self.assets, default_policies(50), load_market(market_file, self.assets), root / "out")
            self.assertEqual(report["account_days"], 1250)
            self.assertEqual(report["invariant_failures"], 0)
            self.assertEqual(report["policy_exception_account_days"], 0)

    def test_market_validation_rejects_stale_and_duplicate_ticks(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "market.csv"
            generate_market(path, self.assets, 2, 7)
            contents = path.read_text(encoding="utf-8")
            with path.open("a", encoding="utf-8") as handle:
                handle.write(contents.splitlines()[1] + "\n")
            with self.assertRaises(ValueError):
                load_market(path, self.assets)
            lines = contents.splitlines()
            fields = lines[1].split(",")
            fields[2] = "0"
            lines[1] = ",".join(fields)
            path.write_text("\n".join(lines), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_market(path, self.assets)

    def test_randomized_order_invariants(self):
        policy = default_policies(1)[0]
        prices = {ticker: 10_000 for ticker in self.assets}
        tick = Tick(__import__("datetime").date(2024, 1, 2), "BOND_A", 10_000, 1000)
        for quantity in range(1, 101):
            account = Account.from_policy(policy)
            before = account.nav(prices)
            result = apply(account, Order(str(quantity), policy.account_id, tick.day,
                                          tick.ticker, quantity), tick, prices, self.assets)
            if result.allowed:
                self.assertEqual(before - account.nav(prices), result.fee_cents + result.slippage_cents)
                self.assertGreaterEqual(account.cash_cents, 0)
                tw, cw, risky = exposures(account.holdings, prices, self.assets, account.nav(prices))
                self.assertLessEqual(max(tw.values()), policy.max_ticker_weight + 1e-12)
                self.assertLessEqual(max(cw.values()), policy.max_class_weight + 1e-12)
                self.assertLessEqual(risky, policy.max_risky_weight + 1e-12)

    def test_conflicting_policy_remains_in_cash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "market.csv"
            generate_market(path, self.assets, 3, 7)
            policy = policy_from_dict({"account_id": "conflict", "initial_cash_cents": 1000000,
                                       "allowed_classes": ["equity"],
                                       "prohibited_tickers": ["EQ_A", "EQ_B", "EQ_C"],
                                       "max_ticker_weight": 0.3, "max_class_weight": 0.6,
                                       "max_risky_weight": 0.2, "max_risk_score": 1,
                                       "max_drawdown": 0.2})
            report = simulate(self.assets, [policy], load_market(path, self.assets), root / "out")
            self.assertEqual(report["allowed_orders"], 0)
            self.assertEqual(report["account_summaries"]["conflict"]["cash_cents"], 1000000)

    def test_shared_daily_volume_cannot_be_double_allocated(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "market.csv"
            generate_market(path, self.assets, 2, 7)
            market = load_market(path, self.assets)
            for _, ticks in market:
                for ticker, tick in list(ticks.items()):
                    ticks[ticker] = Tick(tick.day, ticker, tick.price_cents, 30)
            report = simulate(self.assets, default_policies(50), market, root / "out")
            self.assertGreater(report["denied_orders"], 0)
            fills = {}
            import json
            for line in (root / "out/audit.jsonl").read_text(encoding="utf-8").splitlines():
                event = json.loads(line)
                if event.get("allowed"):
                    key = event["day"], event["ticker"]
                    fills[key] = fills.get(key, 0) + abs(event["quantity"])
            self.assertGreater(len(fills), 0)
            self.assertTrue(all(quantity <= 30 for quantity in fills.values()))


if __name__ == "__main__":
    unittest.main()

