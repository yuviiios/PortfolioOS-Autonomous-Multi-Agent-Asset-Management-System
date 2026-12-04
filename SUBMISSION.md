# Problem 5 — Autonomous Portfolio Management System

**Candidate Name:** Yuvraj Tiwari  
**Institution & Roll Identifier:** VIT Vellore | 23BCT0144  
**Program:** Final-year Computer Science, specializing in Internet of Things  
**GitHub Repository Link:** https://github.com/yuviiios/PortfolioOS-Autonomous-Multi-Agent-Asset-Management-System  
**Target Commit Hash:** `0c377c78d3b4912accc1095f59aca71775558dc4` (verified implementation). The coordinator submission identifies the final snapshot containing this report.

## 1. Problem Definition

Manage 50 portfolios over 504 sessions. Prevent trades that introduce or worsen mandate breaches, and report passive violations caused by market changes, downgrades, or policies.

## 2. Solution Approach with Use Case

The default simulation generates 25 assets and 50 distinct accounts split across retiree, income, balanced, growth, and ESG mandates. Alternatively, supply market CSVs, asset metadata, and versioned investment policies. Every session settles prior sales, evaluates exposure, and proposes a rebalance on schedule, target drift, or mandate breach. Orders pass a separate gate before execution.

## 3. User Interface Design

Run `make run` for the base replay or `make benchmark` for base and stress. JSON reports expose policy exceptions, trade decisions, and per-account performance. The CLI can return a failure when passive exceptions remain.

## 4. System Architecture & Technical Approach

The market agent estimates annualized covariance from lagged log returns with diagonal shrinkage. Its expected returns combine supplied carry, momentum, and short-term reversal. The allocation agent solves a long-only mean-variance problem using Clarabel, with a turnover penalty, linear cash and exposure limits, and a second-order volatility cone. Infeasible problems trigger a repair pass that prioritizes restricted holdings and tries bounded orders under the same gate. The execution agent writes balanced integer-cent fill and settlement postings to a hash-chained journal.

## 5. Invariants, Concurrency & Edge Conditions

Settled cash cannot go negative or reuse pending proceeds. Filled order IDs are unique per account. Journal postings balance exactly, including fees and volume-dependent slippage. The gate checks changes in issuer, asset class, concentration, rating, ESG, yield, cash, and volatility bounds on actual rounded quantities. It also checks available volume and trailing turnover. Shared daily liquidity is consumed in stable account order. Stress cases combine a three-day equity selloff, reduced liquidity, and a BBB downgrade. A resulting position that cannot immediately be sold remains visible as a passive exception.

## 6. Empirical Benchmarks & Performance Metrics

On GitHub Actions Ubuntu with the pinned Python 3.11 container, the cold build and base replay took 33.7 seconds. With seed 42 and container networking disabled, base and stress each covered 25,200 account-days in 6.12 and 6.59 seconds respectively. Base tick latency was 7.46/15.81/149.97 ms at p50/p95/p99. The gate vetoed 122 base orders and 661 stress orders. Neither run detected a trade or ledger invariant failure. The base run recorded zero post-funding passive exceptions. The stress run recorded one account-day with a restricted holding after a downgrade. Each run separately recorded 35 first-day funding deficits while prior-session ADV was unavailable. The summary records returns, Sharpe, Sortino, drawdown, CVaR, and a daily rebalanced 60/40 equity/bond reference.

## 7. Trade-Offs & Scalability Limits

The most expensive sessions rebalance multiple accounts simultaneously. At 500 accounts, cache constraint matrices by mandate and parallelize proposals against a shared market snapshot. Commit fills in a stable order against the shared liquidity budget, or partition liquidity deterministically before execution. Whole-share orders, unsettled sales, and fees mean a continuous solver target may take multiple sessions to reach.

## 8. AI Assistance Audit Log

OpenAI Codex aided implementation and testing. The generated replay initially skipped the first tradable session for accounts whose zero weights matched the empty target. A prefix replay test exposed the empty journal. The fix explicitly schedules the first session with lagged volume, and the test verifies that later inputs cannot alter earlier audit records.

