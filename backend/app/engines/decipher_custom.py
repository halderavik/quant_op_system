"""Write the custom code of programming requests into the survey, after checking it.

A request's ``CustomCode`` goes where it belongs: an ``exec`` before, inside or after its
question (or in the survey's init code), a ``validate`` in the question, attributes on
the question or survey element, CSS in the survey's ``respview.client.css`` style, and
JavaScript in the question's ``question.after`` style. Each piece follows a
``CUSTOM`` comment that names the request, so a programmer can find it.

Nothing here runs the code. ``code_problems`` refuses code that has no place in a survey,
and a piece with problems is left out with a warning rather than written in.
"""

from __future__ import annotations

import ast
import re
import textwrap
import xml.etree.ElementTree as ET

from app.engines.decipher_exec import lint
from app.engines.decipher_styles import STYLE_VERSIONS
from app.schemas.programming_request import CustomCode, ProgrammingRequest

QUESTION_TAGS = {"radio", "checkbox", "number", "float", "text", "textarea", "select", "html"}
# Reason: attributes that hold the survey together; a request may not change them.
_LOCKED = {"label", "name", "where", "compat", "delphi", "state", "builderCompatible", "secure"}
_PLAIN_ATTRIBUTE = re.compile(
    r"^(?:shuffle|optional|atleast|atmost|exactly|verify|size|grouping|adim|minRanks|amount|"
    r"randomize|rowCond|colCond|choiceCond|cond|uses|sst|autosubmit|unique|averages|values|"
    r"rowLegend|colLegend|displayOnError|ratingDirection|fir|mobile|mobileDevices|"
    r"autoRecover|onLoad|rightOf|leftOf|pages|keepRows)$"
)
_PREFIXED_ATTRIBUTE = re.compile(r"^(?:ss|html):[A-Za-z][A-Za-z0-9_]*$")
# Reason: a dynamic style only in a version that works at the survey's compat level.
_STYLE_SETTING = re.compile(r"^(" + "|".join(STYLE_VERSIONS) + r"):[A-Za-z][A-Za-z0-9_]*$")
_CSS_REFUSED = (
    (re.compile(r"@import", re.I), "@import"),
    (re.compile(r"url\(\s*['\"]?\s*(?:https?:|//)", re.I), "files from other sites"),
    (re.compile(r"expression\s*\(", re.I), "CSS expressions"),
    (re.compile(r"javascript:", re.I), "javascript: links"),
    (re.compile(r"</?\s*(?:style|script)", re.I), "style or script tags"),
    (re.compile(r"\]\]>"), "a CDATA end"),
)
_SCRIPT_REFUSED = (
    (re.compile(r"https?:|//[a-z0-9.-]+\.[a-z]{2,}", re.I), "addresses of other sites"),
    (
        re.compile(r"\bfetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource", re.I),
        "network calls",
    ),
    (re.compile(r"\beval\s*\(|new\s+Function|setTimeout\s*\(\s*['\"]", re.I), "eval"),
    (
        re.compile(r"document\.cookie|localStorage|sessionStorage|indexedDB", re.I),
        "cookies or browser storage",
    ),
    (re.compile(r"importScripts|document\.write", re.I), "loading or writing scripts"),
    (re.compile(r"</?\s*script", re.I), "script tags"),
    (re.compile(r"\]\]>"), "a CDATA end"),
)


def survey_helpers(survey: ET.Element) -> set[str]:
    """Names the survey's own exec blocks define (functions and top-level variables)."""
    names: set[str] = set()
    for element in survey.iter("exec"):
        try:
            tree = ast.parse(textwrap.dedent(element.text or ""))
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


