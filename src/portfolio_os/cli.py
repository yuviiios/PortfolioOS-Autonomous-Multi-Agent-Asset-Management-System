from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

from .domain import policy_from_dict
from datetime import date
from .ingest import generate_market, load_assets, load_market, load_policies
from .simulation import simulate
from .personas import demo_policies


def default_policies(count: int) -> list:
    policies = []
    for i in range(count):
        tier = i % 5 + 1
        policies.append(policy_from_dict({
            "account_id": f"client-{i + 1:03d}",
            "initial_cash_cents": 1_000_000 + i * 10_000,
            "allowed_classes": ["bond", "equity", "gold"],
            "prohibited_tickers": ["EQ_B"] if i % 11 == 0 else [],
            "max_ticker_weight": 0.30,
            "max_class_weight": 0.65,
            "max_risky_weight": 0.15 + tier * 0.10,
            "max_risk_score": tier,
            "max_drawdown": 0.10 + tier * 0.04,
            "rebalance_days": 21,
            "drift_trigger": 0.05,
        }))
    return policies


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline, deterministic portfolio simulation")
    parser.add_argument("--assets", type=Path, default=Path("data/sample/universe.json"))
    parser.add_argument("--market", type=Path)
    parser.add_argument("--ips", type=Path)
    parser.add_argument("--policy-updates", type=Path,
                        help="JSON list of policy objects with effective_date and increasing version")
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    parser.add_argument("--accounts", type=int, default=50)
    parser.add_argument("--days", type=int, default=504)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--scenario", choices=["base", "stress"], default="base")
    parser.add_argument("--strict-compliance", action="store_true",
                        help="exit nonzero on any end-of-day policy exception")
    parser.add_argument("--fail-on-passive-exceptions", action="store_true")
    args = parser.parse_args(argv)
    if args.accounts < 1:
        parser.error("--accounts must be positive")
    started = time.perf_counter()
    assets = load_assets(args.assets)
    policies = load_policies(args.ips) if args.ips else demo_policies(args.accounts, args.seed)
    updates = {}
    if args.policy_updates:
        for row in json.loads(args.policy_updates.read_text(encoding="utf-8")):
            effective = date.fromisoformat(row["effective_date"])
            updates.setdefault(effective, []).append(policy_from_dict(row))
    market_path = args.market or args.output / "generated_market.csv"
    if args.market is None:
        generate_market(market_path, assets, args.days, args.seed, args.scenario)
    market = load_market(market_path, assets)
    timings = []
    report = simulate(assets, policies, market, args.output, args.seed, updates,
                      advanced=True, tick_timings=timings)
    ordered = sorted(timings)
    report["tick_latency_ms"] = {f"p{p}": round(1000 * ordered[(len(ordered) - 1) * p // 100], 3)
                                 for p in (50, 95, 99)}
    report["input_sha256"] = {"assets": hashlib.sha256(args.assets.read_bytes()).hexdigest(),
                              "market": hashlib.sha256(market_path.read_bytes()).hexdigest(),
                              "ips": hashlib.sha256(args.ips.read_bytes()).hexdigest() if args.ips else None,
                              "policy_updates": hashlib.sha256(args.policy_updates.read_bytes()).hexdigest()
                              if args.policy_updates else None}
    report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
    (args.output / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({key: report[key] for key in
                      ("accounts", "days", "account_days", "allowed_orders", "denied_orders",
                       "invariant_failures", "policy_exception_account_days",
                       "passive_exception_account_days", "funding_deficit_account_days",
                       "elapsed_seconds", "tick_latency_ms", "audit_sha256")}, sort_keys=True))
    if args.strict_compliance and report["policy_exception_account_days"]:
        return 2
    if args.fail_on_passive_exceptions and report["passive_exception_account_days"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
