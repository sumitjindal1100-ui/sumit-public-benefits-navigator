# Public Benefits Navigator

> One of seven projects in my portfolio: <https://sumitjindal1100-ui.github.io/>. This one is a FastAPI app, so it runs locally rather than on GitHub Pages. See **Run it** below.

A screening tool that helps people find out which government benefits they likely
qualify for — **SNAP, Medicaid, CHIP, WIC, LIHEAP, and the Earned Income Tax
Credit** — and what to do next. Built with Claude for the parts Claude is good at,
and deliberately *not* for the parts it shouldn't touch.

You can describe your situation in plain language ("I'm a single mom with two
kids, I make about $1,500 a month") or fill out a short form. In return you get a
program-by-program eligibility screen and a warm, plain-language summary with
concrete next steps.

---

## The core design decision: a hybrid, not an "ask the LLM" app

The obvious way to build this is to hand the whole problem to Claude: "here's a
household, tell them what they qualify for." **I didn't, on purpose.**

Eligibility determinations affect whether a stressed family gets food assistance
or health coverage. If an LLM hallucinates an income threshold, someone gets told
they don't qualify when they do — or the reverse. That's not an acceptable
failure mode for this audience.

So the app splits the work along a clear line:

| Job | Who does it | Why |
|---|---|---|
| **Eligibility determination** | A deterministic rules engine (`backend/rules.py`) — plain Python, no LLM | Must be auditable, testable, and correct. Every threshold traces to a published 2024 federal guideline. Every rule is covered by an eval. |
| **Understanding the user** | Claude (`parse_intake`) | Turning messy free text into structured facts is exactly what an LLM is good at. |
| **Explaining the result** | Claude (`explain_results`) | Plain-language, 6th-grade-reading-level, multilingual-friendly explanation — again, an LLM strength. |

Claude is told, in its system prompt, that it must **not** change a
determination — only explain it. The determination has already been made by code
that a caseworker could read and verify.

This is the "tell a stakeholder we shouldn't build *that*" judgment in concrete
form: the valuable, defensible product keeps the LLM out of the decision and uses
it generously everywhere else.

---

## What's in the box

```
benefits-navigator/
├── backend/
│   ├── rules.py          # Deterministic eligibility engine (the source of truth)
│   ├── claude_layer.py   # Claude: intake parsing + plain-language explanation
│   └── app.py            # FastAPI: serves the UI and the screening API
├── frontend/
│   └── index.html        # Single-page app (form mode + free-text mode)
├── evals/
│   ├── eval_cases.py     # Hand-verified households + expected eligibility
│   └── run_evals.py      # Eval harness / CI gate for the rules engine
├── requirements.txt
├── run.ps1               # One-command launcher (Windows)
└── .env.example
```

## Run it

**Windows (PowerShell):**

```powershell
cd benefits-navigator
.\run.ps1
```

**Any platform:**

```bash
pip install -r requirements.txt
# optional — enables Claude features:
export ANTHROPIC_API_KEY="sk-ant-..."
python -m uvicorn backend.app:app --reload --port 8000
```

Then open <http://127.0.0.1:8000>.

**No API key? It still works.** The structured form runs fully offline, and
free-text mode falls back to asking for the two facts it needs. The Claude key
only unlocks natural-language intake and the LLM-written summary — the
determinations never depended on it.

## Run the evals

There are two suites, matching the two-layer design:

**1. Rules-engine evals (offline, the hard CI gate):**

```bash
python -m evals.run_evals
```

```
Running 7 eval cases against the rules engine
[PASS] Single parent, 2 kids, part-time work — deep poverty
[PASS] Working couple, no kids — just over Medicaid, under SNAP edge
...
22/22 assertions passed.
All eligibility determinations match hand-verified expectations.
```

The eval suite is the safety net for the part that has to be right. It already
earned its keep: while writing the test cases I encoded two thresholds wrong in
my own "ground truth," and the harness caught both — a couple at $25,200/yr with
no kids is *over* the childless-adult EITC limit, and a single earner at 135% of
poverty is still *under* the 138% Medicaid line. When a guideline changes year to
year, this file is where you update expectations and immediately see what breaks.

**2. Intake-parsing evals (the Claude layer):**

```bash
python -m evals.run_intake_evals
```

These hold `parse_intake()` to account: given a free-text description, does
Claude extract the right structured fields? The cases target what a parser
fumbles — income stated annually or weekly (must normalize to gross monthly),
ages mapped to the under-5 / under-19 buckets, and descriptions missing a
critical fact (should ask a clarifying question, not invent a number). Income is
checked with tolerance; everything else exact. This suite needs `ANTHROPIC_API_KEY`
and **skips cleanly with exit code 0** when it's absent, so offline CI still
passes on the rules-engine suite alone.

## The API

| Endpoint | What it does |
|---|---|
| `GET /api/health` | Status + whether Claude is connected |
| `POST /api/screen` | Structured intake → determinations + summary (no LLM in the decision) |
| `POST /api/screen-text` | Free-text intake → Claude parses → rules engine decides |

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/screen \
  -H "Content-Type: application/json" \
  -d '{"household_size":3,"monthly_income":1500,"num_children_under_5":1,"num_children_under_19":2,"earned_income_annual":18000}'
```

## How Claude is used (technically)

- **Model:** `claude-opus-4-8` with adaptive thinking.
- **Intake:** structured outputs (`output_config.format` with a JSON schema) so the
  parsed household always comes back in exactly the shape the rules engine expects
  — including a `clarifying_question` field Claude sets when a critical fact is
  missing, rather than guessing.
- **Explanation:** a tightly-scoped system prompt that forbids re-deciding
  eligibility and caps length/reading level.

## Honest limitations (and what I'd do next)

This is a screening prototype, not a certified determination system. Specifically:

- **State variation is approximated.** Medicaid expansion status, CHIP/pregnancy
  income limits, and LIHEAP ceilings vary by state; the engine uses representative
  federal screens and flags the assumption in each result. The clear next step is
  a per-state rules table keyed off the `state` field already collected at intake.
- **Net-income tests aren't computed.** SNAP for elderly/disabled households turns
  on deductions (medical, shelter) the intake doesn't capture, so those cases are
  surfaced as "maybe — apply anyway" rather than decided.
- **Guidelines are hardcoded to 2024.** They should load from a dated data file so
  the annual update is a data change, not a code change.

The thing I'd protect through all of that: the line between the rules engine and
the LLM. Everything above can grow without ever letting the model make the call.
