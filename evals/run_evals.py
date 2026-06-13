"""
Eval harness for the eligibility rules engine.

Runs every hand-verified case in eval_cases.py against the live rules engine and
reports pass/fail per program assertion. Exit code is non-zero on any failure, so
this doubles as a CI gate.

    python -m evals.run_evals

This tests the DETERMINATION layer (rules.py) — the part that must never be
wrong. It does not call Claude.
"""

from __future__ import annotations

import sys

from backend.rules import screen_all
from evals.eval_cases import CASES


def _match(results, program_substr):
    for r in results:
        if program_substr.lower() in r.program.lower():
            return r
    return None


def main() -> int:
    total = 0
    failed = 0
    print(f"Running {len(CASES)} eval cases against the rules engine\n")

    for case in CASES:
        results = screen_all(case["household"])
        case_failures = []
        for program_substr, expected in case["expect"].items():
            total += 1
            r = _match(results, program_substr)
            if r is None:
                case_failures.append(f"    {program_substr}: no result returned")
                failed += 1
                continue
            actual = r.likely_eligible
            if actual != expected:
                case_failures.append(
                    f"    {program_substr}: expected likely_eligible={expected}, "
                    f"got {actual} (confidence={r.confidence})"
                )
                failed += 1

        status = "FAIL" if case_failures else "PASS"
        print(f"[{status}] {case['name']}")
        for line in case_failures:
            print(line)

    print(f"\n{total - failed}/{total} assertions passed.")
    if failed:
        print(f"{failed} FAILED.")
        return 1
    print("All eligibility determinations match hand-verified expectations.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
