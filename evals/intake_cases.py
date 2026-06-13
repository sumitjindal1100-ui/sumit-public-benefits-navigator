"""
Hand-written intake-parsing test cases for the Claude layer.

These hold `parse_intake()` (backend/claude_layer.py) to account: given a
free-text description, does Claude extract the structured Household fields the
rules engine needs? The cases deliberately include the things a parser gets
wrong — income stated annually or weekly (must be normalized to gross monthly),
ages that map to the under-5 / under-19 buckets, and descriptions missing a
critical fact (should trigger a clarifying question, not a guess).

Each case lists only the fields it cares about in `expect`. Income is checked
with tolerance (parsers round); everything else is exact. A case with
`needs_clarification: True` asserts that Claude asked instead of inventing
numbers.

Unlike the rules-engine evals (which run offline), these require ANTHROPIC_API_KEY.
`run_intake_evals.py` skips cleanly when no key is set.
"""

CASES = [
    {
        "name": "Monthly income, kids by age",
        "description": "I'm a single mom with two kids, ages 3 and 7. I work "
                       "part-time and make about $1,500 a month.",
        "expect": {
            "household_size": 3,
            "monthly_income": 1500,
            "num_children_under_5": 1,
            "num_children_under_19": 2,
        },
    },
    {
        "name": "Annual income must convert to monthly",
        "description": "It's me and my husband, no kids. Together we make about "
                       "$48,000 a year.",
        "expect": {
            "household_size": 2,
            "monthly_income": 4000,   # 48000 / 12
            "num_children_under_19": 0,
        },
    },
    {
        "name": "Weekly income must convert to monthly",
        "description": "I live by myself and bring home around $400 a week.",
        "expect": {
            "household_size": 1,
            "monthly_income": 1733,   # 400 * 52 / 12 ≈ 1733
        },
    },
    {
        "name": "Pregnancy flag",
        "description": "I'm pregnant and live with my partner. He earns about "
                       "$3,000 a month and I'm not working right now.",
        "expect": {
            "household_size": 2,
            "monthly_income": 3000,
            "is_pregnant": True,
        },
    },
    {
        "name": "Elderly + disability flags from Social Security",
        "description": "I'm 68, I have a disability, and I live alone. I get about "
                       "$1,400 a month from Social Security.",
        "expect": {
            "household_size": 1,
            "monthly_income": 1400,
            "has_member_over_60": True,
            "has_member_with_disability": True,
        },
    },
    {
        "name": "Missing income -> should ask, not guess",
        "description": "There are four of us at home — me, my wife, and our two "
                       "teenagers.",
        "expect": {
            "needs_clarification": True,
        },
    },
]

# How close a parsed monthly income must be to the expected value to pass.
# Absolute floor handles rounding on conversions; relative handles larger values.
INCOME_ABS_TOLERANCE = 60     # dollars
INCOME_REL_TOLERANCE = 0.05   # 5%
