"""Segment typing tools programmed into the survey: a respondent's segment from a few answers.

A typing tool scores every segment as a constant plus weighted answers and puts the
respondent in the segment that scores highest. The weights come from the project's
segmentation (``engines.segmentation.typing_tool``, the same numbers as its Excel scorer)
or from a client's sheet of weights (a logistic regression or a discriminant analysis's
classification functions, which score the same way).

The survey sets a hidden segment question in an exec after the last question the tool
reads::

    typing_SEG = [(1 if Q5.r1.c1 else 2 if Q5.r1.c2 else None), Q9.val, (1 if Q7.r3 else 0)]
    if None not in typing_SEG:
        scores_SEG = [0.25 + (1.5) * typing_SEG[0] + ..., ...]
        SEG.val = scores_SEG.index(max(scores_SEG))

Each answer is read by checking which answer is ticked rather than by position, so a
shuffled list or a reversed scale cannot change the number. A respondent who skipped a
question the tool reads gets no segment. ``score`` does the same sums in the same order,
so the offline checks and the Excel scorer agree with the survey.
"""

from __future__ import annotations

import re
from typing import Any

from app.errors import AppError
from app.schemas.decipher import QuotaSheet
from app.schemas.programming_request import (
    Cell,
    Expectation,
    RequestCheck,
    ScriptedAnswer,
)
from app.schemas.questionnaire import (
    DerivedValue,
    DerivedVariable,
    Question,
    Questionnaire,
    TypingInput,
    TypingTool,
)

CHOICE_TYPES = {"single_select", "screener", "rating"}
GRID_TYPES = {"grid", "matrix"}
NUMBER_TYPES = {"numeric", "allocation"}
_CONSTANT = {"constant", "intercept", "const", "(constant)", "bias"}
_NUMBER_TRIES = (0.0, 1.0, 2.0, 3.0, 5.0, 10.0, 20.0, 50.0, 100.0)


def _number(value: Any) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN is no number


def _codes(question: Question) -> list[tuple[str, float]]:
    """The answer codes that are numbers, with their numbers."""
    found = []
    for option in question.options:
        number = _number(option.code)
        if number is not None:
            found.append((str(option.code), number))
    return found


def input_problem(item: TypingInput, question: Question | None) -> str | None:
    """Why the survey cannot read this input as a number, or None."""
    if question is None:
        return f"{item.name} reads {item.question}, which is not in the questionnaire."
    kind = question.type
    if kind in GRID_TYPES:
        if item.row is None or not item.row.isdigit():
            return f"{item.name} reads the grid {question.id} but names no row."
        if not 1 <= int(item.row) <= len(question.matrix_items):
            return f"{item.name}: {question.id} has no row {item.row}."
        if not _codes(question):
            return f"{item.name}: the scale of {question.id} has no number codes."
        return None
    if kind == "multi_select":
        if item.row is None or item.row not in {str(o.code) for o in question.options}:
            return f"{item.name} reads {question.id}, a multiple choice, but names no answer of it."
        return None
    if kind in NUMBER_TYPES:
        if question.options and item.row is None:
            return f"{item.name} reads the number list {question.id} but names no row."
        if item.row is not None and item.row not in {str(o.code) for o in question.options}:
            return f"{item.name}: {question.id} has no row {item.row}."
        return None
    if kind in CHOICE_TYPES:
        if question.matrix_items:
            return f"{item.name} reads {question.id}, which has rows; name the grid row."
        if not _codes(question):
            return f"{item.name}: the answers of {question.id} have no number codes."
        return None
    return f"{item.name} reads {question.id}, a {kind} question; a typing tool needs a choice, grid or number."


def typing_problem(tool: TypingTool, questions: list[Question]) -> str | None:
    """Why the typing tool cannot be built, or None."""
    by_id = {question.id: question for question in questions}
    if not tool.inputs:
        return f"Typing tool {tool.id} reads no questions."
    if len(tool.values) < 2:
        return f"Typing tool {tool.id} needs at least two segments."
    for item in tool.inputs:
        problem = input_problem(item, by_id.get(item.question))
        if problem:
            return f"Typing tool {tool.id}: {problem}"
    names = {item.name for item in tool.inputs}
    for value in tool.values:
        code = str(value.code)
        if code not in tool.intercepts or code not in tool.weights:
            return f"Typing tool {tool.id} has no weights for segment {value.label}."
        missing = sorted(names - set(tool.weights[code]))
        if missing:
            return f"Typing tool {tool.id}: segment {value.label} has no weight for {', '.join(missing[:4])}."
    if tool.after is not None and tool.after not in by_id:
        return (
            f"Typing tool {tool.id} is set after {tool.after}, which is not in the questionnaire."
        )
    return None


