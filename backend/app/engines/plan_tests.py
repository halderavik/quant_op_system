"""Tests generated from the plan, the quota setup and the lookups, run on the survey XML.

Two kinds, both offline (``engines.request_check`` walks the XML; nothing runs real code):

* **Checks**: scripted respondents with what must happen, written from the plan rather
  than by a model. A least-fill or random choice whose values have conditions gets one
  respondent per value who may only get that value ("bought coffee only: hCAT holds
  coffee"); every screen-out answer of a question asked of everyone gets a respondent
  who picks it; every lookup value that screens out gets a respondent who types a key
  for it ("ZIP 00901: screened out").
* **Coverage**: many random respondents, most steered past the screen-outs, with
  least fill drawn at random. It reports values of an assigned variable no respondent
  got (one side of a random or least-fill branch never taken), section orders never
  seen, code the survey would stop on, and code the walker cannot simulate.

Live runs go through ``services.live_respondent``; test completes count toward
least-fill quotas, so the report reminds the researcher to reset data before launch.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from app.engines.request_check import Labels, Survey, labels_for, run_checks, walk
from app.schemas.decipher import DecipherProgram
from app.schemas.expression import Comparison
from app.schemas.programming_request import (
    CheckResult,
    Expectation,
    RequestCheck,
    ScriptedAnswer,
)
from app.schemas.questionnaire import Questionnaire

COVERAGE_RESPONDENTS = 200
_DEVICES = ("desktop", "smartphone", "tablet")
RESET_REMINDER = (
    "Test completes count toward least-fill quotas: reset the survey's data in Decipher "
    "before launch."
)


def plan_checks(document: Questionnaire) -> list[RequestCheck]:
    """Scripted respondents written from the plan, the quotas, the lookups and the typing tools.

    Args:
        document: Questionnaire with programming and quotas.

    Returns:
        Checks, each with one expectation.
    """
    checks: list[RequestCheck] = []
    checks.extend(_assignment_checks(document))
    checks.extend(_screen_out_checks(document))
    checks.extend(_lookup_checks(document))
    checks.extend(_typing_checks(document))
    checks.extend(_link_checks(document))
    return checks


def _link_checks(document: Questionnaire) -> list[RequestCheck]:
    """One respondent per value of a variable read from the survey link (``?list=8``)."""
    found: list[RequestCheck] = []
    for variable in document.derived_variables:
        name = variable.link_variable
        if not name or variable.multiple:
            continue
        for value in variable.values:
            if not value.link_values:
                continue
            given = value.link_values[0]
            found.append(
                RequestCheck(
                    name=f"{variable.id}: a link with {name}={given} gives {value.label}",
                    link={name: given},
                    expect=[Expectation(kind="value", question=variable.id, value=str(value.code))],
                )
            )
    return found


def _typing_checks(document: Questionnaire) -> list[RequestCheck]:
    from app.engines.typing_tool import typing_checks

    return typing_checks(document)[0]


def _assignment_checks(document: Questionnaire) -> list[RequestCheck]:
    questions = {question.id: question for question in document.questions}
    found: list[RequestCheck] = []
    for variable in document.derived_variables:
        if not variable.assign or not variable.values:
            continue
        conditions = [value.when for value in variable.values]
        if not all(isinstance(item, Comparison) and item.op == "eq" for item in conditions):
            continue
        sources = {item.ref for item in conditions}  # type: ignore[union-attr]
        if len(sources) != 1:
            continue
        source = questions.get(next(iter(sources)))
        if source is None or source.type not in {"single_select", "multi_select", "screener"}:
            continue
        for value, condition in zip(variable.values, conditions, strict=True):
            code = str(condition.value)  # type: ignore[union-attr]
            found.append(
                RequestCheck(
                    name=f"{variable.id}: only {value.label} open, so {value.label} is chosen",
                    answers=[ScriptedAnswer(question=source.id, codes=[code])],
                    expect=[Expectation(kind="value", question=variable.id, value=str(value.code))],
                )
            )
    return found


def _screen_out_checks(document: Questionnaire) -> list[RequestCheck]:
    found: list[RequestCheck] = []
    for question in document.questions:
        if question.display_if is not None:
            continue
        for option in question.options:
            if not option.terminate:
                continue
            found.append(
                RequestCheck(
                    name=f"{question.id} = {option.code} ({option.label[:40]}): screened out",
                    answers=[ScriptedAnswer(question=question.id, codes=[str(option.code)])],
                    expect=[Expectation(kind="terminated")],
                )
            )
    return found


def _lookup_checks(document: Questionnaire) -> list[RequestCheck]:
    found: list[RequestCheck] = []
    for lookup in document.lookups:
        for value in lookup.values:
            if not value.terminate:
                continue
            key = next((key for key, code in lookup.table.items() if code == str(value.code)), None)
            if key is None:
                continue
            found.append(
                RequestCheck(
                    name=f"{lookup.question} = {key} ({lookup.id} {value.label}): screened out",
                    answers=[ScriptedAnswer(question=lookup.question, value=key)],
                    expect=[Expectation(kind="terminated")],
                )
            )
    return found


@dataclass
class Coverage:
    """What many random respondents did."""

    respondents: int = 0
    completed: int = 0
    terminated: dict[str, int] = field(default_factory=dict)
    # Last question and error of respondents who neither finished nor were screened out.
    stopped: dict[str, int] = field(default_factory=dict)
    # Assigned variable -> value label -> respondents who got it.
    assigned: dict[str, dict[str, int]] = field(default_factory=dict)
    # Assigned variable -> value labels no respondent got.
    never: dict[str, list[str]] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)
    unsimulated: list[str] = field(default_factory=list)


def coverage(
    document: Questionnaire, program: DecipherProgram, respondents: int = COVERAGE_RESPONDENTS
) -> Coverage:
    """Take random respondents through the XML and tally the branches they took.

    Args:
        document: Questionnaire (for the assigned variables).
        program: Its compiled survey (XML, data files, quota sheets).
        respondents: How many; three in four avoid screen-out answers.

    Returns:
        Tallies and what was never reached.
    """
    from app.engines.decipher_virtual import random_answers
    from app.services.live_respondent import avoid_rows, default_text

    result = Coverage(respondents=respondents)
    if not program.xml:
        return result
    survey = Survey(program.xml, program.data_files, program.quota_sheets)
    identity = Labels(questions={label: label for label in survey.questions}, rows={}, cols={})
    avoid = avoid_rows(survey)
    labels = labels_for(document, program)
    # Reason: a typed ZIP that a lookup knows takes the respondent down its branch.
    lookup_keys = {
        labels.questions.get(lookup.question, lookup.question): sorted(lookup.table)[:200]
        for lookup in document.lookups
        if lookup.table
    }
    assigned = {
        variable.id: labels.questions.get(variable.id, variable.id)
        for variable in document.derived_variables
        if variable.assign or variable.device
    }
    texts = {
        label: {row.label: row.text for row in survey.questions[label].rows}
        for label in assigned.values()
        if label in survey.questions
    }
    failures: dict[str, None] = {}
    unsimulated: dict[str, None] = {}
    for seed in range(respondents):
        rng = random.Random(seed)
        answers = random_answers(survey, rng)
        for label, answer in list(answers.items()):
            question = survey.questions[label]
            if question.tag in {"text", "textarea"} and answer.value is not None:
                keys = lookup_keys.get(label)
                typed = rng.choice(keys) if keys else default_text(question, "5")
                answers[label] = answer.model_copy(update={"value": typed})
        answers = {
            label: _within_rules(survey.questions[label], answer, rng)
            for label, answer in answers.items()
        }
        if seed % 4:
            answers = {
                label: _steer(answer, avoid.get(label, set()), rng)
                for label, answer in answers.items()
            }
        run = walk(
            survey,
            answers,
            identity,
            seed,
            set(),
            device=_DEVICES[seed % len(_DEVICES)],
            link=_random_link(document, survey, rng),
        )
        if run.completed:
            pass
        elif not run.terminated and run.asked:
            stopped = run.asked[-1]
            reason = run.errors.get(stopped, "")
            result.stopped[f"{stopped}: {reason}" if reason else stopped] = (
                result.stopped.get(f"{stopped}: {reason}" if reason else stopped, 0) + 1
            )
        if run.completed:
            result.completed += 1
        if run.terminated:
            result.terminated[run.terminated] = result.terminated.get(run.terminated, 0) + 1
        for failure in run.failures:
            failures.setdefault(failure, None)
        for owner, what in run.unsimulated.items():
            unsimulated.setdefault(f"{owner}: {what}", None)
        for variable_id, label in assigned.items():
            state = run.state.get(label)
            if state is None:
                continue
            for row in [state.single] if state.single else sorted(state.multi):
                text = texts.get(label, {}).get(row, row)
                tally = result.assigned.setdefault(variable_id, {})
                tally[text] = tally.get(text, 0) + 1
    for variable_id, label in assigned.items():
        missing = [
            text
            for text in texts.get(label, {}).values()
            if text not in result.assigned.get(variable_id, {})
        ]
        if missing:
            result.never[variable_id] = missing
    result.failures = list(failures)[:20]
    result.unsimulated = list(unsimulated)[:20]
    return result


def _within_rules(question: Any, answer: Any, rng: random.Random) -> Any:
    """Keep a random answer inside the question's own rules (at most, exclusive, ranks).

    Coverage is about where respondents go, so answers the page would refuse are
    corrected rather than counted as stops.
    """
    element = question.element
    if question.tag == "checkbox" and answer.codes:
        exclusive = {row.label for row in question.rows if row.element.get("exclusive") == "1"}
        codes = list(answer.codes)
        if len(codes) > 1 and set(codes) & exclusive:
            kept = [code for code in codes if code not in exclusive]
            codes = kept or codes[:1]
        limit = _whole(element.get("atmost")) or _whole(element.get("exactly"))
        if limit and len(codes) > limit:
            codes = rng.sample(codes, limit)
        return answer.model_copy(update={"codes": codes})
    ranks = _whole(element.get("minRanks")) or _whole(element.get("maxRanks"))
    if question.tag == "select" and ranks and question.rows and question.choices:
        from app.schemas.programming_request import Cell

        rows = rng.sample([row.label for row in question.rows], min(ranks, len(question.rows)))
        choices = [choice.label for choice in question.choices][: len(rows)]
        return answer.model_copy(
            update={
                "cells": [
                    Cell(row=row, value=choice) for row, choice in zip(rows, choices, strict=False)
                ]
            }
        )
    return answer


def _whole(text: str | None) -> int | None:
    try:
        return int(text) if text else None
    except ValueError:
        return None


def _steer(answer: Any, avoid: set[str], rng: random.Random) -> Any:
    """Change a random answer that would screen out into one that does not, when possible."""
    if not avoid or not getattr(answer, "codes", None):
        return answer
    kept = [code for code in answer.codes if code not in avoid]
    if kept:
        return answer.model_copy(update={"codes": kept})
    return answer


def _random_link(document: Questionnaire, survey: Survey, rng: random.Random) -> dict[str, str]:
    """Link values for a random respondent: a sample source, and each link variable's values."""
    link: dict[str, str] = {}
    if survey.list_values:
        link["list"] = rng.choice(survey.list_values)
    for variable in document.derived_variables:
        name = variable.link_variable
        if not name or name == "list":
            continue
        values = [item for value in variable.values for item in value.link_values]
        if values:
            link[name] = rng.choice(values)
    return link


