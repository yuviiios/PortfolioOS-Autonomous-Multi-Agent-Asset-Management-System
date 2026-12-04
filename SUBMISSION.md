# Problem 5 — Autonomous Portfolio Management System

**Candidate Name:** Yuvraj Tiwari  
**Institution & Roll Identifier:** VIT Vellore | 23BCT0144  
**Program:** Final-year Computer Science, specializing in Internet of Things  
**GitHub Repository Link:** https://github.com/yuviiios/PortfolioOS-Autonomous-Multi-Agent-Asset-Management-System  
**Target Commit Hash:** `ce4124d8104d68228db832d6c866d34f63734faa` (verified implementation). The coordinator submission identifies the final snapshot containing this report.

## 1. Problem Definition

Manage 50 portfolios over 504 sessions. Prevent unsuitable trades, resolve passive breaches when permitted by liquidity and mandate constraints, and fail strict verification if any end-of-session exception remains.

## 2. Solution Approach with Use Case

The default simulation generates 25 assets and 50 distinct accounts split across retiree, income, balanced, growth, and ESG mandates. Alternatively, supply market CSVs, asset metadata, and versioned investment policies. Accounts fund from the first executable quote, sized by the mandate's participation rate. Later orders use lagged ADV. Each session settles prior sales, evaluates exposure, and proposes rebalancing on schedule, drift, or violation. Orders pass a separate gate.

## 3. User Interface Design

Run `make run` for base or `make benchmark` for base and stress. Both use strict compliance, which returns exit code 2 on any unresolved end-of-session policy exception and still writes the reports.

## 4. System Architecture & Technical Approach

The market agent estimates annualized covariance from lagged log returns with diagonal shrinkage. Expected returns combine supplied carry, momentum, and short-term reversal. Clarabel solves a long-only mean-variance problem with turnover costs, linear exposure and cash limits, and a volatility cone. For rating-sensitive mandates, discretionary plans reserve enough turnover to exit one eligible bond issuer at a 10% stressed NAV haircut. Repairs prioritize restricted holdings. If rounded fills leave an allocation floor unmet, a separate whole-unit purchase must fit remaining liquidity, cash, turnover, and policy limits. The execution agent writes balanced integer-cent postings to a hash-chained journal.

## 5. Invariants, Concurrency & Edge Conditions

Settled cash cannot go negative or reuse pending proceeds. Filled order IDs are unique per account. Postings balance exactly, including fees and slippage. The gate checks effects on issuer, class, rating, ESG, yield, cash, and volatility bounds. It debits shared liquidity in stable account order. Stress combines a three-day equity selloff, reduced liquidity, and a BBB downgrade. A zero-volume regression verifies that an impossible liquidation stays visible as a passive exception.

## 6. Empirical Benchmarks & Performance Metrics

On Docker Desktop Linux/amd64 with pinned Python 3.11, a no-cache build plus base replay took 25.1 seconds. With container networking disabled and seed 42, base and stress each covered 25,200 account-days in 4.14 and 4.32 seconds. Base tick latency was 4.29/9.46/114.85 ms at p50/p95/p99. The gate vetoed 193 base and 626 stress orders. Both reported zero end-of-session policy exceptions and transition invariant failures. Native Python replays of both scenarios at seeds 7 and 73 also passed strict compliance. The summary reports return, Sharpe, Sortino, drawdown, CVaR, and a daily rebalanced 60/40 reference.

## 7. Trade-Offs & Scalability Limits

The most expensive sessions rebalance multiple accounts simultaneously. At 500 accounts, cache constraint matrices by mandate and parallelize proposals against a shared market snapshot. Commit fills in a stable order against the shared liquidity budget, or partition liquidity deterministically before execution. Whole-share orders, unsettled sales, and fees mean a continuous solver target may take multiple sessions to reach.

## 8. AI Assistance Audit Log

OpenAI Codex aided implementation and testing. The initial code waited for lagged volume before opening account positions, creating 35 first-day mandate deficits. The fix uses executable opening volume under the existing participation limit. A separate replay exposed a fractional repair rounded down to zero units. A regression now verifies that the whole-unit follow-up fixes the deficit through the normal trade gate.

