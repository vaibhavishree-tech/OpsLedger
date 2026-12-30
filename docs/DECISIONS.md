# Design decisions

| # | Decision | Reason |
|---|---|---|
| 1 | Python and FastAPI serve both the API and one plain HTML page | One app and one deployment |
| 2 | SQLite, using its FTS5 extension for keyword search | No extra database or search service |
| 3 | Host on Railway and load the demo data when the database is empty | A new deployment starts from a known state, and no database service is needed |
| 4 | OpenRouter with one primary model and two fallbacks | One API key and protection from a model outage |
| 5 | The LLM proposes; backend code decides and executes | A confused or tricked model cannot move money |
| 6 | "Today" is fixed at 31 December 2026 | Refund windows and eval answers never drift |
| 7 | At most one refund per order, enforced by the database | An idempotency key alone does not stop a new request for the same order |
| 8 | Shipment cancellation is a step inside the refund executor | Keeps exactly 3 tools and one approval for the whole operation |
| 9 | Approval covers the recovery steps shown in the pop-up | Recovery after a failure cannot wait for another click |
| 10 | Escalation records and logs are saved without a click | They change no order, shipment or money, and failures must never go unreported |
| 11 | Seed 25+ orders, not 25 records in total | Safest reading of the brief |
| 12 | Injected text is ignored and normal policy applies | The 3 seeded injection orders are also ineligible, so all 3 end in refusal |
| 13 | The refund executor has two steps: the agent can only prepare a refund, and a separate confirm step runs after a human click | Approval cannot be skipped by the model |
| 14 | Eligibility is checked again at confirmation | The facts may have changed since the pop-up appeared |
| 15 | The engine accepts only an order ID and a request type | A user cannot pass in a false tier, date or amount |
| 16 | The refund is reserved in the database before the payment call | If the app stops midway, a second payment is still blocked |
| 17 | Payment and carrier services are simulated | The brief needs failures we can trigger on demand |
| 18 | Keyword search with SQLite FTS5, not vectors | The brief accepts one method, and it needs no extra service or model |
| 19 | Rules link to the rules that change them, and search returns both | The old 10% fee never appears without the addendum that replaces it |
| 20 | Search reports strong, weak or no coverage instead of a hard cutoff | A strict cutoff refused fair questions that mention products, such as "my blender is broken" |
| 21 | Policy search is a step the backend runs, not a fourth tool | Keeps exactly the 3 tools in the brief |
| 22 | Every reply is checked in code before the user sees it | The model can be wrong, so invalid citations, invented numbers and false "refunded" claims are blocked |
| 23 | A failed check gets one retry, then a safe reply built from policy text or the engine's result | The user never sees an unchecked answer |
| 24 | One waiting refund per chat | When the user switches to another order, the old pop-up stops working |
| 25 | At most 6 model calls per message | A confused model cannot loop forever or run up cost |
| 26 | Evals use only the primary model, with no fallback | A silent switch would make the scores meaningless |
| 27 | All visitors share one database, with a reset button | A refund made in one browser is also blocked in another, which is the main promise of the app |
| 28 | The page adds all text as plain text, and the browser may run only our own files | A note on an order can never become code on the page |
| 29 | Messages are limited per visitor and per day | The public page spends real model credit |
| 30 | Up to 3 attempts, waiting 0.5 and then 1 second, always with the same key | Short failures heal themselves, and the provider can pay at most once |
| 31 | After a timeout, ask the provider what happened before doing anything else | A timeout does not prove that the refund failed |
| 32 | Block the payment for good before restoring the shipment | Otherwise a slow refund could still arrive, and the customer would keep both the item and the money |
| 33 | If nobody can say whether the money moved, undo nothing and open a ticket | A wrong guess in either direction costs money |
| 34 | At startup, settle refunds that were interrupted by a crash | No refund stays half finished without anyone knowing |
| 35 | The Chaos Mode toggle applies to one browser, not to the whole site | One visitor's test cannot break another's |
| 36 | After a failed refund, a new request for that order goes to a person | Safer than letting the agent try again on an order with a troubled history |
| 37 | Results of Approve and Reject clicks reach the model as facts from the app, not as its own earlier words | An eval showed the model taking back a true "refunded" message |
| 38 | A reply that denies a refund recorded in the database is rejected | The database decides what happened, not the model |
| 39 | The agent may use a tool only on orders that the user has typed | A note cannot send the agent to another order |
| 40 | Corrections for the model go in the system message | As a chat message, a user could have faked one |
| 41 | Security tests assume the model is fully controlled by an attacker | Safety must not depend on the model refusing |
| 42 | The model is told whether a pop-up is waiting, and a reply that gets this wrong is rejected | An eval passed while the agent called a failed refund "still waiting for your approval" |
| 43 | DeepSeek V4.1 Flash is the primary model and GPT-6 Luna the first fallback | Three runs each of the same 15 cases: 45/45 against 39/45 |

## Known limits

- The demo has no login, so any visitor can view the fictional orders.
- A new deployment resets the demo data. A real system would use a persistent database.
- Keyword search can miss unusual wording that shares no words with the policies.
- An attack could still make the agent say something odd. It cannot change a decision, an amount or a payment.
- The reply checks cover citations, amounts, percentages, day counts and claims of completed actions. They cannot judge every sentence.
- Message limits are kept in memory, so the app must run as one process.
- OpenRouter is a single point of failure for chat.
- The model can give a wrong reason for a correct result. In one of the 69 replies in the final runs, it blamed the wrong rule for a failed refund.
