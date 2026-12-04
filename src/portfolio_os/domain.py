from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Asset:
    ticker: str
    asset_class: str
    risk: int
    issuer: str = ""
    rating: int = 0  # 0 unrated, 1 speculative, 2 BBB, 3 A, 4 AA, 5 AAA
    yield_rate: float = 0.0
    esg: int = 100
    sector: str = ""
    illiquid: bool = False


@dataclass(frozen=True)
class Tick:
    day: date
    ticker: str
    price_cents: int
    volume: int
    rating: int | None = None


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
    max_volatility: float = 1.0
    max_issuer_weight: float = 1.0
    max_equity_weight: float = 1.0
    max_illiquid_weight: float = 1.0
    min_aaa_weight: float = 0.0
    min_ig_weight: float = 0.0
    min_cash_weight: float = 0.0
    min_yield: float = 0.0
    min_rating: int = 0
    min_esg: int = 0
    excluded_sectors: frozenset[str] = frozenset()
    excluded_issuers: frozenset[str] = frozenset()
    max_turnover: float | None = None
    adv_fraction: float = 1.0
    risk_aversion: float = 4.0
    persona: str = "custom"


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
    receivable_cents: int = 0
    turnover_history: dict[int, int] = field(default_factory=dict)
    trading_day: int = 0

    @classmethod
    def from_policy(cls, policy: Policy) -> "Account":
        return cls(policy, policy.initial_cash_cents, peak_nav_cents=policy.initial_cash_cents,
                   last_nav_cents=policy.initial_cash_cents)

    def nav(self, prices: dict[str, int]) -> int:
        return self.cash_cents + self.receivable_cents + sum(
            qty * prices[ticker] for ticker, qty in self.holdings.items())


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
    fractions = {
        "max_volatility": 1.0, "max_issuer_weight": 1.0, "max_equity_weight": 1.0,
        "max_illiquid_weight": 1.0, "min_aaa_weight": 0.0, "min_ig_weight": 0.0,
        "min_cash_weight": 0.0, "min_yield": 0.0, "adv_fraction": 1.0,
    }
    extended = {key: float(raw.get(key, default)) for key, default in fractions.items()}
    if any(not 0 <= value <= 1 for value in extended.values()):
        raise ValueError("extended IPS fractions must be in [0, 1]")
    turnover = raw.get("max_turnover")
    aversion = float(raw.get("risk_aversion", 4))
    rating, esg = int(raw.get("min_rating", 0)), int(raw.get("min_esg", 0))
    if (not 0 <= rating <= 5 or not 0 <= esg <= 100 or not 0 < aversion <= 1_000
            or turnover is not None and not 0 <= float(turnover) <= 100):
        raise ValueError("invalid rating, ESG, turnover, or risk aversion")
    return Policy(account_id, cash, allowed,
                  frozenset(str(x) for x in raw.get("prohibited_tickers", [])),
                  limits["max_ticker_weight"], limits["max_class_weight"],
                  limits["max_risky_weight"], risk, limits["max_drawdown"],
                  interval, drift, version, **extended, min_rating=rating, min_esg=esg,
                  excluded_sectors=frozenset(raw.get("excluded_sectors", [])),
                  excluded_issuers=frozenset(raw.get("excluded_issuers", [])),
                  max_turnover=None if turnover is None else float(turnover),
                  risk_aversion=aversion, persona=str(raw.get("persona", "custom")))
