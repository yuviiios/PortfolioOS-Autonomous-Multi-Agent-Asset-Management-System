from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from datetime import date
from pathlib import Path
from time import perf_counter

from .domain import Account, Asset, Order, Policy, Tick
from .execution import apply, assess, exposures
from .pove import eligible, mandate_rows, market_view, optimize, rating_exit_groups, violations


class Audit:
    def __init__(self, stream):
        self.stream = stream
        self.head = "0" * 64
        self.count = 0

    def append(self, event):
        self.count += 1
        record = {**event, "seq": self.count, "previous_hash": self.head}
        payload = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.head = hashlib.sha256(payload.encode()).hexdigest()
        self.stream.write(json.dumps({**record, "hash": self.head}, sort_keys=True) + "\n")


def _advanced_orders(account, day, prices, assets, limits, rows, view, index, previous):
    policy = account.policy
    nav = account.nav(prices)
    current = {t: q * prices[t] / nav for t, q in account.holdings.items()}
    issues = violations(account.holdings, account.cash_cents, nav, prices, policy, rows, view)
    drift = max((abs(current.get(t, 0) - previous.get(t, 0)) for t in view.tickers), default=0)
    if index != 1 and index % policy.rebalance_days and not issues and drift <= policy.drift_trigger:
        return [], "no_rebalance", previous
    targets, status = optimize(account, prices, limits, rows, view, repair=bool(issues),
                               exit_groups=rating_exit_groups(assets, policy))
    if targets is None:
        # Repair priorities: unload newly restricted holdings, then try other
        # moves that reduce an existing deficit. The gate still vetoes any worsening.
        targets = current.copy()
        for ticker in view.tickers:
            if not eligible(assets[ticker], policy) or any(
                rows.get(rule, ({}, 0))[0].get(ticker, 0) > 0 for rule in issues
            ) or "volatility_cap" in issues or "cash_floor" in issues:
                targets[ticker] = 0
            elif any(rows.get(rule, ({}, 0))[0].get(ticker, 0) < 0 for rule in issues):
                targets[ticker] = min(policy.max_ticker_weight * 0.99,
                                      current.get(ticker, 0) + 0.025)
        status = "repair:" + status
    proposals = []
    for ticker in view.tickers:
        held = account.holdings.get(ticker, 0)
        target_units = math.floor(nav * targets.get(ticker, 0) / prices[ticker] + 1e-8)
        delta = target_units - held
        quantity = min(abs(delta), limits[ticker])
        if quantity:
            proposals.append(Order(f"{policy.account_id}:{day}:{ticker}", policy.account_id, day,
                                   ticker, quantity if delta > 0 else -quantity))
    return sorted(proposals, key=lambda order: (
        order.quantity > 0, eligible(assets[order.ticker], policy), order.ticker)), status, targets


def _floor_repair_orders(account, day, prices, assets, limits, remaining_volume, rows, view):
    """Find whole units to close a lower-bound deficit left by the primary rebalance."""
    policy = account.policy
    for rule in ("aaa_floor", "ig_floor", "yield_floor"):
        if rule not in rows:
            continue
        weights, _ = rows[rule]
        candidates = sorted((t for t, coefficient in weights.items()
                             if coefficient < 0 and eligible(assets[t], policy)),
                            key=lambda t: (-weights[t], prices[t], t))
        for ticker in candidates:
            nav = account.nav(prices)
            deficit = violations(account.holdings, account.cash_cents, nav,
                                 prices, policy, rows, view).get(rule, 0)
            if not deficit:
                break
            volume = min(limits[ticker], remaining_volume[ticker])
            if not volume:
                continue
            quantity = min(volume, math.ceil(deficit * nav / (-weights[ticker] * prices[ticker])))
            tick = Tick(day, ticker, prices[ticker], volume)
            order = Order(f"{policy.account_id}:{day}:{ticker}:repair:{rule}", policy.account_id,
                          day, ticker, quantity)
            if assess(account, order, tick, prices, assets, rows=rows, view=view).allowed:
                yield order
            elif quantity > 1:
                # A valid single unit can still improve the floor if cash or
                # another mandate prevents the full correction.
                order = replace(order, quantity=1)
                if assess(account, order, tick, prices, assets, rows=rows, view=view).allowed:
                    yield order


