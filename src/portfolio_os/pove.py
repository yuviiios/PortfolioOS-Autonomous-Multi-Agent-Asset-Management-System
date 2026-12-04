"""Market signals, shared mandate rules and conic portfolio construction."""
from dataclasses import dataclass

import clarabel
import numpy as np
from scipy import sparse


@dataclass
class MarketView:
    tickers: tuple
    expected: np.ndarray
    covariance: np.ndarray
    factor: np.ndarray
    adv: dict
    regime: str


def market_view(assets, history, volumes):
    tickers = tuple(sorted(assets))
    n = len(tickers)
    prior = np.array([0.012 * assets[t].risk for t in tickers])
    covariance = np.diag([(0.04 * assets[t].risk) ** 2 for t in tickers])
    expected = np.array([assets[t].yield_rate for t in tickers]) + prior
    regime = "warmup"
    if len(history) >= 6:
        returns = np.diff(np.log(np.asarray(history[-61:])), axis=0)
        realized = np.cov(returns, rowvar=False, ddof=1)
        covariance = 0.75 * np.atleast_2d(realized) * 252 + 0.25 * covariance
        trend = np.clip(returns.mean(axis=0) * 252, -0.15, 0.15)
        reversal = np.clip(-returns[-3:].mean(axis=0) * 12, -0.04, 0.04)
        expected += 0.45 * trend + reversal
        if np.sqrt(np.diag(covariance)).mean() > 0.16:
            regime = "high_volatility"
        elif trend.mean() > 0.015:
            regime = "rising"
        elif trend.mean() < -0.015:
            regime = "falling"
        else:
            regime = "stable"
    adv = dict(zip(tickers, np.mean(volumes[-20:], axis=0))) if volumes else {}
    return MarketView(tickers, expected, covariance, np.linalg.cholesky(covariance), adv, regime)


def eligible(asset, policy):
    return (asset.asset_class in policy.allowed_classes and asset.ticker not in policy.prohibited_tickers
            and asset.risk <= policy.max_risk_score and asset.esg >= policy.min_esg
            and asset.sector not in policy.excluded_sectors
            and (asset.issuer or asset.ticker) not in policy.excluded_issuers
            and (asset.asset_class != "bond" or asset.rating >= policy.min_rating))


def mandate_rows(assets, policy):
    """Rows express minimum or maximum weight as coefficients times weights <= limit."""
    groups = {}
    for ticker, asset in assets.items():
        issuer = asset.issuer or ticker
        for label, cap in ((f"ticker:{ticker}", policy.max_ticker_weight),
                           (f"class:{asset.asset_class}", policy.max_class_weight),
                           (f"issuer:{issuer}", policy.max_issuer_weight)):
            weights, _ = groups.setdefault(label, ({}, cap))
            weights[ticker] = 1
        if not eligible(asset, policy):
            groups[f"restricted:{ticker}"] = ({ticker: 1}, 0)
    for label, predicate, limit in (
        ("risky_cap", lambda a: a.risk >= 3, policy.max_risky_weight),
        ("equity_cap", lambda a: a.asset_class == "equity", policy.max_equity_weight),
        ("illiquid_cap", lambda a: a.illiquid, policy.max_illiquid_weight),
    ):
        groups[label] = ({t: 1 for t, a in assets.items() if predicate(a)}, limit)
    for label, threshold, floor in (("aaa_floor", 5, policy.min_aaa_weight),
                                    ("ig_floor", 2, policy.min_ig_weight)):
        if floor:
            groups[label] = ({t: -1 for t, a in assets.items()
                              if a.asset_class == "bond" and a.rating >= threshold}, -floor)
    if policy.min_yield:
        groups["yield_floor"] = ({t: -a.yield_rate for t, a in assets.items()}, -policy.min_yield)
    return groups


def violations(holdings, cash, nav, prices, policy, rows, view=None):
    weights = {t: q * prices[t] / nav for t, q in holdings.items()}
    excess = {label: sum(weights.get(t, 0) * coefficient for t, coefficient in row.items()) - limit
              for label, (row, limit) in rows.items()}
    excess["cash_floor"] = policy.min_cash_weight - cash / nav
    if view is not None and holdings and policy.max_volatility < 1:
        w = np.array([weights.get(t, 0) for t in view.tickers])
        excess["volatility_cap"] = float(np.linalg.norm(view.factor.T @ w)) - policy.max_volatility
    return {label: value for label, value in excess.items() if value > 1e-10}


