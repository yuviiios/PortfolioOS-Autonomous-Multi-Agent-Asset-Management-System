# PortfolioOS — Design Blueprint (Problem 5)

**Status:** architecture plan; no implementation or benchmark claims.  
**Goal:** 50 isolated client accounts × 504 simulated trading days, with zero unsuitable trades or compliance breaches. A two-year replay must finish within the assignment's three-minute one-command limit; **30–60 seconds is a design target to measure, not a measured result**.

## 1. Open-source patterns to adapt

| Source | Pattern to borrow | Keep out of the hot path |
| --- | --- | --- |
| [TradingAgents](https://github.com/TauricResearch/TradingAgents), [FinRL](https://github.com/AI4Finance-Foundation/FinRL), [FinRobot](https://github.com/AI4Finance-Foundation/FinRobot) | Distinct roles and explicit handoffs: research proposes; risk independently vetoes; execution records. | LLM calls, stochastic dialogue, training, and remote APIs during each account-day. |
| [LEAN](https://github.com/QuantConnect/Lean), [NautilusTrader](https://github.com/nautechsystems/nautilus_trader), [Backtrader](https://github.com/mementum/backtrader) | Timestamped event loop, orders/fills separated from portfolio accounting, and replayable market input. | Building a general brokerage or tick engine. |
| [PyPortfolioOpt](https://github.com/PyPortfolio/PyPortfolioOpt), [Riskfolio-Lib](https://github.com/dcajasn/Riskfolio-Lib) | Explicit weight constraints, covariance estimates, and risk reporting. | Solver-heavy optimization on every account-day. Use bounded, deterministic allocation rules first. |
| [OPA](https://www.openpolicyagent.org/docs) | Policy as a pure decision over proposed order + IPS + current state; explicit allow/deny reasons and decision log. | A separate policy service or network dependency. Implement the same pattern in-process. |

A multi-agent system here means independently testable **decision roles** with a strict state transition contract. It does not require separate processes or an LLM swarm.

## 2. Stack and trade-offs

- Python 3.11, NumPy and pandas for preloaded market arrays, Pydantic or dataclasses for validated boundary objects, and a pinned lockfile. Use only packages that materially help; avoid a solver dependency until a benchmark shows a need.
- Single process, deterministic daily event loop. Precompute asset returns and covariance estimates once per day; evaluate 50 account states in a stable account-ID order. This is easier to replay and audit than parallel mutation. Account-level parallelism can be added later.
- Integer cents for cash, fees, and settlement; integer units or fixed-precision quantities for holdings. Define rounding explicitly. Float calculations may propose target weights, but the compliance and ledger transition re-checks rounded orders.
- CSV market data and JSON IPS files; seeded synthetic data generator for the default demo. Input validation rejects duplicate dates/tickers, missing or nonpositive prices, non-monotonic dates, and malformed policies. Stale/zero-liquidity assets are non-tradable; prior holdings can still be valued by a stated stale-price policy and flagged.
- Append-only JSONL audit events with deterministic sequence IDs and state hashes; summary JSON plus optional static HTML report. No database, server, UI framework, API key, or network requirement for evaluation.
- pytest plus Hypothesis for invariants. Dockerfile uses a pinned base image digest and lockfile. Docker is the evaluation path; a Makefile can be a convenience wrapper.
- Optional LLM commentary reads completed, redacted reports **after** simulation. It cannot produce orders, alter policy decisions, or affect deterministic replay.

## 3. Agent topology and data flow

```text
market CSV / seeded generator ──> validation ──> dated market snapshot
IPS JSON (50+ accounts) ────────> validation ──> immutable policy versions
                                              |
                                              v
                                     Market Regime Agent
                                              |
                         per-account isolated state + current IPS
                                              |
                                              v
                                 Allocation Agent proposes orders
                                              |
                                              v
                       Suitability + Compliance Gate (pure veto)
                                  | allow             | deny
                                  v                   v
                         Execution/Ledger Agent     audit reason
                                  |
                                  v
                        next account state + audit
                                  |
                                  v
                         metrics / proof report
```

Daily sequence: publish only the current day's market snapshot; update each account's marked NAV and drawdown; trigger a rebalance only on policy-scheduled dates, material drift, or a policy change; propose orders; apply a pre-trade policy gate; simulate constrained fills with fees/slippage; apply an atomic ledger transition; apply post-trade invariant checks; append an audit event. A deny creates **no trade**. Each account owns its own cash, holdings, policy version, order IDs, and ledger. Shared market arrays are read-only. Sort accounts and assets, and seed all randomness by explicit global seed plus stable scenario ID.

No strategy may access future rows. Indicators at date `t` use data through `t-1`; orders formed at `t` fill using the declared `t` execution price/volume model. Alternative timing must be an explicit mode with tests.

## 4. Mathematics and invariants

Let `q[a,i,t]` be units, `p[i,t]` the tradable price, `c[a,t]` cash, and `NAV[a,t] = c[a,t] + Σ_i q[a,i,t] p[i,t]`. Return `r[t] = NAV[t]/NAV[t-1]-1`, adjusted for any external flows. Target weights `w*` are derived from lagged, shrinkage-estimated returns/covariance and clipped to the IPS's asset-class, ticker, and risk-tier bounds. A simple deterministic risk-budget allocation is the first implementation; mean-variance/HRP is optional only after a reliable baseline. Rebalance when `max_i |w_i-w*_i| > δ`, subject to minimum trade size, turnover cap, and costs. If constraints conflict, remain in cash and emit a policy-conflict event rather than forcing a trade.

Use rolling volatility and portfolio beta/risk tier for suitability. Report annualized Sharpe `sqrt(252)·mean(excess daily return)/std(daily return)`; Sortino using downside deviation; max drawdown `min_t(NAV_t/peak_t-1)`; Calmar `annualized return/|max drawdown|`; historical 95% CVaR as mean loss beyond the empirical 95th percentile; tracking error as annualized standard deviation of portfolio minus benchmark returns; and turnover as traded notional divided by average NAV. Undefined metrics (for example zero volatility) are null with a reason, never infinity.

**Hard properties, checked after each allowed transition:**
1. Cash and all holdings remain nonnegative; no leverage or short positions unless a future policy explicitly permits them.
2. Ledger conservation: pre-trade marked NAV equals post-trade marked NAV plus explicit fees/slippage, within one cent of the documented rounding model.
3. No prohibited ticker or asset class can be bought or held after a restrictive IPS change; if immediate liquidation is impossible, freeze new trades and flag an exception rather than falsely claiming compliance.
4. Post-trade single-name and asset-class weights satisfy the current policy caps, including rounding.
5. Risk-tier ceiling and maximum exposure to risky assets are enforced before execution.
6. Drawdown circuit breaker blocks new risk-increasing buys when its threshold is breached.
7. Every filled order has a unique account-scoped ID; reprocessing the same ID has no second effect.
8. No account may read or mutate another account's state; totals equal the sum of independent ledgers.
9. No order can use a signal computed from future market rows.
10. Every trade has an allow decision, policy version, input snapshot ID, and matching ledger entry; denied orders have no fill.

Liquidity, fees, and rounding are part of pre-trade validation. A downgrade or changed prohibition is handled with an explicit transition policy: sell when tradable, otherwise quarantine the position and report unresolved exceptions. **Zero unsuitable trades** is achievable as a gate property; **zero out-of-policy holdings under a sudden untradable downgrade** cannot honestly be guaranteed, so that case must be disclosed and measured.

Stress suite: 35% single-day crash, correlated drawdown, volatility spike, zero volume, stale/missing price, conflicting IPS bounds, policy downgrade mid-run, duplicate order replay, fee-induced cash shortfall, and reordered account processing. Property tests generate arbitrary valid policies and portfolios, then assert all ten properties.

## 5. Planned repository layout and one-command contract

```text
README.md
DESIGN.md
SUBMISSION.md
Dockerfile
Makefile
pyproject.toml
uv.lock
data/sample/market.csv
data/sample/ips.json
src/portfolio_os/
  cli.py
  domain.py
  ingest.py
  market.py
  allocation.py
  policy.py
  execution.py
  ledger.py
  simulation.py
  metrics.py
  audit.py
tests/
  test_policy.py
  test_ledger.py
  test_replay.py
  test_stress.py
  test_properties.py
```

`make run` builds and runs the pinned Docker image on sample data, then writes `artifacts/summary.json`, `artifacts/audit.jsonl`, and `artifacts/compliance.json`. The command prints seed, input hashes, elapsed time, 50/504 coverage, attempted/allowed/denied trades, invariant-failure count, unresolved policy exceptions, and performance metrics. It exits nonzero on a broken invariant or missing coverage. No dashboard is required for the scoring path.

## 6. Ten-times-scale defense

At 500 accounts, repeated per-account covariance/optimization is likely the first CPU bottleneck; compute shared market features once per date and cache policy-compatible target portfolios. Audit JSONL volume and repeated full-history risk calculation become the next memory/I/O bottlenecks; update rolling statistics incrementally and stream partitioned audit files. At intraday frequency, replace the monolithic loop with account-keyed actors and an ordered event bus, and move the execution/ledger transition to a compiled core only if profiling warrants it. Use durable, partitioned storage such as ClickHouse/TimescaleDB for query workloads. Preserve deterministic per-account order and idempotent event IDs through any migration. These are proposed remedies, not present components.

## 7. Thursday–Sunday roadmap (IST)

| Milestone | Target | Deliverable / commit checkpoint | Gate |
| --- | --- | --- | --- |
| M0 | Thu evening | Blueprint, scope, and repo skeleton | Review assumptions and invariant list |
| M1 | Fri morning | Validated market/IPS schemas, seeded sample generator, CLI contract | Invalid input and replay tests |
| M2 | Fri afternoon | Isolated account state, deterministic policy veto, audit decisions | Property tests for cash, caps, exclusions, isolation |
| M3 | Sat morning | Execution/ledger with costs, idempotency, atomic transitions | Conservation and duplicate-fill tests |
| M4 | Sat afternoon | 504-day/50-account simulation and report metrics | End-to-end run and no look-ahead tests |
| M5 | Sun morning | Adversarial suite, profiling, bottleneck fix if measured | Stress suite; full run comfortably below 3 minutes |
| M6 | Sun 12:00–15:30 | Pinned Docker clean-room run, README, ≤800-word SUBMISSION.md, technical-defense rehearsal | Fresh checkout one-command run; record SHA; freeze by 15:30 |
| Submit | Before Sun 17:00 | Send coordinator name, roll number, problem title, repo URL, frozen SHA | Confirm submitted SHA matches tested commit |

**Deadline note:** The assignment states Sunday 17:00 IST but no calendar date. Confirm the exact Sunday with the campus coordinator. Do not push changes to the submitted branch after the cutoff.

## Decisions needing owner input

- Candidate full name, institution, and roll number for final submission.
- Whether the coordinator requires a particular market dataset or reviewer access.
- Exact Sunday date and designated coordinator contact.

## Sources

[TradingAgents](https://github.com/TauricResearch/TradingAgents) · [FinRL](https://github.com/AI4Finance-Foundation/FinRL) · [FinRobot](https://github.com/AI4Finance-Foundation/FinRobot) · [LEAN](https://github.com/QuantConnect/Lean) · [NautilusTrader](https://github.com/nautechsystems/nautilus_trader) · [Backtrader](https://github.com/mementum/backtrader) · [PyPortfolioOpt](https://github.com/PyPortfolio/PyPortfolioOpt) · [Riskfolio-Lib](https://github.com/dcajasn/Riskfolio-Lib) · [OPA](https://www.openpolicyagent.org/docs)
