"""Proposal arithmetic: tasks and hours, a business-day timeline, and the price.

Everything here is a plain calculation from the inputs and the rate card, so the
proposal can be checked line by line. Hours scale with the questionnaire's size
(questions), the number of markets, open ends and deliverables; fieldwork days
scale with completes and incidence. The timeline runs in business days and
includes the client's review and sign-off steps.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

DEFAULT_RATES = {
    "Research director": 165.0,
    "Research manager": 115.0,
    "Survey programmer": 95.0,
    "Data processing": 85.0,
    "Coding": 60.0,
}


class Deliverables(BaseModel):
    """What the study delivers."""

    questionnaire_design: bool = True
    programming: bool = True
    tab_book: bool = True
    report: bool = True
    weighting: bool = False
    open_ends: int = Field(default=0, ge=0, le=50)
    tracking_waves: int = Field(default=1, ge=1, le=24)


class ProposalInputs(BaseModel):
    """Everything the proposal is worked out from."""

    title: str = "Study proposal"
    client: str = ""
    objectives: list[str] = Field(default_factory=list)
    audience: str = ""
    markets: list[str] = Field(default_factory=lambda: ["United States"])
    sample_size: int = Field(default=500, ge=10, le=100000)
    incidence: float = Field(default=0.6, gt=0, le=1)
    loi_minutes: int = Field(default=15, ge=1, le=90)
    questions: int = Field(default=0, ge=0, le=500)
    cost_per_complete: float = Field(default=0.0, ge=0)
    sample_note: str = ""
    deliverables: Deliverables = Field(default_factory=Deliverables)
    currency: str = "GBP"
    rates: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_RATES))
    translation_per_word: float = Field(default=0.12, ge=0)
    contingency: float = Field(default=0.10, ge=0, le=0.5)
    start: date | None = None


def build(inputs: ProposalInputs) -> dict[str, Any]:
    """Work out the tasks, timeline and price.

    Args:
        inputs: Proposal inputs.

    Returns:
        ``tasks`` (role, hours, cost), ``timeline`` (phases with dates),
        ``price`` (lines and totals), and the ``assumptions`` behind them.
    """
    questions = inputs.questions or inputs.loi_minutes  # about one question a minute
    markets = max(1, len(inputs.markets))
    extra_markets = markets - 1
    deliver = inputs.deliverables
    tasks: list[dict[str, Any]] = []

    def task(name: str, role: str, hours: float) -> None:
        hours = round(hours * 2) / 2
        if hours > 0:
            rate = float(inputs.rates.get(role, 0.0))
            tasks.append(
                {
                    "task": name,
                    "role": role,
                    "hours": hours,
                    "rate": rate,
                    "cost": round(hours * rate, 2),
                }
            )

    task(
        "Kick-off and project management",
        "Research manager",
        6 + 2 * markets + 2 * deliver.tracking_waves,
    )
    if deliver.questionnaire_design:
        task("Questionnaire design", "Research manager", 8 + 0.25 * questions)
        task("Questionnaire review", "Research director", 2 + 0.05 * questions)
    if deliver.programming:
        task(
            "Survey programming and testing",
            "Survey programmer",
            4 + 0.2 * questions + 2 * extra_markets,
        )
    task("Fieldwork management", "Research manager", 3 + 1.5 * markets)
    task("Data cleaning and checks", "Data processing", 4 + 1 * markets)
    if deliver.weighting:
        task("Weighting", "Data processing", 3 + markets)
    if deliver.tab_book:
        task("Tab book", "Data processing", 6 + 0.12 * questions * markets)
    if deliver.open_ends:
        per_open_end = 2 + inputs.sample_size / 500
        task("Open-end coding", "Coding", deliver.open_ends * per_open_end * markets)
    if deliver.report:
        task(
            "Analysis and report",
            "Research manager",
            16 + 2 * len(inputs.objectives) + 4 * extra_markets,
        )
        task(
            "Report review and presentation", "Research director", 4 + 0.5 * len(inputs.objectives)
        )
    # Each further wave repeats fieldwork, data and reporting at about 60% of the effort.
    if deliver.tracking_waves > 1:
        repeat = sum(
            t["hours"]
            for t in tasks
            if t["task"] not in {"Questionnaire design", "Questionnaire review"}
        )
        task(
            f"Waves 2 to {deliver.tracking_waves}",
            "Research manager",
            0.6 * repeat * (deliver.tracking_waves - 1) / 2,
        )
        task(
            f"Waves 2 to {deliver.tracking_waves} (data)",
            "Data processing",
            0.6 * repeat * (deliver.tracking_waves - 1) / 2,
        )

    labour = round(sum(t["cost"] for t in tasks), 2)
    completes = inputs.sample_size * markets * deliver.tracking_waves
    sample = round(completes * inputs.cost_per_complete, 2)
    words = questions * 35
    translation = round(words * inputs.translation_per_word * extra_markets, 2)
    lines = [
        {
            "item": "Research and data team",
            "detail": f"{sum(t['hours'] for t in tasks):g} hours",
            "amount": labour,
        },
        {
            "item": "Sample",
            "detail": f"{completes:,} completes at {inputs.cost_per_complete:,.2f} each"
            + (f" ({inputs.sample_note})" if inputs.sample_note else ""),
            "amount": sample,
        },
    ]
    if translation:
        lines.append(
            {
                "item": "Translation",
                "detail": f"{extra_markets} language(s), about {words:,} words each",
                "amount": translation,
            }
        )
    subtotal = round(sum(line["amount"] for line in lines), 2)
    contingency = round(subtotal * inputs.contingency, 2)
    timeline = _timeline(inputs, questions, markets)
    return {
        "tasks": tasks,
        "timeline": timeline,
        "price": {
            "currency": inputs.currency,
            "lines": lines,
            "subtotal": subtotal,
            "contingency_rate": inputs.contingency,
            "contingency": contingency,
            "total": round(subtotal + contingency, 2),
        },
        "fieldwork_days": next(p["days"] for p in timeline if p["phase"] == "Fieldwork"),
        "assumptions": _assumptions(inputs, questions, markets),
    }


def _timeline(inputs: ProposalInputs, questions: int, markets: int) -> list[dict[str, Any]]:
    """Phases in business days, each starting the day after the previous ends."""
    deliver = inputs.deliverables
    per_day = 250 * inputs.incidence  # completes a typical online panel delivers per market per day
    fieldwork = min(25, max(3, math.ceil(inputs.sample_size / max(per_day, 1))))
    phases: list[tuple[str, int, str]] = [("Kick-off", 1, "team")]
    if deliver.questionnaire_design:
        phases += [
            ("Questionnaire design", 3 if questions <= 25 else 5, "team"),
            ("Client review of the questionnaire", 2, "client"),
        ]
    if markets > 1:
        phases.append(("Translation and review", 4, "team"))
    if deliver.programming:
        phases += [
            ("Programming and testing", 2 if questions <= 25 else 4, "team"),
            ("Client review of the test link", 2, "client"),
        ]
    phases += [
        ("Soft launch", 1, "team"),
        ("Fieldwork", fieldwork, "team"),
        ("Data cleaning", 2, "team"),
    ]
    if deliver.tab_book:
        phases.append(("Tab book", 2, "team"))
    if deliver.report:
        phases += [
            ("Report", 4 if len(inputs.objectives) <= 4 else 6, "team"),
            ("Client review of the report", 2, "client"),
        ]
    day = inputs.start or _next_business_day(date.today())
    out = []
    for name, days, owner in phases:
        start = _business(day)
        end = _add_business_days(start, days - 1)
        out.append(
            {
                "phase": name,
                "days": days,
                "owner": owner,
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        )
        day = _add_business_days(end, 1)
    return out


def _assumptions(inputs: ProposalInputs, questions: int, markets: int) -> list[str]:
    notes = [
        f"About {questions} questions and {inputs.loi_minutes} minutes per interview"
        + ("" if inputs.questions else " (questions estimated from the interview length)")
        + ".",
        f"{inputs.sample_size:,} completes per market in {markets} market(s), with {inputs.incidence:.0%} incidence.",
        "Fieldwork assumes about 250 completes a day per market at full incidence; low incidence lengthens it.",
        "Client review steps take two business days each; a later decision moves every date after it.",
    ]
    if inputs.deliverables.tracking_waves > 1:
        notes.append(
            f"{inputs.deliverables.tracking_waves} waves; later waves reuse the questionnaire, programming and tab spec."
        )
    if markets > 1:
        notes.append(
            "Translation is priced per word for each market after the first, plus a review step."
        )
    notes.append(
        f"Contingency of {inputs.contingency:.0%} covers small changes; larger changes are re-quoted."
    )
    return notes


def _next_business_day(day: date) -> date:
    return _business(day + timedelta(days=1))


def _business(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def _add_business_days(day: date, days: int) -> date:
    day = _business(day)
    for _ in range(days):
        day = _business(day + timedelta(days=1))
    return day


__all__ = ["DEFAULT_RATES", "Deliverables", "ProposalInputs", "build"]
