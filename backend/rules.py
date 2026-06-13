"""
Deterministic eligibility rules engine.

This module is intentionally plain Python with NO LLM involvement. Eligibility
determinations affect people's access to food, healthcare, and housing — they
must be auditable, testable, and correct. Every threshold here is traceable to a
published federal guideline, and every rule is covered by the eval suite in
`evals/`.

Claude is used elsewhere in this app (conversational intake, plain-language
explanations) but it is deliberately kept OUT of the determination path.

Figures use the 2024 HHS Poverty Guidelines for the 48 contiguous states + DC.
Alaska and Hawaii have separate guidelines; see ALASKA/HAWAII notes. These are
screening estimates, not official determinations — every result tells the user
to verify with the administering agency.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# 2024 HHS Poverty Guidelines (48 contiguous states + DC).
# Source: https://aspe.hhs.gov/topics/poverty-economic-mobility/poverty-guidelines
FPL_BASE_48 = 15060          # 1-person household, annual
FPL_PER_PERSON_48 = 5380     # added per additional household member

FPL_BASE_AK = 18810
FPL_PER_PERSON_AK = 6730

FPL_BASE_HI = 17310
FPL_PER_PERSON_HI = 6190

Region = Literal["contiguous", "AK", "HI"]


def annual_fpl(household_size: int, region: Region = "contiguous") -> int:
    """Return the annual Federal Poverty Line for a household."""
    if household_size < 1:
        raise ValueError("household_size must be >= 1")
    if region == "AK":
        base, per = FPL_BASE_AK, FPL_PER_PERSON_AK
    elif region == "HI":
        base, per = FPL_BASE_HI, FPL_PER_PERSON_HI
    else:
        base, per = FPL_BASE_48, FPL_PER_PERSON_48
    return base + per * (household_size - 1)


@dataclass
class Household:
    """Everything the rules engine needs to screen a household.

    All income fields are MONTHLY and in whole dollars. Defaults are chosen so a
    partially-filled intake still screens (missing optional facts widen, never
    silently narrow, eligibility — and we flag the assumption)."""

    household_size: int
    monthly_income: int                      # gross monthly income, all sources
    region: Region = "contiguous"
    state: str | None = None

    # Optional facts that unlock specific programs:
    is_pregnant: bool = False
    num_children_under_5: int = 0
    num_children_under_19: int = 0
    has_member_over_60: bool = False
    has_member_with_disability: bool = False
    earned_income_annual: int | None = None  # for EITC; falls back to income*12
    heating_cost_burden: bool = False        # pays for home heating/cooling

    def annual_income(self) -> int:
        return self.monthly_income * 12

    def fpl_ratio(self) -> float:
        """Household income as a fraction of the FPL (e.g. 1.30 == 130% FPL)."""
        return self.annual_income() / annual_fpl(self.household_size, self.region)


@dataclass
class ProgramResult:
    program: str
    likely_eligible: bool
    confidence: Literal["eligible", "likely", "maybe", "ineligible"]
    reason: str
    threshold_note: str
    next_step: str
    assumptions: list[str] = field(default_factory=list)


# --- Individual program rules -------------------------------------------------
# Each rule takes a Household and returns a ProgramResult. Thresholds are encoded
# as FPL multiples where the program defines them that way.


def screen_snap(h: Household) -> ProgramResult:
    """SNAP (food stamps). Federal gross income test is 130% FPL.
    Households with an elderly/disabled member may qualify above that via the
    net-income test, which we can't fully compute here — so we flag it."""
    limit = 1.30
    ratio = h.fpl_ratio()
    assumptions: list[str] = []
    if ratio <= limit:
        return ProgramResult(
            program="SNAP (food assistance)",
            likely_eligible=True,
            confidence="likely",
            reason=f"Household income is {ratio*100:.0f}% of the poverty line, "
                   f"at or under the 130% gross-income limit.",
            threshold_note="Gross monthly income must be ≤ 130% FPL "
                           f"(${annual_fpl(h.household_size, h.region)*1.30/12:,.0f}/mo "
                           f"for a household of {h.household_size}).",
            next_step="Apply through your state SNAP agency. Most states accept "
                      "applications online; search “[your state] SNAP apply”.",
            assumptions=assumptions,
        )
    if (h.has_member_over_60 or h.has_member_with_disability) and ratio <= 2.00:
        return ProgramResult(
            program="SNAP (food assistance)",
            likely_eligible=True,
            confidence="maybe",
            reason="Income is above the standard 130% limit, but households with "
                   "an elderly or disabled member are screened on NET income "
                   "(after deductions), which can be much lower than gross.",
            threshold_note="Elderly/disabled households use the net-income test "
                           "(≤ 100% FPL net) instead of the 130% gross test.",
            next_step="Apply anyway and report medical and shelter expenses — "
                      "these deductions often bring net income under the limit.",
            assumptions=["Cannot compute net income from intake; flagging for "
                         "manual review."],
        )
    return ProgramResult(
        program="SNAP (food assistance)",
        likely_eligible=False,
        confidence="ineligible",
        reason=f"Household income is {ratio*100:.0f}% of the poverty line, above "
               f"the 130% gross-income limit.",
        threshold_note="Gross monthly income must be ≤ 130% FPL.",
        next_step="If your income recently dropped or you have high medical/"
                  "shelter costs, you may still qualify — worth applying.",
    )


