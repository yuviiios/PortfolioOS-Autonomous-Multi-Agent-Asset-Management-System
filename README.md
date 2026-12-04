# PortfolioOS

Offline portfolio simulation for **Yubi Engineering Campus Challenge, Problem 5**. The default run covers 50 accounts, five investment mandates, 25 assets, and 504 trading sessions.

## Run with Docker

Start Docker Desktop in Linux container mode and open PowerShell in the repository root.

```powershell
docker build -t portfolio-os:local .
docker run --rm --network none -v "${PWD}/artifacts:/app/artifacts" portfolio-os:local --strict-compliance
docker run --rm --network none -v "${PWD}/artifacts/stress:/app/artifacts" portfolio-os:local --scenario stress --strict-compliance
```

`make run` builds and runs the base case in one command. `make benchmark` runs both scenarios. The first image build downloads the pinned base image and hash-checked Python wheels. The containers run without network access.

Results include `summary.json` (timings, performance, and input hashes), `compliance.json` (checked account-days and exceptions), `audit.jsonl` (hash-chained decisions and ledger postings), and the seeded market CSV. `--strict-compliance` exits with code 2 on any end-of-session policy exception, including an opening funding deficit. The reports are still written. Both bundled scenarios use this check in CI.

## Test and supply custom inputs

For Python 3.11 and uv on PowerShell:

```powershell
$env:PYTHONPATH = "src"
uv run --locked --no-install-project pytest -q
```

Use `--assets assets.json --market market.csv --ips policies.json` for custom inputs. Market columns are `date,ticker,price_cents,volume`, with optional `rating`. Each date needs a complete set of asset rows. `--policy-updates` accepts full IPS objects with an ISO `effective_date` and increasing `version`. See the [submission write-up](SUBMISSION.md) for the decision flow and benchmark results.

## Execution model

Signals and ADV use prior sessions. On the first session, account funding uses the participation limit against the opening quote's executable volume. The input `volume` is available at execution time. Clarabel proposes targets under linear IPS constraints and a volatility cone. The trade gate checks whole-unit orders independently. Sells settle on the next simulated trading session, and pending proceeds cannot fund buys. When a mandate restricts bond ratings, the optimizer budgets discretionary turnover against 90% of marked NAV and leaves room to exit any one eligible bond issuer. Repairs still obey the actual IPS turnover limit. The solver fallback prioritizes restricted positions and applies the same trade gate. Synthetic yield is an IPS input and signal. The replay values price changes and execution costs without crediting coupon or dividend cash flows.

A price move, rating downgrade, or IPS update can create a passive breach. If whole-unit rounding leaves a mandate floor unmet after rebalancing, the engine tries a separate purchase against remaining volume, cash, turnover, and IPS limits. It logs any unresolved breach and denies orders that would introduce or worsen one. The audit hash chain is independently checkable against a trusted final hash.

The [Container replay workflow](.github/workflows/replay.yml) checks the Linux build and both offline scenarios on pushes to `main`.

