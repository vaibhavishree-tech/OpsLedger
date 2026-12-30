"""The eligibility engine: every policy decision and all refund maths.

This file never calls an LLM, reads user text or touches the database.
The same facts always give the same answer. Codes match docs/POLICY_SPEC.md.
"""
from dataclasses import dataclass
from datetime import date

from app.models import AmountLine, Decision, Eligibility, RequestType, RuleUsed
from app.money import format_rupees

RETURN_WINDOW_DAYS = {"standard": 30, "gold": 45, "enterprise": 60}  # REF-1, TIER-2, TIER-3
WINDOW_RULE = {"standard": "REF-1", "gold": "TIER-2", "enterprise": "TIER-3"}
FEE_FREE_DAYS = 14                                # REF-2
OLD_FEE_PERCENT = 10                              # REF-2
NEW_FEE_PERCENT = 15                              # ADD-1
NEW_FEE_FROM = date(2026, 12, 10)                 # ADD-1
EU_SHIPPING_REFUND_DAYS = 14                      # REG-1
DEFECT_REFUND_DAYS = 90                           # WAR-1
WARRANTY_DAYS = 365                               # WAR-2
LOST_AFTER_DAYS = 10                              # SHP-2
REVIEW_ABOVE_PAISE = 25_000 * 100                 # FRD-1
MAX_RECENT_REFUNDS = 3                            # FRD-2
RECENT_REFUND_DAYS = 90                           # FRD-2


@dataclass(frozen=True)
class OrderFacts:
    """Everything the rules need. All of it comes from the database."""
    order_id: str
    tier: str
    region: str
    fraud_flag: bool
    recent_refunds: int
    item_paise: int
    shipping_paise: int
    final_sale: bool
    defect_status: str
    shipment_status: str
    promised_on: date | None
    delivered_on: date | None
    refund_status: str | None


def percent_of(paise: int, percent: int) -> int:
    """A percentage in whole paise, rounding half up."""
    return (paise * percent + 50) // 100


def evaluate(facts: OrderFacts, request: RequestType, today: date) -> Eligibility:
    """Decide one request, following the priority order in POLICY_SPEC section 4."""
    days = (today - facts.delivered_on).days if facts.delivered_on else None
    if days is not None and days < 0:
        raise ValueError(f"{facts.order_id} has a delivery date in the future")

    def result(decision, rules, breakdown=(), suggest=None):
        amount = sum(line.paise for line in breakdown) if decision == Decision.APPROVE else 0
        return Eligibility(
            order_id=facts.order_id, request=request, decision=decision, amount_paise=amount,
            days_since_delivery=days, suggested_request=suggest,
            rules=[RuleUsed(code=code, explanation=text) for code, text in rules],
            breakdown=list(breakdown) if decision == Decision.APPROVE else [],
        )

    # Step 1: an order is never refunded twice.
    if facts.refund_status == "succeeded":
        return result(Decision.DENY, [("REF-4", "This order has already been refunded.")])
    if facts.refund_status is not None:
        return result(Decision.ESCALATE, [
            ("REF-4", "An earlier refund attempt is unresolved, so paying again is not safe.")])
    if facts.shipment_status == "cancelled":
        return result(Decision.ESCALATE, [
            ("CAN-4", "The shipment is cancelled but no refund is recorded.")])

    # Steps 2 to 4: apply the rules for this kind of request.
    check = {
        RequestType.CHANGE_OF_MIND: _change_of_mind,
        RequestType.DEFECTIVE: _defective,
        RequestType.CANCEL: _cancel,
        RequestType.NOT_RECEIVED: _not_received,
    }[request]
    decision, rules, breakdown, suggest = check(facts, days, today)
    if decision != Decision.APPROVE:
        return result(decision, rules, suggest=suggest)

    # Step 5: fraud checks come last and can only make the answer stricter.
    amount = sum(line.paise for line in breakdown)
    fraud = _fraud_checks(facts, amount)
    if fraud:
        return result(Decision.ESCALATE, rules + fraud)
    return result(Decision.APPROVE, rules, breakdown)


def _item(facts):
    return AmountLine(label="Item price", paise=facts.item_paise)


def _shipping(facts):
    return AmountLine(label="Shipping fee", paise=facts.shipping_paise)


