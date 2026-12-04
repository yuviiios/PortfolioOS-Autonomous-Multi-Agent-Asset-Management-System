import hashlib
import json
from dataclasses import replace
from datetime import date

from hypothesis import given, strategies as st

from portfolio_os.cli import default_policies
from portfolio_os.domain import Account, Asset, Order, Tick
from portfolio_os.execution import apply
from portfolio_os.pove import mandate_rows, market_view, optimize, violations
from portfolio_os.simulation import simulate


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
