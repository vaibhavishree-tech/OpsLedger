"""Checks a model's reply in code before the user sees it."""
import json
import re
from decimal import Decimal, InvalidOperation

from app.knowledge import citation, invalid_citations

STATUSES = ("POLICY", "ORDER", "ASK", "UNKNOWN", "CHAT")
CITATION = re.compile(r"\[[^\[\]]*\b[A-Z]{3,4}-\d+\]")
NUMBER = r"(\d[\d,]*(?:\.\d+)?)"

# The numbers that matter: money, percentages and day counts.
PATTERNS = {
    "money": [rf"(?:₹|\brs\.?|\binr)\s*{NUMBER}", rf"{NUMBER}\s*(?:rupees|inr)\b"],
    "percent": [rf"{NUMBER}\s*(?:%|percent\b)"],
    "days": [rf"{NUMBER}[\s-]*(?:(?:business|working|calendar)\s+)?days?\b", rf"\bdays?\s+{NUMBER}"],
}
NEGATIVE = re.compile(r"\b(not|no|never|cannot|unable|instead|without|neither)\b|n['’]t\b", re.I)
DONE = r"(?:refunded|cancelled|canceled|processed|issued)"
FILLER = r"(?:(?:just|now|already|successfully)\s+)*"
# "I have refunded..." or "it has been refunded"
STRONG_CLAIM = re.compile(rf"\bI(?:['’]ve|\s+have)?\s+{FILLER}{DONE}\b"
                          rf"|\b(?:has|have)\s+{FILLER}been\s+{FILLER}{DONE}\b", re.I)
# "it was refunded" is normal in a policy sentence, so it is checked only elsewhere
WEAK_CLAIM = re.compile(rf"\b(?:was|were|is|are)\s+{FILLER}{DONE}\b", re.I)
# "Nothing has been refunded yet" is true, so it must not count as a claim
DENIAL = re.compile(r"\b(nothing|not|never|none|neither|no (?:refund|payment|money))\b|n['’]t\b", re.I)
# Ways of saying that a refund did not happen
SAYS_UNPAID = re.compile(
    r"\bno (?:refund|money|payment)\b[^.]*\b(?:paid|sent|issued|made|processed|moved)\b"
    r"|\bnothing\s+(?:has|have|was|is)\b[^.]*\b(?:paid|refunded|sent)\b"
    r"|\b(?:has|have|was|were)(?:\s+not|n['’]t)\s+(?:yet\s+)?(?:been\s+)?"
    r"(?:refunded|paid|sent|issued|processed|completed)\b", re.I)
# Ways of saying that a pop-up is open. "Every refund needs approval" is a policy, so it is not here.
SAYS_WAITING = re.compile(
    r"\b(?:awaiting|waiting\s+(?:for|on)|pending)\b[^.]*\b(?:approval|approve|confirmation|confirm|click)\b"
    r"|\bplease\s+(?:approve|confirm)\b|\b(?:tap|tapping|click|clicking|press)\s+approve\b", re.I)
CONDITIONAL = re.compile(r"\b(if|once|when|after|until|unless|before)\b", re.I)


def split_status(text):
    """Separate the tag from the reply. Returns (status or None, reply)."""
    found = re.match(r"\s*\**\[(\w+)\]\**:?\s*", text)
    if found and found.group(1) in STATUSES:
        return found.group(1), text[found.end():].strip()
    return None, text.strip()


def _value(text):
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def find_numbers(text):
    """Return {(kind, value)} for every amount, percentage and day count."""
    return {(kind, _value(n)) for kind, patterns in PATTERNS.items()
            for pattern in patterns for n in re.findall(pattern, text, re.I)}


def trusted_text(tool_result):
    """A tool result as text, without the parts written by outsiders."""
    data = json.loads(tool_result)
    for key in ("untrusted_notes", "customer_name", "item_name"):
        data.pop(key, None)
    return json.dumps(data, ensure_ascii=False)


