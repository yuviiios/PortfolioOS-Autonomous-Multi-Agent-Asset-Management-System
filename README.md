# PortfolioOS

Offline portfolio simulation for **Yubi Engineering Campus Challenge, Problem 5**. The default run covers 50 accounts, five investment mandates, 25 assets, and 504 trading sessions.

## Run with Docker

Start Docker Desktop in Linux container mode and open PowerShell in the repository root.

```powershell
docker build -t portfolio-os:local .
docker run --rm --network none -v "${PWD}/artifacts:/app/artifacts" portfolio-os:local
docker run --rm --network none -v "${PWD}/artifacts/stress:/app/artifacts" portfolio-os:local --scenario stress
```

`make run` builds and runs the base case in one command. `make benchmark` runs both scenarios. The first image build downloads the pinned base image and hash-checked Python wheels. The containers run without network access.

Results include `summary.json` (timings, performance, and input hashes), `compliance.json` (checked account-days and exceptions), `audit.jsonl` (hash-chained decisions and ledger postings), and the seeded market CSV. Use `--fail-on-passive-exceptions` to make unresolved passive exceptions fail the command. Starting-cash funding deficits are counted separately.

## Test and supply custom inputs

For Python 3.11 and uv on PowerShell:

```powershell
$env:PYTHONPATH = "src"
uv run --locked --no-install-project pytest -q
```

Use `--assets assets.json --market market.csv --ips policies.json` for custom inputs. Market columns are `date,ticker,price_cents,volume`, with optional `rating`. Each date needs a complete set of asset rows. `--policy-updates` accepts full IPS objects with an ISO `effective_date` and increasing `version`. See the [submission write-up](SUBMISSION.md) for the decision flow and benchmark results.

## Execution model

Signals and ADV use prior sessions. Orders use the current simulated executable quote. Clarabel proposes targets under linear IPS constraints and a volatility cone. The trade gate checks whole-unit orders independently. Sells settle on the next simulated trading session, and pending proceeds cannot fund buys. The 252-session gross turnover budget reserves headroom for repairing policy breaches. The solver fallback prioritizes restricted positions and applies the same trade gate. Synthetic yield is an IPS input and signal. The replay values price changes and execution costs without crediting coupon or dividend cash flows.

A price move, rating downgrade, or IPS update can create a passive breach. The system logs any unresolved holding and denies orders that would introduce or worsen a breach. The audit hash chain is independently checkable against a trusted final hash.

The [Container replay workflow](.github/workflows/replay.yml) checks the Linux build and both offline scenarios on pushes to `main`.

