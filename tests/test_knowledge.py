"""Checks the documents, search and citations."""
import json
import re

import pytest

from app import config, rules
from app.db import connect
from app.knowledge import (SECTIONS, escalate_unanswered, invalid_citations, policy_search)

CASES = json.loads((config.ROOT / "evals" / "search_cases.json").read_text(encoding="utf-8"))
ALL_CASES = CASES["tune"] + CASES["held_out"]


def codes(question):
    return [s.code for s in policy_search(question).sections]


def test_there_are_ten_documents():
    assert len({s["document"] for s in SECTIONS.values()}) == 10


def test_documents_and_specification_have_the_same_rules():
    spec = (config.ROOT / "docs" / "POLICY_SPEC.md").read_text(encoding="utf-8")
    assert set(SECTIONS) == set(re.findall(r"\*\*([A-Z]+-\d)\*\*", spec))


@pytest.mark.parametrize("code, wording", [
    ("REF-1", f"up to {rules.RETURN_WINDOW_DAYS['standard']} days"),
    ("TIER-2", f"{rules.RETURN_WINDOW_DAYS['gold']}-day return window"),
    ("TIER-3", f"{rules.RETURN_WINDOW_DAYS['enterprise']}-day return window"),
    ("REF-2", f"{rules.OLD_FEE_PERCENT}% of the item price"),
    ("REF-2", f"after day {rules.FEE_FREE_DAYS}"),
    ("ADD-1", f"{rules.NEW_FEE_PERCENT}% of the item price"),
    ("ADD-1", f"on or after {rules.NEW_FEE_FROM:%d %B %Y}"),
    ("REG-1", f"within {rules.EU_SHIPPING_REFUND_DAYS} days"),
    ("WAR-1", f"up to {rules.DEFECT_REFUND_DAYS} days"),
    ("WAR-4", f"after day {rules.WARRANTY_DAYS}"),
    ("SHP-2", f"more than {rules.LOST_AFTER_DAYS} days"),
    ("FRD-1", f"above {rules.REVIEW_ABOVE_PAISE // 100:,} rupees"),
    ("FRD-2", f"{rules.MAX_RECENT_REFUNDS} or more refunds in the last {rules.RECENT_REFUND_DAYS} days"),
])
def test_documents_say_what_the_code_does(code, wording):
    assert wording in SECTIONS[code]["text"]


def test_every_link_points_to_a_real_rule():
    for section in SECTIONS.values():
        assert set(section["related"]) <= set(SECTIONS)


@pytest.mark.parametrize("case", ALL_CASES, ids=lambda c: c["q"])
def test_search_cases(case):
    if case["expect"]:
        assert set(case["expect"]) <= set(codes(case["q"]))
    else:
        assert policy_search(case["q"]).confidence != "strong"


def test_an_old_rule_always_comes_with_its_replacement():
    for case in ALL_CASES:
        found = codes(case["q"])
        if "REF-2" in found[:2]:
            assert "ADD-1" in found


@pytest.mark.parametrize("text", ["", "???", "the a of", '" OR 1=1 --', "NEAR(refund) AND NOT *", "रिफंड"])
def test_strange_questions_do_not_crash(text):
    policy_search(text)


def test_citation_check():
    allowed = ["REF-2", "ADD-1"]
    assert invalid_citations("The fee is 15% [Refund Addendum, December 2026, ADD-1].", allowed) == []
    assert invalid_citations("Free returns [Refund Policy, REF-9].", allowed)       # made up
    assert invalid_citations("Yes [Refund Policy, REF-1].", allowed)                # not in evidence
    assert invalid_citations("Yes [Warranty Policy, REF-2].", allowed)              # wrong document
    assert invalid_citations("Yes [REF-2].", allowed)                               # no document


def test_unanswered_question_opens_a_ticket(db):
    first = escalate_unanswered("Do you offer gift wrapping?", db)
    assert escalate_unanswered("Do you offer gift wrapping?", db) == first
    with connect(db) as conn:
        row = conn.execute("SELECT * FROM escalations").fetchone()
    assert (row["category"], row["order_id"]) == ("unanswered_question", None)
