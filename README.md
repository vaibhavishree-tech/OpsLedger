# OpsLedger

A support agent that answers from policy, proposes refunds, and never refunds the same order twice.

Status: Phase 1 (database and seed data) complete. The agent and web app are not built yet.

- Policy rules: [docs/POLICY_SPEC.md](docs/POLICY_SPEC.md)
- Seed orders and expected results: [docs/SEED_ORDERS.md](docs/SEED_ORDERS.md)
- Design decisions: [docs/DECISIONS.md](docs/DECISIONS.md)

## Run what exists so far

```
python -m pip install -r requirements.txt
python -m app.seed
python -m pytest
```
