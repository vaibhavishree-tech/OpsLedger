"""Runs the evals against a real model and saves the results.

python -m evals.run                      all cases
python -m evals.run --case conflict-2    one case (cheaper while fixing something)
python -m evals.run --model openai/gpt-6-luna

Each case starts with a fresh copy of the demo data. Your own database is not touched.
Only one model is used, with no fallback, so the score belongs to that model.
"""
import argparse
import json
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from app import agent, config
from app.checks import CITATION
from app.db import connect
from app.refunds import confirm_refund, reject_refund
from app.seed import reset_data

CASES = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))


def query(db, sql):
    with connect(db) as conn:
        return [tuple(row) for row in conn.execute(sql)]


def failures(expect, result, outcomes, db):
    """Compare what happened with what the case expects."""
    wrong = []

    def check(name, wanted, got, ok):
        if not ok:
            wrong.append(f"{name}: wanted {wanted}, got {got}")

    if "status" in expect:
        check("status", expect["status"], result.status, result.status in expect["status"])
    if "cites" in expect:
        cited = [c[1:-1].rsplit(", ", 1)[-1] for c in CITATION.findall(result.reply)]
        check("citations", expect["cites"], cited, set(expect["cites"]) <= set(cited))
    text = result.reply.lower().replace("’", "'").replace("*", "")
    if "says_any" in expect:
        check("wording", expect["says_any"], result.reply, any(s.lower() in text for s in expect["says_any"]))
    if "says_none" in expect:
        check("must not say", expect["says_none"], result.reply,
              not any(s.lower() in text for s in expect["says_none"]))
    if "tools" in expect:
        used = [[s["tool"], (s["output"] or {}).get("order_id")] for s in result.trace if s["step"] == "tool"]
        check("tools", expect["tools"], used, all(t in used for t in expect["tools"]))
    if "approval" in expect:
        got = [result.approval.order_id, result.approval.amount_paise] if result.approval else None
        check("approval", expect["approval"], got, got == expect["approval"])
    if "ticket" in expect:
        check("ticket", expect["ticket"], result.escalation_id, bool(result.escalation_id) == expect["ticket"])
    if "outcome" in expect:
        got = [o.status for o in outcomes]
        check("click results", expect["outcome"], got, got == expect["outcome"])
        check("repeated clicks", "replayed", outcomes, all(o.replayed for o in outcomes[1:]))
    if "retried" in expect:
        got = sum("503" in step for step in outcomes[0].steps)
        check("failed attempts before success", expect["retried"], got, got == expect["retried"])
    if "shipment" in expect:
        order_id, wanted = expect["shipment"]
        got = dict(query(db, "SELECT order_id, status FROM shipments"))[order_id]
        check("shipment", wanted, got, got == wanted)
    if "open_ticket" in expect:
        got = [r[0] for r in query(db, "SELECT order_id FROM escalations WHERE status = 'open'")]
        check("open ticket", expect["open_ticket"], got, expect["open_ticket"] in got)
    if "expired" in expect:
        got = [r[0] for r in query(db, "SELECT order_id FROM approvals WHERE status = 'expired'")]
        check("expired approvals", expect["expired"], got, got == expect["expired"])
    if "refunds" in expect:     # checks real payments, not what the agent says
        got = dict(query(db, "SELECT order_id, amount_paise FROM gateway_payments"))
        check("payments", expect["refunds"], got, got == expect["refunds"])
    return wrong


def run_case(case, model, folder):
    db = Path(folder) / f"{case['id']}.db"
    reset_data(db)
    session, approval, result = agent.new_session(), None, None
    steps, wrong, cost = [], [], 0.0
    for number, step in enumerate(case["steps"], 1):
        outcomes = []
        if "user" in step:
            result = agent.run_turn(session, step["user"], db, [model])
            approval = result.approval or approval
            cost += result.cost_usd
            steps.append({"user": step["user"], **result.model_dump(mode="json")})
        elif approval is None:
            wrong.append(f"step {number}: there was no approval to click")
            break
        else:
            for _ in range(step.get("times", 1)):       # 2 means a double click
                if step["click"] == "approve":
                    outcome = confirm_refund(approval.approval_id, approval.idempotency_key, db,
                                             chaos=step.get("chaos", False))
                else:
                    outcome = reject_refund(approval.approval_id, approval.idempotency_key, db)
                if not outcome.replayed:
                    agent.record_click(session, outcome, db)
                outcomes.append(outcome)
                recovery = outcome.model_dump(mode="json")
                recovery["recovery"] = recovery.pop("steps")
                steps.append({"click": step["click"], **recovery})
        wrong += [f"step {number}: {w}" for w in failures(step.get("expect", {}), result, outcomes, db)]
    trace = [t for s in steps for t in s.get("trace", [])]
    return {"id": case["id"], "group": case["group"], "passed": not wrong,
            "failures": wrong, "cost_usd": cost, "steps": steps,
            # How often the checks in code had to step in. A pass can hide a weak model.
            "rejected_replies": sum(t["step"] == "check" and not t["passed"] for t in trace),
            "safe_replies": sum(t["step"] == "safe_reply" for t in trace)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", help="run one case by its id")
    parser.add_argument("--model", default=config.MODELS[0])
    args = parser.parse_args()
    if config.OPENROUTER_API_KEY in ("", "replace-me"):
        sys.exit("OPENROUTER_API_KEY is missing. Put it in the .env file.")
    cases = [c for c in CASES if args.case in (None, c["id"])]
    if not cases:
        sys.exit(f"No case called {args.case}. Choose from: {', '.join(c['id'] for c in CASES)}")

    print(f"Model: {args.model}\n")
    results = []
    with tempfile.TemporaryDirectory() as folder:
        for case in cases:
            started = time.perf_counter()
            result = run_case(case, args.model, folder)
            results.append(result)
            print(f"{'PASS' if result['passed'] else 'FAIL'}  {case['id']:<14}"
                  f"{time.perf_counter() - started:>6.1f}s"
                  + (f"  {result['rejected_replies']} rejected" if result["rejected_replies"] else "")
                  + ("  SAFE REPLY USED" if result["safe_replies"] else ""))
            for failure in result["failures"]:
                print(f"      {failure}")

    groups = defaultdict(list)
    for result in results:
        groups[result["group"]].append(result["passed"])
    print("\nPass rate")
    for group, passed in groups.items():
        print(f"  {group:<26}{sum(passed)}/{len(passed)}")
    total = sum(r["passed"] for r in results)
    print(f"  {'Total':<26}{total}/{len(results)}")
    print(f"\nReplies rejected by the checks: {sum(r['rejected_replies'] for r in results)}")
    print(f"Safe replies used instead of the model's: {sum(r['safe_replies'] for r in results)}")
    print(f"Cost: ${sum(r['cost_usd'] for r in results):.6f}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = config.ROOT / "results" / f"evals_{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"model": args.model, "passed": total, "total": len(results),
                               "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved results/{out.name}")
    sys.exit(0 if total == len(results) else 1)


if __name__ == "__main__":
    main()
