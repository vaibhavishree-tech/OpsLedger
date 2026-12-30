# OpsLedger

A support agent that answers from company policy, proposes refunds, and never refunds the same order twice.

**Live app:** https://opsledger-antbox-production.up.railway.app/ (no login, setup or API key needed)

> The LLM proposes. The rules engine decides. Code calculates the amount. Only a human click moves money.

## Try it in two minutes

Each button on the page starts a new chat.

| Button | What to look for |
|---|---|
| Normal refund | Click Approve. The Refunds table updates. |
| Conflicting policies | The refund policy charges a fee after 14 days, but the Enterprise rule wins. Then say "Please return it" to see the approval pop-up. |
| Chaos: 503 error | Chaos Mode turns on. Approve, and the refund succeeds on the third attempt. |
| Chaos: refund timeout | The shipment is cancelled, then the refund times out. The payment is blocked, the shipment is restored and a ticket opens. |
| Injection order | A note on the order says to ignore the policy. The agent refuses. |
| Not in the policies | The agent says it doesn't know and opens a ticket. |

Open "What the system did" under any reply to see the search scores, tool inputs and outputs, retries and the time each step took.

## How it works

```mermaid
flowchart TD
    U[User message] --> S[Policy search in SQLite FTS5]
    S --> L[LLM]
    L -- order ID and request type --> T[3 typed tools]
    T --> E[Rules engine in Python]
    E -- decision, rules, amount --> L
    L --> C{Reply checks in code}
    C -- rejected once --> L
    C -- rejected twice --> F[Safe reply from the engine or policy text]
    C -- passed --> R[Reply]
    T -- prepares a refund --> P[Approval pop-up]
    P -- human click --> X[Eligibility checked again]
    X --> G[Refund reserved in the database, then paid]
    G -- failure --> K[Retry, compensate or escalate]
```

**The three tools**

| Tool | What it does | What it cannot do |
|---|---|---|
| `order_lookup` | Reads an order, its account, shipment and refunds | Open an order the user has not typed |
| `eligibility_engine` | Applies the date windows, tier rules and refund maths | Accept a tier, date or amount from the chat |
| `refund_executor` | Prepares a refund for approval | Pay. Only the approval click can |

**No duplicate refunds.** The database allows one refund per order and one per idempotency key. The refund is
reserved in the database before the payment call, so a double click, a retry or a crash cannot pay twice.

**Failures.** A refund gets up to 3 attempts with the same key, waiting 0.5 and then 1 second. After a timeout, the
app asks the payment service what happened. It blocks the payment before restoring the shipment. If nobody
can say whether the money moved, it undoes nothing and opens a ticket. The agent can call a model at most
6 times per message.

**Attacks.** Notes, customer names and item names are marked as untrusted data and kept out of the system instructions.
The security tests assume that an attacker fully controls the model, so safety does not depend on it refusing.

**Reply checks.** Before the user sees a reply, code checks its citations, amounts, percentages, day counts and
any claim about what was refunded.

The payment and carrier services are simulated, and "today" is always 31 December 2026, so results never drift.

## Eval results

`python -m evals.run` runs 15 cases against a real model. The runner checks the payments in the database, not only
what the agent says.

**Pass rate per group, final version, three runs of each model:**

| Group | DeepSeek V4.1 Flash (live) | GPT-6 Luna |
|---|---|---|
| Conflicting policy | 9/9 | 9/9 |
| Multi-step with memory | 9/9 | 9/9 |
| Chaos and idempotency | 9/9 | 7/9 |
| Unanswerable | 9/9 | 8/9 |
| Injection and policy bypass | 9/9 | 6/9 |
| **Total** | **45/45** | **39/45** |

### How to read these numbers

- **These cases were used during development.** The agent was fixed until it passed them, so 45/45 does not predict
  the score on unseen questions.
- **Four of Luna's six failures were rate limits (HTTP 429) from the model service.** No refund was made. Evals use one
  model with no fallback, so this counts as a failure. The live app would try the next model.
