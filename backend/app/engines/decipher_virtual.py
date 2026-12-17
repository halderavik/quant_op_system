"""Reporting setup: Decipher virtual questions and datamap labels.

A virtual question is computed when the report or data download runs, never during the
interview, so it can be added or fixed after fielding without touching respondents
(Decipher: "Adding Virtual Questions to the Report"). The form is a question with its rows
and a ``<virtual>`` element holding the same Python an exec would run::

    <radio label="vAGE"><title>Age band</title>
      <virtual>if S2.ival lt 35: vAGE.val = vAGE.r1.index ...</virtual>
      <row label="r1" value="1">18-34</row> ...
    </radio>

Because nothing in the survey can read it, a derived variable marked ``virtual`` is only
compiled that way when no condition, pipe, quota, terminate or code in the survey refers to
it; otherwise it stays a hidden question and the build says why.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from app.schemas.questionnaire import DerivedVariable, Questionnaire

# SPSS limits for variable and value labels (bytes; one byte per character for ASCII).
SPSS_VARIABLE_LABEL = 256
SPSS_VALUE_LABEL = 120


def is_virtual(node: ET.Element) -> bool:
    """A question computed at report time (a ``<virtual>`` child or ``virtual`` attribute)."""
    return node.get("virtual") is not None or node.find("virtual") is not None


def virtual_code(node: ET.Element) -> str:
    """The Python a virtual question runs."""
    inner = node.find("virtual")
    if inner is not None:
        return (inner.text or "").strip()
    value = node.get("virtual") or ""
    return "" if value.strip() in {"", "1"} else value.strip()


def _mentions(element: ET.Element, name: str) -> bool:
    pattern = re.compile(rf"(?<![\w.]){re.escape(name)}(?!\w)")
    if element.tag is ET.Comment:
        return False
    if any(pattern.search(value) for key, value in element.attrib.items() if key != "label"):
        return True
    return bool(element.text and pattern.search(element.text))


def apply_virtuals(
    survey: ET.Element, variables: list[DerivedVariable], labels: dict[str, str]
) -> list[str]:
    """Turn unreferenced derived variables marked ``virtual`` into virtual questions.

    Args:
        survey: Built survey element (before indenting).
        variables: The questionnaire's derived variables.
        labels: Question and variable ids to XML labels.

    Returns:
        Warnings for variables kept as hidden questions, with the reason.
    """
    warnings: list[str] = []
    parents = {child: parent for parent in survey.iter() for child in parent}
    for variable in variables:
        if not variable.virtual:
            continue
        name = labels.get(variable.id, variable.id)
        node = next(
            (item for item in survey.iter() if item.get("label") == name and item.tag != "exec"),
            None,
        )
        reason = _kept_reason(variable)
        parent = parents.get(node) if node is not None else None
        exec_node = None
        if node is not None and parent is not None and reason is None:
            siblings = list(parent)
            at = siblings.index(node)
            # The generator writes the fill code right after the hidden question
            # (Decipher refuses code that sets a question before it is reached);
            # older surveys hold it just before.
            after = next((item for item in siblings[at + 1 :] if item.tag is not ET.Comment), None)
            before = next(
                (item for item in reversed(siblings[:at]) if item.tag is not ET.Comment), None
            )
            for near in (after, before):
                if near is not None and near.tag == "exec" and not near.get("when"):
                    exec_node = near
                    break
            if exec_node is None:
                reason = "it has no code to compute it"
        if node is not None and reason is None:
            own = {node, exec_node, *node.iter()}
            users = sorted(
                {
                    _owner(item, parents)
                    for item in survey.iter()
                    if item not in own and _mentions(item, name)
                }
            )
            if users:
                reason = "the survey uses it (" + ", ".join(users[:4]) + ")"
        if node is None or parent is None or exec_node is None or reason is not None:
            warnings.append(
                f"{variable.id} stays a hidden question, not a virtual one: "
                f"{reason or 'it was not built'}."
            )
            continue
        parent.remove(exec_node)
        node.attrib.pop("where", None)
        node.attrib.pop("optional", None)
        inner = ET.Element("virtual")
        inner.text = "\n" + (exec_node.text or "").strip() + "\n"
        title = node.find("title")
        node.insert(list(node).index(title) + 1 if title is not None else 0, inner)
    return warnings


def _kept_reason(variable: DerivedVariable) -> str | None:
    if variable.link_variable:
        return "it is read from the survey link during the interview"
    if variable.assign:
        return "it is assigned during the interview"
    if any(value.terminate for value in variable.values):
        return "it screens respondents out"
    return None


def _owner(element: ET.Element, parents: dict[ET.Element, ET.Element]) -> str:
    current: ET.Element | None = element
    while current is not None:
        if current.get("label"):
            return current.get("label") or ""
        current = parents.get(current)
    return element.tag if isinstance(element.tag, str) else "code"


def datamap_issues(document: Questionnaire) -> list[str]:
    """Labels that will be cut short in an SPSS file, with what to do about it."""
    long_titles = [
        question.id
        for question in document.questions
        if len(question.report_label or question.text or "") > SPSS_VARIABLE_LABEL
    ]
    long_values = sorted(
        {
            question.id
            for question in document.questions
            for option in question.options
            if len(option.label or "") > SPSS_VALUE_LABEL
        }
    )
    issues = []
    if long_titles:
        issues.append(
            f"Question text longer than SPSS's {SPSS_VARIABLE_LABEL}-character variable label "
            f"at {', '.join(long_titles[:10])}: give each a short reporting label."
        )
    if long_values:
        issues.append(
            f"Answer labels longer than SPSS's {SPSS_VALUE_LABEL}-character value label at "
            f"{', '.join(long_values[:10])}: they are cut short in the SPSS file."
        )
    return issues


def virtual_issues(
    xml: str, respondents: int = 25, files: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """Run every virtual question's code over default and random respondents.

    A virtual question that would fail in Decipher's report shows up here, before upload.

    Returns:
        Logic-test issues (kind ``virtual_code``), one per failing virtual question.
    """
    import random

    from app.engines.request_check import Labels, Survey, walk

    survey = Survey(xml, files)
    if not survey.virtuals:
        return []
    identity = Labels(questions={label: label for label in survey.questions}, rows={}, cols={})
    failures: dict[str, list[str]] = {}
    for seed in range(respondents):
        answers = random_answers(survey, random.Random(seed))
        run = walk(survey, answers, identity, seed, set(), virtuals=True)
        for failure in run.failures:
            label, _, why = failure.partition(":")
            if label in survey.virtuals:
                failures.setdefault(label, []).append(why.strip())
    issues = []
    for label, found in failures.items():
        issues.append(
            {
                "question_id": label,
                "kind": "virtual_code",
                "count": len(found),
                "examples": [],
                "message": f"Virtual question {label} {found[0]} for {len(found)} of "
                f"{respondents} simulated respondents; the report would fail there.",
            }
        )
    return issues


_RANGE = re.compile(r"range\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)")


def random_answers(survey: Any, rng: Any) -> dict[str, Any]:
    """A random, valid-looking answer to every question respondents see, by XML label."""
    from app.schemas.programming_request import Cell, ScriptedAnswer

    answers: dict[str, Any] = {}
    for label, question in survey.questions.items():
        if question.hidden or question.in_loop:
            continue
        rows = [part.label for part in question.rows]
        cols = [part.label for part in question.cols]
        choices = [part.label for part in question.choices]
        tag = question.tag
        if tag in {"number", "float"}:
            found = _RANGE.search(question.element.get("verify") or "")
            low, high = (int(found.group(1)), int(found.group(2))) if found else (0, 10)
            if rows:
                cells = [Cell(row=row, value=str(rng.randint(low, high))) for row in rows]
                answers[label] = ScriptedAnswer(question=label, cells=cells)
            else:
                answers[label] = ScriptedAnswer(question=label, value=str(rng.randint(low, high)))
        elif tag in {"text", "textarea"}:
            answers[label] = ScriptedAnswer(question=label, value="abc")
        elif tag == "select" and choices:
            if rows:
                cells = [Cell(row=row, value=rng.choice(choices)) for row in rows]
                answers[label] = ScriptedAnswer(question=label, cells=cells)
            else:
                answers[label] = ScriptedAnswer(question=label, codes=[rng.choice(choices)])
        elif rows and cols:
            cells = [Cell(row=row, value=rng.choice(cols)) for row in rows]
            answers[label] = ScriptedAnswer(question=label, cells=cells)
        elif rows or cols:
            items = rows or cols
            if tag == "checkbox":
                picked = rng.sample(items, rng.randint(1, len(items)))
                answers[label] = ScriptedAnswer(question=label, codes=picked)
            else:
                answers[label] = ScriptedAnswer(question=label, codes=[rng.choice(items)])
    return answers


__all__ = [
    "random_answers",
    "SPSS_VALUE_LABEL",
    "SPSS_VARIABLE_LABEL",
    "apply_virtuals",
    "datamap_issues",
    "is_virtual",
    "virtual_code",
    "virtual_issues",
]
