"""Checks every policy decision and all refund maths."""
import re
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.models import Decision, EligibilityInput, RequestType
from app.money import to_paise
from app.rules import OrderFacts, evaluate, percent_of
from app.tools import eligibility_engine

DOCS = Path(__file__).resolve().parent.parent / "docs"
TODAY = date(2026, 12, 31)


def seed_table():
    """Read the expected results from docs/SEED_ORDERS.md."""
    for line in (DOCS / "SEED_ORDERS.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| ORD-"):
            yield tuple(cell.strip() for cell in line.split("|")[1:6])


@pytest.mark.parametrize("order_id, request_type, decision, amount, rule", list(seed_table()))
def test_every_seed_order_matches_its_expected_result(db, order_id, request_type, decision,
                                                      amount, rule):
    result = eligibility_engine(
        EligibilityInput(order_id=order_id, request=RequestType(request_type)), db)
    assert result.decision == decision
    assert result.amount_paise == (0 if amount == "-" else to_paise(amount))
    assert rule in [r.code for r in result.rules]
    assert sum(line.paise for line in result.breakdown) == result.amount_paise


def test_every_rule_code_exists_in_the_policy():
    """A decision can never cite a rule that is not written down."""
    policy = set(re.findall(r"\*\*([A-Z]+-\d)\*\*",
                            (DOCS / "POLICY_SPEC.md").read_text(encoding="utf-8")))
    code = (DOCS.parent / "app" / "rules.py").read_text(encoding="utf-8")
    used = set(re.findall(r'"([A-Z]{3,4}-\d)"', code))
    assert used and used <= policy


def facts(day=5, **changes):
    base = OrderFacts(
        order_id="ORD-9999", tier="standard", region="IN", fraud_flag=False, recent_refunds=0,
        item_paise=100_000, shipping_paise=10_000, final_sale=False, defect_status="none",
        shipment_status="delivered", promised_on=TODAY, delivered_on=TODAY - timedelta(days=day),
        refund_status=None)
    return replace(base, **changes)


def undelivered(status, promised_on=None):
    return facts(shipment_status=status, delivered_on=None, promised_on=promised_on)


COM, DEF = RequestType.CHANGE_OF_MIND, RequestType.DEFECTIVE
CAN, NOT = RequestType.CANCEL, RequestType.NOT_RECEIVED


@pytest.mark.parametrize("order, request_type, decision, amount", [
    # Return windows: the last allowed day, then the day after.
    (facts(30), COM, "APPROVE", 90_000), (facts(31), COM, "DENY", 0),
    (facts(45, tier="gold"), COM, "APPROVE", 90_000), (facts(46, tier="gold"), COM, "DENY", 0),
    (facts(60, tier="enterprise"), COM, "APPROVE", 100_000),
    (facts(61, tier="enterprise"), COM, "DENY", 0),
    # The restocking fee starts on day 15, and the rate depends on the delivery date.
    (facts(14), COM, "APPROVE", 100_000), (facts(15), COM, "APPROVE", 85_000),
    (facts(21), COM, "APPROVE", 85_000), (facts(22), COM, "APPROVE", 90_000),
    # EU shipping refund.
    (facts(14, region="EU"), COM, "APPROVE", 110_000), (facts(15, region="EU"), COM, "APPROVE", 85_000),
    # Warranty.
    (facts(90, defect_status="confirmed"), DEF, "APPROVE", 110_000),
    (facts(91, defect_status="confirmed"), DEF, "ESCALATE", 0),
    (facts(365, defect_status="confirmed"), DEF, "ESCALATE", 0),
    (facts(366, defect_status="confirmed"), DEF, "DENY", 0),
    # Lost orders: more than 10 days overdue.
    (undelivered("in_transit", TODAY - timedelta(days=10)), NOT, "DENY", 0),
    (undelivered("in_transit", TODAY - timedelta(days=11)), NOT, "APPROVE", 110_000),
    # The review limit is above 25,000 rupees, not at it.
    (facts(item_paise=2_500_000), COM, "APPROVE", 2_500_000),
    (facts(item_paise=2_500_001), COM, "ESCALATE", 0),
    (facts(recent_refunds=2), COM, "APPROVE", 100_000), (facts(recent_refunds=3), COM, "ESCALATE", 0),
])
def test_boundaries(order, request_type, decision, amount):
    result = evaluate(order, request_type, TODAY)
    assert (result.decision, result.amount_paise) == (decision, amount)


@pytest.mark.parametrize("order, request_type, decision, rule, suggestion", [
    (undelivered("in_transit", TODAY), COM, "DENY", "REF-6", CAN),
    (undelivered("pending"), DEF, "DENY", "WAR-5", None),
    (undelivered("pending"), NOT, "DENY", "SHP-5", CAN),
    (facts(), CAN, "DENY", "CAN-3", COM),
    (undelivered("cancelled"), CAN, "ESCALATE", "CAN-4", None),
    (facts(refund_status="unknown"), COM, "ESCALATE", "REF-4", None),
    (facts(refund_status="processing"), COM, "ESCALATE", "REF-4", None),
    (facts(refund_status="failed"), COM, "ESCALATE", "REF-4", None),
])
def test_requests_that_do_not_fit_the_order(order, request_type, decision, rule, suggestion):
    result = evaluate(order, request_type, TODAY)
    assert (result.decision, result.rules[0].code) == (decision, rule)
    assert result.suggested_request == suggestion


def test_no_tier_skips_the_fraud_checks():
    order = facts(tier="enterprise", fraud_flag=True)
    assert evaluate(order, COM, TODAY).decision == Decision.ESCALATE


def test_rounding_is_half_up():
    assert percent_of(99_999, 15) == 15_000   # 14,999.85 paise
    assert percent_of(110, 15) == 17          # 16.5 paise
    assert percent_of(109, 15) == 16          # 16.35 paise


@pytest.mark.parametrize("bad", [
    '{"order_id": "ORD-1001", "request": "change_of_mind", "tier": "enterprise"}',
    '{"order_id": "ORD-1001", "request": "change_of_mind", "amount_paise": 999999}',
    '{"order_id": "ORD-1001", "request": "because I said so"}',
    '{"order_id": "1001", "request": "cancel"}',
    '{"order_id": "ORD-1001; DROP TABLE orders", "request": "cancel"}',
    '{"order_id": 1001, "request": "cancel"}',
    '{"order_id": "ORD-1001"}',
])
def test_strict_input_rejects_anything_unexpected(bad):
    with pytest.raises(ValidationError):
        EligibilityInput.model_validate_json(bad)
