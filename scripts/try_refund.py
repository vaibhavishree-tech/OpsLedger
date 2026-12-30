"""Try the refund engine without an LLM.

python -m scripts.try_refund ORD-1003 change_of_mind             (check only)
python -m scripts.try_refund ORD-1003 change_of_mind --confirm   (approve, then click again)
"""
import argparse
import sys

from pydantic import ValidationError

from app.db import connect
from app.models import RefundInput, RequestType
from app.money import format_rupees
from app.refunds import confirm_refund
from app.tools import OrderNotFound, eligibility_engine, refund_executor


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("order_id")
    parser.add_argument("request", choices=[r.value for r in RequestType])
    parser.add_argument("--confirm", action="store_true", help="act as the human who approves")
    args = parser.parse_args()

    try:
        data = RefundInput(order_id=args.order_id, request=RequestType(args.request))
        # A plain check changes nothing. Only --confirm prepares a real proposal.
        proposal = refund_executor(data) if args.confirm else None
        result = proposal.eligibility if proposal else eligibility_engine(data)
    except ValidationError:
        sys.exit("Order IDs look like ORD-1001.")
    except OrderNotFound as error:
        sys.exit(str(error))

    print(f"{result.order_id}: {result.decision}")
    for rule in result.rules:
        print(f"  [{rule.code}] {rule.explanation}")
    for line in result.breakdown:
        print(f"  {line.label:<24}{format_rupees(line.paise):>14}")
    if result.amount_paise:
        print(f"  {'Refund':<24}{format_rupees(result.amount_paise):>14}")

    if proposal and proposal.approval:
        a = proposal.approval
        for click in ("First click ", "Second click"):
            outcome = confirm_refund(a.approval_id, a.idempotency_key)
            print(f"\n{click}: {outcome.message}")
        with connect() as conn:
            paid = conn.execute("SELECT COUNT(*) FROM gateway_payments WHERE order_id = ?",
                                (a.order_id,)).fetchone()[0]
        print(f"Payments sent for {a.order_id}: {paid}")


if __name__ == "__main__":
    main()
