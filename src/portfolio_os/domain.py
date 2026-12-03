from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Asset:
    ticker: str
    asset_class: str
    risk: int


@dataclass(frozen=True)
class Tick:
    day: date
    ticker: str
    price_cents: int
    volume: int


@dataclass(frozen=True)
class Policy:
    account_id: str
    initial_cash_cents: int
    allowed_classes: frozenset[str]
    prohibited_tickers: frozenset[str]
    max_ticker_weight: float
    max_class_weight: float
    max_risky_weight: float
    max_risk_score: int
    max_drawdown: float
    rebalance_days: int
    drift_trigger: float
    version: int = 1


@dataclass
class Account:
    policy: Policy
    cash_cents: int
    holdings: dict[str, int] = field(default_factory=dict)
    filled_ids: set[str] = field(default_factory=set)
    peak_nav_cents: int = 0
    last_nav_cents: int = 0
    returns: list[float] = field(default_factory=list)
    turnover_cents: int = 0
    fees_cents: int = 0
    max_drawdown_seen: float = 0.0

    @classmethod
    def from_policy(cls, policy: Policy) -> "Account":
        return cls(policy, policy.initial_cash_cents, peak_nav_cents=policy.initial_cash_cents,
                   last_nav_cents=policy.initial_cash_cents)

    def nav(self, prices: dict[str, int]) -> int:
        return self.cash_cents + sum(qty * prices[ticker] for ticker, qty in self.holdings.items())


@dataclass(frozen=True)
class Order:
    order_id: str
    account_id: str
    day: date
    ticker: str
    quantity: int  # positive buy, negative sell


def policy_from_dict(raw: dict[str, Any]) -> Policy:
    required = {"account_id", "initial_cash_cents", "allowed_classes", "max_ticker_weight",
                "max_class_weight", "max_risky_weight", "max_risk_score", "max_drawdown"}
    missing = required - raw.keys()
    if missing:
        raise ValueError(f"missing policy fields: {sorted(missing)}")
    account_id = str(raw["account_id"])
    if not account_id:
        raise ValueError("empty account_id")
    cash = int(raw["initial_cash_cents"])
    if cash <= 0:
        raise ValueError("initial_cash_cents must be positive")
    allowed = frozenset(str(x) for x in raw["allowed_classes"])
    if not allowed:
        raise ValueError("allowed_classes cannot be empty")
    limits = {name: float(raw[name]) for name in
              ("max_ticker_weight", "max_class_weight", "max_risky_weight", "max_drawdown")}
    if any(not 0 < value <= 1 for value in limits.values()):
        raise ValueError("weight and drawdown limits must be in (0, 1]")
    risk = int(raw["max_risk_score"])
    if not 1 <= risk <= 5:
        raise ValueError("max_risk_score must be 1..5")
    interval = int(raw.get("rebalance_days", 21))
    drift = float(raw.get("drift_trigger", 0.05))
    version = int(raw.get("version", 1))
    if interval < 1 or not 0 < drift <= 1 or version < 1:
        raise ValueError("invalid rebalance_days, drift_trigger, or version")
    return Policy(account_id, cash, allowed,
                  frozenset(str(x) for x in raw.get("prohibited_tickers", [])),
                  limits["max_ticker_weight"], limits["max_class_weight"],
                  limits["max_risky_weight"], risk, limits["max_drawdown"],
                  interval, drift, version)