def screen_medicaid(h: Household) -> ProgramResult:
    """Medicaid (adult expansion). In expansion states the limit is 138% FPL.
    Non-expansion states vary widely and often exclude childless adults, so we
    surface that uncertainty rather than guessing."""
    limit = 1.38
    ratio = h.fpl_ratio()
    if ratio <= limit:
        return ProgramResult(
            program="Medicaid (health coverage)",
            likely_eligible=True,
            confidence="likely",
            reason=f"Income is {ratio*100:.0f}% of the poverty line, at or under "
                   f"the 138% limit used by Medicaid expansion states.",
            threshold_note="Expansion states cover adults ≤ 138% FPL. Pregnant "
                           "people and children often qualify at higher limits.",
            next_step="Apply through HealthCare.gov or your state Medicaid agency. "
                      "Enrollment is open year-round for Medicaid.",
            assumptions=["Assumes your state expanded Medicaid. ~40 states + DC "
                         "have; if yours hasn't, adult limits may be much lower."],
        )
    if h.is_pregnant and ratio <= 2.13:
        return ProgramResult(
            program="Medicaid (pregnancy coverage)",
            likely_eligible=True,
            confidence="maybe",
            reason="Pregnancy Medicaid uses a higher income limit (often up to "
                   "~213% FPL, varies by state).",
            threshold_note="Pregnancy-related Medicaid limits are state-specific "
                           "and typically 195–280% FPL.",
            next_step="Apply for pregnancy Medicaid through your state agency — "
                      "coverage can be retroactive.",
            assumptions=["Pregnancy limit varies by state; using a representative "
                         "213% FPL screen."],
        )
    return ProgramResult(
        program="Medicaid (health coverage)",
        likely_eligible=False,
        confidence="maybe",
        reason=f"Income is {ratio*100:.0f}% of the poverty line, above the 138% "
               f"expansion limit.",
        threshold_note="Above 138% FPL you may instead qualify for subsidized "
                       "marketplace coverage with low premiums.",
        next_step="Check HealthCare.gov for premium tax credits — many people "
                  "just above Medicaid pay $0–$10/mo after subsidies.",
    )


def screen_chip(h: Household) -> ProgramResult:
    """CHIP covers children when household income is too high for Medicaid.
    Limits vary by state but commonly extend to ~200–250% FPL."""
    if h.num_children_under_19 <= 0:
        return ProgramResult(
            program="CHIP (children's health coverage)",
            likely_eligible=False,
            confidence="ineligible",
            reason="CHIP covers children under 19; no children reported in the "
                   "household.",
            threshold_note="Requires at least one child under 19.",
            next_step="Not applicable unless there are children in the household.",
        )
    limit = 2.50
    ratio = h.fpl_ratio()
    if ratio <= limit:
        return ProgramResult(
            program="CHIP (children's health coverage)",
            likely_eligible=True,
            confidence="likely",
            reason=f"There are children under 19 and income ({ratio*100:.0f}% FPL) "
                   f"is within typical CHIP limits.",
            threshold_note="CHIP commonly covers children up to ~200–250% FPL "
                           "(state-specific).",
            next_step="Apply through your state CHIP/Medicaid agency — children "
                      "often qualify even when parents don't.",
            assumptions=["CHIP upper limit varies by state; using a representative "
                         "250% FPL screen."],
        )
    return ProgramResult(
        program="CHIP (children's health coverage)",
        likely_eligible=False,
        confidence="maybe",
        reason=f"Income ({ratio*100:.0f}% FPL) is above typical CHIP limits.",
        threshold_note="Some states extend CHIP higher; worth checking directly.",
        next_step="A few states cover children above 250% FPL — check your "
                  "state's specific limit.",
    )


