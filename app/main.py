"""The web server: one page and a small API.

Run on your computer:  python -m uvicorn app.main:app --reload
Then open http://127.0.0.1:8000
"""
import logging
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from threading import Lock
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from app import agent, config
from app.db import connect, create_tables
from app.knowledge import SECTIONS
from app.models import RefundOutcome
from app.refunds import ApprovalError, confirm_refund, recover_interrupted, reject_refund
from app.seed import reset_data

STATIC = config.ROOT / "static"
log = logging.getLogger("uvicorn.error")

# The public page spends real model credit, so messages are limited.
MESSAGES_PER_MINUTE = 12        # per visitor
MESSAGES_PER_DAY = 600          # everyone together
RESETS_PER_MINUTE = 3           # per visitor

SessionId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class Limiter:
    """Allows a number of events per time window. Kept in memory, so it needs one server process."""

    def __init__(self):
        self._events = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key, limit, seconds):
        current = time.monotonic()
        with self._lock:
            events = self._events[key]
            while events and events[0] <= current - seconds:
                events.popleft()
            if len(events) >= limit:
                return False
            events.append(current)
            return True


limiter = Limiter()


@asynccontextmanager
async def lifespan(app):
    """Load the demo data when the server starts with an empty database."""
    create_tables()
    with connect() as conn:
        empty = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    if empty:
        reset_data()
    recover_interrupted()
    yield


app = FastAPI(title="OpsLedger", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith(("/docs", "/openapi")):
        # Only our own files may run, so text from an order can never become a script.
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(Exception)
async def unexpected_error(request: Request, error: Exception):
    """Log the details, but never show them to a visitor."""
    log.error("Unexpected error on %s", request.url.path, exc_info=error)
    return JSONResponse(status_code=500, content={
        "detail": "Something went wrong on the server. Check the refunds table before trying again."})


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatRequest(Body):
    message: str = Field(min_length=1, max_length=agent.MAX_MESSAGE_LENGTH)
    session_id: SessionId | None = None     # empty for a new chat


class DecisionRequest(Body):
    session_id: SessionId
    idempotency_key: str = Field(max_length=64)
    decision: Literal["approve", "reject"]
    chaos: bool = False     # the Chaos Mode toggle; it affects only this click


def visitor(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/chat")
def chat(body: ChatRequest, request: Request):
    if not limiter.allow(("chat", visitor(request)), MESSAGES_PER_MINUTE, 60):
        raise HTTPException(429, "Too many messages. Please wait a minute.")
    if not limiter.allow("chat-all", MESSAGES_PER_DAY, 86_400):
        raise HTTPException(429, "The demo has reached its message limit for today.")
    try:
        return agent.run_turn(body.session_id or agent.new_session(), body.message)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/api/approvals/{approval_id}")
def decide(approval_id: str, body: DecisionRequest) -> RefundOutcome:
    """The human's click. The agent has no way to call this."""
    with connect() as conn:     # check first, so a refund never runs without a chat to report to
        if not conn.execute("SELECT 1 FROM sessions WHERE id = ?", (body.session_id,)).fetchone():
            raise HTTPException(404, "This chat has ended. Please start a new one.")
    try:
        if body.decision == "approve":
            outcome = confirm_refund(approval_id, body.idempotency_key, chaos=body.chaos)
        else:
            outcome = reject_refund(approval_id, body.idempotency_key)
    except ApprovalError as error:
        raise HTTPException(404, str(error)) from error
    if not outcome.replayed:
        agent.record_click(body.session_id, outcome)
    return outcome


@app.get("/api/policies")
def policies():
    """The policy sections, so the page can show what a search found."""
    return {code: {"title": s["heading"], "text": s["text"]} for code, s in SECTIONS.items()}


@app.get("/api/tables")
def tables():
    """Read-only data for the page."""
    with connect() as conn:
        def rows(sql):
            return [dict(row) for row in conn.execute(sql)]
        return {
            "today": config.BUSINESS_DATE.isoformat(),
            "orders": rows("""
                SELECT o.id, a.name AS customer, a.tier, a.region, o.item_name, o.item_price_paise,
                       o.shipping_fee_paise, s.status AS shipment, s.delivered_on, r.status AS refund,
                       TRIM(o.customer_notes || ' ' || s.carrier_notes) AS notes
                FROM orders o JOIN accounts a ON a.id = o.account_id
                JOIN shipments s ON s.order_id = o.id
                LEFT JOIN refunds r ON r.order_id = o.id ORDER BY o.id"""),
            "refunds": rows("""
                SELECT id, order_id, amount_paise, reason, status, refunded_on
                FROM refunds ORDER BY rowid DESC"""),
            "tickets": rows("""
                SELECT id, order_id, category, summary, created_at
                FROM escalations WHERE status = 'open' ORDER BY id DESC LIMIT 50"""),
        }


@app.post("/api/reset")
def reset(request: Request):
    if not limiter.allow(("reset", visitor(request)), RESETS_PER_MINUTE, 60):
        raise HTTPException(429, "The data was reset several times. Please wait a minute.")
    reset_data()
    return {"status": "reset"}


app.mount("/static", StaticFiles(directory=STATIC), name="static")