def placed_after(tool: TypingTool, questions: list[Question]) -> str | None:
    """The question the segment is set after: the tool's, or the last one it reads."""
    if tool.after:
        return tool.after
    read = {item.question for item in tool.inputs}
    last = None
    for question in questions:
        if question.id in read:
            last = question.id
    return last


def with_typing_tools(document: Questionnaire) -> Questionnaire:
    """The questionnaire with each typing tool as a derived variable set after its last input."""
    if not document.typing_tools:
        return document
    known = {variable.id for variable in document.derived_variables}
    added = [
        DerivedVariable(
            id=tool.id,
            label=tool.label or tool.id,
            definition=(
                f"{tool.label or tool.id}: segment typed from "
                f"{', '.join(dict.fromkeys(item.question for item in tool.inputs))}"
            ),
            after=placed_after(tool, document.questions),
            values=tool.values,
            typing=tool,
        )
        for tool in document.typing_tools
        if tool.id not in known
    ]
    return document.model_copy(update={"derived_variables": [*document.derived_variables, *added]})


# The survey side.


def _chain(pairs: list[tuple[float, str]], otherwise: str = "None") -> str:
    """``(1 if Q.r1 else 2 if Q.r2 else None)``: the number of whichever answer is ticked."""
    if not pairs:
        return otherwise
    parts = " else ".join(f"{_literal(number)} if {test}" for number, test in pairs)
    return f"({parts} else {otherwise})"


def _literal(number: float) -> str:
    return str(int(number)) if number == int(number) and abs(number) < 1e15 else repr(number)


def input_expression(
    item: TypingInput,
    question: Question,
    label: str,
    rows: dict[str, str],
    cols: dict[str, str],
) -> str:
    """Decipher code giving the input's number, or None when it was not answered."""
    kind = question.type
    if kind in GRID_TYPES:
        row = rows[str(item.row)]
        return _chain([(n, f"{label}.{row}.{cols[code]}") for code, n in _codes(question)])
    if kind == "multi_select":
        return f"(1 if {label}.{rows[str(item.row)]} else 0)"
    if kind in NUMBER_TYPES:
        if item.row is not None:
            return f"{label}.{rows[str(item.row)]}.val"
        return f"{label}.val"
    return _chain([(n, f"{label}.{rows[code]}") for code, n in _codes(question) if code in rows])


def typing_code(
    tool: TypingTool,
    name: str,
    questions: dict[str, Question],
    labels: dict[str, str],
    rows: dict[str, dict[str, str]],
    cols: dict[str, dict[str, str]],
) -> str:
    """The exec that scores every segment and sets the hidden segment question."""
    answers = f"typing_{name}"
    scores = f"scores_{name}"
    reads = [
        input_expression(
            item,
            questions[item.question],
            labels[item.question],
            rows.get(item.question, {}),
            cols.get(item.question, {}),
        )
        for item in tool.inputs
    ]
    sums = []
    for value in tool.values:
        code = str(value.code)
        terms = [_literal(tool.intercepts[code])]
        terms += [
            f"({_literal(tool.weights[code][item.name])}) * {answers}[{index}]"
            for index, item in enumerate(tool.inputs)
        ]
        sums.append(" + ".join(terms))
    return (
        f"{answers} = [{', '.join(reads)}]\n"
        f"if None not in {answers}:\n"
        f"    {scores} = [{', '.join(sums)}]\n"
        f"    {name}.val = {scores}.index(max({scores}))"
    )


# The offline side.


def score(tool: TypingTool, numbers: list[float | None]) -> int | str | None:
    """The segment code the survey gives these input numbers (in ``tool.inputs`` order)."""
    if any(number is None for number in numbers):
        return None
    totals = []
    for value in tool.values:
        code = str(value.code)
        total = tool.intercepts[code]
        for item, number in zip(tool.inputs, numbers, strict=True):
            total = total + tool.weights[code][item.name] * float(number)  # type: ignore[arg-type]
        totals.append(total)
    return tool.values[totals.index(max(totals))].code


