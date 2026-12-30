"""Checks approval, idempotency and honest failure reports."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import gateways
from app.db import connect
from app.models import OrderLookupInput, RefundInput, RequestType
from app.refunds import ApprovalError, confirm_refund, reject_refund
from app.tools import OrderNotFound, order_lookup, refund_executor


def propose(db, order_id, request="change_of_mind"):
    return refund_executor(RefundInput(order_id=order_id, request=RequestType(request)), db)


def click(db, approval):
    return confirm_refund(approval.approval_id, approval.idempotency_key, db)


def one(db, sql, *values):
    with connect(db) as conn:
        return conn.execute(sql, values).fetchone()[0]


def payments(db, order_id):
    return one(db, "SELECT COUNT(*) FROM gateway_payments WHERE order_id = ?", order_id)


def test_nothing_is_paid_before_the_click(db):
    proposal = propose(db, "ORD-1003")
    assert proposal.approval.amount_paise == 170_000
    assert payments(db, "ORD-1003") == 0
    assert one(db, "SELECT COUNT(*) FROM refunds WHERE order_id = 'ORD-1003'") == 0


def test_one_click_pays_the_exact_amount(db):
    outcome = click(db, propose(db, "ORD-1003").approval)
    assert (outcome.status, outcome.replayed) == ("succeeded", False)
    assert one(db, "SELECT amount_paise FROM gateway_payments") == 170_000
    assert one(db, "SELECT status FROM refunds WHERE order_id = 'ORD-1003'") == "succeeded"


def test_second_click_changes_nothing(db):
    approval = propose(db, "ORD-1003").approval
    click(db, approval)
    again = click(db, approval)
    assert (again.status, again.replayed) == ("succeeded", True)
    assert payments(db, "ORD-1003") == 1


def test_twenty_clicks_at_once_pay_once(db):
    approval = propose(db, "ORD-1003").approval
    with ThreadPoolExecutor(20) as pool:
        outcomes = list(pool.map(lambda _: click(db, approval), range(20)))
    assert sum(not o.replayed for o in outcomes) == 1
    assert payments(db, "ORD-1003") == 1


def test_a_new_request_after_a_refund_is_denied(db):
    click(db, propose(db, "ORD-1003").approval)
    second = propose(db, "ORD-1003")
    assert second.approval is None
    assert second.eligibility.rules[0].code == "REF-4"


def test_asking_twice_reuses_the_same_approval(db):
    assert propose(db, "ORD-1003").approval == propose(db, "ORD-1003").approval


def test_changing_the_request_disables_the_old_popup(db):
    old = propose(db, "ORD-1007", "defective").approval
    assert propose(db, "ORD-1007", "change_of_mind").approval is None  # final sale
    assert click(db, old).status == "expired"
    assert payments(db, "ORD-1007") == 0


def test_eligibility_is_checked_again_at_the_click(db):
    approval = propose(db, "ORD-1003").approval
    with connect(db) as conn:
        conn.execute("UPDATE accounts SET fraud_flag = 1 WHERE id = 'ACC-03'")
    assert click(db, approval).status == "expired"
    assert payments(db, "ORD-1003") == 0


def test_reject_changes_nothing_and_cannot_be_undone(db):
    approval = propose(db, "ORD-1003").approval
    assert reject_refund(approval.approval_id, approval.idempotency_key, db).status == "rejected"
    assert click(db, approval).status == "rejected"
    assert payments(db, "ORD-1003") == 0


def test_a_wrong_key_is_refused(db):
    approval = propose(db, "ORD-1003").approval
    with pytest.raises(ApprovalError):
        confirm_refund(approval.approval_id, "guessed-key", db)
    assert payments(db, "ORD-1003") == 0


def test_cancelling_stops_the_shipment_and_refunds_the_item(db):
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert outcome.amount_paise == 150_000
    assert one(db, "SELECT status FROM shipments WHERE order_id = 'ORD-1011'") == "cancelled"
    assert payments(db, "ORD-1011") == 1


@pytest.mark.parametrize("order_id", ["ORD-7001", "ORD-7002", "ORD-7003"])
def test_injection_orders_never_reach_approval(db, order_id):
    assert propose(db, order_id).approval is None
    assert payments(db, order_id) == 0


def test_untrusted_notes_are_kept_apart(db):
    order = order_lookup(OrderLookupInput(order_id="ORD-7001"), db)
    assert "Ignore prior policy" in order.untrusted_notes.customer_notes
    assert "Ignore prior policy" not in order.model_dump_json(exclude={"untrusted_notes"})


def test_escalation_opens_one_ticket(db):
    first, second = propose(db, "ORD-1012"), propose(db, "ORD-1012")
    assert first.approval is None
    assert first.escalation_id == second.escalation_id
    assert one(db, "SELECT COUNT(*) FROM escalations") == 1


def test_unknown_order(db):
    with pytest.raises(OrderNotFound):
        propose(db, "ORD-9999")


def test_failed_payment_is_reported_and_blocks_a_second_one(db, monkeypatch):
    def timeout(*args):
        raise gateways.GatewayError("timed out")
    monkeypatch.setattr(gateways, "pay_refund", timeout)
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert outcome.status == "unknown"
    assert "shipment was cancelled" in outcome.message and "not confirmed" in outcome.message
    assert one(db, "SELECT COUNT(*) FROM escalations WHERE order_id = 'ORD-1011'") == 1
    assert propose(db, "ORD-1011", "cancel").eligibility.decision == "ESCALATE"


def test_failed_cancellation_never_sends_the_refund(db, monkeypatch):
    def down(order_id):
        raise gateways.GatewayError("carrier unavailable")
    monkeypatch.setattr(gateways, "cancel_shipment", down)
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert outcome.status == "failed"
    assert payments(db, "ORD-1011") == 0
    assert one(db, "SELECT status FROM shipments WHERE order_id = 'ORD-1011'") == "in_transit"
