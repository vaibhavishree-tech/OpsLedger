"""Summarises the final eval runs. It only reads saved files, so it costs nothing.

python -m scripts.metrics            print the tables
python -m scripts.metrics --write    also put them in the README
"""
import argparse
import json
import math
import sys
from collections import defaultdict

from app.config import ROOT

FIRST_FINAL_RUN = "evals_20261230T151844Z.json"     # the agent did not change after this run
START, END = "<!-- metrics:start -->", "<!-- metrics:end -->"


def percentile(values, p):
    """Nearest rank: always a time that was really measured."""
    values = sorted(values)
    return values[max(0, math.ceil(p / 100 * len(values)) - 1)]


def replies(case):
    return [s for s in case["steps"] if "user" in s]


def service_errors(case):
    """Reasons why the model service gave no answer at all."""
    return [t["error"] for s in replies(case) for t in s["trace"] if t.get("error")]


def summarise(runs):
    cases = [c for run in runs for c in run["results"]]
    groups = defaultdict(list)
    for case in cases:
        groups[case["group"]].append(case["passed"])
    # An outage takes 0.5 s and costs nothing, so it would make the averages look too good.
    answered = [c for c in cases if not service_errors(c)]
    turns = [s for c in answered for s in replies(c)]
    def per_case(key):
        return sum(s[key] for s in turns) / len(answered)
    return {
        "Runs": " / ".join(f"{r['passed']}/{r['total']}" for r in runs),
        **{g: f"{sum(p)}/{len(p)}" for g, p in groups.items()},
        "**Total**": f"**{sum(c['passed'] for c in cases)}/{len(cases)}**",
        "Cases failed during a model service error": sum(bool(service_errors(c)) and not c["passed"] for c in cases),
        "Replies rejected by the checks": sum(c["rejected_replies"] for c in cases),
        "Safe replies used": sum(c["safe_replies"] for c in cases),
        "Reply time, p50": f"{percentile([s['ms'] for s in turns], 50) / 1000:.1f} s",
        "Reply time, p95": f"{percentile([s['ms'] for s in turns], 95) / 1000:.1f} s",
        "Replies measured": len(turns),
        "Tokens per ticket (in / out)": f"{per_case('tokens_in'):,.0f} / {per_case('tokens_out'):,.0f}",
        "Cost per ticket": f"${per_case('cost_usd'):.5f}",
    }


def table(by_model):
    columns = {model: summarise(runs) for model, runs in by_model.items()}
    labels = list(dict.fromkeys(label for c in columns.values() for label in c))
    lines = ["| | " + " | ".join(f"`{m}`" for m in columns) + " |", "|---" * (len(columns) + 1) + "|"]
    lines += [f"| {label} | " + " | ".join(str(c.get(label, "-")) for c in columns.values()) + " |"
              for label in labels]
    return "\n".join(lines)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="put the table in the README")
    args = parser.parse_args()

    by_model, errors = defaultdict(list), []
    for file in sorted((ROOT / "results").glob("evals_*.json")):
        run = json.loads(file.read_text(encoding="utf-8"))
        if file.name >= FIRST_FINAL_RUN and run["total"] == 15:     # full runs only
            by_model[run["model"]].append(run)
            errors += [f"{file.name} {c['id']}: {e}" for c in run["results"] for e in service_errors(c)]
    if not by_model:
        sys.exit("No final eval runs found in results/.")

    text = table(by_model)
    print(text)
    if errors:
        print("\nModel service errors:")
        print("\n".join(f"  {e}" for e in errors))
    if args.write:
        readme = ROOT / "README.md"
        before, rest = readme.read_text(encoding="utf-8").split(START)
        after = rest.split(END)[1]
        readme.write_text(f"{before}{START}\n{text}\n{END}{after}", encoding="utf-8")
        print("\nREADME.md updated.")


if __name__ == "__main__":
    main()
