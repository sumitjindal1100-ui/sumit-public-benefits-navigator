"""
The Claude layer: conversational intake + plain-language explanation.

Claude does two jobs here, and deliberately NOT a third:

  1. parse_intake()  — turn a free-text description of someone's situation into
     the structured Household fields the rules engine needs. (Structured output.)
  2. explain_results() — turn the rules engine's determinations into a warm,
     plain-language summary at a ~6th-grade reading level.

  NOT eligibility determination. That lives in rules.py and never touches an LLM.

If no ANTHROPIC_API_KEY is set, both functions fall back to deterministic
behavior so the app still runs end-to-end for demos and tests.
"""

from __future__ import annotations

import json
import os

from .rules import Household, ProgramResult

MODEL = "claude-opus-4-8"

INTAKE_SCHEMA = {
    "type": "object",
    "properties": {
        "household_size": {"type": "integer"},
        "monthly_income": {"type": "integer"},
        "region": {"type": "string", "enum": ["contiguous", "AK", "HI"]},
        "state": {"type": ["string", "null"]},
        "is_pregnant": {"type": "boolean"},
        "num_children_under_5": {"type": "integer"},
        "num_children_under_19": {"type": "integer"},
        "has_member_over_60": {"type": "boolean"},
        "has_member_with_disability": {"type": "boolean"},
        "earned_income_annual": {"type": ["integer", "null"]},
        "heating_cost_burden": {"type": "boolean"},
        "clarifying_question": {
            "type": ["string", "null"],
            "description": "If a critical fact (household size or income) is "
                           "missing or ambiguous, the single most important "
                           "question to ask the user. Otherwise null.",
        },
    },
    "required": [
        "household_size", "monthly_income", "region", "state", "is_pregnant",
        "num_children_under_5", "num_children_under_19", "has_member_over_60",
        "has_member_with_disability", "earned_income_annual",
        "heating_cost_burden", "clarifying_question",
    ],
    "additionalProperties": False,
}

INTAKE_SYSTEM = """You are the intake assistant for a public-benefits screening \
tool used by social-services caseworkers and the people they serve. Your only \
job is to extract structured facts from a plain-language description of someone's \
household. You do NOT decide eligibility — a separate rules engine does that.

Rules:
- Convert all income to GROSS MONTHLY dollars (annual ÷ 12; weekly × 52 ÷ 12).
- household_size includes everyone in the home who buys/prepares food together.
- If household size or income is missing or ambiguous, set clarifying_question to \
the single most important question. If you have both, set it to null.
- Never invent numbers. If income isn't stated, set monthly_income to 0 and ask.
- Default booleans to false and counts to 0 unless the text supports otherwise."""


def _client():
    """Return an Anthropic client, or None if the SDK/key isn't available."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    return anthropic.Anthropic()


def parse_intake(description: str) -> tuple[Household, str | None]:
    """Parse free text into a Household. Returns (household, clarifying_question).

    Falls back to a conservative empty household (size 1, income 0) with a
    clarifying question when Claude isn't available."""
    client = _client()
    if client is None:
        return (
            Household(household_size=1, monthly_income=0),
            "To screen your household I need two things: how many people live "
            "with you, and your household's total monthly income before taxes?",
        )

    resp = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        thinking={"type": "adaptive"},
        output_config={"format": {"type": "json_schema", "schema": INTAKE_SCHEMA}},
        system=INTAKE_SYSTEM,
        messages=[{"role": "user", "content": description}],
    )
    text = next(b.text for b in resp.content if b.type == "text")
    data = json.loads(text)
    question = data.pop("clarifying_question", None)
    household = Household(
        household_size=max(1, data["household_size"]),
        monthly_income=max(0, data["monthly_income"]),
        region=data.get("region", "contiguous"),
        state=data.get("state"),
        is_pregnant=data.get("is_pregnant", False),
        num_children_under_5=data.get("num_children_under_5", 0),
        num_children_under_19=data.get("num_children_under_19", 0),
        has_member_over_60=data.get("has_member_over_60", False),
        has_member_with_disability=data.get("has_member_with_disability", False),
        earned_income_annual=data.get("earned_income_annual"),
        heating_cost_burden=data.get("heating_cost_burden", False),
    )
    return household, question


EXPLAIN_SYSTEM = """You write for people applying for public benefits, many \
under stress and reading at a 6th-grade level in their second language. Turn the \
screening results below into a short, warm, plain-language summary.

Strict rules:
- Do NOT change any eligibility determination. The results are computed by an \
audited rules engine; your job is to explain them, not re-decide them.
- Lead with the good news (programs they likely qualify for) and the concrete \
next step for each.
- Be honest about "maybe" results without being discouraging.
- Always end with one sentence reminding them this is an estimate and the agency \
makes the final decision.
- No more than ~200 words. No medical, legal, or tax advice beyond the next steps \
given. Never promise approval."""


def explain_results(household: Household, results: list[ProgramResult]) -> str:
    """Produce a plain-language summary of the determinations.

    Falls back to a clean templated summary when Claude isn't available, so the
    app is fully functional without an API key."""
    client = _client()
    eligible = [r for r in results if r.likely_eligible]
    maybes = [r for r in results if r.confidence == "maybe" and not r.likely_eligible]

    if client is None:
        return _template_summary(eligible, maybes)

    payload = {
        "household": {
            "size": household.household_size,
            "monthly_income": household.monthly_income,
            "pct_of_poverty_line": round(household.fpl_ratio() * 100),
        },
        "results": [
            {
                "program": r.program,
                "likely_eligible": r.likely_eligible,
                "confidence": r.confidence,
                "reason": r.reason,
                "next_step": r.next_step,
            }
            for r in results
        ],
    }
    resp = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        thinking={"type": "adaptive"},
        system=EXPLAIN_SYSTEM,
        messages=[{"role": "user", "content": json.dumps(payload, indent=2)}],
    )
    return next(b.text for b in resp.content if b.type == "text")


def _template_summary(eligible: list[ProgramResult], maybes: list[ProgramResult]) -> str:
    lines: list[str] = []
    if eligible:
        lines.append("Based on what you told me, you likely qualify for:")
        for r in eligible:
            lines.append(f"  • {r.program} — {r.next_step}")
    else:
        lines.append("Based on what you told me, you may not qualify for the "
                     "programs screened here on income alone.")
    if maybes:
        lines.append("\nWorth applying for anyway (your situation may still "
                     "qualify you):")
        for r in maybes:
            lines.append(f"  • {r.program} — {r.next_step}")
    lines.append("\nThis is an estimate to point you in the right direction — "
                 "the agency that runs each program makes the final decision.")
    return "\n".join(lines)
