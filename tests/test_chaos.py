"""Checks retries, recovery and honest reports when outside services fail."""
import pytest

from app import refunds
from app.db import connect
from app.gateways import Services, ServiceTimeout, ServiceUnavailable
from app.refunds import MAX_ATTEMPTS, confirm_refund, recover_interrupted
from tests.test_refunds import one, payments, propose


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """Record the waits instead of really waiting."""
    seen = []
    monkeypatch.setattr(refunds.time, "sleep", seen.append)
    return seen


def click(db, approval, chaos=True):
    return confirm_refund(approval.approval_id, approval.idempotency_key, db, chaos)


def shipment(db, order_id):
    return one(db, "SELECT status FROM shipments WHERE order_id = ?", order_id)


def refund_status(db, order_id):
    return one(db, "SELECT status FROM refunds WHERE order_id = ?", order_id)


def tickets(db, order_id):
    return one(db, "SELECT COUNT(*) FROM escalations WHERE order_id = ?", order_id)


def fail(error, times=99):
    """A service call that fails the first `times` times."""
    calls = []

    def call(self, *args):
        calls.append(args)
        if len(calls) <= times:
            raise error
    call.calls = calls
    return call


# ---------- The two fixed Chaos Mode orders ----------

def test_temporary_503_is_retried_and_pays_once(db, waits):
    approval = propose(db, "ORD-5001").approval
    outcome = click(db, approval)
    assert outcome.status == "succeeded"
    assert waits == [0.5, 1.0]
    assert payments(db, "ORD-5001") == 1
    assert sum("503" in step for step in outcome.steps) == 2
    assert click(db, approval).replayed and payments(db, "ORD-5001") == 1


def test_timeout_after_cancelling_restores_the_shipment(db, waits):
    approval = propose(db, "ORD-5002", "cancel").approval
    outcome = click(db, approval)
    assert outcome.status == "failed"
    assert "No money was sent" in outcome.message and "restored" in outcome.message
    assert "Ticket #" in outcome.message
    assert len(waits) == MAX_ATTEMPTS - 1
    assert outcome.steps[0] == "The shipment was cancelled."
    assert outcome.steps[-1] == "The shipment was restored."
    assert payments(db, "ORD-5002") == 0
    assert shipment(db, "ORD-5002") == "in_transit"
    assert tickets(db, "ORD-5002") == 1


def test_a_slow_payment_cannot_arrive_after_the_shipment_is_restored(db):
    approval = propose(db, "ORD-5002", "cancel").approval
    click(db, approval)
    with pytest.raises(ValueError, match="voided"):
        Services(path=db).pay_refund(approval.idempotency_key, "ORD-5002", approval.amount_paise)
    assert payments(db, "ORD-5002") == 0


def test_after_a_failure_a_new_request_goes_to_a_person(db):
    click(db, propose(db, "ORD-5002", "cancel").approval)
    again = propose(db, "ORD-5002", "cancel")
    assert again.approval is None and again.escalation_id


@pytest.mark.parametrize("order_id, request_type", [("ORD-5001", "change_of_mind"), ("ORD-5002", "cancel")])
def test_chaos_orders_work_normally_with_chaos_off(db, waits, order_id, request_type):
    outcome = click(db, propose(db, order_id, request_type).approval, chaos=False)
    assert (outcome.status, outcome.steps, waits) == ("succeeded", [], [])


def test_chaos_mode_does_not_affect_other_orders(db):
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert (outcome.status, outcome.steps) == ("succeeded", [])


# ---------- Harder cases ----------

def test_timeout_when_the_money_did_go_through(db, monkeypatch):
    """The answer was lost, but the payment worked. It must not be paid again or undone."""
    real, calls = Services.pay_refund, []

    def pays_then_times_out(self, *args):
        calls.append(args)
        real(self, *args)
        raise ServiceTimeout("no answer")
    monkeypatch.setattr(Services, "pay_refund", pays_then_times_out)
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert outcome.status == "succeeded"
    assert len(calls) == 1 and payments(db, "ORD-1011") == 1
    assert shipment(db, "ORD-1011") == "cancelled"


def test_payment_found_only_at_the_last_moment(db, monkeypatch):
    """The provider says "not paid" at first, but the slow request lands before it is blocked."""
    real = Services.pay_refund
    monkeypatch.setattr(Services, "was_paid", lambda self, key: False)

    def slow(self, *args):
        if self.pay_calls == MAX_ATTEMPTS - 1:
            real(self, *args)
        self.pay_calls += 1
        raise ServiceTimeout("no answer")
    monkeypatch.setattr(Services, "pay_refund", slow)
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert outcome.status == "succeeded"
    assert payments(db, "ORD-1011") == 1 and shipment(db, "ORD-1011") == "cancelled"


def test_unclear_payment_is_never_undone_or_retried(db, monkeypatch):
    monkeypatch.setattr(Services, "pay_refund", fail(ServiceTimeout("no answer")))
    monkeypatch.setattr(Services, "void_payment", fail(ServiceTimeout("no answer")))
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert outcome.status == "unknown" and "not confirmed" in outcome.message
    assert shipment(db, "ORD-1011") == "cancelled"      # not restored, as the money may have moved
    assert tickets(db, "ORD-1011") == 1
    assert propose(db, "ORD-1011", "cancel").approval is None


def test_carrier_down_means_no_refund_is_sent(db, monkeypatch):
    carrier = fail(ServiceUnavailable("503"))
    monkeypatch.setattr(Services, "cancel_shipment", carrier)
    outcome = click(db, propose(db, "ORD-1011", "cancel").approval)
    assert outcome.status == "failed" and "No refund was sent" in outcome.message
    assert len(carrier.calls) == MAX_ATTEMPTS
    assert payments(db, "ORD-1011") == 0
    assert shipment(db, "ORD-1011") == "in_transit"
    assert tickets(db, "ORD-1011") == 1


def test_failed_restore_is_reported(db, monkeypatch):
    monkeypatch.setattr(Services, "restore_shipment", fail(ServiceUnavailable("503")))
    outcome = click(db, propose(db, "ORD-5002", "cancel").approval)
    assert "still cancelled and could not be restored" in outcome.message
    assert shipment(db, "ORD-5002") == "cancelled" and tickets(db, "ORD-5002") == 1


def test_unexpected_bug_is_also_reported(db, monkeypatch):
    monkeypatch.setattr(Services, "pay_refund", fail(RuntimeError("bug")))
    outcome = click(db, propose(db, "ORD-1003").approval)
    assert outcome.status == "unknown" and tickets(db, "ORD-1003") == 1


# ---------- The app stops in the middle ----------

class PowerCut(BaseException):
    """Not a normal Exception, so the code cannot catch it, just like a real crash."""


@pytest.mark.parametrize("paid_first, status, truck", [
    (False, "failed", "in_transit"), (True, "succeeded", "cancelled")])
def test_restart_settles_an_interrupted_refund(db, monkeypatch, paid_first, status, truck):
    real = Services.pay_refund

    def crash(self, *args):
        if paid_first:
            real(self, *args)
        raise PowerCut
    monkeypatch.setattr(Services, "pay_refund", crash)
    with pytest.raises(PowerCut):
        click(db, propose(db, "ORD-1011", "cancel").approval)
    assert refund_status(db, "ORD-1011") == "processing"

    recover_interrupted(db)
    assert refund_status(db, "ORD-1011") == status
    assert shipment(db, "ORD-1011") == truck
    assert payments(db, "ORD-1011") == int(paid_first)
    assert recover_interrupted(db) == []
