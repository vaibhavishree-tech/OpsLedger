<div align="center">

<img src="static/icon.svg" width="88" alt="OpsLedger logo">

# OpsLedger

**A support agent that refunds once, never twice.**

The LLM proposes. The rules engine decides. Code calculates the amount.<br>
Only a human click moves money.

[**Open the live app**](https://opsledger-antbox-production.up.railway.app/) &nbsp;|&nbsp; [Eval results](#eval-results) &nbsp;|&nbsp; [Post-mortem](#post-mortem)

No login, setup or API key needed

<img src="docs/screenshot.png" width="900" alt="OpsLedger answering a policy question, with its execution trace and the orders table">

</div>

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

## Stretch items

| Item | Where to find it |
|---|---|
| Ablation study: two models, same 15 cases, three runs each | [Eval results](#eval-results) |
| p50 and p95 latency, tokens and cost per ticket | [Speed and cost](#speed-and-cost) |
| Execution trace view | "What the system did" under any reply in the live app |
| Grounding check (partial): blocks invented citations and unsupported numbers, but cannot judge every claim | `app/checks.py` |

## Post-mortem

Both failures happened with the real model and were caught by the evals. No money was paid wrongly in either one.

### 1. The refund amount was right, but the proof was missing

**What happened.** In the case `multistep-3`, an EU customer asks how much they would get back for ORD-1009, 11 days
after delivery. The agent said ₹5,400, which was correct: ₹5,000 for the item and ₹400 for shipping. But it left out
one of the two rules behind that amount.

| Rule | What it says | What it explains | Cited? |
|---|---|---|---|
| REF-1 | An item can be returned within 30 days | Why the return is allowed | Yes |
| REG-1 | An EU return within 14 days also gets the shipping fee back | Why the ₹400 is included | **No** |

This matters because shipping is normally not refunded when a customer changes their mind (REF-5). Anyone who opened
REF-1 to check the answer would find nothing about the extra ₹400.

**Why it happened.** The rules engine gave the agent both rules, but the agent used only one. My check did not notice,
because it only asked, "Is this a real rule?" REF-1 is a real rule, so the reply passed.

**What I changed.**
- `app/checks.py`: a reply is now blocked if any rule behind the decision is not cited. The agent is told what is
  missing and gets one more try. If that fails too, the app builds a safe reply from the engine's result.
- `app/prompts.py`: the agent is told to cite every rule, next to the part it explains.
- `evals/cases.json`: the next step of this case must now cite REG-1 too.

**Result.** The score went from 8/9 (`evals_20261230T122137Z.json`) to 9/9 (`evals_20261230T123453Z.json`). In the 8/9
run, this was the only case that failed. It had passed in an earlier run, so the mistake came and went. One passing
run was not enough to trust it, and that is why the fix is in code and not only in the prompt.

One limit remains. The check makes sure every rule is cited, but not that each one sits next to the right sentence.

### 2. The agent said a paid refund had not been paid

**What happened.** In the case `chaos-1`, the refund service fails twice with a 503 error and works on the third try.
The ₹14,000 for ORD-5001 was paid correctly, and only once. Then the customer asked, "Did my refund go through?" The
agent said that no refund had been paid. The money was safe, but the customer got a false answer.

**Why it happened.** After the customer clicked Approve, the app saved "₹14,000.00 was refunded" in the chat as if the
agent had said it. Just before that, the agent had said that nothing was paid yet. The likely cause is that the agent
saw two messages of its own that disagreed, and trusted the wrong one. My checks blocked false claims that a refund
*had* happened, but not false claims that it *had not*.

**What I changed.**
- `app/agent.py`: the result of a click is now given to the agent as a fact confirmed by the app, not as its own words.
- `app/checks.py`: a reply that denies a refund is blocked if the database shows it was paid.
- `evals/cases.json`: the chaos cases now fail if the agent says a paid refund was not paid.

**Result.** The score went from 11/12 (`evals_20261230T142149Z.json`) to 12/12 (`evals_20261230T144238Z.json`).

**My first fix was not complete.** It covered refunds that worked, but not refunds that failed. In a later run, `chaos-2`
passed even though the agent said a failed refund was "still waiting for your approval". Reading the saved replies
showed the problem, not the score. The agent is now told whether an approval is really waiting, a false claim about it
is blocked, and the eval checks for it. The final version then passed 15/15 in three runs in a row.

**What I learned.** A passing eval only proves what it checks. My evals checked the payment, but not always whether the
agent told the truth about it. Now they check both, and I read the replies as well as the score.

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
