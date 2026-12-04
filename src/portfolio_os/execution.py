from __future__ import annotations

from dataclasses import dataclass

from .domain import Account, Asset, Order, Tick
from .pove import eligible, mandate_rows, violations


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    fee_cents: int = 0
    slippage_cents: int = 0
    cash_after: int = 0
    receivable_delta: int = 0
    postings: tuple[tuple[str, int], ...] = ()


def _ceil_bps(notional: int, bps: int) -> int:
    return (notional * bps + 9999) // 10000


def exposures(holdings: dict[str, int], prices: dict[str, int],
              assets: dict[str, Asset], nav: int) -> tuple[dict[str, float], dict[str, float], float]:
    if nav <= 0:
        raise ValueError("NAV must be positive")
    ticker_weights = {ticker: qty * prices[ticker] / nav for ticker, qty in holdings.items() if qty}
    class_weights: dict[str, float] = {}
    risky = 0.0
    for ticker, weight in ticker_weights.items():
        kind = assets[ticker].asset_class
        class_weights[kind] = class_weights.get(kind, 0.0) + weight
        if assets[ticker].risk >= 3:
            risky += weight
    return ticker_weights, class_weights, risky


def assess(account: Account, order: Order, tick: Tick, prices: dict[str, int],
           assets: dict[str, Asset], fee_bps: int = 10, slippage_bps: int = 5, *,
           rows=None, view=None) -> Decision:
    policy = account.policy
    if order.account_id != policy.account_id or order.day != tick.day or order.ticker != tick.ticker:
        return Decision(False, "order_identity_mismatch")
    if order.order_id in account.filled_ids:
        return Decision(False, "duplicate_order")
    if order.quantity == 0 or abs(order.quantity) > tick.volume:
        return Decision(False, "invalid_or_illiquid_quantity")
    if tick.price_cents <= 0 or fee_bps < 0 or slippage_bps < 0:
        return Decision(False, "invalid_execution_parameters")
    asset = assets[tick.ticker]
    if order.quantity > 0:
        if asset.asset_class not in policy.allowed_classes or tick.ticker in policy.prohibited_tickers:
            return Decision(False, "prohibited_asset")
        if asset.risk > policy.max_risk_score:
            return Decision(False, "risk_tier")
        if not eligible(asset, policy):
            return Decision(False, "mandate_exclusion")
        if asset.risk >= 3 and account.peak_nav_cents and account.nav(prices) / account.peak_nav_cents - 1 < -policy.max_drawdown:
            return Decision(False, "drawdown_circuit_breaker")
    elif account.holdings.get(tick.ticker, 0) < -order.quantity:
        return Decision(False, "insufficient_holdings")

    notional = abs(order.quantity) * tick.price_cents
    nav_before = account.nav(prices)
    if policy.max_turnover is not None and (sum(account.turnover_history.values()) + notional
                                           > policy.max_turnover * nav_before):
        return Decision(False, "turnover_cap")
    fee = _ceil_bps(notional, fee_bps)
    impact = min(25, (25 * abs(order.quantity) + tick.volume - 1) // tick.volume) if view else 0
    slippage = _ceil_bps(notional, slippage_bps + impact)
    buying = order.quantity > 0
    receivable = 0 if buying else notional - fee - slippage
    cash_after = account.cash_cents - (notional + fee + slippage if buying else 0)
    if receivable < 0:
        return Decision(False, "negative_sale_proceeds")
    if cash_after < 0:
        return Decision(False, "insufficient_cash")
    after = dict(account.holdings)
    after[tick.ticker] = after.get(tick.ticker, 0) + order.quantity
    if after[tick.ticker] == 0:
        del after[tick.ticker]
    nav_after = cash_after + account.receivable_cents + receivable + sum(q * prices[t] for t, q in after.items())
    if nav_after <= 0:
        return Decision(False, "nonpositive_nav")
    rows = mandate_rows(assets, policy) if rows is None else rows
    old = violations(account.holdings, account.cash_cents, nav_before, prices, policy, rows, view)
    new = violations(after, cash_after, nav_after, prices, policy, rows, view)
    for name, excess in new.items():
        if excess > old.get(name, 0) + 1e-10:
            aliases = {"ticker": "ticker_cap", "class": "class_cap"}
            return Decision(False, aliases.get(name.split(":")[0], name))
    postings = (("cash", cash_after - account.cash_cents), ("settlement_receivable", receivable),
                (f"position:{tick.ticker}", order.quantity * tick.price_cents),
                ("fee_expense", fee), ("slippage_expense", slippage))
    if sum(value for _, value in postings):
        raise RuntimeError("unbalanced fill journal")
    return Decision(True, "allowed", fee, slippage, cash_after, receivable, postings)


def apply(account: Account, order: Order, tick: Tick, prices: dict[str, int],
          assets: dict[str, Asset], fee_bps: int = 10, slippage_bps: int = 5, **gate) -> Decision:
    decision = assess(account, order, tick, prices, assets, fee_bps, slippage_bps, **gate)
    if not decision.allowed:
        return decision
    before = account.nav(prices)
    account.cash_cents = decision.cash_after
    account.receivable_cents += decision.receivable_delta
    account.holdings[order.ticker] = account.holdings.get(order.ticker, 0) + order.quantity
    if account.holdings[order.ticker] == 0:
        del account.holdings[order.ticker]
    account.filled_ids.add(order.order_id)
    account.turnover_cents += abs(order.quantity) * tick.price_cents
    index = account.trading_day
    account.turnover_history[index] = (account.turnover_history.get(index, 0)
                                       + abs(order.quantity) * tick.price_cents)
    account.fees_cents += decision.fee_cents + decision.slippage_cents
    if before - account.nav(prices) != decision.fee_cents + decision.slippage_cents:
        raise RuntimeError("ledger conservation invariant failed")
    if account.cash_cents < 0 or any(q <= 0 for q in account.holdings.values()):
        raise RuntimeError("nonnegative state invariant failed")
    return decision
