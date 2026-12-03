# PortfolioOS

Design-stage submission for **Yubi Engineering Campus Challenge — Problem 5: Autonomous Portfolio Management System**.

The [architecture blueprint and phased execution roadmap](DESIGN.md) defines the deterministic multi-agent roles, policy gate, ledger invariants, stress tests, repository layout, benchmarks to collect, and 10× scaling plan.

## Current status

Blueprint only. No simulation, tests, Docker image, benchmark, or compliance guarantee has been implemented or measured yet. The one-command run described in the blueprint is the planned acceptance contract.

## Next checkpoint

Implement M1 after the design is approved: validated market/IPS schemas, seeded sample input, and a command-line entry point. Commit each milestone to `main` after its verification gate passes.

## Submission requirements

The final repository must include `src/`, `tests/`, `SUBMISSION.md` (at most 800 words), a pinned build, and a single command that runs sample evaluation data end to end within three minutes. The final tested commit SHA must be submitted to the campus coordinator before the stated Sunday 17:00 IST cutoff. Confirm the exact calendar date with the coordinator.
