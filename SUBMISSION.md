# Problem 5 — Autonomous Portfolio Management System

**Candidate Name:** Yuvraj Tiwari  
**Institution & Roll Identifier:** VIT Vellore | 23BCT0144  
**Program:** Final-year Computer Science, specializing in Internet of Things  
**GitHub Repository Link:** https://github.com/yuviiios/PortfolioOS-Autonomous-Multi-Agent-Asset-Management-System  
**Target Commit Hash:** [Insert tested SHA at freeze]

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

With seed 42 on Windows Python 3.11, base and stress each covered 25,200 account-days in 3.87 and 4.81 seconds respectively. Base tick latency was 4.70/9.80/94.89 ms at p50/p95/p99. Both runs completed without detected trade or ledger invariant failures. The base run had zero post-funding passive exception days and stress had one. Both reported 35 initial funding deficits while prior-day ADV was unavailable. Returns, Sharpe, Sortino, drawdown, CVaR, and a daily 60/40 equity/bond reference are recorded in the summary.

## 7. Trade-Offs & Scalability Limits

The most expensive sessions rebalance multiple accounts simultaneously. At 500 accounts, cache constraint matrices by mandate and parallelize proposals against a shared market snapshot. Commit fills in a stable order against the shared liquidity budget, or partition liquidity deterministically before execution. Whole-share orders, unsettled sales, and fees mean a continuous solver target may take multiple sessions to reach.

## 8. AI Assistance Audit Log

OpenAI Codex aided implementation and testing. The generated replay initially skipped the first tradable session for accounts whose zero weights matched the empty target. A prefix replay test exposed the empty journal. The fix explicitly schedules the first session with lagged volume, and the test verifies that later inputs cannot alter earlier audit records.