def answer_number(item: TypingInput, question: Question | None, answer: Any) -> float | None:
    """An input's number from a respondent's answer as the logic test keeps it."""
    if question is None:
        return None
    kind = question.type
    if kind == "multi_select":
        picked = answer if isinstance(answer, list) else []
        return 1.0 if str(item.row) in {str(code) for code in picked} else 0.0
    if answer is None:
        return None
    if kind in GRID_TYPES or (kind in NUMBER_TYPES and item.row is not None):
        if not isinstance(answer, dict):
            return None
        cell = answer.get(str(item.row), answer.get(item.row))
        return _number(cell)
    if isinstance(answer, (list, dict)):
        return None
    return _number(answer)


def typed_segment(
    tool: TypingTool, answers: dict[str, Any], questions: dict[str, Question]
) -> int | str | None:
    """The segment a respondent gets from their answers, or None while one is missing."""
    numbers = [
        answer_number(item, questions.get(item.question), answers.get(item.question))
        for item in tool.inputs
    ]
    return score(tool, numbers)


# Where the weights come from.


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def match_input(name: str, document: Questionnaire) -> TypingInput | None:
    """The question (and row) a data column or sheet row names: Q5, Q5r1, Q5_1, Q7_r3."""
    wanted = _plain(name)
    questions = sorted(document.questions, key=lambda q: len(q.id), reverse=True)
    for question in questions:
        own = _plain(question.id)
        if not own or not wanted.startswith(own):
            continue
        tail = wanted[len(own) :]
        if not tail:
            item = TypingInput(name=name, question=question.id)
            return item if input_problem(item, question) is None else None
        match = re.fullmatch(r"r?(\d+|[a-z0-9]+)", tail)
        if match is None:
            continue
        row = match.group(1)
        if question.type not in GRID_TYPES:
            codes = {str(o.code).lower(): str(o.code) for o in question.options}
            row = codes.get(row, row)
        item = TypingInput(name=name, question=question.id, row=row)
        if input_problem(item, question) is None:
            return item
    return None


def match_inputs(
    names: list[str], document: Questionnaire, mapping: dict[str, str] | None = None
) -> tuple[list[TypingInput], list[str]]:
    """Inputs for these names, and the names no question matches.

    Args:
        names: Data columns or sheet row names.
        document: Questionnaire.
        mapping: Name -> "Q5" or "Q5:1" (question, then the row) given by the researcher.
    """
    mapping = mapping or {}
    found: list[TypingInput] = []
    unmatched: list[str] = []
    for name in names:
        given = mapping.get(name)
        if given:
            question, _, row = given.partition(":")
            item = TypingInput(name=name, question=question.strip(), row=row.strip() or None)
        else:
            item = match_input(name, document)  # type: ignore[assignment]
        if item is None:
            unmatched.append(name)
        else:
            found.append(item)
    return found, unmatched


def from_segmentation(
    content: dict[str, Any],
    document: Questionnaire,
    *,
    name: str,
    label: str,
    k: int | None = None,
    mapping: dict[str, str] | None = None,
) -> TypingTool:
    """A typing tool from a segmentation solution's weights and segment names.

    Raises:
        AppError: No such solution, or a variable no question matches.
    """
    solutions = {int(item["k"]): item for item in content.get("solutions") or []}
    chosen = int(k if k is not None else content.get("chosen") or 0)
    solution = solutions.get(chosen)
    if solution is None or not solution.get("typing"):
        raise AppError(
            "That segmentation has no typing tool for this solution.", "bad_request", 400
        )
    typing = solution["typing"]
    inputs, unmatched = match_inputs(list(typing["variables"]), document, mapping)
    if unmatched:
        raise AppError(
            "No question matches these typing variables: "
            f"{', '.join(unmatched)}. Say which question (and row) each one is.",
            "bad_request",
            400,
        )
    names = {
        int(p["segment"]): str(p.get("name") or f"Segment {p['segment']}")
        for p in solution.get("profiles") or []
    }
    segments = [int(code) for code in typing["segments"]]
    return TypingTool(
        id=name,
        label=label or name,
        inputs=inputs,
        values=[
            DerivedValue(code=code, label=names.get(code, f"Segment {code}")) for code in segments
        ],
        intercepts={str(code): float(typing["intercepts"][str(code)]) for code in segments},
        weights={
            str(code): {key: float(w) for key, w in typing["coefficients"][str(code)].items()}
            for code in segments
        },
        source=f"Segments: {chosen}-segment solution",
        accuracy=typing.get("accuracy"),
    )


