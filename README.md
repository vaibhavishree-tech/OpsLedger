# OpsLedger

A support agent that answers from policy, proposes refunds, and never refunds the same order twice.

Status: Phase 5 (web app) complete. Chaos Mode is not built yet.

- Policy rules: [docs/POLICY_SPEC.md](docs/POLICY_SPEC.md)
- Seed orders and expected results: [docs/SEED_ORDERS.md](docs/SEED_ORDERS.md)
- Policy documents the agent searches: [policies/](policies)
- Design decisions: [docs/DECISIONS.md](docs/DECISIONS.md)

## Run what exists so far

```
python -m pip install -r requirements.txt
python -m app.seed
python -m pytest
python -m scripts.try_refund ORD-1003 change_of_mind --confirm
python -m scripts.ask_policy "Is the restocking fee 10% or 15%?"
python -m scripts.check_search
```

These two use a real model, so first copy `.env.example` to `.env` and add your OpenRouter key:

```
python -m uvicorn app.main:app --reload      # open http://127.0.0.1:8000
python -m scripts.chat --trace
python -m evals.run
```

## Policy search results

Measured on 32 questions in `evals/search_cases.json`. No LLM is involved.

| Question set | Right sections found | Unanswerable, not marked strong |
|---|---|---|
| Tuning (used while building) | 10/10 | 6/6 |
| Held out, first run | 9/10 | 6/6 |
| Held out, after fixing the one miss | 10/10 | 6/6 |

The miss was "Can the same order be refunded twice?", because the policy says "once". After that fix
the held-out set is no longer unseen, so the first run is the fairer number.
