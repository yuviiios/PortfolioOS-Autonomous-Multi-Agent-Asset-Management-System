from __future__ import annotations

import hashlib
import json
import math
from datetime import date
from pathlib import Path

from .domain import Account, Asset, Order, Policy, Tick
from .execution import apply, exposures


def _metrics(account: Account) -> dict:
    values = account.returns
    if not values:
        return {"return": 0.0, "sharpe": None, "sortino": None,
                "max_drawdown": 0.0, "cvar_95": None}
    total = math.prod(1 + r for r in values) - 1
    mean = sum(values) / len(values)
    variance = sum((r - mean) ** 2 for r in values) / len(values)
    sharpe = math.sqrt(252) * mean / math.sqrt(variance) if variance > 0 else None
    downside = math.sqrt(sum(min(0, r) ** 2 for r in values) / len(values))
    sortino = math.sqrt(252) * mean / downside if downside > 0 else None
    losses = sorted((-r for r in values), reverse=True)
    tail = losses[:max(1, math.ceil(len(losses) * 0.05))]
    return {"return": total, "sharpe": sharpe,
            "sortino": sortino, "max_drawdown": account.max_drawdown_seen,
            "cvar_95": sum(tail) / len(tail)}


def _policy_exceptions(account: Account, prices: dict[str, int],
                       assets: dict[str, Asset]) -> list[str]:
    policy = account.policy
    tw, cw, risky = exposures(account.holdings, prices, assets, account.nav(prices))
    exceptions = []
    for ticker in account.holdings:
        asset = assets[ticker]
        if (ticker in policy.prohibited_tickers or asset.asset_class not in policy.allowed_classes
                or asset.risk > policy.max_risk_score):
            exceptions.append(f"unsuitable_holding:{ticker}")
    if any(w > policy.max_ticker_weight + 1e-12 for w in tw.values()):
        exceptions.append("ticker_cap")
    if any(w > policy.max_class_weight + 1e-12 for w in cw.values()):
        exceptions.append("class_cap")
    if risky > policy.max_risky_weight + 1e-12:
        exceptions.append("risky_cap")
    return exceptions


def _target_weights(policy: Policy, assets: dict[str, Asset]) -> dict[str, float]:
    eligible = [a for a in assets.values() if a.asset_class in policy.allowed_classes
                and a.ticker not in policy.prohibited_tickers and a.risk <= policy.max_risk_score]
    if not eligible:
        return {}
    budget = 0.65
    raw = {a.ticker: 1 / a.risk for a in eligible}
    denominator = sum(raw.values())
    weights = {ticker: min(policy.max_ticker_weight * 0.8, budget * value / denominator)
               for ticker, value in raw.items()}
    by_class: dict[str, float] = {}
    for ticker, weight in weights.items():
        by_class[assets[ticker].asset_class] = by_class.get(assets[ticker].asset_class, 0) + weight
    for ticker in weights:
        total = by_class[assets[ticker].asset_class]
        if total > policy.max_class_weight * 0.8:
            weights[ticker] *= policy.max_class_weight * 0.8 / total
    risky = sum(weight for ticker, weight in weights.items() if assets[ticker].risk >= 3)
    if risky > policy.max_risky_weight * 0.8:
        for ticker in weights:
            if assets[ticker].risk >= 3:
                weights[ticker] *= policy.max_risky_weight * 0.8 / risky
    return weights


def _orders(account: Account, day: date, ticks: dict[str, Tick],
            assets: dict[str, Asset], index: int) -> list[Order]:
    prices = {ticker: tick.price_cents for ticker, tick in ticks.items()}
    nav = account.nav(prices)
    targets = _target_weights(account.policy, assets)
    current, _, _ = exposures(account.holdings, prices, assets, nav)
    drift = max((abs(current.get(t, 0) - targets.get(t, 0))
                 for t in set(current) | set(targets)), default=0)
    if index % account.policy.rebalance_days != 0 and drift <= account.policy.drift_trigger:
        return []
    orders = []
    for ticker in sorted(set(targets) | set(account.holdings)):
        desired = int(nav * targets.get(ticker, 0) / prices[ticker])
        delta = desired - account.holdings.get(ticker, 0)
        if delta:
            orders.append(Order(f"{account.policy.account_id}:{day}:{ticker}",
                                account.policy.account_id, day, ticker, delta))
    return sorted(orders, key=lambda o: (o.quantity > 0, o.ticker))


