# OpsLedger

A support agent that answers from policy, proposes refunds, and never refunds the same order twice.

Status: Phase 2 (rules and refund engine) complete. The agent and web app are not built yet.

- Policy rules: [docs/POLICY_SPEC.md](docs/POLICY_SPEC.md)
- Seed orders and expected results: [docs/SEED_ORDERS.md](docs/SEED_ORDERS.md)
- Design decisions: [docs/DECISIONS.md](docs/DECISIONS.md)

## Run what exists so far

```
python -m pip install -r requirements.txt
python -m app.seed
python -m pytest
python -m scripts.try_refund ORD-1003 change_of_mind --confirm
```
