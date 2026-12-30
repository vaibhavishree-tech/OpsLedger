"""Searches the policy documents and checks citations. No LLM is used here."""
import math
import re
import sqlite3
import threading
from pathlib import Path

from app import config
from app.db import connect, escalate
from app.models import PolicySection, SearchResult

POLICY_DIR = config.ROOT / "policies"
TOP_RESULTS = 4        # best matches from the search itself
EXPAND_FROM = 2        # add the related rules of this many best matches
STRONG_COVERAGE = 0.5  # at or above this, the documents clearly cover the question

# Words that say nothing about the topic of a question.
STOP_WORDS = set("""
    a about after all already also am an and any are as at back be because been before but by
    can could did do does doing don dont for from get gets getting give go going got had happen
    happens has have having he her hers him his how i if in into is it its just know like ll long
    many may me much must my need no not of off on once one or our out please re s same say says send
    sent she should so some something still t tell than that the their them then there these they
    thing this those to too two up us use ve want was way we were what when where which while who
    why will with without would yes yet you your
    two three four five six seven eight nine ten
""".split())

# Everyday words mapped to the words the policies use.
SYNONYMS = {
    "broken": ["defect", "faulty"], "faulty": ["defect"], "damaged": ["defect", "faulty"],
    "defective": ["defect"], "parcel": ["shipment", "order"], "package": ["shipment", "order"],
    "product": ["item"], "delayed": ["late"], "delay": ["late"], "overdue": ["late"],
    "money": ["refund"], "reimburse": ["refund"], "reaches": ["arrive"], "reach": ["arrive"],
    "ship": ["shipping", "delivery"], "charge": ["fee"], "deduct": ["fee"], "deduction": ["fee"],
    "exchange": ["replacement"], "sale": ["clearance"], "europe": ["european"],
    "tracking": ["record"], "fast": ["promised"], "quickly": ["promised"], "missing": ["lost"],
    "dispatch": ["dispatched"], "shipped": ["dispatched"], "business": ["enterprise"],
    "twice": ["once"], "again": ["once"],
    "week": ["day"], "weeks": ["day"], "month": ["day"], "months": ["day"], "year": ["day"],
}


def load_sections(folder=POLICY_DIR):
    """Split every document into numbered sections."""
    sections = {}
    for path in sorted(Path(folder).glob("*.md")):
        header, *parts = re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)
        title = re.search(r"^# (.+)$", header, re.M).group(1).strip()
        effective = re.search(r"^Effective: (.+)$", header, re.M).group(1).strip()
        for part in parts:
            heading_line, body = part.split("\n", 1)
            code, heading = heading_line.split(": ", 1)
            found = re.search(r"^Related: (.+)$", body, re.M)
            related = [c.strip() for c in found.group(1).split(",")] if found else []
            text = re.sub(r"^Related: .+$", "", body, flags=re.M).strip()
            if code in sections:
                raise ValueError(f"Section {code} appears twice")
            sections[code] = {"document": title, "effective": effective,
                              "heading": heading.strip(), "text": text, "related": related}
    return sections


SECTIONS = load_sections()


def _build_index():
    """Put the sections in an in-memory keyword index.

    The porter tokenizer matches word forms, so "returns" finds "return".
    """
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute("CREATE VIRTUAL TABLE idx USING fts5("
                 "code UNINDEXED, document, heading, text, tokenize = 'porter unicode61')")
    conn.executemany("INSERT INTO idx VALUES (?, ?, ?, ?)", [
        (code, s["document"], s["heading"], s["text"]) for code, s in SECTIONS.items()])
    return conn


_INDEX = _build_index()
_LOCK = threading.Lock()


def _match(expression):
    """Return {section code: score}. bm25 is negative in SQLite, so flip the sign."""
    with _LOCK:
        # The weights make a match in a heading count more than one in the text.
        rows = _INDEX.execute(
            "SELECT code, -bm25(idx, 0, 1.0, 2.0, 1.0) FROM idx WHERE idx MATCH ?",
            (expression,)).fetchall()
    return dict(rows)


def _terms(question):
    """Turn a question into search terms, each with its synonyms.

    Only letters survive, so a question can never inject search syntax. Numbers are
    dropped because "200 days" is a question about days, not about the number 200.
    """
    words = dict.fromkeys(re.findall(r"[a-z]+", question.lower()))
    return [[word, *SYNONYMS.get(word, [])] for word in words if word not in STOP_WORDS]


def _either(term):
    return " OR ".join(f'"{word}"' for word in term)


def policy_search(question: str) -> SearchResult:
    """Find the policy sections for a question and say how well they cover it.

    strong: the documents clearly discuss this topic.
    weak:   some words match, but the answer may not be there. The agent must be
            ready to say "I don't know".
    none:   nothing matches, so the agent must not answer.
    """
    terms = _terms(question)
    if not terms:
        return SearchResult(question=question, confidence="none", coverage=0.0, sections=[])

    scores = _match(" OR ".join(_either(term) for term in terms))
    best = sorted(scores, key=scores.get, reverse=True)[:TOP_RESULTS]

    # Coverage: how much of the question do the best sections talk about?
    # Rare words count more. A word found in no document counts the most.
    covered = total = 0.0
    for term in terms:
        matches = set(_match(_either(term)))
        weight = math.log((len(SECTIONS) + 1) / (len(matches) + 0.5))
        total += weight
        if matches & set(best):
            covered += weight
    coverage = round(covered / total, 2) if total else 0.0
    if not best:
        return SearchResult(question=question, confidence="none", coverage=0.0, sections=[])

    # Bring in linked rules, so an old rule never appears without the one that changes it.
    linked = [code for hit in best[:EXPAND_FROM] for code in SECTIONS[hit]["related"]]
    ordered = list(dict.fromkeys(best + linked))
    confidence = "strong" if coverage >= STRONG_COVERAGE else "weak"
    return SearchResult(question=question, confidence=confidence, coverage=coverage, sections=[
        PolicySection(code=code, citation=citation(code), document=SECTIONS[code]["document"],
                      effective=SECTIONS[code]["effective"], heading=SECTIONS[code]["heading"],
                      text=SECTIONS[code]["text"], score=round(scores.get(code, 0.0), 2),
                      matched_by="search" if code in best else "link")
        for code in ordered])


def citation(code: str) -> str:
    """The inline form, for example [Refund Policy, REF-2]."""
    return f"[{SECTIONS[code]['document']}, {code}]"


def invalid_citations(answer: str, allowed_codes) -> list[str]:
    """Find citations that are made up, mislabelled or not in the evidence given."""
    allowed = {citation(code) for code in allowed_codes if code in SECTIONS}
    used = re.findall(r"\[[^\[\]]*\b[A-Z]{3,4}-\d+\]", answer)
    return [c for c in used if c not in allowed]


def escalate_unanswered(question: str, path=None) -> int:
    """Open a ticket for a question the documents do not answer."""
    with connect(path) as conn:
        return escalate(conn, None, "unanswered_question", question.strip()[:500])