def code_problems(
    item: CustomCode,
    known: set[str],
    questions: set[str],
    helpers: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """Why a piece of custom code may not go into the survey.

    Args:
        item: The code.
        known: Labels the survey defines (questions and hidden variables).
        questions: Question ids of the questionnaire.
        helpers: Names the survey's own execs define, which code may call but not redefine.

    Returns:
        Plain sentences; empty when the code may be used.
    """
    problems: list[str] = []
    if item.target != "survey" and item.target not in questions:
        problems.append(f"{item.target} is not a question of this questionnaire.")
    if item.kind in {"exec", "validate"}:
        if not item.code.strip():
            problems.append("The code is empty.")
        if item.kind == "validate" and item.target == "survey":
            problems.append("A validate belongs to a question, not the survey.")
        problems.extend(lint(item.code, known, helpers))
        if "]]>" in item.code:
            problems.append("The code may not contain ']]>'.")
    elif item.kind == "attrs":
        if not item.attrs:
            problems.append("No attributes were given.")
        for attribute in item.attrs:
            name = attribute.name.strip()
            if name in _LOCKED:
                problems.append(f"A request may not change the {name} attribute.")
            elif not (
                _PLAIN_ATTRIBUTE.match(name)
                or _PREFIXED_ATTRIBUTE.match(name)
                or _STYLE_SETTING.match(name)
            ):
                problems.append(f"{name} is not an attribute requests may set.")
            elif name == "uses" and attribute.value.strip() not in STYLE_VERSIONS.values():
                problems.append(
                    f"uses={attribute.value!r} is not a style version this survey can use; "
                    f"use one of {', '.join(sorted(STYLE_VERSIONS.values()))}."
                )
            if attribute.name in {"cond", "rowCond", "colCond", "choiceCond"}:
                problems.extend(lint(attribute.value, known | {"row", "col", "choice"}))
    elif item.kind == "pipe":
        if item.target == "survey":
            problems.append("A pipe belongs to a question's wording.")
        if not item.replace.strip():
            problems.append("A pipe needs the placeholder text it replaces.")
        if "\n" in item.code.strip() or "}" in item.code:
            problems.append("A pipe is one expression without braces.")
        problems.extend(lint(item.code, known, helpers))
    elif item.kind == "style":
        if item.target != "survey":
            problems.append("CSS goes on the survey; scope it to a question with #question_LABEL.")
        problems.extend(
            f"CSS may not use {what}."
            for pattern, what in _CSS_REFUSED
            if pattern.search(item.code)
        )
    elif item.kind == "script":
        if item.target == "survey":
            problems.append("JavaScript goes on the question that needs it.")
        problems.extend(
            f"JavaScript may not use {what}."
            for pattern, what in _SCRIPT_REFUSED
            if pattern.search(item.code)
        )
    return list(dict.fromkeys(problems))


def apply_custom(
    survey: ET.Element,
    requests: list[ProgrammingRequest],
    labels: dict[str, str],
    questions: set[str],
) -> list[str]:
    """Write every request's custom code into the survey tree.

    Args:
        survey: The survey element, with every question already in it.
        requests: The questionnaire's programming requests.
        labels: Question and derived variable ids to XML labels.
        questions: Question ids.

    Returns:
        Warnings: pieces left out and why.
    """
    warnings: list[str] = []
    known = {element.get("label") or "" for element in survey.iter() if element.get("label")}
    helpers = survey_helpers(survey)
    nodes = {
        element.get("label"): element
        for element in survey.iter()
        if element.tag in QUESTION_TAGS and element.get("label")
    }
    parents = {child: parent for parent in survey.iter() for child in parent}
    css: list[str] = []
    for request in requests:
        if request.status == "needs_input":
            continue
        for item in request.custom:
            problems = code_problems(item, known, questions, helpers)
            node = nodes.get(labels.get(item.target, "")) if item.target != "survey" else survey
            if node is None and not problems:
                problems.append(f"{item.target} is not in the survey XML.")
            if problems:
                warnings.append(
                    f"Request '{_short(request.text)}': {item.kind} code for {item.target} "
                    f"was left out: {problems[0]}"
                )
                continue
            assert node is not None
            note = ET.Comment(f" CUSTOM ({request.id}): {_comment(item.note or request.text)} ")
            if item.kind == "style":
                css.append(
                    f"/* {request.id}: {_css_comment(item.note or request.text)} */\n"
                    f"{item.code.strip()}"
                )
            elif item.kind == "attrs":
                for attribute in item.attrs:
                    node.set(_qualified(attribute.name.strip()), attribute.value)
                _before(survey if node is survey else parents.get(node, survey), node, note)
            elif item.kind == "pipe":
                if not _pipe(node, item):
                    warnings.append(
                        f"Request '{_short(request.text)}': the wording of {item.target} has no "
                        f"'{item.replace}', so nothing was piped."
                    )
                    continue
                _before(parents.get(node, survey), node, note)
            elif item.kind == "script":
                node.append(note)
                style = ET.SubElement(node, "style", {"name": "question.after"})
                style.text = f"<script>\n{item.code.strip()}\n</script>"
            elif item.kind == "validate":
                existing = node.find("validate")
                if existing is None:
                    node.append(note)
                    existing = ET.SubElement(node, "validate")
                    existing.text = ""
                existing.text = (existing.text or "").rstrip("\n")
                existing.text = (existing.text + "\n" if existing.text else "") + (
                    item.code.strip() + "\n"
                )
            elif node is survey:
                _survey_exec(survey, item, note)
            else:
                _question_exec(node, parents.get(node, survey), item, note)
    if css:
        style = ET.Element("style", {"name": "respview.client.css", "mode": "after"})
        style.text = "<style>\n" + "\n\n".join(css) + "\n</style>"
        place = _after_setup(survey)
        survey.insert(place, ET.Comment(" CUSTOM: look and feel requests "))
        survey.insert(place + 1, style)
    return warnings


def _pipe(node: ET.Element, item: CustomCode) -> bool:
    """Put ``${code}`` where the placeholder stands in the title (or the comment)."""
    shown = "${" + item.code.strip() + "}"
    for tag in ("title", "comment"):
        part = node.find(tag)
        if part is None:
            continue
        for element in part.iter():
            for attribute in ("text", "tail"):
                value = getattr(element, attribute)
                if element is part and attribute == "tail":
                    continue
                if value and item.replace in value:
                    setattr(element, attribute, value.replace(item.replace, shown))
                    return True
    return False


def _survey_exec(survey: ET.Element, item: CustomCode, note: ET.Element) -> None:
    element = ET.Element("exec", {"when": item.when} if item.when else {})
    element.text = item.code.strip()
    place = _after_setup(survey)
    survey.insert(place, note)
    survey.insert(place + 1, element)


def _question_exec(
    node: ET.Element, parent: ET.Element, item: CustomCode, note: ET.Element
) -> None:
    element = ET.Element("exec")
    element.text = item.code.strip()
    if item.position == "inside":
        node.append(note)
        node.append(element)
        return
    place = list(parent).index(node) + (1 if item.position == "after" else 0)
    if item.position == "after":
        # Reason: the compiler puts a <suspend/> after each question; code after it runs
        # on the next page, once the answer is stored.
        while place < len(parent) and parent[place].tag == "suspend":
            place += 1
    parent.insert(place, note)
    parent.insert(place + 1, element)


def _before(parent: ET.Element, node: ET.Element, note: ET.Element) -> None:
    if node is parent:
        parent.insert(_after_setup(parent), note)
        return
    parent.insert(list(parent).index(node), note)


def _after_setup(survey: ET.Element) -> int:
    """Where survey-wide code goes: after the sample sources and init code."""
    place = 0
    for index, child in enumerate(list(survey)):
        if child.tag in {"samplesources", "style"} or (
            child.tag == "exec" and child.get("when") in {"init", "started"}
        ):
            place = index + 1
    return place


def _qualified(name: str) -> str:
    from app.engines.decipher_markup import qualified

    return qualified(name)


def _comment(text: str) -> str:
    return " ".join(text.replace("--", "- -").split())[:300]


def _css_comment(text: str) -> str:
    return _comment(text).replace("*/", "* /")


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 80 else text[:77] + "..."


__all__ = ["apply_custom", "code_problems"]
