from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from random import Random

from .domain import Asset, Policy, Tick, policy_from_dict


def load_assets(path: Path) -> dict[str, Asset]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    assets = {}
    for row in rows:
        ticker = str(row["ticker"])
        if not ticker or ticker in assets:
            raise ValueError("blank or duplicate ticker")
        risk = int(row["risk"])
        if not 1 <= risk <= 5:
            raise ValueError("asset risk must be 1..5")
        item = Asset(ticker, str(row["asset_class"]), risk, str(row.get("issuer", ticker)),
                     int(row.get("rating", 0)), float(row.get("yield_rate", 0)),
                     int(row.get("esg", 100)), str(row.get("sector", "")), row.get("illiquid", False))
        if (not item.asset_class or not 0 <= item.rating <= 5 or not 0 <= item.yield_rate <= 1
                or not 0 <= item.esg <= 100 or type(item.illiquid) is not bool):
            raise ValueError(f"invalid asset metadata: {ticker}")
        assets[ticker] = item
    if not assets:
        raise ValueError("no assets")
    return assets


def load_policies(path: Path) -> list[Policy]:
    policies = [policy_from_dict(row) for row in json.loads(path.read_text(encoding="utf-8"))]
    ids = [p.account_id for p in policies]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("empty or duplicate account IDs")
    return sorted(policies, key=lambda p: p.account_id)


def load_market(path: Path, assets: dict[str, Asset]) -> list[tuple[date, dict[str, Tick]]]:
    by_day: dict[date, dict[str, Tick]] = {}
    previous_day = None
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            day = date.fromisoformat(row["date"])
            ticker = row["ticker"]
            price = int(row["price_cents"])
            volume = int(row["volume"])
            if ticker not in assets or price <= 0 or volume < 0:
                raise ValueError(f"invalid market tick: {row}")
            if previous_day is not None and day < previous_day:
                raise ValueError("market dates must be ordered")
            previous_day = day
            ticks = by_day.setdefault(day, {})
            if ticker in ticks:
                raise ValueError(f"duplicate market tick: {day} {ticker}")
            rating = int(row["rating"]) if row.get("rating") else None
            if rating is not None and not 0 <= rating <= 5:
                raise ValueError("invalid tick credit rating")
            ticks[ticker] = Tick(day, ticker, price, volume, rating)
    if not by_day:
        raise ValueError("empty market")
    for day, ticks in by_day.items():
        if ticks.keys() != assets.keys():
            raise ValueError(f"missing asset tick on {day}")
    return sorted(by_day.items())


def generate_market(path: Path, assets: dict[str, Asset], days: int, seed: int,
                    scenario: str = "legacy") -> None:
    if days < 2:
        raise ValueError("days must be at least 2")
    rng = Random(seed)
    prices = {ticker: 10_000 + i * 500 for i, ticker in enumerate(sorted(assets))}
    current = date(2024, 1, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        enhanced = scenario != "legacy"
        writer.writerow(("date", "ticker", "price_cents", "volume", "rating") if enhanced
                        else ("date", "ticker", "price_cents", "volume"))
        downgrade = next((t for t in sorted(assets) if assets[t].rating == 2), "")
        for index in range(days):
            while current.weekday() >= 5:
                current += timedelta(days=1)
            regime = min(3, index * 4 // days)
            common = rng.gauss(0, (0.002, 0.004, 0.006, 0.003)[regime] if enhanced else 0.004)
            for ticker in sorted(assets):
                asset = assets[ticker]
                shock = common * asset.risk / 3 + rng.gauss(0, 0.002 * asset.risk)
                if enhanced:
                    shock += (0.00025, -0.00015, -0.00025, 0.00030)[regime] * asset.risk
                    if scenario == "stress" and days // 2 <= index < days // 2 + 3:
                        shock += -0.0914 if asset.asset_class == "equity" else -0.012
                prices[ticker] = max(1, round(prices[ticker] * (1 + shock)))
                volume = 20_000 if scenario == "stress" and regime == 2 else 100_000
                row = (current.isoformat(), ticker, prices[ticker], volume)
                if enhanced:
                    rating = 1 if scenario == "stress" and ticker == downgrade and index >= days // 2 else asset.rating
                    row += (rating,)
                writer.writerow(row)
            current += timedelta(days=1)
