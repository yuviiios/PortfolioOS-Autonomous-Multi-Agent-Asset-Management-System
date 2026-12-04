"""Deterministic demo mandates. Custom IPS inputs use the same policy parser."""
from random import Random

from .domain import policy_from_dict


def demo_policies(count, seed):
    profiles = [
        (10, "retiree", 0.05, 0.15, 0, {"min_aaa_weight": 0.70, "min_cash_weight": 0.05,
                                            "min_rating": 5, "risk_aversion": 16}),
        (10, "income", 0.08, 0.35, 0.10, {"min_ig_weight": 0.50, "min_yield": 0.035,
                                            "min_rating": 2, "risk_aversion": 9}),
        (15, "balanced", 0.12, 0.60, 0.15, {"min_ig_weight": 0.25, "min_rating": 2,
                                              "drift_trigger": 0.03}),
        (10, "growth", 0.18, 0.85, 0.20, {"min_cash_weight": 0.05, "max_ticker_weight": 0.08,
                                            "risk_aversion": 1.5}),
        (5, "esg", 0.11, 0.60, 0.15, {"min_esg": 75,
                                        "excluded_sectors": ["fossil", "sin"],
                                        "excluded_issuers": ["RestrictedEnergy"]}),
    ]
    universe = [(name, vol, equity, illiquid, extra) for n, name, vol, equity, illiquid, extra in profiles
                for _ in range(n)]
    rng = Random(seed)
    return [policy_from_dict({
        "account_id": f"client-{index + 1:03d}",
        "initial_cash_cents": rng.randrange(1_800_000, 3_200_000),
        "allowed_classes": ["bond", "equity", "gold", "bill"],
        "max_ticker_weight": 0.21, "max_class_weight": 0.92, "max_issuer_weight": 0.30,
        "max_risky_weight": min(1, equity + 0.2), "max_risk_score": 5,
        "max_drawdown": 0.20, "rebalance_days": 42, "drift_trigger": 0.06,
        "max_turnover": 1.5, "adv_fraction": 0.05, "persona": name,
        "max_volatility": vol, "max_equity_weight": equity, "max_illiquid_weight": illiquid,
        **extra,
    }) for index in range(count) for name, vol, equity, illiquid, extra in [universe[index % 50]]]
