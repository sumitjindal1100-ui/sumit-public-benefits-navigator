"""
Eval harness for the Claude intake-parsing layer.

Runs every case in intake_cases.py through `parse_intake()` and checks that the
extracted Household fields match expectations (income with tolerance, everything
else exact), or that Claude asked a clarifying question when a critical fact was
missing.

    python -m evals.run_intake_evals

Requires ANTHROPIC_API_KEY (this layer IS the LLM). If the key isn't set, the
suite skips cleanly with exit code 0 so it never blocks an offline CI run — the
rules-engine evals (run_evals.py) cover the must-be-correct path without a key.

Because LLM output is non-deterministic, a single field miss is reported but the
harness is meant to be read by a human deciding whether a prompt change regressed
extraction — not as a hard pass/fail gate like the rules-engine evals.
"""

from __future__ import annotations

import dataclasses
import os
import sys

from backend.claude_layer import parse_intake
from evals.intake_cases import CASES, INCOME_ABS_TOLERANCE, INCOME_REL_TOLERANCE


def _income_ok(expected: int, actual: int) -> bool:
    tol = max(INCOME_ABS_TOLERANCE, expected * INCOME_REL_TOLERANCE)
    return abs(expected - actual) <= tol


def _check_case(case) -> list[str]:
    """Return a list of failure strings (empty == pass)."""
    household, question = parse_intake(case["description"])
    expect = case["expect"]
    failures: list[str] = []

    if expect.get("needs_clarification"):
        if question is None:
            failures.append(
                "    expected a clarifying question (missing critical fact), "
                "but parser returned a complete household and asked nothing"
            )
        return failures

    # A non-clarification case that triggered a question is a miss — Claude
    # should have extracted the facts that are present.
    if question is not None:
        failures.append(f"    unexpected clarifying question: {question!r}")

    fields = dataclasses.asdict(household)
    for key, expected in expect.items():
        if key == "needs_clarification":
            continue
        actual = fields.get(key)
        if key == "monthly_income":
            if not _income_ok(expected, actual):
                failures.append(
                    f"    monthly_income: expected ~{expected} "
                    f"(±{max(INCOME_ABS_TOLERANCE, int(expected*INCOME_REL_TOLERANCE))}), "
                    f"got {actual}"
                )
        elif actual != expected:
            failures.append(f"    {key}: expected {expected}, got {actual}")
    return failures


def main() -> int:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY not set — skipping Claude intake evals.")
        print("(These exercise the LLM parser; the rules-engine evals run "
              "offline via `python -m evals.run_evals`.)")
        return 0

    print(f"Running {len(CASES)} intake-parsing cases through Claude\n")
    total = len(CASES)
    failed = 0
    for case in CASES:
        try:
            failures = _check_case(case)
        except Exception as e:  # noqa: BLE001 — surface any parse error as a fail
            failures = [f"    raised {type(e).__name__}: {e}"]
        status = "FAIL" if failures else "PASS"
        if failures:
            failed += 1
        print(f"[{status}] {case['name']}")
        for line in failures:
            print(line)

    print(f"\n{total - failed}/{total} cases passed.")
    if failed:
        print(f"{failed} case(s) had field mismatches — review whether a prompt "
              f"change regressed extraction.")
        return 1
    print("All intake descriptions parsed to the expected fields.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
