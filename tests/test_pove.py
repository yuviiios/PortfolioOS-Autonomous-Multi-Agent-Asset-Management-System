import hashlib
import json
from dataclasses import replace
from datetime import date

import pytest
from hypothesis import given, strategies as st

from portfolio_os.cli import default_policies
from portfolio_os.domain import Account, Asset, Order, Tick
from portfolio_os.execution import apply
from portfolio_os.pove import mandate_rows, market_view, optimize, rating_exit_groups, violations
from portfolio_os.simulation import _advanced_orders, _floor_repair_orders, simulate


@given(quantity=st.integers(1, 300), cash=st.integers(100, 10_000_000))
def test_journal_never_creates_cash_and_receivable_cannot_fund_buys(quantity, cash):
    policy = replace(default_policies(1)[0], initial_cash_cents=cash, max_ticker_weight=1,
                     max_class_weight=1)
    account = Account.from_policy(policy)
    day = date(2024, 1, 2)
    assets = {"X": Asset("X", "bond", 1)}
    prices = {"X": 100}
    tick = Tick(day, "X", 100, 500)
    before = account.nav(prices)
    first = apply(account, Order("buy", policy.account_id, day, "X", quantity), tick, prices, assets)
    if not first.allowed:
        assert account.nav(prices) == before
        return
    sold = apply(account, Order("sell", policy.account_id, day, "X", -quantity), tick, prices, assets)
    assert sold.allowed and account.receivable_cents > 0
    assert account.cash_cents == first.cash_after
    assert all(sum(amount for _, amount in decision.postings) == 0 for decision in (first, sold))
    assert account.nav(prices) == before - account.fees_cents
    if account.cash_cents < 102:
        assert not apply(account, Order("buy2", policy.account_id, day, "X", 1), tick, prices, assets).allowed


def test_optimizer_and_gate_share_issuer_rating_and_volatility_rules():
    assets = {"A": Asset("A", "bond", 1, "shared", 5, 0.07),
              "B": Asset("B", "bond", 2, "shared", 1, 0.08),
              "C": Asset("C", "bond", 1, "other", 5, 0.05)}
    policy = replace(default_policies(1)[0], max_risk_score=2, min_rating=2,
                     max_issuer_weight=0.18, max_volatility=0.02, min_aaa_weight=0.25)
    account = Account.from_policy(policy)
    prices = dict.fromkeys(assets, 1_000)
    rows = mandate_rows(assets, policy)
    view = market_view(assets, [], [])
    weights, status = optimize(account, prices, dict.fromkeys(assets, 10_000), rows, view)
    assert status == "Solved"
    positions = {t: int(weights[t] * account.cash_cents / prices[t]) for t in weights}
    cash = account.cash_cents - sum(positions[t] * prices[t] for t in positions)
    assert positions["B"] == 0
    assert not violations(positions, cash, account.cash_cents, prices, policy, rows, view)


def test_discretionary_rebalance_reserves_turnover_for_an_issuer_exit():
    assets = {"A": Asset("A", "bond", 1, "shared", 2, 0.09),
              "B": Asset("B", "bond", 1, "shared", 3, 0.08)}
    policy = replace(default_policies(1)[0], min_rating=2, max_turnover=1.0, risk_aversion=0.1)
    account = Account.from_policy(policy)
    account.holdings = {"A": 150, "B": 150}
    account.cash_cents = 700_000
    account.turnover_history = {0: 550_000}
    prices = dict.fromkeys(assets, 1_000)
    limits = dict.fromkeys(assets, 10_000)
    rows = mandate_rows(assets, policy)
    view = market_view(assets, [], [])

    unreserved, _ = optimize(account, prices, limits, rows, view)
    reserved, status = optimize(account, prices, limits, rows, view,
                                exit_groups=rating_exit_groups(assets, policy))
    assert status == "Solved"

    def turnover_with_exit(weights):
        return 0.55 + sum(abs(weight - 0.15) + weight for weight in weights.values())

    assert turnover_with_exit(unreserved) > 0.90
    assert turnover_with_exit(reserved) <= 0.90 + 1e-8


def test_opening_quote_funds_a_cash_account_with_rating_floor(tmp_path):
    assets = {"A": Asset("A", "bond", 1, "issuer", 5, 0.07)}
    policy = replace(default_policies(1)[0], min_aaa_weight=0.55, max_ticker_weight=0.65,
                     adv_fraction=0.05)
    first, second = date(2024, 1, 1), date(2024, 1, 2)
    market = [(day, {"A": Tick(day, "A", 1_000, 12_000)}) for day in (first, second)]

    report = simulate(assets, [policy], market, tmp_path, advanced=True)
    events = [json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()]
    first_fill = next(event for event in events if event.get("allowed"))
    assert first_fill["day"] == first.isoformat()
    assert 550 <= first_fill["quantity"] <= 600
    assert report["policy_exception_account_days"] == 0
    assert report["funding_deficit_account_days"] == 0


