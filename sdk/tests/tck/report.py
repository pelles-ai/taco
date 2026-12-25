"""Fail when a2a-tck finds something that TACO does not do on purpose."""

from __future__ import annotations

import json
import sys
from collections import Counter

BY_DESIGN = {
    # The kit asks for an answer without a task. A2A lets an agent choose, and
    # a TACO agent always answers with a task: it can be followed and canceled.
    "DM-MSG-001",
}
# Far fewer passes than this means the kit did not reach the agent.
AT_LEAST = 80


def main(path: str) -> int:
    with open(path) as file:
        requirements = json.load(file)["per_requirement"]
    failed = {name for name, result in requirements.items() if result["status"] == "FAIL"}
    counts = Counter(result["status"] for result in requirements.values())
    print("\nA2A requirements:", ", ".join(f"{n} {status}" for status, n in counts.most_common()))
    print("Different by design:", ", ".join(sorted(failed & BY_DESIGN)) or "none")
    for name in sorted(failed - BY_DESIGN):
        print(f"FAILED {name}: {'; '.join(requirements[name]['errors'])}")
    if counts["PASS"] < AT_LEAST:
        print(f"Only {counts['PASS']} passed; expected at least {AT_LEAST}")
        return 1
    return 1 if failed - BY_DESIGN else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
