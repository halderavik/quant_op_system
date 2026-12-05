"""Logic test for MaxDiff and conjoint: the XML against the stored design, every version and task.

A design is finite, so nothing is sampled: for each version and task the items (in
order) or concepts the XML shows are worked out from its own data, conditions and
order map (read, never executed; see ``choice_xml``) and compared with the stored
design. The XML is also checked for what the data needs: every version reachable,
one task per loop pass, best and worst never the same item, item codes stored as
codes, and None as the question has it.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from app.engines.choice_xml import Exercise, read_exercises
from app.engines.decipher_choice import NONE_VALUE, _stale, _tasks
from app.schemas.choice import ChoiceDesign
from app.schemas.questionnaire import Question, Questionnaire

_EXAMPLES = 3


def exercise_issues(
    document: Questionnaire,
    xml: str,
    label_of: dict[str, str],
    designs: dict[str, ChoiceDesign] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Check every MaxDiff and conjoint question's programmed exercise.

    Args:
        document: Questionnaire the XML was built from.
        xml: Survey XML.
        label_of: Decipher label of each question id.
        designs: Stored designs by question id, or None to check the XML against itself.

    Returns:
        Issues in the logic test's shape, and warnings.
    """
    exercises = [q for q in document.questions if q.type in {"maxdiff", "conjoint"}]
    if not exercises:
        return [], []
    try:
        found = read_exercises(ET.fromstring(xml))
    except ET.ParseError:
        return [], []
    issues: list[dict[str, Any]] = []
    warnings: list[str] = []
    for question in exercises:
        design = (designs or {}).get(question.id)
        if design is not None and design.kind != question.type:
            design = None
        exercise = found.get(label_of.get(question.id, question.id))
        if exercise is None:
            if design is not None:
                issues.append(
                    _issue(
                        question,
                        "exercise_missing",
                        1,
                        [],
                        f"{question.id} has a design, but the XML has no exercise for it. "
                        "Program the survey again.",
                    )
                )
            else:
                warnings.append(
                    f"{question.id} has no design yet, so its exercise is not in the XML and was "
                    "not checked."
                )
            continue
        if designs is None:
            warnings.append(
                f"{question.id}: the stored design was not available, so the XML's exercise was "
                "checked against itself only."
            )
        issues.extend(_check(question, exercise, design))
    return issues, warnings


def _check(
    question: Question, exercise: Exercise, design: ChoiceDesign | None
) -> list[dict[str, Any]]:
    """Everything wrong with one exercise."""
    found: list[dict[str, Any]] = []
    qid = question.id
    if design is not None:
        if exercise.design != _tasks(design):
            wrong = [
                {"version": str(v + 1), "task": str(t + 1)}
                for v, tasks in enumerate(_tasks(design))
                for t, task in enumerate(tasks)
                if v >= len(exercise.design)
                or t >= len(exercise.design[v])
                or exercise.design[v][t] != task
            ]
            found.append(
                _issue(
                    question,
                    "design_differs",
                    max(len(wrong), 1),
                    wrong[:_EXAMPLES],
                    f"The XML holds a different design for {qid} from the one stored under "
                    "Designs (it was generated or uploaded again after programming). Program "
                    "the survey again so respondents get the stored design.",
                )
            )
        stale = _stale(question, design)
        if stale:
            found.append(_issue(question, "design_question", 1, [], f"{qid}: {stale}"))
    versions = len(exercise.design)
    if len(exercise.versions) != versions or not exercise.random_version:
        found.append(
            _issue(
                question,
                "versions",
                1,
                [
                    {
                        "versions in design": str(versions),
                        "version rows": str(len(exercise.versions)),
                    }
                ],
                f"{qid}: the hidden question {exercise.version_label} does not give each "
                f"respondent one of the {versions} versions at random, so some versions are "
                "never asked.",
            )
        )
    elif exercise.version_values != [str(number) for number in range(1, versions + 1)]:
        found.append(
            _issue(
                question,
                "versions",
                1,
                [],
                f"{qid}: {exercise.version_label} does not store versions as 1 to {versions}, "
                "so the data cannot be matched to the design.",
            )
        )
    tasks = {len(version) for version in exercise.design}
    if tasks != {exercise.tasks}:
        found.append(
            _issue(
                question,
                "tasks",
                1,
                [
                    {
                        "tasks in design": ", ".join(map(str, sorted(tasks))),
                        "loop passes": str(exercise.tasks),
                    }
                ],
                f"{qid}: the loop asks {exercise.tasks} tasks, but the design has "
                f"{', '.join(map(str, sorted(tasks)))} per version.",
            )
        )
    if exercise.kind == "maxdiff":
        found.extend(_maxdiff(question, exercise))
    else:
        found.extend(_conjoint(question, exercise, design))
    return found