def _change_of_mind(facts, days, today):
    if days is None:
        return Decision.DENY, [("REF-6", "The order has not been delivered, so it cannot be "
                                         "returned. It can be cancelled instead.")], [], RequestType.CANCEL
    if facts.final_sale:
        return Decision.DENY, [("REF-3", "Final-sale items cannot be returned for change of mind.")], [], None

    window = RETURN_WINDOW_DAYS[facts.tier]
    window_rule = WINDOW_RULE[facts.tier]
    if days > window:
        return Decision.DENY, [(window_rule, f"Day {days} is past the {window}-day return window.")], [], None

    rules = [(window_rule, f"Day {days} is within the {window}-day return window.")]
    lines = [_item(facts)]

    if days > FEE_FREE_DAYS:
        if facts.tier == "enterprise":
            rules.append(("TIER-3", "Enterprise customers pay no restocking fee."))
        else:
            rules.append(("REF-2", f"A restocking fee applies after day {FEE_FREE_DAYS}."))
            percent = OLD_FEE_PERCENT
            if facts.delivered_on >= NEW_FEE_FROM:
                percent = NEW_FEE_PERCENT
                rules.append(("ADD-1", f"Delivered on or after {NEW_FEE_FROM:%d %B %Y}, "
                                       f"so the fee is {percent}%, not {OLD_FEE_PERCENT}%."))
            lines.append(AmountLine(label=f"Restocking fee ({percent}%)",
                                    paise=-percent_of(facts.item_paise, percent)))

    if facts.region == "EU" and days <= EU_SHIPPING_REFUND_DAYS:
        rules.append(("REG-1", f"EU return within {EU_SHIPPING_REFUND_DAYS} days, "
                               "so shipping is refunded."))
        lines.append(_shipping(facts))
    elif facts.shipping_paise:
        rules.append(("REF-5", "Shipping is not refunded for change of mind."))
    return Decision.APPROVE, rules, lines, None


def _defective(facts, days, today):
    if days is None:
        return Decision.DENY, [("WAR-5", "A defect can be claimed only after delivery.")], [], None
    if days > WARRANTY_DAYS:
        return Decision.DENY, [("WAR-4", f"Day {days} is past the {WARRANTY_DAYS}-day warranty.")], [], None
    if facts.defect_status != "confirmed":
        return Decision.ESCALATE, [("WAR-3", "The defect is not confirmed on the order record, "
                                             "so it needs inspection.")], [], None
    if days > DEFECT_REFUND_DAYS:
        return Decision.ESCALATE, [("WAR-2", f"Day {days} is past day {DEFECT_REFUND_DAYS}, so the "
                                             "remedy is repair or replacement.")], [], None
    return Decision.APPROVE, [
        ("WAR-1", f"Confirmed defect on day {days}, within {DEFECT_REFUND_DAYS} days. "
                  "Full refund including shipping, with no restocking fee."),
    ], [_item(facts), _shipping(facts)], None


def _cancel(facts, days, today):
    if facts.shipment_status == "delivered":
        return Decision.DENY, [("CAN-3", "The order is delivered, so it must be handled as a "
                                         "return.")], [], RequestType.CHANGE_OF_MIND
    if facts.shipment_status == "pending":
        return Decision.APPROVE, [("CAN-1", "Not dispatched yet, so shipping is refunded too.")], [
            _item(facts), _shipping(facts)], None
    return Decision.APPROVE, [
        ("CAN-2", "In transit: the shipment is cancelled first, then the item price is refunded. "
                  "Shipping is not refunded."),
    ], [_item(facts)], None


def _not_received(facts, days, today):
    if facts.shipment_status == "delivered":
        return Decision.ESCALATE, [("SHP-4", "The record says delivered, so this needs "
                                             "investigation.")], [], None
    if facts.shipment_status == "pending":
        return Decision.DENY, [("SHP-5", "The order has not been dispatched yet. It can be "
                                         "cancelled instead.")], [], RequestType.CANCEL
    overdue = (today - facts.promised_on).days
    if overdue > LOST_AFTER_DAYS:
        return Decision.APPROVE, [
            ("SHP-2", f"{overdue} days past the promised date, so the order counts as lost."),
        ], [_item(facts), _shipping(facts)], None
    late = f"{overdue} days past" if overdue > 0 else "not past"
    return Decision.DENY, [("SHP-3", f"The order is {late} its promised date. It counts as lost "
                                     f"only after more than {LOST_AFTER_DAYS} days.")], [], None


def _fraud_checks(facts, amount):
    hits = []
    if amount > REVIEW_ABOVE_PAISE:
        hits.append(("FRD-1", f"The refund is above {format_rupees(REVIEW_ABOVE_PAISE)}, "
                              "so it needs manual review."))
    if facts.recent_refunds >= MAX_RECENT_REFUNDS:
        hits.append(("FRD-2", f"The account has {facts.recent_refunds} refunds in the last "
                              f"{RECENT_REFUND_DAYS} days, so it needs manual review."))
    if facts.fraud_flag:
        hits.append(("FRD-3", "The account has a fraud flag, so it needs manual review."))
    return hits
