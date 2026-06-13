"""
FastAPI backend for the Public Benefits Navigator.

Endpoints:
  GET  /                 -> serves the single-page frontend
  GET  /api/health       -> health + whether Claude is wired up
  POST /api/screen       -> structured intake (no NLP) -> determinations + summary
  POST /api/screen-text  -> free-text intake (Claude parses) -> determinations

The eligibility determinations always come from rules.py. Claude only parses
intake and explains results.
"""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .claude_layer import explain_results, parse_intake
from .rules import Household, screen_all

app = FastAPI(title="Public Benefits Navigator")

# Permissive CORS so the UI works even when index.html is opened directly as a
# file (or in a preview pane) and falls back to calling the local server. This
# is a local screening tool with no secrets in the API; if deployed publicly,
# lock allow_origins down to the real frontend origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"


class StructuredIntake(BaseModel):
    household_size: int = Field(ge=1)
    monthly_income: int = Field(ge=0)
    region: str = "contiguous"
    state: str | None = None
    is_pregnant: bool = False
    num_children_under_5: int = 0
    num_children_under_19: int = 0
    has_member_over_60: bool = False
    has_member_with_disability: bool = False
    earned_income_annual: int | None = None
    heating_cost_burden: bool = False
    explain: bool = True  # set false to skip the Claude explanation call


class TextIntake(BaseModel):
    description: str
    explain: bool = True


def _run(household: Household, explain: bool) -> dict:
    results = screen_all(household)
    payload = {
        "household": asdict(household),
        "pct_of_poverty_line": round(household.fpl_ratio() * 100),
        "results": [asdict(r) for r in results],
        "summary": explain_results(household, results) if explain else None,
    }
    return payload


@app.get("/")
def index():
    return FileResponse(FRONTEND)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "claude_enabled": bool(os.environ.get("ANTHROPIC_API_KEY")),
    }


@app.post("/api/screen")
def screen(intake: StructuredIntake):
    """Screen from structured fields. No LLM involved in the determination."""
    household = Household(
        household_size=intake.household_size,
        monthly_income=intake.monthly_income,
        region=intake.region,  # type: ignore[arg-type]
        state=intake.state,
        is_pregnant=intake.is_pregnant,
        num_children_under_5=intake.num_children_under_5,
        num_children_under_19=intake.num_children_under_19,
        has_member_over_60=intake.has_member_over_60,
        has_member_with_disability=intake.has_member_with_disability,
        earned_income_annual=intake.earned_income_annual,
        heating_cost_burden=intake.heating_cost_burden,
    )
    return _run(household, intake.explain)


@app.post("/api/screen-text")
def screen_text(intake: TextIntake):
    """Screen from a free-text description. Claude parses; rules engine decides."""
    household, question = parse_intake(intake.description)
    if question is not None:
        return {"needs_clarification": True, "question": question}
    return _run(household, intake.explain)