def simulate(assets: dict[str, Asset], policies: list[Policy],
             market: list[tuple[date, dict[str, Tick]]], output: Path,
             seed: int = 7, policy_updates: dict[date, list[Policy]] | None = None) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    accounts = {p.account_id: Account.from_policy(p) for p in policies}
    if len(accounts) != len(policies):
        raise ValueError("duplicate accounts")
    if len(market) < 2:
        raise ValueError("market needs at least two days")
    allowed = denied = 0
    exception_events = 0
    audit_path = output / "audit.jsonl"
    with audit_path.open("w", encoding="utf-8") as audit:
        sequence = 0
        for index, (day, ticks) in enumerate(market):
            prices = {ticker: tick.price_cents for ticker, tick in ticks.items()}
            remaining_volume = {ticker: tick.volume for ticker, tick in ticks.items()}
            for updated in (policy_updates or {}).get(day, []):
                if updated.account_id not in accounts:
                    raise ValueError(f"policy update has unknown account: {updated.account_id}")
                account = accounts[updated.account_id]
                if (updated.version <= account.policy.version
                        or updated.initial_cash_cents != account.policy.initial_cash_cents):
                    raise ValueError("policy update needs a newer version and unchanged initial cash")
                account.policy = updated
            for account_id in sorted(accounts):
                account = accounts[account_id]
                marked_nav = account.nav(prices)
                if index:
                    account.returns.append(marked_nav / account.last_nav_cents - 1)
                account.peak_nav_cents = max(account.peak_nav_cents, marked_nav)
                account.max_drawdown_seen = min(account.max_drawdown_seen,
                                                marked_nav / account.peak_nav_cents - 1)
                for order in _orders(account, day, ticks, assets, index):
                    market_tick = ticks[order.ticker]
                    available_tick = Tick(day, order.ticker, market_tick.price_cents,
                                          remaining_volume[order.ticker])
                    decision = apply(account, order, available_tick, prices, assets)
                    allowed += decision.allowed
                    denied += not decision.allowed
                    if decision.allowed:
                        remaining_volume[order.ticker] -= abs(order.quantity)
                    sequence += 1
                    event = {"seq": sequence, "day": day.isoformat(), "account": account_id,
                             "policy_version": account.policy.version, "order_id": order.order_id,
                             "ticker": order.ticker, "quantity": order.quantity,
                             "allowed": decision.allowed, "reason": decision.reason,
                             "fee_cents": decision.fee_cents,
                             "slippage_cents": decision.slippage_cents}
                    audit.write(json.dumps(event, sort_keys=True) + "\n")
                account.last_nav_cents = account.nav(prices)
                if account.cash_cents < 0:
                    raise RuntimeError("negative cash invariant failed")
                exceptions = _policy_exceptions(account, prices, assets)
                if exceptions:
                    exception_events += 1
                    sequence += 1
                    audit.write(json.dumps({"seq": sequence, "day": day.isoformat(),
                                            "account": account_id, "policy_version": account.policy.version,
                                            "event": "policy_exception", "reasons": exceptions},
                                           sort_keys=True) + "\n")
    account_summaries = {}
    for account_id, account in accounts.items():
        account_summaries[account_id] = {"nav_cents": account.last_nav_cents,
                                         "cash_cents": account.cash_cents,
                                         "holdings": account.holdings,
                                         "fees_cents": account.fees_cents,
                                         "turnover_cents": account.turnover_cents,
                                         **_metrics(account)}
    report = {"seed": seed, "days": len(market), "accounts": len(accounts),
              "account_days": len(market) * len(accounts), "allowed_orders": allowed,
              "denied_orders": denied, "invariant_failures": 0,
              "policy_exception_account_days": exception_events,
              "audit_sha256": hashlib.sha256(audit_path.read_bytes()).hexdigest(),
              "account_summaries": account_summaries}
    compliance = {"account_days_checked": len(market) * len(accounts),
                  "allowed_orders": allowed, "denied_orders": denied,
                  "transition_invariant_failures": 0,
                  "policy_exception_account_days": exception_events,
                  "audit_sha256": report["audit_sha256"],
                  "status": "pass" if exception_events == 0 else "exceptions"}
    (output / "compliance.json").write_text(json.dumps(compliance, sort_keys=True, indent=2),
                                             encoding="utf-8")
    (output / "summary.json").write_text(json.dumps(report, sort_keys=True, indent=2), encoding="utf-8")
    return report

