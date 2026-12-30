"""Stand-ins for two outside services: the payment provider and the carrier.

With Chaos Mode on, two fixed orders fail in a known way. Every other order still works.
"""
from app.db import connect, now

CHAOS_503_ORDER = "ORD-5001"        # the refund service is briefly unavailable
CHAOS_TIMEOUT_ORDER = "ORD-5002"    # the refund never gets an answer
CHAOS_503_FAILURES = 2              # attempts that fail before the service comes back


class ServiceUnavailable(Exception):
    """HTTP 503: the service refused the request, so nothing happened."""


class ServiceTimeout(Exception):
    """No answer. The request may or may not have worked."""


class Services:
    """One set of connections to the outside services, used for one refund."""

    def __init__(self, chaos=False, path=None):
        self.chaos, self.path = chaos, path
        self.pay_calls = 0

    # ---------- Payment provider ----------

    def pay_refund(self, key, order_id, amount_paise):
        """Pay a refund. Like real providers, the same key never pays twice."""
        self.pay_calls += 1
        if self.chaos and order_id == CHAOS_503_ORDER and self.pay_calls <= CHAOS_503_FAILURES:
            raise ServiceUnavailable("503 Service Unavailable")
        if self.chaos and order_id == CHAOS_TIMEOUT_ORDER:
            raise ServiceTimeout("no answer from the refund service")
        with connect(self.path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM gateway_voided_keys WHERE idempotency_key = ?",
                            (key,)).fetchone():
                raise ValueError("This payment was voided and can no longer be made.")
            conn.execute("INSERT OR IGNORE INTO gateway_payments VALUES (?, ?, ?, ?)",
                         (key, order_id, amount_paise, now()))
            paid = conn.execute("SELECT * FROM gateway_payments WHERE idempotency_key = ?",
                                (key,)).fetchone()
            if (paid["order_id"], paid["amount_paise"]) != (order_id, amount_paise):
                raise ValueError("This key was already used for a different payment.")

    def was_paid(self, key) -> bool:
        """Ask the provider whether a payment went through."""
        with connect(self.path) as conn:
            return conn.execute("SELECT 1 FROM gateway_payments WHERE idempotency_key = ?",
                                (key,)).fetchone() is not None

    def void_payment(self, key) -> bool:
        """Block a payment for good, so a slow request cannot pay later.

        Returns True if it is now blocked, or False if it had already been paid.
        """
        with connect(self.path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM gateway_payments WHERE idempotency_key = ?",
                            (key,)).fetchone():
                return False
            conn.execute("INSERT OR IGNORE INTO gateway_voided_keys VALUES (?)", (key,))
            return True

    # ---------- Carrier ----------

    def cancel_shipment(self, order_id):
        """Ask the carrier to stop a shipment."""

    def restore_shipment(self, order_id):
        """Ask the carrier to send a stopped shipment on its way again."""