@pytest.mark.parametrize("downgrade_volume", [10_000, 0])
def test_downgrade_sells_on_event_day_or_reports_blocked_exit(tmp_path, downgrade_volume):
    assets = {"A": Asset("A", "bond", 1, "issuer", 2, 0.07)}
    policy = replace(default_policies(1)[0], min_rating=2, max_turnover=1.0, adv_fraction=0.05)
    first, second = date(2024, 1, 1), date(2024, 1, 2)
    market = [(first, {"A": Tick(first, "A", 1_000, 10_000, rating=2)}),
              (second, {"A": Tick(second, "A", 1_000, downgrade_volume, rating=1)})]

    report = simulate(assets, [policy], market, tmp_path, advanced=True)
    events = [json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()]
    fills = [event for event in events if event.get("allowed")]
    assert fills[0]["quantity"] > 0 and fills[0]["day"] == first.isoformat()
    proof = json.loads((tmp_path / "compliance.json").read_text())
    if downgrade_volume:
        assert [(fill["day"], fill["quantity"]) for fill in fills[1:]] == [
            (second.isoformat(), -fills[0]["quantity"])]
        assert report["policy_exception_account_days"] == 0
        assert proof["status"] == "pass"
    else:
        assert len(fills) == 1
        assert report["policy_exception_account_days"] == 1
        assert proof["status"] == "exceptions"
        assert any(event.get("reasons") == ["restricted:A"] for event in events)


def test_floor_repair_rounds_a_fractional_target_to_an_executable_buy():
    assets = {"A": Asset("A", "bond", 1, "issuer-a", 5),
              "B": Asset("B", "equity", 2, "issuer-b", yield_rate=0.15)}
    policy = replace(default_policies(1)[0], min_aaa_weight=0.70, max_ticker_weight=0.80,
                     max_class_weight=0.90, max_risk_score=2, risk_aversion=0.1)
    account = Account.from_policy(policy)
    account.holdings = {"A": 70}
    account.cash_cents = 301_400
    prices = {"A": 9_980, "B": 10_000}
    rows = mandate_rows(assets, policy)
    view = market_view(assets, [], [])
    day = date(2024, 1, 2)
    assert "aaa_floor" in violations(account.holdings, account.cash_cents, account.nav(prices),
                                     prices, policy, rows, view)

    orders, status, _ = _advanced_orders(account, day, prices, assets, dict.fromkeys(assets, 1_000),
                                          rows, view, 2, {})
    assert status == "Solved"
    assert not any(order.ticker == "A" and order.quantity > 0 for order in orders)
    available = dict.fromkeys(assets, 1_000)
    bond_fill = next(_floor_repair_orders(account, day, prices, assets, available,
                                          available, rows, view))
    assert (bond_fill.ticker, bond_fill.quantity) == ("A", 1)
    tick = Tick(day, "A", prices["A"], 1_000)
    assert apply(account, bond_fill, tick, prices, assets, rows=rows, view=view).allowed
    assert not violations(account.holdings, account.cash_cents, account.nav(prices),
                          prices, policy, rows, view)


def test_advanced_replay_is_prefix_causal_and_audit_chain_verifies(tmp_path):
    from portfolio_os.ingest import generate_market, load_assets, load_market
    from pathlib import Path

    assets = load_assets(Path("data/sample/universe.json"))
    source = tmp_path / "market.csv"
    generate_market(source, assets, 16, 42, "base")
    market = load_market(source, assets)
    policy = default_policies(2)
    prefix = tmp_path / "prefix"
    full = tmp_path / "full"
    simulate(assets, policy, market[:12], prefix, advanced=True)
    report = simulate(assets, policy, market, full, advanced=True)
    rows = (full / "audit.jsonl").read_text().splitlines()
    assert rows
    assert rows[:len((prefix / "audit.jsonl").read_text().splitlines())] == (
        prefix / "audit.jsonl").read_text().splitlines()
    previous = "0" * 64
    for line in rows:
        record = json.loads(line)
        digest = record.pop("hash")
        assert record["previous_hash"] == previous
        payload = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        assert digest == hashlib.sha256(payload.encode()).hexdigest()
        previous = digest
    assert previous == report["audit_chain_head"]
