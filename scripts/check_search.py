"""Measure policy search. No LLM, no cost.

python -m scripts.check_search
"""
import json
from pathlib import Path

from app.knowledge import policy_search

ROOT = Path(__file__).resolve().parent.parent


def main():
    cases = json.loads((ROOT / "evals" / "search_cases.json").read_text(encoding="utf-8"))
    for group, items in cases.items():
        found = cautious = answerable = 0
        misses = []
        for case in items:
            result = policy_search(case["q"])
            codes = [s.code for s in result.sections]
            if case["expect"]:
                answerable += 1
                ok = set(case["expect"]) <= set(codes)
                found += ok
            else:
                ok = result.confidence != "strong"
                cautious += ok
            if not ok:
                misses.append(f"    {case['q']}  ({result.confidence}, coverage {result.coverage})\n"
                              f"      wanted {case['expect'] or 'no answer'}, got {codes}")
        print(f"{group}: right sections {found}/{answerable}, "
              f"unanswerable not marked strong {cautious}/{len(items) - answerable}")
        for miss in misses:
            print(miss)


if __name__ == "__main__":
    main()
