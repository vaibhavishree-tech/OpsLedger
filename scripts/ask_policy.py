"""See which policy sections a question finds. No LLM, no cost.

python -m scripts.ask_policy "Is the restocking fee 10% or 15%?"
"""
import sys

from app.knowledge import policy_search


def main():
    if len(sys.argv) < 2:
        sys.exit('Add a question in quotes, for example "How long do refunds take?"')
    result = policy_search(" ".join(sys.argv[1:]))
    print(f"Coverage: {result.confidence} ({result.coverage})")
    if result.confidence == "none":
        print("I don't know. The documents do not cover this, so it goes to a person.")
    for s in result.sections:
        how = f"score {s.score}" if s.matched_by == "search" else "linked rule"
        print(f"\n{s.citation} {s.heading}  ({how})\n  {s.text}")


if __name__ == "__main__":
    main()