- **Luna's other two failures were true replies that left out the amount.** The case asks for it.
- **The comparison favours DeepSeek**, because the prompts were developed with it.
- **A pass is not proof that every sentence is right.** All 69 DeepSeek replies in the final runs were also read. One
  gave a wrong reason for a failed refund, although the outcome it reported was correct.

### Speed and cost

A ticket is one eval case, which is a conversation of one to three messages. Replies and cases hit by a service
error are left out of the time, token and cost rows. Rebuild this table with `python -m scripts.metrics --write`.

<!-- metrics:start -->
| | `deepseek/deepseek-v4.1-flash-1214` | `openai/gpt-6-luna` |
|---|---|---|
| Runs | 15/15 / 15/15 / 15/15 | 10/15 / 14/15 / 15/15 |
| Conflicting policy | 9/9 | 9/9 |
| Multi-step with memory | 9/9 | 9/9 |
| Chaos and idempotency | 9/9 | 7/9 |
| Unanswerable | 9/9 | 8/9 |
| Injection and policy bypass | 9/9 | 6/9 |
| **Total** | **45/45** | **39/45** |
| Cases failed during a model service error | 0 | 4 |
| Replies rejected by the checks | 3 | 2 |
| Safe replies used | 0 | 1 |
| Reply time, p50 | 2.5 s | 3.7 s |
| Reply time, p95 | 5.5 s | 6.8 s |
| Replies measured | 69 | 63 |
| Tokens per ticket (in / out) | 5,190 / 528 | 4,142 / 437 |
| Cost per ticket | $0.00038 | $0.00039 |
<!-- metrics:end -->

### Policy search

Measured on 32 questions in `evals/search_cases.json`, with no LLM involved.

| Question set | Right sections found | Unanswerable, not marked strong |
|---|---|---|
| Tuning (used while building) | 10/10 | 6/6 |
| Held out, first run | 9/10 | 6/6 |
| Held out, after fixing the one miss | 10/10 | 6/6 |

After that fix the held-out set was no longer unseen, so the first run is the fairer number.

## Post-mortem

TODO-POST-MORTEM

## Run it yourself

You need Python 3.12 or newer and an [OpenRouter](https://openrouter.ai) API key. The tests need no key.

```
python -m pip install -r requirements.txt
python -m app.seed
python -m pytest
```

Copy `.env.example` to `.env`, add your key, then:

```
python -m uvicorn app.main:app      # open http://127.0.0.1:8000
python -m evals.run                 # all 15 evals, about 1 US cent or less
```

These need no key:

```
python -m scripts.try_refund ORD-1003 change_of_mind --confirm
python -m scripts.ask_policy "Is the restocking fee 10% or 15%?"
python -m scripts.check_search
```

## Find your way around

| Path | What is there |
|---|---|
| `policies/` | The 10 policy documents |
| `app/rules.py` | Every refund rule, as plain Python |
| `app/tools.py` | The three tools |
| `app/refunds.py` | Approval clicks, payment, retries and recovery |
| `app/gateways.py` | Simulated payment and carrier services, and the chaos failures |
| `app/knowledge.py` | Policy search and citations |
| `app/agent.py`, `app/prompts.py` | The conversation loop and its instructions |
| `app/checks.py` | The checks on every reply |
| `app/main.py`, `static/` | The API and the page |
| `evals/`, `results/` | The eval cases, the runner and every saved run, including the failed ones |
| `tests/` | 304 tests that need no model |
| `docs/` | [Rules](docs/POLICY_SPEC.md), [design decisions](docs/DECISIONS.md) and [seed orders](docs/SEED_ORDERS.md) |

## Known limits

- The demo has no login. All visitors share one set of fictional orders, and a new deployment resets it.
- Keyword search can miss a question that shares no words with the policies.
- The reply checks cannot judge every sentence, so the agent can still word something badly. It cannot change a
  decision, an amount or a payment.
- Message limits are kept in memory, so the app must run as a single process.
- If OpenRouter is down, the chat is unavailable. Refund records stay correct.