def _maxdiff(question: Question, exercise: Exercise) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    qid = question.id
    wrong = []
    total = 0
    for version, tasks in enumerate(exercise.design):
        for task in range(1, len(tasks) + 1):
            if task > exercise.tasks:
                continue
            total += 1
            wanted, shown = exercise.items(version, task), exercise.shown(version, task)
            if [str(code) for code in shown] != [str(code) for code in wanted]:
                wrong.append(
                    {
                        "version": str(version + 1),
                        "task": str(task),
                        "design": ", ".join(map(str, wanted)),
                        "XML shows": ", ".join(map(str, shown)) or "nothing",
                    }
                )
    if wrong:
        found.append(
            _issue(
                question,
                "task_items",
                len(wrong),
                wrong[:_EXAMPLES],
                f"In {len(wrong)} of {total} tasks, {qid} shows other items, or the same items "
                "in another order, than the design.",
            )
        )
    attributes = exercise.attributes
    if attributes.get("adim") != "cols" or attributes.get("unique") != "1":
        found.append(
            _issue(
                question,
                "best_worst",
                1,
                [],
                f"{qid}: a task can take the same item as most and least important "
                '(the task question needs adim="cols" and unique="1").',
            )
        )
    stored = []
    for position, (row, code) in enumerate(exercise.item_of_row.items(), start=1):
        value = exercise.row_values.get(row, str(position))
        if str(code).lstrip("-").isdigit() and value != str(code):
            stored.append({"item": str(code), "stored as": value})
    if stored:
        found.append(
            _issue(
                question,
                "stored_codes",
                len(stored),
                stored[:_EXAMPLES],
                f"{qid}: Decipher would store row positions, not item codes, for "
                f"{len(stored)} item(s), so the data would not match the design.",
            )
        )
    return found


def _conjoint(
    question: Question, exercise: Exercise, design: ChoiceDesign | None
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    qid = question.id
    concepts = {len(task) for version in exercise.design for task in version}
    if concepts != {len(exercise.concepts)}:
        found.append(
            _issue(
                question,
                "concepts",
                1,
                [
                    {
                        "concepts in design": ", ".join(map(str, sorted(concepts))),
                        "concept rows": str(len(exercise.concepts)),
                    }
                ],
                f"{qid}: each task has {len(exercise.concepts)} concept rows, but the design "
                f"has {', '.join(map(str, sorted(concepts)))} concepts per task.",
            )
        )
    if design is not None:
        wanted = [[attribute.name, attribute.levels] for attribute in design.attributes]
        if exercise.levels != wanted:
            found.append(
                _issue(
                    question,
                    "levels",
                    1,
                    [],
                    f"{qid}: the XML writes concepts with other attributes or level text "
                    "than the stored design.",
                )
            )
    bad_levels = [
        {"version": str(v + 1), "task": str(t + 1), "concept": str(c + 1)}
        for v, version in enumerate(exercise.design)
        for t, task in enumerate(version)
        for c, concept in enumerate(task)
        if len(concept) != len(exercise.levels)
        or any(
            not 1 <= int(level) <= len(labels)
            for level, (_, labels) in zip(concept, exercise.levels, strict=False)
        )
    ]
    if bad_levels:
        found.append(
            _issue(
                question,
                "levels",
                len(bad_levels),
                bad_levels[:_EXAMPLES],
                f"{qid}: {len(bad_levels)} concept(s) use a level the attribute does not have, "
                "so Decipher would stop with an error on that screen.",
            )
        )
    setup = question.programming.choice if question.programming else None
    offered = setup.none_option if setup else bool(design and design.none_option)
    if offered and exercise.none_value != str(NONE_VALUE):
        found.append(
            _issue(
                question,
                "none_option",
                1,
                [],
                f"{qid} offers None of these, but the XML has no None row stored as {NONE_VALUE}.",
            )
        )
    elif not offered and exercise.none_value is not None:
        found.append(
            _issue(
                question,
                "none_option",
                1,
                [],
                f"{qid} has no None of these option, but the XML shows one.",
            )
        )
    return found


def _issue(
    question: Question, kind: str, count: int, examples: list[dict[str, str]], message: str
) -> dict[str, Any]:
    return {
        "question_id": question.id,
        "kind": kind,
        "count": count,
        "examples": examples,
        "message": message,
    }
