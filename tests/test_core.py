import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from portfolio_os.cli import default_policies
from portfolio_os.domain import Account, Order, Tick, policy_from_dict
from portfolio_os.execution import apply, assess
from portfolio_os.ingest import generate_market, load_assets, load_market
from portfolio_os.simulation import simulate


ASSETS = Path(__file__).resolve().parents[1] / "data/sample/assets.json"


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.assets = load_assets(ASSETS)
        self.policy = default_policies(1)[0]
        self.account = Account.from_policy(self.policy)
        self.day = date(2024, 1, 2)
        self.tick = Tick(self.day, "BOND_A", 10_000, 1000)
        self.prices = {ticker: 10_000 for ticker in self.assets}

    def test_conservation_and_idempotency(self):
        order = Order("one", self.policy.account_id, self.day, "BOND_A", 10)
        before = self.account.nav(self.prices)
        result = apply(self.account, order, self.tick, self.prices, self.assets)
        self.assertTrue(result.allowed)
        self.assertEqual(before - self.account.nav(self.prices), result.fee_cents + result.slippage_cents)
        after = self.account.nav(self.prices)
        self.assertEqual(apply(self.account, order, self.tick, self.prices, self.assets).reason, "duplicate_order")
        self.assertEqual(after, self.account.nav(self.prices))

    def test_prohibited_and_risk(self):
        tick = Tick(self.day, "EQ_B", 10_000, 1000)
        order = Order("x", self.policy.account_id, self.day, "EQ_B", 1)
        self.assertEqual(assess(self.account, order, tick, self.prices, self.assets).reason, "prohibited_asset")
        tick = Tick(self.day, "EQ_A", 10_000, 1000)
        order = Order("y", self.policy.account_id, self.day, "EQ_A", 1)
        self.assertEqual(assess(self.account, order, tick, self.prices, self.assets).reason, "risk_tier")

    def test_cash_liquidity_and_caps(self):
        self.assertEqual(assess(self.account, Order("x", self.policy.account_id, self.day, "BOND_A", 1001),
                                self.tick, self.prices, self.assets).reason, "invalid_or_illiquid_quantity")
        self.assertEqual(assess(self.account, Order("x", self.policy.account_id, self.day, "BOND_A", 101),
                                self.tick, self.prices, self.assets).reason, "insufficient_cash")
        self.assertEqual(assess(self.account, Order("x", self.policy.account_id, self.day, "BOND_A", 31),
                                self.tick, self.prices, self.assets).reason, "ticker_cap")

    def test_invalid_policy(self):
        with self.assertRaises(ValueError):
            policy_from_dict({"account_id": "x"})

    def test_replay_and_account_isolation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            market_file = root / "market.csv"
            generate_market(market_file, self.assets, 40, 11)
            market = load_market(market_file, self.assets)
            one = simulate(self.assets, default_policies(2), market, root / "one", 11)
            two = simulate(self.assets, default_policies(2), market, root / "two", 11)
            self.assertEqual(one, two)
            self.assertEqual((root / "one/audit.jsonl").read_bytes(), (root / "two/audit.jsonl").read_bytes())
            self.assertEqual(one["account_days"], 80)
            self.assertEqual(one["invariant_failures"], 0)
            self.assertEqual(one["policy_exception_account_days"], 0)
            proof = json.loads((root / "one/compliance.json").read_text(encoding="utf-8"))
            self.assertEqual(proof["status"], "pass")
            self.assertEqual(proof["account_days_checked"], 80)
            only = simulate(self.assets, default_policies(1), market, root / "only", 11)
            self.assertEqual(one["account_summaries"]["client-001"],
                             only["account_summaries"]["client-001"])

    def test_downgrade_sells_and_untradable_exception(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            market_file = root / "market.csv"
            generate_market(market_file, self.assets, 3, 11)
            market = load_market(market_file, self.assets)
            base = default_policies(1)[0]
            policy_data = {"account_id": base.account_id, "initial_cash_cents": base.initial_cash_cents,
                           "allowed_classes": ["gold"], "prohibited_tickers": [],
                           "max_ticker_weight": 0.3, "max_class_weight": 0.65,
                           "max_risky_weight": 0.2, "max_risk_score": 2,
                           "max_drawdown": 0.2, "version": 2}
            revised = policy_from_dict(policy_data)
            report = simulate(self.assets, [base], market, root / "liquid",
                              policy_updates={market[1][0]: [revised]})
            self.assertEqual(report["policy_exception_account_days"], 0)
            self.assertFalse(any(t.startswith("BOND") for t in report["account_summaries"][base.account_id]["holdings"]))
            for _, ticks in market[1:]:
                ticks["BOND_A"] = Tick(ticks["BOND_A"].day, "BOND_A", ticks["BOND_A"].price_cents, 0)
            report = simulate(self.assets, [base], market, root / "illiquid",
                              policy_updates={market[1][0]: [revised]})
            self.assertGreater(report["policy_exception_account_days"], 0)


if __name__ == "__main__":
    unittest.main()

