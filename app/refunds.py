"""Runs after a human clicks Approve or Reject. The agent never calls this file.

When an outside service fails: retry a few times, find out what really happened,
then undo the half-finished work or hand it to a person. Never guess, never pay twice.
"""
import time

from app import config
from app.db import connect, escalate, log, now
from app.gateways import Services, ServiceTimeout, ServiceUnavailable
from app.models import Decision, RefundOutcome, RequestType
from app.money import format_rupees
from app.tools import assess


MAX_ATTEMPTS = 3
WAIT_SECONDS = (0.5, 1.0)       # the wait doubles after each failed attempt


class ApprovalError(Exception):
    """The click does not match a real proposal."""


def _get_approval(conn, approval_id, idempotency_key):
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None or row["idempotency_key"] != idempotency_key:
        raise ApprovalError("This approval was not found or its key does not match.")
    return row


def _outcome(approval, status, message, replayed=False, steps=()):
    return RefundOutcome(order_id=approval["order_id"], status=status,
                         amount_paise=approval["amount_paise"], message=message,
                         replayed=replayed, steps=list(steps))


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


def confirm_refund(approval_id, idempotency_key, path=None, chaos=False) -> RefundOutcome:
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
    return _Execution(approval, path, chaos).run()


class _Execution:
    """Carries out one approved refund and recovers when a step fails."""

    def __init__(self, approval, path, chaos=False):
        self.approval, self.path = approval, path
        self.order_id, self.key = approval["order_id"], approval["idempotency_key"]
        self.cancelling = approval["action"] == "cancel_and_refund"
        self.services = Services(chaos, path)
        self.steps = []

    def run(self):
        payment_sent = False
        try:
            if self.cancelling:
                if not self._with_retries("Shipment cancellation",
                                          lambda: self.services.cancel_shipment(self.order_id)):
                    return self._close("failed", "No refund was sent, because the shipment "
                                                 "cancellation was not confirmed.")
                self._set_shipment("cancelled")
            payment_sent = True
            if self._pay():
                return self._succeed()
            return self._undo()
        except Exception as error:      # an unexpected bug must also be reported to someone
            self._note(f"Unexpected error: {type(error).__name__}")
            return self._unclear() if payment_sent else self._close(
                "failed", "Something went wrong before any refund was sent.")

    # ---------- Trying ----------

    def _with_retries(self, name, action, check=None):
        """Try up to MAX_ATTEMPTS times. Returns True once it has worked.

        After a timeout, `check` asks the service whether it worked after all.
        """
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                action()
                if attempt > 1:
                    self._note(f"{name}, attempt {attempt}: worked.")
                return True
            except (ServiceUnavailable, ServiceTimeout) as error:
                self._note(f"{name}, attempt {attempt}: {error}.")
                if isinstance(error, ServiceTimeout) and check and check():
                    self._note("The service confirms that it went through.")
                    return True
            if attempt < MAX_ATTEMPTS:
                wait = WAIT_SECONDS[attempt - 1]
                self._note(f"Waited {wait} seconds.")
                time.sleep(wait)
        return False

    def _pay(self):
        """Every attempt uses the same key, so the provider can pay at most once."""
        return self._with_retries(
            "Refund",
            lambda: self.services.pay_refund(self.key, self.order_id, self.approval["amount_paise"]),
            check=lambda: self.services.was_paid(self.key))

    # ---------- Finishing ----------

    def _succeed(self):
        with connect(self.path) as conn:
            conn.execute("UPDATE refunds SET status = 'succeeded' WHERE order_id = ?", (self.order_id,))
            log(conn, self.order_id, "refund_succeeded", amount_paise=self.approval["amount_paise"])
        money = format_rupees(self.approval["amount_paise"])
        done = f"The shipment was cancelled and {money}" if self.cancelling else money
        return _outcome(self.approval, "succeeded", f"{done} was refunded for {self.order_id}.",
                        steps=self.steps)

    def _undo(self):
        """The refund did not go through. Block it for good, then reverse the cancellation.

        The order matters. Restoring the shipment while a slow refund could still arrive
        might give the customer both the item and the money.
        """
        if self._shipment() == "cancelled":
            self.steps.insert(0, "The shipment was cancelled.")     # it happened first
        if not self.services.void_payment(self.key):
            self._note("The service confirms that it went through.")
            return self._succeed()
        self._note("The refund was blocked, so it cannot be paid later.")
        if self._shipment() != "cancelled":
            return self._close("failed", "The refund could not be completed. No money was sent.")
        if self._with_retries("Shipment restore",
                              lambda: self.services.restore_shipment(self.order_id)):
            self._set_shipment("in_transit" if self._was_dispatched() else "pending")
            self._note("The shipment was restored.")
            return self._close("failed", "The refund could not be completed. No money was sent, and the "
                                         "shipment was restored, so the order is still active.")
        return self._close("failed", "The refund could not be completed. No money was sent, but the "
                                     "shipment is still cancelled and could not be restored.")

    def _unclear(self):
        """Nobody knows whether the money moved, so a person must look. Nothing is undone."""
        shipment = "The shipment was cancelled. " if self._shipment() == "cancelled" else ""
        return self._close("unknown", f"{shipment}The refund is not confirmed. Do not pay it again "
                                      "until the team has checked.")

    def _close(self, status, summary):
        """Save the honest state and open a ticket."""
        with connect(self.path) as conn:
            conn.execute("UPDATE refunds SET status = ? WHERE order_id = ?", (status, self.order_id))
            log(conn, self.order_id, f"refund_{status}", summary=summary)
            ticket = escalate(conn, self.order_id, f"refund_{status}", summary)
        return _outcome(self.approval, status, f"{summary} Ticket #{ticket} is open for the team.",
                        steps=self.steps)

    # ---------- Small helpers ----------

    def _note(self, text):
        self.steps.append(text)
        with connect(self.path) as conn:
            log(conn, self.order_id, "recovery_step", text=text)

    def _shipment(self):
        with connect(self.path) as conn:
            return conn.execute("SELECT status FROM shipments WHERE order_id = ?",
                                (self.order_id,)).fetchone()["status"]

    def _was_dispatched(self):
        with connect(self.path) as conn:
            return conn.execute("SELECT dispatched_on FROM shipments WHERE order_id = ?",
                                (self.order_id,)).fetchone()["dispatched_on"] is not None

    def _set_shipment(self, status):
        with connect(self.path) as conn:
            conn.execute("UPDATE shipments SET status = ? WHERE order_id = ?", (status, self.order_id))
            log(conn, self.order_id, f"shipment_{status}")


def recover_interrupted(path=None):
    """Settle refunds that were still running when the app last stopped.

    Called once at startup, before any new click can arrive.
    """
    with connect(path) as conn:
        stuck = conn.execute("""
            SELECT a.* FROM refunds r JOIN approvals a ON a.id = r.approval_id
            WHERE r.status = 'processing'""").fetchall()
    outcomes = []
    for approval in stuck:
        execution = _Execution(approval, path)
        execution._note("The app stopped during this refund.")
        try:
            outcomes.append(execution._undo())
        except Exception:
            outcomes.append(execution._unclear())
    return outcomes
