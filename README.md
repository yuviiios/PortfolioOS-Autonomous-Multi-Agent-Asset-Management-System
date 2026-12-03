# PortfolioOS

Deterministic, offline prototype for **Yubi Engineering Campus Challenge — Problem 5**. The [design blueprint](DESIGN.md) explains the architecture and milestone plan.

## Run

Requirements: Docker and Make. From the repository root:

```sh
make run
```

This builds the image and replays 50 accounts over 504 simulated trading days. It writes `artifacts/generated_market.csv`, `artifacts/audit.jsonl`, `artifacts/summary.json`, and `artifacts/compliance.json`. The summary includes SHA-256 input hashes and the audit hash for replay verification. The Docker base image is pinned by digest; the runtime uses only Python's standard library. The first Docker build may spend time pulling the image; the three-minute clean-room build requirement still needs verification on a Docker host.

For a local Python 3.11 run without Docker:

```sh
PYTHONPATH=src python -m portfolio_os.cli --output artifacts
PYTHONPATH=src python -m unittest discover -s tests -v
```

Custom data: `--assets assets.json --market market.csv --ips policies.json --output artifacts`. The market CSV columns are `date,ticker,price_cents,volume`, with one row per asset per trading date. Assets JSON is a list of `{ticker, asset_class, risk}` where risk is 1–5. IPS JSON is a list of policy objects; see `src/portfolio_os/domain.py` for required fields. `--policy-updates updates.json` accepts policy objects with `effective_date` and an increasing `version`. Repeated market data and seed yield the same audit hash. A nonzero exit means an unresolved policy exception or invalid input.

## Architecture

The market generator/CSV loader validates data. A deterministic allocation role proposes trades. The policy gate checks asset permission, risk tier, cash, liquidity, concentration, and drawdown before the execution role can mutate an account ledger. Daily volume is a shared budget across accounts, consumed in stable account-ID order. Each account has isolated cash, holdings, filled order IDs, policy version, and metrics. The audit records every allowed/denied order and unresolved policy exception. No LLM call, remote API, or training is in the simulation loop.

The default allocation is a conservative inverse-risk weighting, capped below IPS limits. It is a baseline for system correctness, **not an optimized investment strategy or a claim of positive returns**. Current-day prices are observed before a static target order; no return signal accesses future prices. Orders fill at that day's observed price with deterministic fee and slippage. An untradable position after an IPS downgrade is flagged as a policy exception rather than falsely reported compliant.

## Verification to date

Local Python 3.11 run on the generated dataset: 50 accounts × 504 days = 25,200 account-days; 1,191 allowed orders; zero denied orders; zero policy-exception account-days; 0.34 seconds elapsed. Eleven unit/integration/stress tests pass, covering conservation, idempotency, gates, replay, isolation, downgrade/liquidity behavior, a flash crash, input validation, arbitrary order quantities, and shared-volume accounting. **Docker was unavailable in the development environment, so the clean-room container run is not yet verified.** These figures describe the generated sample only, not unseen data or investment performance.

## Submission status

Implementation is underway. `SUBMISSION.md` is a draft under the 800-word limit; candidate details, the final tested SHA, and Docker verification remain. Confirm the exact Sunday calendar date with the campus coordinator. Freeze and submit the tested commit SHA before the stated Sunday 17:00 IST cutoff.

