"""Chat with the agent in the terminal. This uses your OpenRouter credit.

python -m scripts.chat            normal chat
python -m scripts.chat --trace    also show each step
python -m scripts.chat --chaos    Chaos Mode: ORD-5001 and ORD-5002 fail
"""
import argparse
import sys

from app import agent, config
from app.db import create_tables
from app.money import format_rupees
from app.refunds import confirm_refund, reject_refund


def show_trace(result):
    for step in result.trace:
        detail = {k: v for k, v in step.items() if k not in ("step", "ms")}
        print(f"    {step['step']:<11}{step['ms']:>6} ms  {str(detail)[:230]}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--chaos", action="store_true")
    args = parser.parse_args()
    if config.OPENROUTER_API_KEY in ("", "replace-me"):
        sys.exit("OPENROUTER_API_KEY is missing. Put it in the .env file.")
    create_tables()
    session = agent.new_session()
    print('OpsLedger. Type "quit" to stop.\n')
    while (text := input("You: ").strip()).lower() != "quit":
        if not text:
            continue
        try:
            result = agent.run_turn(session, text)
        except ValueError as error:
            print(error)
            continue
        print(f"\nAgent [{result.status}]: {result.reply}")
        if args.trace:
            show_trace(result)
        print(f"    ({result.ms / 1000:.1f}s, ${result.cost_usd:.6f})\n")
        if result.approval:
            a = result.approval
            answer = input(f"Approve {format_rupees(a.amount_paise)} for {a.order_id}? (yes/no): ")
            if answer.strip().lower() in ("y", "yes"):
                outcome = confirm_refund(a.approval_id, a.idempotency_key, chaos=args.chaos)
            else:
                outcome = reject_refund(a.approval_id, a.idempotency_key)
            for step in outcome.steps:
                print(f"    {step}")
            agent.record_click(session, outcome)
            print(f"\n{outcome.message}\n")


if __name__ == "__main__":
    main()