def rating_exit_groups(assets, policy):
    """Eligible issuers whose bonds could become restricted after a downgrade."""
    groups = {}
    if policy.min_rating:
        for ticker, asset in assets.items():
            if asset.asset_class == "bond" and eligible(asset, policy):
                groups.setdefault(asset.issuer or ticker, []).append(ticker)
    return groups.values()


def optimize(account, prices, limits, rows, view, repair=False, exit_groups=()):
    """Solve mean-variance with an auxiliary absolute-turnover vector."""
    tickers = view.tickers
    n = len(tickers)
    policy = account.policy
    nav = account.nav(prices)
    w0 = np.array([account.holdings.get(t, 0) * prices[t] / nav for t in tickers])
    trade = np.array([limits[t] * prices[t] / nav for t in tickers])
    eye = np.eye(n)
    zero = np.zeros((n, n))
    ones = np.ones((1, n))
    rhs = [*np.minimum(w0 + trade, 1), *-np.maximum(w0 - trade, 0), *w0, *-w0,
           max(0, 1 - policy.min_cash_weight - account.receivable_cents / nav - 0.003),
           account.cash_cents / nav - policy.min_cash_weight + w0.sum()]
    blocks = [np.hstack((eye, zero)), np.hstack((-eye, zero)),
              np.hstack((eye, -eye)), np.hstack((-eye, -eye)),
              np.hstack((ones, np.zeros((1, n)))),
              np.hstack((0.5 * ones, 0.502 * ones))]
    rhs[-1] -= 0.5 * w0.sum()
    for label, (row, limit) in rows.items():
        if row and (limit < 1 or label.startswith("restricted:")):
            blocks.append(np.array([[row.get(t, 0) for t in tickers] + [0] * n]))
            margin = (0.007 if label in {"aaa_floor", "ig_floor"} else
                      0.001 if label == "yield_floor" else min(0.008, limit / 10) if 0 < limit < 1 else 0)
            rhs.append(limit - margin)
        elif not row and limit < 0:
            return None, "infeasible_floor"
    if policy.max_turnover is not None:
        blocks.append(np.hstack((np.zeros((1, n)), ones)))
        budget = policy.max_turnover * (1 if repair else 0.8)
        spent = sum(account.turnover_history.values()) / nav
        rhs.append(max(0, budget - spent))
        if not repair:
            # Reserve capacity to exit any one downgrade-sensitive issuer.
            # Budget against a lower NAV because the cap shrinks in a drawdown.
            stressed_budget = policy.max_turnover * 0.90 - spent
            for group in exit_groups:
                if stressed_budget <= 0:
                    return None, "turnover_reserve"
                blocks.append(np.array([[int(t in group) for t in tickers] + [1] * n]))
                rhs.append(stressed_budget)
    cones = [clarabel.NonnegativeConeT(len(rhs))]
    if policy.max_volatility < 1:
        blocks += [np.zeros((1, 2 * n)), np.hstack((-view.factor.T, zero))]
        rhs.extend([max(0, policy.max_volatility - 0.002), *np.zeros(n)])
        cones.append(clarabel.SecondOrderConeT(n + 1))
    aversion = policy.risk_aversion * (1.5 if view.regime in {"falling", "high_volatility"} else 1)
    p = sparse.block_diag((sparse.triu(aversion * view.covariance), sparse.csc_matrix((n, n))), format="csc")
    objective = np.concatenate((-view.expected, np.full(n, 0.002)))
    settings = clarabel.DefaultSettings()
    settings.verbose = False
    settings.max_threads = 1
    solution = clarabel.DefaultSolver(p, objective, sparse.csc_matrix(np.vstack(blocks)),
                                      np.asarray(rhs), cones, settings).solve()
    if str(solution.status) not in {"Solved", "AlmostSolved"}:
        return None, str(solution.status)
    return dict(zip(tickers, np.maximum(solution.x[:n], 0))), str(solution.status)
