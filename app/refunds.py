"""Runs after a human clicks Approve or Reject. The agent never calls this file."""
from app import config, gateways
from app.db import connect, escalate, log, now
from app.models import Decision, RefundOutcome, RequestType
from app.money import format_rupees
from app.tools import assess


class ApprovalError(Exception):
    """The click does not match a real proposal."""


def _get_approval(conn, approval_id, idempotency_key):
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None or row["idempotency_key"] != idempotency_key:
        raise ApprovalError("This approval was not found or its key does not match.")
    return row


def _outcome(approval, status, message, replayed=False):
    return RefundOutcome(order_id=approval["order_id"], status=status,
                         amount_paise=approval["amount_paise"], message=message,
                         replayed=replayed)


def _already_decided(conn, approval):
    """Answer a repeated click with what already happened. Nothing runs again."""
    if approval["status"] != "approved":
        return _outcome(approval, approval["status"],
                        f"This request was already {approval['status']}. Nothing was changed.", True)
    refund = conn.execute("SELECT status FROM refunds WHERE order_id = ?",
                          (approval["order_id"],)).fetchone()
    return _outcome(approval, refund["status"],
                    f"This click was already handled. Refund status: {refund['status']}.", True)


def reject_refund(approval_id, idempotency_key, path=None) -> RefundOutcome:
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        approval = _get_approval(conn, approval_id, idempotency_key)
        if approval["status"] != "pending":
            return _already_decided(conn, approval)
        conn.execute("UPDATE approvals SET status = 'rejected', decided_at = ? WHERE id = ?",
                     (now(), approval_id))
        log(conn, approval["order_id"], "approval_rejected", approval_id=approval_id)
        return _outcome(approval, "rejected", "The refund was rejected. Nothing was changed.")


def confirm_refund(approval_id, idempotency_key, path=None) -> RefundOutcome:
    """Tool 3, step 2: check again, reserve the refund, then act."""
    # Part 1: reserve. BEGIN IMMEDIATE lets only one click in at a time.
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        approval = _get_approval(conn, approval_id, idempotency_key)
        if approval["status"] != "pending":
            return _already_decided(conn, approval)

        order_id = approval["order_id"]
        fresh = assess(conn, order_id, RequestType(approval["reason"]))
        if fresh.decision != Decision.APPROVE or fresh.amount_paise != approval["amount_paise"]:
            conn.execute("UPDATE approvals SET status = 'expired', decided_at = ? WHERE id = ?",
                         (now(), approval_id))
            log(conn, order_id, "approval_expired", approval_id=approval_id)
            return _outcome(approval, "expired",
                            "The order changed after this was proposed, so nothing was paid. "
                            "Please check it again.")

        conn.execute("UPDATE approvals SET status = 'approved', decided_at = ? WHERE id = ?",
                     (now(), approval_id))
        conn.execute("INSERT INTO refunds VALUES (?, ?, ?, ?, ?, ?, 'processing', ?)",
                     (f"RFD-{order_id[4:]}", order_id, approval_id, approval["amount_paise"],
                      approval["reason"], idempotency_key, config.BUSINESS_DATE.isoformat()))
        log(conn, order_id, "refund_approved", approval_id=approval_id,
            amount_paise=approval["amount_paise"])

    # Part 2: act. The reservation is saved, so no other click can reach this point.
    cancelling = approval["action"] == "cancel_and_refund"
    shipment_cancelled = payment_sent = False
    try:
        if cancelling:
            gateways.cancel_shipment(order_id)
            with connect(path) as conn:
                conn.execute("UPDATE shipments SET status = 'cancelled' WHERE order_id = ?",
                             (order_id,))
                log(conn, order_id, "shipment_cancelled")
            shipment_cancelled = True
        payment_sent = True
        gateways.pay_refund(idempotency_key, order_id, approval["amount_paise"], path)
        with connect(path) as conn:
            conn.execute("UPDATE refunds SET status = 'succeeded' WHERE order_id = ?", (order_id,))
            log(conn, order_id, "refund_succeeded", amount_paise=approval["amount_paise"])
    except Exception as error:  # whatever went wrong, someone must be told
        return _report_failure(approval, error, shipment_cancelled, payment_sent, path)

    money = format_rupees(approval["amount_paise"])
    done = f"The shipment was cancelled and {money}" if cancelling else money
    return _outcome(approval, "succeeded", f"{done} was refunded for {order_id}.")


def _report_failure(approval, error, shipment_cancelled, payment_sent, path):
    """Save the honest state and open a ticket. It never guesses or pays again."""
    # Once the payment was sent, an error does not prove that it failed.
    status = "unknown" if payment_sent else "failed"
    parts = []
    if approval["action"] == "cancel_and_refund":
        parts.append("The shipment was cancelled." if shipment_cancelled
                     else "The shipment cancellation was not confirmed.")
    parts.append("The refund is not confirmed." if payment_sent else "No refund was sent.")
    summary = " ".join(parts)
    order_id = approval["order_id"]
    with connect(path) as conn:
        conn.execute("UPDATE refunds SET status = ? WHERE order_id = ?", (status, order_id))
        log(conn, order_id, "refund_" + status, error=f"{type(error).__name__}: {error}")
        ticket = escalate(conn, order_id, "refund_" + status, summary)
    return _outcome(approval, status, f"{summary} Ticket #{ticket} is open for the team.")
