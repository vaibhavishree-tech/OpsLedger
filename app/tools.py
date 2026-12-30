"""The 3 tools the agent may call: order_lookup, eligibility_engine, refund_executor.

None of them can pay money. refund_executor only prepares a refund for approval.
"""
import json
import uuid
from datetime import date, timedelta

from app import config
from app.db import connect, escalate, log, now
from app.models import (Approval, Decision, Eligibility, EligibilityInput, OrderDetails,
                        OrderLookupInput, RefundInput, RefundProposal, RequestType,
                        UntrustedNotes)
from app.rules import RECENT_REFUND_DAYS, OrderFacts, evaluate


class OrderNotFound(Exception):
    pass


def _read_order(conn, order_id):
    row = conn.execute("""
        SELECT o.*, a.name, a.tier, a.region, a.fraud_flag,
               s.method, s.status AS shipment_status, s.dispatched_on, s.promised_on,
               s.delivered_on, s.carrier_notes,
               r.status AS refund_status, r.amount_paise AS refunded_paise
        FROM orders o
        JOIN accounts a ON a.id = o.account_id
        JOIN shipments s ON s.order_id = o.id
        LEFT JOIN refunds r ON r.order_id = o.id
        WHERE o.id = ?""", (order_id,)).fetchone()
    if row is None:
        raise OrderNotFound(f"No order found with ID {order_id}.")
    return row


def assess(conn, order_id: str, request: RequestType) -> Eligibility:
    """Read the facts from the database and run the rules on them."""
    row = _read_order(conn, order_id)
    since = config.BUSINESS_DATE - timedelta(days=RECENT_REFUND_DAYS)
    recent = conn.execute("""
        SELECT COUNT(*) FROM refunds r JOIN orders o ON o.id = r.order_id
        WHERE o.account_id = ? AND r.refunded_on >= ? AND r.status <> 'failed'""",
        (row["account_id"], since.isoformat())).fetchone()[0]

    def as_date(value):
        return date.fromisoformat(value) if value else None

    facts = OrderFacts(
        order_id=row["id"], tier=row["tier"], region=row["region"],
        fraud_flag=bool(row["fraud_flag"]), recent_refunds=recent,
        item_paise=row["item_price_paise"], shipping_paise=row["shipping_fee_paise"],
        final_sale=bool(row["final_sale"]), defect_status=row["defect_status"],
        shipment_status=row["shipment_status"], promised_on=as_date(row["promised_on"]),
        delivered_on=as_date(row["delivered_on"]), refund_status=row["refund_status"],
    )
    return evaluate(facts, request, config.BUSINESS_DATE)


def order_lookup(data: OrderLookupInput, path=None) -> OrderDetails:
    """Tool 1: read one order. Free text is kept apart in untrusted_notes."""
    with connect(path) as conn:
        r = _read_order(conn, data.order_id)
    return OrderDetails(
        order_id=r["id"], customer_name=r["name"], tier=r["tier"], region=r["region"],
        item_name=r["item_name"], item_price_paise=r["item_price_paise"],
        shipping_fee_paise=r["shipping_fee_paise"], payment_method=r["payment_method"],
        final_sale=bool(r["final_sale"]), defect_status=r["defect_status"],
        ordered_on=r["ordered_on"], shipping_method=r["method"],
        shipment_status=r["shipment_status"], dispatched_on=r["dispatched_on"],
        promised_on=r["promised_on"], delivered_on=r["delivered_on"],
        refund_status=r["refund_status"], refunded_paise=r["refunded_paise"],
        untrusted_notes=UntrustedNotes(customer_notes=r["customer_notes"],
                                       carrier_notes=r["carrier_notes"]),
    )


def eligibility_engine(data: EligibilityInput, path=None) -> Eligibility:
    """Tool 2: decide a request without changing anything."""
    with connect(path) as conn:
        return assess(conn, data.order_id, data.request)


def refund_executor(data: RefundInput, path=None) -> RefundProposal:
    """Tool 3, step 1: prepare a refund and wait for a human click.

    Step 2 is confirm_refund in refunds.py. The agent has no access to it.
    """
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")  # one writer at a time, so two requests cannot clash
        result = assess(conn, data.order_id, data.request)
        action = "cancel_and_refund" if data.request == RequestType.CANCEL else "refund"

        waiting = conn.execute(
            "SELECT * FROM approvals WHERE order_id = ? AND status = 'pending'",
            (data.order_id,)).fetchone()
        if waiting:
            unchanged = (result.decision == Decision.APPROVE
                         and waiting["reason"] == data.request
                         and waiting["amount_paise"] == result.amount_paise)
            if unchanged:
                return RefundProposal(eligibility=result, approval=to_approval(waiting),
                                      escalation_id=None)
            # The user changed the request, so the old pop-up must stop working.
            expire_approval(conn, waiting["id"])

        if result.decision == Decision.ESCALATE:
            summary = f"{data.request}: " + " ".join(r.explanation for r in result.rules)
            ticket = escalate(conn, data.order_id, result.rules[-1].code, summary)
            return RefundProposal(eligibility=result, approval=None, escalation_id=ticket)
        if result.decision == Decision.DENY:
            log(conn, data.order_id, "refund_denied", request=data.request,
                rules=[r.code for r in result.rules])
            return RefundProposal(eligibility=result, approval=None, escalation_id=None)

        approval_id = f"APR-{uuid.uuid4().hex[:12]}"
        conn.execute(
            "INSERT INTO approvals (id, order_id, action, reason, amount_paise, rules_json, "
            "idempotency_key, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (approval_id, data.order_id, action, data.request, result.amount_paise,
             json.dumps([r.code for r in result.rules]), uuid.uuid4().hex, now()))
        log(conn, data.order_id, "approval_requested", approval_id=approval_id,
            amount_paise=result.amount_paise)
        row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
        return RefundProposal(eligibility=result, approval=to_approval(row), escalation_id=None)


def expire_approval(conn, approval_id):
    """Switch off a waiting pop-up. A decided one is left alone."""
    row = conn.execute("SELECT order_id FROM approvals WHERE id = ? AND status = 'pending'",
                       (approval_id,)).fetchone()
    if row:
        conn.execute("UPDATE approvals SET status = 'expired', decided_at = ? WHERE id = ?",
                     (now(), approval_id))
        log(conn, row["order_id"], "approval_expired", approval_id=approval_id)


def to_approval(row) -> Approval:
    return Approval(approval_id=row["id"], idempotency_key=row["idempotency_key"],
                    order_id=row["order_id"], action=row["action"],
                    amount_paise=row["amount_paise"])
