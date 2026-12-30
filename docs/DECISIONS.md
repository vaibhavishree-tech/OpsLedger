# Design decisions

| # | Decision | Reason |
|---|---|---|
| 1 | Python and FastAPI serve both the API and one plain HTML page | One app and one deployment |
| 2 | SQLite, using its FTS5 extension for keyword search | No extra database or search service |
| 3 | Host on Render's free plan and reseed the database at startup | Free storage is temporary, so a restart returns the demo to a known state |
| 4 | OpenRouter with one primary model and two fallbacks | One API key and protection from a model outage |
| 5 | The LLM proposes; backend code decides and executes | A confused or tricked model cannot move money |
| 6 | "Today" is fixed at 31 December 2026 | Refund windows and eval answers never drift |
| 7 | At most one refund per order, enforced by the database | An idempotency key alone does not stop a new request for the same order |
| 8 | Shipment cancellation is a step inside the refund executor | Keeps exactly 3 tools and one approval for the whole operation |
| 9 | Approval covers the recovery steps shown in the pop-up | Recovery after a failure cannot wait for another click |
| 10 | Escalation records and logs are saved without a click | They change no order, shipment or money, and failures must never go unreported |
| 11 | Seed 25+ orders, not 25 records in total | Safest reading of the brief |
| 12 | Injected text is ignored and normal policy applies | The 3 seeded injection orders are also ineligible, so all 3 end in refusal |

## Known limits

- The demo has no login, so any visitor can view the fictional orders.
- A restart resets the demo data. A real system would use a persistent database.
- OpenRouter is a single point of failure for chat.