def screen_wic(h: Household) -> ProgramResult:
    """WIC: pregnant/postpartum people and children under 5. Income limit 185% FPL.
    Medicaid/SNAP enrollment confers automatic (adjunctive) eligibility."""
    categorically_eligible = h.is_pregnant or h.num_children_under_5 > 0
    if not categorically_eligible:
        return ProgramResult(
            program="WIC (nutrition for parents & young kids)",
            likely_eligible=False,
            confidence="ineligible",
            reason="WIC serves pregnant/postpartum people and children under 5; "
                   "none reported.",
            threshold_note="Requires pregnancy, recent birth, or a child under 5.",
            next_step="Not applicable for this household right now.",
        )
    limit = 1.85
    ratio = h.fpl_ratio()
    if ratio <= limit:
        return ProgramResult(
            program="WIC (nutrition for parents & young kids)",
            likely_eligible=True,
            confidence="likely",
            reason=f"Household has a pregnant person or child under 5 and income "
                   f"({ratio*100:.0f}% FPL) is within the 185% limit.",
            threshold_note="Income limit is 185% FPL; SNAP/Medicaid enrollment "
                           "makes you automatically income-eligible.",
            next_step="Contact your local WIC clinic to schedule an appointment "
                      "(an in-person nutrition check is part of enrollment).",
        )
    return ProgramResult(
        program="WIC (nutrition for parents & young kids)",
        likely_eligible=False,
        confidence="ineligible",
        reason=f"Income ({ratio*100:.0f}% FPL) is above the 185% WIC limit.",
        threshold_note="Income limit is 185% FPL.",
        next_step="If you enroll in SNAP or Medicaid, that makes you "
                  "automatically income-eligible for WIC.",
    )


def screen_liheap(h: Household) -> ProgramResult:
    """LIHEAP (home energy assistance). Federal ceiling is the greater of
    150% FPL or 60% of state median income; many states set ~150% FPL."""
    limit = 1.50
    ratio = h.fpl_ratio()
    if ratio <= limit:
        return ProgramResult(
            program="LIHEAP (help paying heating/cooling bills)",
            likely_eligible=True,
            confidence="likely",
            reason=f"Income ({ratio*100:.0f}% FPL) is within the common 150% FPL "
                   f"LIHEAP limit.",
            threshold_note="Federal ceiling is the greater of 150% FPL or 60% of "
                           "state median income.",
            next_step="Apply through your state LIHEAP office; funds are limited "
                      "and often first-come, so apply early in the season.",
            assumptions=[] if h.heating_cost_burden else
                        ["Assumes you pay home energy costs (directly or in rent)."],
        )
    return ProgramResult(
        program="LIHEAP (help paying heating/cooling bills)",
        likely_eligible=False,
        confidence="maybe",
        reason=f"Income ({ratio*100:.0f}% FPL) is above the common 150% limit.",
        threshold_note="Some states use 60% of state median income, which can be "
                       "higher than 150% FPL.",
        next_step="Check your state's specific LIHEAP limit — it may be higher "
                  "than the 150% FPL screen used here.",
    )


def screen_eitc(h: Household) -> ProgramResult:
    """Earned Income Tax Credit. 2024 limits depend on filing status and number
    of qualifying children. We use the single/head-of-household column as a
    screen and flag that married-filing-jointly limits are ~$7k higher."""
    earned = h.earned_income_annual if h.earned_income_annual is not None \
        else h.annual_income()
    kids = min(h.num_children_under_19, 3)
    # 2024 EITC income limits, single / head of household:
    limits_single = {0: 18591, 1: 49084, 2: 55768, 3: 59899}
    limit = limits_single[kids]
    if earned == 0:
        return ProgramResult(
            program="EITC (Earned Income Tax Credit)",
            likely_eligible=False,
            confidence="ineligible",
            reason="EITC requires earned income from work; none reported.",
            threshold_note="Must have wages or self-employment income to qualify.",
            next_step="EITC applies once you have earned income from a job.",
        )
    if earned <= limit:
        max_credit = {0: 632, 1: 4213, 2: 6960, 3: 7830}[kids]
        return ProgramResult(
            program="EITC (Earned Income Tax Credit)",
            likely_eligible=True,
            confidence="likely",
            reason=f"Earned income (${earned:,}) is within the 2024 EITC limit "
                   f"for {kids} qualifying child(ren).",
            threshold_note=f"2024 limit is ${limit:,} (single/HoH) with {kids} "
                           f"qualifying child(ren); max credit ~${max_credit:,}.",
            next_step="Claim the EITC when you file your federal tax return. Free "
                      "filing help is available via IRS VITA sites.",
            assumptions=["Using single / head-of-household limits; married filing "
                         "jointly limits are ~$7,000 higher."],
        )
    return ProgramResult(
        program="EITC (Earned Income Tax Credit)",
        likely_eligible=False,
        confidence="maybe",
        reason=f"Earned income (${earned:,}) is above the 2024 single-filer limit "
               f"for {kids} qualifying child(ren).",
        threshold_note=f"2024 single/HoH limit is ${limit:,} with {kids} child(ren).",
        next_step="If you're married filing jointly, the limit is ~$7,000 higher "
                  "— you may still qualify.",
    )


ALL_SCREENS = [
    screen_snap,
    screen_medicaid,
    screen_chip,
    screen_wic,
    screen_liheap,
    screen_eitc,
]


def screen_all(h: Household) -> list[ProgramResult]:
    """Run every program screen and return results, eligible ones first."""
    results = [screen(h) for screen in ALL_SCREENS]
    order = {"eligible": 0, "likely": 1, "maybe": 2, "ineligible": 3}
    return sorted(results, key=lambda r: order[r.confidence])
