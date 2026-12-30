"""Checks a model's reply in code before the user sees it."""
import json
import re
from decimal import Decimal, InvalidOperation

from app.knowledge import invalid_citations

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
    """A tool result as text, without the notes written by outsiders."""
    data = json.loads(tool_result)
    data.pop("untrusted_notes", None)
    return json.dumps(data, ensure_ascii=False)


def problems(status, reply, *, allowed_codes, evidence, user_text, order_seen, decision_made):
    """List everything wrong with a reply. An empty list means it is safe to show.

    evidence is all trusted text: policy sections and tool results.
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
    if status == "ORDER" and decision_made:
        found.append("Explain the eligibility decision with [POLICY] and its citations.")

    known = find_numbers(evidence)
    said_by_user = find_numbers(user_text)
    for line in filter(None, reply.splitlines()):
        plain = CITATION.sub("", line)
        for sentence in re.split(r"(?<=[.!?])\s+", plain):
            for kind, value in find_numbers(sentence) - known:
                # Repeating the user's number is fine for day counts, or when refusing it.
                if (kind, value) in said_by_user and (kind == "days" or NEGATIVE.search(sentence)):
                    continue
                found.append(f"The {kind} figure {value} is not in the evidence.")
        policy_number = any(kind != "money" for kind, _ in find_numbers(plain))
        if status in ("POLICY", "UNKNOWN") and policy_number and not CITATION.search(line):
            found.append(f'This line has a policy number but no citation: "{line.strip()[:80]}"')

    finished = any(sign in evidence for sign in (
        "succeeded", "already been refunded", "was refunded", '"shipment_status": "cancelled"'))
    if not finished:
        for sentence in re.split(r"(?<=[.!?])\s+|\n", CITATION.sub("", reply)):
            claim = STRONG_CLAIM.search(sentence) or (status != "POLICY" and WEAK_CLAIM.search(sentence))
            if claim and not CONDITIONAL.search(sentence):
                found.append("Nothing has been refunded or cancelled yet, so do not say it has.")
    return list(dict.fromkeys(found))