def read_weights(
    sheets: list[QuotaSheet],
) -> tuple[list[str], list[str], dict[str, float], dict[str, dict[str, float]]]:
    """A client's weights sheet: one column per segment, one row per question, and a constant.

    The table may also be the other way round (one row per segment). The constant row is
    named Constant, Intercept or (Constant).

    Returns:
        Input names, segment names, constants and weights by segment position ("1", "2", ...).

    Raises:
        AppError: No table with a constant and at least two segments.
    """
    for sheet in sheets:
        table = [
            [("" if cell is None else str(cell).strip()) for cell in row] for row in sheet.rows
        ]
        table = [row for row in table if any(row)]
        for grid in (table, _transpose(table)):
            found = _weights_table(grid)
            if found is not None:
                return found
    raise AppError(
        "The weights sheet needs one column per segment, one row per question and a "
        "Constant (or Intercept) row.",
        "bad_request",
        400,
    )


def _transpose(table: list[list[str]]) -> list[list[str]]:
    width = max((len(row) for row in table), default=0)
    padded = [row + [""] * (width - len(row)) for row in table]
    return [list(column) for column in zip(*padded, strict=True)] if padded else []


def _weights_table(
    table: list[list[str]],
) -> tuple[list[str], list[str], dict[str, float], dict[str, dict[str, float]]] | None:
    for start, header in enumerate(table):
        segments = [(index, text) for index, text in enumerate(header) if index > 0 and text]
        if len(segments) < 2:
            continue
        constants: dict[str, float] = {}
        weights: dict[str, dict[str, float]] = {str(n): {} for n in range(1, len(segments) + 1)}
        names: list[str] = []
        for row in table[start + 1 :]:
            key = row[0] if row else ""
            numbers = [_number(row[index]) if index < len(row) else None for index, _ in segments]
            if not key or any(number is None for number in numbers):
                continue
            if key.lower() in _CONSTANT:
                constants = {str(n): float(v) for n, v in enumerate(numbers, start=1)}  # type: ignore[arg-type]
                continue
            names.append(key)
            for n, value in enumerate(numbers, start=1):
                weights[str(n)][key] = float(value)  # type: ignore[arg-type]
        if constants and names:
            return names, [text for _, text in segments], constants, weights
    return None


def from_weights(
    sheets: list[QuotaSheet],
    document: Questionnaire,
    *,
    name: str,
    label: str,
    mapping: dict[str, str] | None = None,
    source: str = "client weights",
) -> TypingTool:
    """A typing tool from a client's sheet of weights.

    Raises:
        AppError: The sheet has no weights table, or a row no question matches.
    """
    names, segments, constants, weights = read_weights(sheets)
    inputs, unmatched = match_inputs(names, document, mapping)
    if unmatched:
        raise AppError(
            "No question matches these rows of the weights sheet: "
            f"{', '.join(unmatched)}. Say which question (and row) each one is.",
            "bad_request",
            400,
        )
    return TypingTool(
        id=name,
        label=label or name,
        inputs=inputs,
        values=[DerivedValue(code=n, label=text) for n, text in enumerate(segments, start=1)],
        intercepts=constants,
        weights=weights,
        source=source,
    )


# Checks the build runs on the survey.


def _domain(item: TypingInput, question: Question) -> list[float]:
    if question.type == "multi_select":
        return [0.0, 1.0]
    if question.type in NUMBER_TYPES:
        spec = question.programming
        low = spec.min_value if spec and spec.min_value is not None else None
        high = spec.max_value if spec and spec.max_value is not None else None
        tries = [
            n for n in _NUMBER_TRIES if (low is None or n >= low) and (high is None or n <= high)
        ]
        return sorted({*tries, *(x for x in (low, high) if x is not None)})
    return [number for _, number in _codes(question)]


