# Problem 5 — Autonomous Portfolio Management System

**Candidate Name:** Yuvraj Tiwari  
**Institution & Roll Identifier:** VIT Vellore | 23BCT0144  
**Program:** Final-year Computer Science, specializing in Internet of Things  
**GitHub Repository Link:** https://github.com/yuviiios/PortfolioOS-Autonomous-Multi-Agent-Asset-Management-System  
**Target Commit Hash:** [Insert final tested SHA at freeze]

## 1. Problem Definition

Manage 50 isolated client portfolios across 504 simulated trading days, preventing unsuitable trades and recording any policy exceptions caused by market moves or untradable holdings.

## 2. Solution Approach with Use Case

A user supplies market CSV, asset metadata, and account IPS JSON, or runs the seeded default demo. The loader rejects malformed input. A deterministic allocation role proposes conservative inverse-risk target weights. A pure policy gate vetoes buys violating asset permission, risk tier, cash, liquidity, concentration, or drawdown limits. An execution role applies allowed fills with explicit fees/slippage to an account-owned ledger. Daily volume is shared across accounts and consumed in stable order. The engine writes summary JSON and an append-only decision audit. A changed IPS takes effect on its dated version; unsuitable positions are sold when tradable, otherwise reported as unresolved exceptions. This favors defensible compliance over forced trading.

## 3. User Interface Design

The command-line interface accepts `--assets`, `--market`, `--ips`, `--policy-updates`, `--seed`, and `--output`. `make run` is the Docker entry point; JSON output is machine-readable. No browser UI is needed for automated evaluation.

## 4. System Architecture & Technical Approach

The single-process, date-ordered event loop uses read-only shared market ticks and isolated account state. Cash/price are integer cents; holdings are integer units. For a proposed order, the gate constructs the post-trade state, checks IPS caps using post-fee NAV, then the executor mutates the ledger once. Per-account filled IDs make replay idempotent. Static inverse-risk targets are an intentionally simple baseline; no LLM or remote API participates in trading. Deterministic data generation and sorted iteration make the audit reproducible.

## 5. Invariants, Concurrency & Edge Conditions

Allowed transitions preserve nonnegative cash/holdings and exact marked-NAV conservation after fees and slippage. Buys obey prohibited-asset, risk-tier, ticker/class/risky-weight, liquidity, and drawdown gates. Duplicate orders cannot fill twice, and account state is never shared. Tests cover a 35% equity crash, zero-volume tick, invalid/duplicate prices, conflicting IPS, and an IPS downgrade. An untradable newly prohibited holding is **reported**, not falsely counted as compliant.

## 6. Empirical Benchmarks & Performance Metrics

On the generated sample (six assets, seed 7, Python 3.11.9, local Windows execution), the 50 × 504 replay completed in **0.34 seconds**, with 1,191 allowed orders, zero policy-exception account-days, and zero detected transition invariant failures. Eleven automated tests pass. Per-account return, Sharpe, Sortino, maximum drawdown, 95% historical CVaR, fees, and turnover are in `summary.json`. This is a local runtime measurement; Docker build/run and out-of-sample performance remain to be measured. No investment-return superiority is claimed.

## 7. Trade-Offs & Scalability Limits

Sequential accounts simplify determinism and auditability but cost CPU at 500+ accounts. Shared daily features, incremental rolling metrics, then account-keyed workers would address that bottleneck while preserving ordered per-account transitions. JSONL is transparent but will become I/O-heavy at intraday scale; partitioned event storage is a later migration. Whole-unit execution leaves residual cash and can deny an order after fees; that is preferable to violating a cash constraint.

## 8. AI Assistance Audit Log

OpenAI Codex assisted with architecture, code, and tests. An initial generated maximum-drawdown metric incorrectly used the minimum single-day return rather than peak-to-trough NAV loss. I corrected it by tracking each account's running peak NAV and worst peak-to-trough decline, and added tests around stress scenarios. All AI-produced changes were reviewed through local test and replay runs.