def _execute_order(account, order, volume, prices, assets, rows, view, status, audit):
    tick = Tick(order.day, order.ticker, prices[order.ticker], volume)
    decision = apply(account, order, tick, prices, assets, rows=rows, view=view)
    audit.append({"event": "order", "day": order.day.isoformat(), "account": order.account_id,
                  "policy_version": account.policy.version, "order_id": order.order_id,
                  "ticker": order.ticker, "quantity": order.quantity,
                  "allowed": decision.allowed, "reason": decision.reason,
                  "fee_cents": decision.fee_cents, "slippage_cents": decision.slippage_cents,
                  "postings": decision.postings, "optimizer_status": status,
                  "signal": view.regime if view else "static"})
    return decision.allowed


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
             seed: int = 7, policy_updates: dict[date, list[Policy]] | None = None,
             *, advanced=False, tick_timings=None) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    accounts = {p.account_id: Account.from_policy(p) for p in policies}
    if len(accounts) != len(policies):
        raise ValueError("duplicate accounts")
    if len(market) < 2:
        raise ValueError("market needs at least two days")
    allowed = denied = 0
    exception_events = strict_exception_events = initial_floor_events = 0
    history, volumes = [], []
    target_cache = {}
    last_rating = dict(assets)
    benchmark_growth = 1.0
    benchmark_returns = []
    previous_prices = None
    audit_path = output / "audit.jsonl"
    with audit_path.open("w", encoding="utf-8", newline="\n") as stream:
        audit = Audit(stream)
        for index, (day, ticks) in enumerate(market):
            tick_start = perf_counter()
            prices = {ticker: tick.price_cents for ticker, tick in ticks.items()}
            remaining_volume = {ticker: tick.volume for ticker, tick in ticks.items()}
            for ticker, tick in ticks.items():
                if tick.rating is not None and last_rating[ticker].rating != tick.rating:
                    last_rating[ticker] = replace(last_rating[ticker], rating=tick.rating)
            view = market_view(last_rating, history, volumes) if advanced else None
            rows_cache = {}
            benchmark = 0
            if previous_prices is not None:
                for kind, weight in (("equity", 0.6), ("bond", 0.4)):
                    component = [prices[t] / previous_prices[t] - 1
                                 for t, a in assets.items() if a.asset_class == kind]
                    benchmark += weight * sum(component) / max(1, len(component))
                benchmark_growth *= 1 + benchmark
            benchmark_returns.append(benchmark)
            for updated in (policy_updates or {}).get(day, []):
                if updated.account_id not in accounts:
                    raise ValueError(f"policy update has unknown account: {updated.account_id}")
                account = accounts[updated.account_id]
                if (updated.version <= account.policy.version
                        or updated.initial_cash_cents != account.policy.initial_cash_cents):
                    raise ValueError("policy update needs a newer version and unchanged initial cash")
                account.policy = updated
                target_cache.pop(updated.account_id, None)
                audit.append({"event": "policy_update", "account": updated.account_id,
                              "day": day.isoformat(), "policy_version": updated.version})
            for account_id in sorted(accounts):
                account = accounts[account_id]
                account.trading_day = index
                account.turnover_history.pop(index - 252, None)
                if account.receivable_cents:
                    cents = account.receivable_cents
                    account.cash_cents += cents
                    account.receivable_cents = 0
                    audit.append({"event": "settlement", "day": day.isoformat(), "account": account_id,
                                  "postings": [["cash", cents], ["settlement_receivable", -cents]]})
                marked_nav = account.nav(prices)
                account.peak_nav_cents = max(account.peak_nav_cents, marked_nav)
                policy = account.policy
                key = replace(policy, account_id="", initial_cash_cents=0)
                if key not in rows_cache:
                    rows_cache[key] = mandate_rows(last_rating, policy)
                rows = rows_cache[key]
                if view:
                    # The first tick supplies executable volume. After that,
                    # historical ADV also limits participation.
                    limits = {t: min(remaining_volume[t], math.floor(policy.adv_fraction *
                              view.adv.get(t, ticks[t].volume))) for t in view.tickers}
                    orders, status, targets = _advanced_orders(account, day, prices, last_rating,
                        limits, rows, view, index, target_cache.get(account_id, {}))
                    target_cache[account_id] = targets
                else:
                    orders, status = _orders(account, day, ticks, assets, index), "baseline"
                for order in orders:
                    if view and policy.max_turnover is not None:
                        budget = max(0, math.floor(policy.max_turnover * account.nav(prices))
                                     - sum(account.turnover_history.values()))
                        qty = min(abs(order.quantity), budget // prices[order.ticker])
                        if qty:
                            order = replace(order, quantity=qty if order.quantity > 0 else -qty)
                    volume = remaining_volume[order.ticker]
                    if view:
                        volume = min(volume, limits[order.ticker])
                    filled = _execute_order(account, order, volume, prices, last_rating,
                                            rows, view, status, audit)
                    allowed += filled
                    denied += not filled
                    if filled:
                        remaining_volume[order.ticker] -= abs(order.quantity)
                        if view:
                            limits[order.ticker] -= abs(order.quantity)
                end_nav = account.nav(prices)
                exceptions = violations(account.holdings, account.cash_cents, end_nav, prices,
                                        policy, rows, view)
                if view and {"aaa_floor", "ig_floor", "yield_floor"}.intersection(exceptions):
                    for order in _floor_repair_orders(account, day, prices, last_rating, limits,
                                                      remaining_volume, rows, view):
                        volume = min(remaining_volume[order.ticker], limits[order.ticker])
                        if not _execute_order(account, order, volume, prices, last_rating, rows,
                                              view, "whole_unit_floor_repair", audit):
                            raise RuntimeError("prechecked floor repair was unexpectedly denied")
                        allowed += 1
                        remaining_volume[order.ticker] -= order.quantity
                        limits[order.ticker] -= order.quantity
                    end_nav = account.nav(prices)
                    exceptions = violations(account.holdings, account.cash_cents, end_nav, prices,
                                            policy, rows, view)
                account.returns.append(end_nav / account.last_nav_cents - 1)
                account.last_nav_cents = end_nav
                account.max_drawdown_seen = min(account.max_drawdown_seen,
                                                end_nav / account.peak_nav_cents - 1)
                if account.cash_cents < 0:
                    raise RuntimeError("negative cash invariant failed")
                if exceptions:
                    funding = index == 0 and all(
                        name in {"aaa_floor", "ig_floor", "yield_floor"} for name in exceptions)
                    exception_events += 1
                    initial_floor_events += int(funding)
                    strict_exception_events += int(not funding)
                    audit.append({"day": day.isoformat(), "account": account_id,
                                  "policy_version": policy.version,
                                  "event": "funding_deficit" if funding else "policy_exception",
                                  "reasons": sorted(exceptions), "optimizer_status": status,
                                  "signal": view.regime if view else "static"})
            previous_prices = prices
            if advanced:
                history.append([prices[t] for t in view.tickers])
                volumes.append([ticks[t].volume for t in view.tickers])
            if tick_timings is not None:
                tick_timings.append(perf_counter() - tick_start)
    account_summaries = {}
    benchmark_mean = sum(benchmark_returns) / len(benchmark_returns)
    benchmark_vol = math.sqrt(sum((r - benchmark_mean) ** 2 for r in benchmark_returns)
                              / len(benchmark_returns))
    for account_id, account in accounts.items():
        account_summaries[account_id] = {"nav_cents": account.last_nav_cents,
                                         "cash_cents": account.cash_cents,
                                         "receivable_cents": account.receivable_cents,
                                         "holdings": account.holdings,
                                         "fees_cents": account.fees_cents,
                                         "turnover_cents": account.turnover_cents,
                                         **_metrics(account)}
    report = {"seed": seed, "days": len(market), "accounts": len(accounts),
              "account_days": len(market) * len(accounts), "allowed_orders": allowed,
              "denied_orders": denied, "invariant_failures": 0,
              "policy_exception_account_days": exception_events,
              "passive_exception_account_days": strict_exception_events,
              "funding_deficit_account_days": initial_floor_events,
              "benchmark_60_40_return": benchmark_growth - 1,
              "benchmark_60_40_sharpe": math.sqrt(252) * benchmark_mean / benchmark_vol
              if benchmark_vol else None,
              "audit_chain_head": audit.head,
              "audit_sha256": hashlib.sha256(audit_path.read_bytes()).hexdigest(),
              "account_summaries": account_summaries}
    compliance = {"account_days_checked": len(market) * len(accounts),
                  "allowed_orders": allowed, "denied_orders": denied,
                  "transition_invariant_failures": 0,
                  "policy_exception_account_days": exception_events,
                  "passive_exception_account_days": strict_exception_events,
                  "funding_deficit_account_days": initial_floor_events,
                  "audit_chain_head": audit.head,
                  "audit_sha256": report["audit_sha256"],
                  "status": "pass" if exception_events == 0 else "exceptions"}
    (output / "compliance.json").write_text(json.dumps(compliance, sort_keys=True, indent=2),
                                             encoding="utf-8")
    (output / "summary.json").write_text(json.dumps(report, sort_keys=True, indent=2), encoding="utf-8")
    return report