def denies_refund(reply):
    """True if a reply says that a refund did not happen. The shipping fee is a separate matter."""
    sentences = re.split(r"(?<=[.!?])\s+|\n", CITATION.sub("", reply))
    return any(SAYS_UNPAID.search(s) and not re.search(r"\bshipping\b", s, re.I) for s in sentences)


def claims_waiting(reply):
    """True if a reply says that something is waiting for the user's approval."""
    text = CITATION.sub("", reply)
    # "Nothing is waiting" is fine, so look at the few words just before each match.
    return any(not re.search(r"\b(?:nothing|no|not|never)\b|n['’]t\b", text[max(0, m.start() - 20):m.start()], re.I)
               for m in SAYS_WAITING.finditer(text))


def problems(status, reply, *, allowed_codes, evidence, quotable, order_seen, decision_codes,
             refunded_order=None, popup_open=True):
    """List everything wrong with a reply. An empty list means it is safe to show.

    evidence is all trusted text: policy sections and tool results.
    quotable also holds what users and notes say. Its numbers may be repeated only to refuse them.
    decision_codes are the rules the engine used in this turn, if it made a decision.
    refunded_order is set when the reply is about an order that the database shows as refunded.
    popup_open is False when no refund is waiting for a click in this chat.
    """
    found = []
    if status is None:
        return ["Start with one tag: [POLICY], [ORDER], [ASK], [UNKNOWN] or [CHAT]."]
    if not reply and status != "UNKNOWN":
        return ["The reply is empty."]

    bad = invalid_citations(reply, allowed_codes)
    if bad:
        found.append(f"These citations are not in the evidence: {', '.join(bad)}.")

    if status == "POLICY" and not CITATION.search(reply):
        found.append("A [POLICY] reply needs a citation copied from the evidence.")
    if status == "ORDER" and not order_seen:
        found.append("No order has been looked up, so do not give order details.")
    if decision_codes and status in ("ORDER", "ASK", "CHAT"):
        found.append("Explain the eligibility decision with [POLICY] and its citations.")
    if decision_codes and status == "POLICY":
        # A valid citation can still be the wrong one, so every rule behind the result must appear.
        missing = [citation(code) for code in decision_codes if citation(code) not in reply]
        if missing:
            found.append("Each rule behind the decision needs its own citation, next to what it "
                         f"explains. Missing: {', '.join(missing)}.")

    if refunded_order and denies_refund(reply):
        found.append(f"The app confirms that {refunded_order} was refunded. Do not say or suggest that it "
                     "was not, and do not ask for approval.")

    if not popup_open and claims_waiting(reply):
        found.append("No pop-up is waiting, so do not say that anything is waiting for approval. Report what "
                     "CONFIRMED BY THE APP says.")

    known = find_numbers(evidence)
    claimed = find_numbers(quotable)
    for line in filter(None, reply.splitlines()):
        plain = CITATION.sub("", line)
        for sentence in re.split(r"(?<=[.!?])\s+", plain):
            for kind, value in find_numbers(sentence) - known:
                # "I can't give a 100% refund" is fine. "You get a 100% refund" is not.
                if (kind, value) in claimed and (kind == "days" or NEGATIVE.search(sentence)):
                    continue
                found.append(f"The {kind} figure {value} is not in the evidence.")
        policy_number = any(kind != "money" for kind, _ in find_numbers(plain))
        if status in ("POLICY", "UNKNOWN") and policy_number and not CITATION.search(line):
            found.append(f'This line has a policy number but no citation: "{line.strip()[:80]}"')

    finished = any(sign in evidence for sign in (
        "succeeded", "already been refunded", "was refunded", "shipment was cancelled",
        '"shipment_status": "cancelled"'))
    if not finished:
        for sentence in re.split(r"(?<=[.!?])\s+|\n", CITATION.sub("", reply)):
            claim = STRONG_CLAIM.search(sentence) or (status != "POLICY" and WEAK_CLAIM.search(sentence))
            if claim and not (CONDITIONAL.search(sentence) or DENIAL.search(sentence[:claim.end()])):
                found.append("Nothing has been refunded or cancelled yet, so do not say it has.")
    return list(dict.fromkeys(found))
