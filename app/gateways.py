"""Stand-ins for two outside services: the payment provider and the carrier.

They always work for now. Chaos Mode will make them fail in a later phase.
"""
from app.db import connect, now


class GatewayError(Exception):
    """An outside service failed or did not answer."""


def pay_refund(key, order_id, amount_paise, path=None):
    """Pay a refund. Like real providers, the same key never pays twice."""
    with connect(path) as conn:
        conn.execute("INSERT OR IGNORE INTO gateway_payments VALUES (?, ?, ?, ?)",
                     (key, order_id, amount_paise, now()))
        paid = conn.execute("SELECT * FROM gateway_payments WHERE idempotency_key = ?",
                            (key,)).fetchone()
    if (paid["order_id"], paid["amount_paise"]) != (order_id, amount_paise):
        raise GatewayError("This key was already used for a different payment.")


def cancel_shipment(order_id):
    """Ask the carrier to stop a shipment."""