def respondent_for(
    tool: TypingTool, segment: int | str, questions: dict[str, Question]
) -> list[float] | None:
    """Answers (one number per input) that put a respondent in ``segment``, or None."""
    domains = [_domain(item, questions[item.question]) for item in tool.inputs]
    if any(not domain for domain in domains):
        return None
    target = str(segment)
    others = [str(value.code) for value in tool.values if str(value.code) != target]

    def margin(numbers: list[float]) -> float:
        def total(code: str) -> float:
            value = tool.intercepts[code]
            for item, number in zip(tool.inputs, numbers, strict=True):
                value = value + tool.weights[code][item.name] * number
            return value

        mine = total(target)
        return mine - max(total(code) for code in others)

    numbers = [
        max(domain, key=lambda n, i=i: tool.weights[target][tool.inputs[i].name] * n)
        for i, domain in enumerate(domains)
    ]
    best = margin(numbers)
    for _ in range(6):
        improved = False
        for index, domain in enumerate(domains):
            for candidate in domain:
                trial = [*numbers[:index], candidate, *numbers[index + 1 :]]
                value = margin(trial)
                if value > best + 1e-12:
                    numbers, best, improved = trial, value, True
        if not improved:
            break
    if best <= 1e-9 or score(tool, list(numbers)) != segment:  # type: ignore[arg-type]
        return None
    return numbers


def scripted_answers(
    tool: TypingTool, numbers: list[float], questions: dict[str, Question]
) -> list[ScriptedAnswer]:
    """The scripted answers that give these input numbers."""
    by_question: dict[str, ScriptedAnswer] = {}
    for item, number in zip(tool.inputs, numbers, strict=True):
        question = questions[item.question]
        answer = by_question.setdefault(item.question, ScriptedAnswer(question=item.question))
        if question.type in GRID_TYPES:
            code = next(code for code, n in _codes(question) if n == number)
            answer.cells.append(Cell(row=str(item.row), value=code))
        elif question.type == "multi_select":
            if number:
                answer.codes.append(str(item.row))
        elif question.type in NUMBER_TYPES:
            if item.row is None:
                answer.value = _literal(number)
            else:
                answer.cells.append(Cell(row=str(item.row), value=_literal(number)))
        else:
            answer.codes = [next(code for code, n in _codes(question) if n == number)]
    # Reason: a grid needs every row answered, and a multiple choice at least one tick, or the
    # live survey stops the respondent; rows and answers the tool does not read cannot change
    # the segment.
    for qid, answer in by_question.items():
        question = questions[qid]
        if question.type in GRID_TYPES:
            given = {cell.row for cell in answer.cells}
            first = _codes(question)[0][0]
            for index in range(1, len(question.matrix_items) + 1):
                if str(index) not in given:
                    answer.cells.append(Cell(row=str(index), value=first))
            answer.cells.sort(key=lambda cell: int(cell.row))
        elif question.type == "multi_select" and not answer.codes:
            read = {str(item.row) for item in tool.inputs if item.question == qid}
            spare = next(
                (
                    str(option.code)
                    for option in question.options
                    if str(option.code) not in read and not option.exclusive
                ),
                None,
            )
            if spare is not None:
                answer.codes.append(spare)
    return list(by_question.values())


def typing_checks(document: Questionnaire) -> tuple[list[RequestCheck], list[str]]:
    """One scripted respondent per segment, and the segments no answers can reach.

    Each respondent's expected segment is worked out here with ``score``; the check runs
    the survey's own exec, so a pass means the survey and the weights agree.
    """
    questions = {question.id: question for question in document.questions}
    checks: list[RequestCheck] = []
    unreachable: list[str] = []
    for tool in document.typing_tools:
        if typing_problem(tool, document.questions):
            continue
        for value in tool.values:
            numbers = respondent_for(tool, value.code, questions)
            if numbers is None:
                unreachable.append(f"{tool.id}: no answers put a respondent in {value.label}.")
                continue
            checks.append(
                RequestCheck(
                    name=f"{tool.id}: answers typical of {value.label} are typed {value.label}",
                    answers=scripted_answers(tool, numbers, questions),
                    expect=[Expectation(kind="value", question=tool.id, value=str(value.code))],
                )
            )
    return checks, unreachable


__all__ = [
    "answer_number",
    "from_segmentation",
    "from_weights",
    "input_expression",
    "input_problem",
    "match_input",
    "match_inputs",
    "placed_after",
    "read_weights",
    "respondent_for",
    "score",
    "scripted_answers",
    "typed_segment",
    "typing_checks",
    "typing_code",
    "typing_problem",
    "with_typing_tools",
]