def run_plan_tests(
    document: Questionnaire, program: DecipherProgram, respondents: int = COVERAGE_RESPONDENTS
) -> dict[str, Any]:
    """Generate the checks, run them and the coverage run, and summarise.

    Args:
        document: Questionnaire.
        program: Its compiled survey.
        respondents: Coverage respondents.

    Returns:
        Checks with results, coverage, request results and a one-line summary.
    """
    checks = plan_checks(document)
    labels = labels_for(document, program)
    results: list[CheckResult] = (
        run_checks(
            program.xml,
            checks,
            labels,
            set(),
            files=program.data_files,
            quotas=program.quota_sheets,
        )
        if checks and program.xml
        else []
    )
    report = coverage(document, program, respondents)
    requests = [
        {"id": request.id, "text": request.text[:200], "status": request.status}
        for request in document.requests
    ]
    passed = sum(1 for result in results if result.status == "passed")
    failed = [result for result in results if result.status == "failed"]
    parts = [f"{passed} of {len(results)} generated checks passed"]
    if failed:
        parts.append(f"{len(failed)} failed")
    parts.append(f"{report.completed} of {report.respondents} random respondents completed")
    if report.never:
        parts.append(f"{len(report.never)} assigned variable(s) with values never given")
    if report.failures:
        parts.append(f"{len(report.failures)} code failure(s)")
    return {
        "checks": [
            {
                "name": check.name,
                "status": result.status,
                "detail": result.detail,
            }
            for check, result in zip(checks, results, strict=False)
        ],
        "coverage": {
            "respondents": report.respondents,
            "completed": report.completed,
            "terminated": report.terminated,
            "stopped": report.stopped,
            "assigned": report.assigned,
            "never": report.never,
            "failures": report.failures,
            "unsimulated": report.unsimulated,
        },
        "requests": requests,
        "reminder": RESET_REMINDER,
        "summary": "; ".join(parts) + ".",
    }


__all__ = ["coverage", "plan_checks", "run_plan_tests", "RESET_REMINDER"]
