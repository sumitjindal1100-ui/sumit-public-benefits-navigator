"""
Hand-verified eligibility test cases.

Each case is a household plus the EXPECTED eligibility for specific programs,
worked out by hand from the 2024 federal guidelines. These are the ground truth
the rules engine is held to. When a threshold changes year to year, this file is
where you update the expectations — and `run_evals.py` tells you exactly what
broke.

`expect` maps a program-name substring to the expected `likely_eligible` bool.
Only the programs listed are checked, so a case can assert on just what it cares
about.
"""

from backend.rules import Household

# Annual FPL (contiguous) for reference when reading these:
#   1 person: $15,060   2: $20,440   3: $25,820   4: $31,200   5: $36,580

CASES = [
    {
        "name": "Single parent, 2 kids, part-time work — deep poverty",
        "household": Household(
            household_size=3, monthly_income=1500,
            num_children_under_5=1, num_children_under_19=2,
            earned_income_annual=18000,
        ),
        # $18k/yr = 70% FPL for a household of 3 -> under every limit
        "expect": {
            "SNAP": True,        # 70% < 130%
            "Medicaid": True,    # 70% < 138%
            "WIC": True,         # has child under 5, 70% < 185%
            "CHIP": True,        # kids present, 70% < 250%
            "LIHEAP": True,      # 70% < 150%
            "EITC": True,        # earned income, 2 kids, $18k < $55,768
        },
    },
    {
        "name": "Working couple, no kids — just over Medicaid, under SNAP edge",
        "household": Household(household_size=2, monthly_income=2100,
                               earned_income_annual=25200),
        # $25,200/yr = 123% FPL for household of 2
        "expect": {
            "SNAP": True,        # 123% < 130%
            "Medicaid": True,    # 123% < 138%
            "WIC": False,        # no pregnancy / no under-5
            "EITC": False,       # 0 qualifying kids -> limit is only $18,591
        },
    },
    {
        "name": "Single earner just above SNAP and Medicaid limits",
        "household": Household(household_size=1, monthly_income=1700,
                               earned_income_annual=20400),
        # $20,400/yr = 135% FPL for 1 person
        "expect": {
            "SNAP": False,       # 135% > 130%
            "Medicaid": True,    # 135% < 138% -> still within expansion limit
        },
    },
    {
        "name": "Pregnant person, moderate income — pregnancy pathways",
        "household": Household(household_size=2, monthly_income=3200,
                               is_pregnant=True),
        # $38,400/yr = 188% FPL for household of 2
        "expect": {
            "SNAP": False,       # 188% > 130%
            "Medicaid": True,    # pregnancy pathway up to 213% -> maybe-eligible
            "WIC": False,        # 188% > 185% (just over)
        },
    },
    {
        "name": "Elderly household above gross limit — net-income pathway",
        "household": Household(household_size=1, monthly_income=1800,
                               has_member_over_60=True),
        # $21,600/yr = 143% FPL -> over 130% gross, but elderly net-income path
        "expect": {
            "SNAP": True,        # elderly net-income pathway (confidence "maybe")
        },
    },
    {
        "name": "Higher-income family — children's programs only",
        "household": Household(household_size=4, monthly_income=5000,
                               num_children_under_19=2, num_children_under_5=1,
                               earned_income_annual=60000),
        # $60k/yr = 192% FPL for household of 4
        "expect": {
            "SNAP": False,       # 192% > 130%
            "Medicaid": False,   # 192% > 138%
            "CHIP": True,        # 192% < 250%, kids present
            "WIC": False,        # 192% > 185%
        },
    },
    {
        "name": "No earned income — EITC must be ineligible",
        "household": Household(household_size=2, monthly_income=900,
                               earned_income_annual=0),
        "expect": {
            "SNAP": True,        # very low income
            "EITC": False,       # no earned income
        },
    },
]
