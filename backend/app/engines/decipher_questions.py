"""Program one questionnaire question as a Decipher element."""

import re
import xml.etree.ElementTree as ET

from app.engines.decipher_expr import col_labels, horizontal_scale, safe_label
from app.engines.decipher_markup import (
    SurveyBuild,
    _comment_body,
    _condition,
    _item,
    _notes,
    _option_rows,
    _question_element,
    _terms_and_gotos,
    _titles,
    _warn,
    add_element,
    block_cells,
    column_condition,
    listed_condition,
    spec_of,
)
from app.engines.decipher_styles import STYLE_VERSIONS, apply_style, uses_select
from app.schemas.decipher import CoverageItem, Punch
from app.schemas.questionnaire import Question, Questionnaire

_CHOICE = {"single_select", "screener", "rating"}
# Reason: Forsta's rank sort style. Pinned so a live survey's style does not change under it.
_RANKSORT = STYLE_VERSIONS["ranksort"]
_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
_RANK_LIST = re.compile(
    r"\brank(?:ed|ing)?\s+1\s*(?:,\s*\d+\s*)*(?:,|-|–|to|through)\s*(\d+)\b", re.I
)
_TOP_N = re.compile(
    r"\b(?:top|first|best)\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
    r"|\brank\s+(?:only\s+|up\s+to\s+)?(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b",
    re.I,
)


def emit_question(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Append one question and the terminate or goto elements that follow it.

    Args:
        parent: Survey or block element.
        question: Question to program.
        build: Shared labels and warnings.

    Returns:
        Coverage for this question.
    """
    if question.unsupported:
        return _unsupported(parent, question, build)
    if question.type == "display":
        return _display(parent, question, build)
    if question.type == "terminate":
        return _terminate(parent, question, build)
    if question.type in _CHOICE or question.type == "multi_select":
        return _choice(parent, question, build)
    if question.type in {"grid", "matrix"}:
        if spec_of(question).bipolar:
            from app.engines.decipher_layouts import bipolar_problem, emit_bipolar

            problem = bipolar_problem(question)
            if problem is None:
                return emit_bipolar(parent, question, build)
            _warn(build, f"{problem} It is programmed as a plain grid.")
        return _grid(parent, question, build)
    if question.type == "numeric":
        if _is_zip(question):
            return _textarea(parent, _as_zip_text(question), build)
        return _numeric(parent, question, build)
    if question.type == "text":
        from app.engines.decipher_layouts import emit_item_text, text_items

        if text_items(question):
            return emit_item_text(parent, question, build)
        if _is_zip(question):
            # Reason: a ZIP question imported as text still needs the 5-digit box (P#16126 S3).
            return _textarea(parent, _as_zip_text(question), build)
        return _textarea(parent, question, build)
    if question.type == "date":
        return _date(parent, question, build)
    if question.type == "allocation":
        return _allocation(parent, question, build)
    if question.type == "rank":
        return _rank(parent, question, build)
    if question.type == "loop":
        return _loop(parent, question, build)
    if question.type in {"maxdiff", "conjoint"}:
        from app.engines.decipher_choice import emit_choice

        return emit_choice(parent, question, build)
    return _unsupported(parent, question, build)


def _choice(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a single-select, screener, rating, or multi-select.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    multi = question.type == "multi_select"
    spec = spec_of(question)
    if uses_select(question):
        return _dropdown(parent, question, build)
    node = _question_element(parent, "checkbox" if multi else "radio", question, build)
    _style(node, question, build)
    # Reason: a required checkbox already needs one answer; atleast="1" is only noise.
    if multi and question.required and (spec.min_choices or 1) > 1:
        node.set("atleast", str(spec.min_choices))
    if multi and spec.max_choices:
        node.set("atmost", str(spec.max_choices))
    punches = _option_rows(node, question, build, values=not multi)
    if not multi and horizontal_scale(question):
        # Reason: a scale laid out across the page is programmed as columns; the
        # label map already names them c1 ... c5 for conditions and terminates.
        for child in node:
            if child.tag == "row":
                child.tag = "col"
                child.attrib.pop("randomize", None)
    _terms_and_gotos(parent, question, build, punches)
    return _item(question, build, "checkbox" if multi else "radio", "programmed", [], punches)


def _dropdown(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """A single choice as Decipher's select with choices: a drop-down, slider or stars."""
    node = _question_element(parent, "select", question, build)
    _style(node, question, build)
    labels = build.rows.get(question.id, {})
    punches: list[Punch] = []
    # Reason: values go on every choice or none; Decipher rejects a mix.
    numbered = all(str(option.code).lstrip("-").isdigit() for option in question.options)
    for index, option in enumerate(question.options, start=1):
        label = labels.get(str(option.code), f"ch{index}")
        code = str(option.code)
        add_element(
            node,
            "choice",
            option.label,
            label=label,
            value=code if numbered else None,
        )
        punches.append(Punch(code=code, label=option.label, row_label=label))
    _terms_and_gotos(parent, question, build, punches)
    return _item(question, build, "select", "programmed", [], punches)


def _style(node: ET.Element, question: Question, build: SurveyBuild) -> None:
    """Apply the question's respondent-facing style, or warn that it does not fit."""
    from app.engines.decipher_styles import too_many_rows

    warning = apply_style(node, question)
    if warning:
        _warn(build, warning)
    crowded = too_many_rows(question)
    if crowded:
        _warn(build, crowded)


def _boxes(node: ET.Element, question: Question, build: SurveyBuild) -> list[Punch]:
    """Separate entry boxes (r1..rN) filled in order; the first one is required."""
    count = spec_of(question).boxes or 0
    if count < 2:
        return []
    name = build.labels[question.id]
    punches = []
    for index in range(1, count + 1):
        add_element(node, "row", "", label=f"r{index}")
        punches.append(Punch(code=str(index), label=f"Box {index}", row_label=f"r{index}"))
    add_element(
        node,
        "validate",
        f"for i in range(1, len({name}.rows)):\n"
        f"    if {name}.rows[i].val not in (None, '') and {name}.rows[i - 1].val in (None, ''):\n"
        '        error("Please fill in the boxes in order.")\n'
        f"if {name}.rows[0].val in (None, ''):\n"
        '    error("Please provide an answer.")\n',
    )
    return punches


def _grid(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a grid. Missing rows or scale points are not invented.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    tag = "checkbox" if spec_of(question).multiple else "radio"
    node = _question_element(parent, tag, question, build)
    _style(node, question, build)
    by_column = tag == "checkbox" and bool(
        re.search(
            r"\b(?:in|per|for) each column\b",
            " ".join([question.instruction or "", question.text]),
            re.I,
        )
    )
    if by_column:
        # Reason: "select all that apply in each column": one answer is needed, and "None
        # of these" clears the others, within a column rather than within a row.
        node.set("grouping", "cols")
    if tag == "checkbox" and question.required:
        node.set("atleast", "1")
    punches: list[Punch] = []
    columns = col_labels(question.options)
    codes = [str(option.code) for option in question.options]
    repeated = len(set(codes)) != len(codes)
    if repeated:
        # Reason: "Which is closer to your view?" pairs each numbered 1, 2 read as one
        # scale; Decipher needs unique column labels, so number them by position.
        _warn(
            build,
            f"{question.id} repeats answer codes ({', '.join(codes)}); it may be several "
            "either/or questions. Columns are numbered by position; check the structure.",
        )
    for position, option in enumerate(question.options, start=1):
        code = str(option.code)
        label, value = (f"c{position}", code) if repeated else columns[code]
        extra: dict[str, str] = {}
        shown = column_condition(question, option, build)
        if shown:
            extra["cond"] = shown
        if tag == "checkbox" and option.exclusive and not by_column:
            extra["exclusive"] = "1"
        if "cols" in (node.get("shuffle") or "") and (option.anchor or option.exclusive):
            extra["randomize"] = "0"
        add_element(node, "col", option.label, label=label, value=value, **extra)
        punches.append(Punch(code=code, label=option.label, row_label=label))
    row_names = build.rows.get(question.id, {})
    # Reason: reviewers expect "Other Private Label/Store Brand" and "None" closing a
    # shuffled brand grid to stay last, as in a plain list (P#16126 Q20).
    from app.engines.decipher_markup import _TAIL_ANSWER, plain_text

    tail: set[int] = set()
    for index in range(len(question.matrix_items), 0, -1):
        if not _TAIL_ANSWER.search(plain_text(question.matrix_items[index - 1])):
            break
        tail.add(index)
    if len(tail) == len(question.matrix_items):
        tail = set()
    shuffled = "rows" in (node.get("shuffle") or "")
    for index, item in enumerate(question.matrix_items, start=1):
        label = row_names.get(str(index), f"r{index}")
        attrs = {"randomize": "0"} if shuffled and index in tail else {}
        shown = listed_condition(spec_of(question).item_rows, index, build)
        if shown:
            attrs["cond"] = shown
        if by_column:
            if re.search(r"\(\s*(?:please\s+)?specify", item, re.I):
                attrs.update(open="1", openSize="25")
            if re.match(r"\W*none of\b", item, re.I):
                attrs["exclusive"] = "1"
        add_element(node, "row", item, label=label, **attrs)
        punches.append(Punch(code=str(index), label=item, row_label=label))
    block_cells(node, question, build)
    warnings: list[str] = []
    status = "programmed"
    if not question.matrix_items or not question.options:
        status = "partial"
        warnings.append(
            f"{question.id} has no rows or scale points, so no grid cells were invented."
        )
        _warn(build, warnings[-1])
    _terms_and_gotos(parent, question, build, punches)
    return _item(question, build, tag, status, warnings, punches)


_ZIP_WORDING = re.compile(r"\bzip(?:\s*code)?\b", re.I)


def _is_zip(question: Question) -> bool:
    """A single number entry that asks for a US ZIP code, which must keep its leading zeros."""
    if question.matrix_items:
        return False
    spec = spec_of(question)
    return spec.text_format == "zip5" or (
        spec.text_format is None and bool(_ZIP_WORDING.search(question.text or ""))
    )


def _as_zip_text(question: Question) -> Question:
    """The ZIP question as a one-line text box with the 5-digit check; Prefer not to answer stays."""
    spec = spec_of(question).model_copy(
        update={"text_format": "zip5", "single_line": True, "min_value": None, "max_value": None}
    )
    return question.model_copy(update={"type": "text", "programming": spec})


def _numeric(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a number entry without inventing a range.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    spec = spec_of(question)
    # Reason: Decipher's number element takes whole numbers only; float allows decimals.
    tag = "float" if spec.decimals else "number"
    node = _question_element(
        parent,
        tag,
        question,
        build,
        size=_number_size(spec.max_value),
        verify=_verify(spec.min_value, spec.max_value),
        amount=_whole(spec.total),
        **({"ss:listDisplay": "0"} if _rows_of(question) else {}),
    )
    _style(node, question, build)
    punches = (
        _option_rows(node, question, build) if _rows_of(question) else _boxes(node, question, build)
    )
    if not _rows_of(question):
        for code in spec.noanswer_codes:
            option = next((o for o in question.options if str(o.code) == str(code)), None)
            if option is not None:
                label = build.rows.get(question.id, {}).get(str(code), f"r{code}")
                add_element(node, "noanswer", option.label, label=label)
                punches.append(Punch(code=str(code), label=option.label, row_label=label))
    _terms_and_gotos(parent, question, build, punches)
    return _item(question, build, tag, "programmed", [], punches)


def _rows_of(question: Question) -> bool:
    """Whether a number question asks for one number per option (not only a no-answer box)."""
    noanswer = {str(code) for code in spec_of(question).noanswer_codes}
    return any(str(option.code) not in noanswer for option in question.options)


def _verify(low: float | None, high: float | None) -> str | None:
    """Decipher range check, such as range(0,999)."""
    if low is None and high is None:
        return None
    low_text = _whole(low) if low is not None else "0"
    high_text = _whole(high) if high is not None else "999999999"
    return f"range({low_text},{high_text})"


def _whole(value: float | None) -> str | None:
    """A number without a trailing .0."""
    if value is None:
        return None
    return str(int(value)) if float(value).is_integer() else str(value)


def _number_size(high: float | None) -> str:
    """Box width that fits the largest allowed number."""
    if high is None:
        return "5"
    return str(max(2, len(str(int(abs(high)))) + 1))


def _textarea(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program an open-end text question.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    spec = spec_of(question)
    tag = "text" if spec.single_line or (spec.boxes or 0) > 1 else "textarea"
    # Reason: reviewers flagged a 50-wide box for a 5-digit ZIP (P#16126 S3).
    size = ("5" if spec.text_format == "zip5" else "50") if tag == "text" else None
    node = _question_element(parent, tag, question, build, size=size)
    punches: list[Punch] = _boxes(node, question, build)
    for code in spec.noanswer_codes:
        option = next((o for o in question.options if str(o.code) == str(code)), None)
        if option is not None:
            label = build.rows.get(question.id, {}).get(str(code), f"r{code}")
            add_element(node, "noanswer", option.label, label=label)
            punches.append(Punch(code=str(code), label=option.label, row_label=label))
    warnings: list[str] = []
    script = _text_checks(build.labels[question.id], spec)
    if script and (spec.boxes or 0) > 1 and (spec.text_format or spec.max_chars):
        warnings.append(
            f"{question.id}: the format and length checks apply to one box; check them on each box"
        )
        _warn(build, warnings[-1])
    if script:
        add_element(node, "validate", script)
    _terms_and_gotos(parent, question, build, punches)
    return _item(question, build, tag, "programmed", warnings, punches)


_FORMAT_MESSAGES = {
    "zip5": "Please enter a 5-digit ZIP code.",
    "email": "Please enter a valid email address.",
}


def _text_checks(name: str, spec) -> str:
    """Length and format checks on a text answer, skipped when the box is left empty
    (a "Prefer not to answer" box leaves it empty)."""
    checks: list[str] = []
    if spec.min_chars:
        checks.append(
            f"if len(answer) lt {spec.min_chars}:\n"
            f'        error("Please enter at least {spec.min_chars} characters.")'
        )
    if spec.max_chars:
        checks.append(
            f"if len(answer) gt {spec.max_chars}:\n"
            f'        error("Please keep your answer to {spec.max_chars} characters or fewer.")'
        )
    if spec.text_format == "zip5":
        checks.append(
            f"if len(answer) != 5 or not answer.isdigit():\n        error({_FORMAT_MESSAGES['zip5']!r})"
        )
    elif spec.text_format == "digits" and spec.digits:
        checks.append(
            f"if len(answer) != {spec.digits} or not answer.isdigit():\n"
            f'        error("Please enter exactly {spec.digits} digits.")'
        )
    elif spec.text_format == "email":
        checks.append(
            "if '@' not in answer or '.' not in answer.split('@')[-1] or ' ' in answer:\n"
            f"        error({_FORMAT_MESSAGES['email']!r})"
        )
    if not checks:
        return ""
    body = "\n    ".join(checks)
    return f"answer = ({name}.val or '').strip()\nif answer:\n    {body}\n"


def _date(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a date as a text box with a real-date check and the plan's range.

    Compat 153 has no date picker or date verifier (checked live), so the date is typed in
    the plan's format; see ``decipher_dates``.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    from app.engines.decipher_dates import DEFAULT_FORMAT, date_validate

    label = build.labels[question.id]
    spec = spec_of(question)
    node = _question_element(parent, "text", question, build, size="10")
    script, warnings = date_validate(label, spec.date_format, spec.date_min, spec.date_max)
    add_element(node, "validate", script)
    for warning in warnings:
        _warn(build, warning)
    _terms_and_gotos(parent, question, build, [])
    note = f"{question.id} is typed as {spec.date_format or DEFAULT_FORMAT} (Decipher has no date picker)."
    return _item(
        question, build, "text", "partial" if warnings else "programmed", [*warnings, note], []
    )


def _allocation(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a 100-point allocation when the question has rows.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    spec = spec_of(question)
    total = spec.total if spec.total is not None else 100
    node = _question_element(parent, "number", question, build, size=_number_size(total))
    punches = _option_rows(node, question, build)
    warnings: list[str] = []
    status = "programmed"
    if punches:
        node.set("verify", _verify(spec.min_value or 0, spec.max_value or total) or "")
        node.set("amount", _whole(total) or "100")
        node.set("ss:listDisplay", "0")
    else:
        status = "partial"
        warnings.append(
            f"{question.id} has no allocation rows, so a total of 100 was not programmed."
        )
        _warn(build, warnings[-1])
    _terms_and_gotos(parent, question, build, punches)
    return _item(question, build, "number", status, warnings, punches)


def _rank(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a rank as Decipher's rank sort, or as a drop-down per item.

    Each option is a row and each rank position is a choice. ``unique="none,cols"``
    stops two items sharing a rank. A "top N" question gets N rank positions,
    optional rows, and a check that exactly N items were ranked.

    Checked live on selfserve/563/261207 at phone width: the rank sort ranks an item when
    it is tapped (no dragging needed), the data holds each item's rank (1 = first) and
    leaves an unranked item blank. ``dropdown`` drops the rank-sort style for plain
    drop-downs. Unranked items coded 0 (autofill ``zero_unselected``) go into a hidden
    number list ``LABEL_RANK`` set after the question, because a drop-down cannot hold 0.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    label = build.labels[question.id]
    count = len(question.options)
    top = spec_of(question).rank_positions or rank_limit(question)
    partial = top is not None and top < count
    spec = spec_of(question)
    plain = bool(spec.dropdown)
    node = _question_element(
        parent,
        "select",
        question,
        build,
        unique="none,cols",
        uses=None if plain else _RANKSORT,
    )
    positions = top if partial and top is not None else count
    if not plain:
        # Reason: Decipher rejects the ranksort style without minRanks, the items each respondent must rank.
        node.set("minRanks", str(max(positions, 1)))
    if partial:
        node.set("optional", "1")
    punches = _option_rows(node, question, build)
    for index in range(1, positions + 1):
        add_element(node, "choice", str(index), label=f"ch{index}", value=str(index))
    warnings: list[str] = []
    status = "programmed"
    if partial:
        # Reason: optional rows let respondents skip items, so the exact count is checked here.
        # An unranked row's val is -1 in Decipher, not None (checked live on 261207), so a
        # ranked row is one with ``any``.
        script = (
            f"ranked = len([row for row in {label}.rows if row.any])\n"
            f"if ranked != {positions}:\n"
            f'    error("Please rank exactly {positions} items")\n'
        )
        add_element(node, "validate", script)
    if count < 2:
        status = "partial"
        warnings.append(
            f"{question.id} is a rank with fewer than two items, so nothing can be ordered."
        )
        _warn(build, warnings[-1])
    _terms_and_gotos(parent, question, build, punches)
    if spec.autofill is not None and spec.autofill.mode == "zero_unselected":
        _rank_with_zeros(parent, question, node, build)
    return _item(question, build, "select", status, warnings, punches)


def rank_scores_label(label: str) -> str:
    """The hidden number list holding each item's rank, 0 when unranked."""
    return f"{label}_RANK"


def _rank_with_zeros(
    parent: ET.Element, question: Question, node: ET.Element, build: SurveyBuild
) -> None:
    """Each item's rank, or 0 when it was not ranked, in a hidden number list after the rank."""
    label = build.labels[question.id]
    name = rank_scores_label(label)
    # Reason: the hidden question reads the rank, so it must be on a later page.
    add_element(parent, "suspend")
    hidden = add_element(
        parent,
        "number",
        label=name,
        optional="1",
        size="3",
        where="execute,survey,report",
    )
    add_element(hidden, "title", f"{question.id}: rank of each item (0 = not ranked)")
    for row in node.findall("row"):
        add_element(hidden, "row", row.text or "", label=row.get("label") or "")
    add_element(
        hidden,
        "exec",
        f"for row in {label}.rows:\n    {name}.attr(row.label).val = row.val + 1 if row.any else 0",
    )


def rank_limit(question: Question) -> int | None:
    """Return N when the question asks for only the top N items.

    Args:
        question: Rank question.

    Returns:
        N, or None when every item is ranked.
    """
    blob = " ".join([question.text, question.instruction or "", *question.programmer_notes])
    # Reason: "RANK 1,2,3" or "rank 1-3" lists the positions; the last one is N.
    listed = _RANK_LIST.search(blob)
    if listed:
        return int(listed.group(1))
    match = _TOP_N.search(blob)
    if match is None:
        return None
    word = (match.group(1) or match.group(2)).lower()
    value = int(word) if word.isdigit() else _NUMBER_WORDS.get(word)
    return value if value and value > 0 else None


def _loop(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a loop shell. Nested questions are not invented.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    label = build.labels[question.id]
    _notes(parent, question)
    node = add_element(parent, "loop", label=label, vars="item", cond=_condition(question, build))
    _titles(node, question)
    block_label = safe_label(f"Block_{label}_body", build.used)
    block = add_element(node, "block", label=block_label)
    block.append(ET.Comment(" Nested questions are not in the questionnaire schema. "))
    punches: list[Punch] = []
    for index, option in enumerate(question.options, start=1):
        row_label = f"r{index}"
        row = add_element(node, "looprow", label=row_label)
        add_element(row, "loopvar", option.label, name="item")
        punches.append(Punch(code=str(option.code), label=option.label, row_label=row_label))
    warning = f"{question.id} is a loop. Nested questions are not in the questionnaire, so the loop body is empty."
    _warn(build, warning)
    return _item(question, build, "loop", "partial", [warning], punches)


def _display(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program respondent-facing display text.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    _notes(parent, question)
    add_element(
        parent,
        "html",
        question.text,
        label=build.labels[question.id],
        where="survey",
        cond=_condition(question, build),
    )
    return _item(question, build, "html", "programmed", [], [])


def _terminate(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Program a question whose only job is to end the interview.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Coverage item.
    """
    add_element(
        parent,
        "term",
        question.text or "Thank you for your time.",
        label=build.labels[question.id],
        cond=_condition(question, build) or "1",
    )
    return _item(question, build, "term", "programmed", [], [])


def _unsupported(parent: ET.Element, question: Question, build: SurveyBuild) -> CoverageItem:
    """Keep an unsupported question in the file as a programmer note.

    Args:
        parent: Parent element.
        question: Question.
        build: Shared build state.

    Returns:
        Partial coverage item.
    """
    warning = (
        f"{question.id} is marked unsupported and was exported as a note, not a live question."
    )
    _notes(parent, question)
    add_element(
        parent,
        "html",
        question.text,
        label=build.labels[question.id],
        where="survey",
    )
    parent.append(ET.Comment(f" {_comment_body(warning)} "))
    _warn(build, warning)
    return _item(question, build, "html", "partial", [warning], [])


LOOP_VAR = "item"


def loop_plan(questions: list[Question]) -> tuple[dict[str, list[Question]], set[str]]:
    """Which questions each loop holds, and which questions are emitted inside a loop.

    A loop starts at the question carrying ``programming.loop``; its body is that
    question (unless it is only a loop header) plus ``loop.questions``, in
    questionnaire order. A question already in an earlier loop is not used twice.

    Args:
        questions: Questions in order.

    Returns:
        Body questions by the id of the question that starts the loop, and the ids of
        every body question other than those starters.
    """
    by_id = {question.id: question for question in questions}
    order = {question.id: index for index, question in enumerate(questions)}
    plans: dict[str, list[Question]] = {}
    inside: set[str] = set()
    for question in questions:
        loop = spec_of(question).loop
        if loop is None or question.id in inside:
            continue
        ids = [] if question.type == "loop" else [question.id]
        ids += [
            qid
            for qid in loop.questions
            if qid in by_id and qid != question.id and qid not in inside
        ]
        ids = sorted(dict.fromkeys(ids), key=lambda qid: order[qid])
        plans[question.id] = [by_id[qid] for qid in ids]
        inside.update(qid for qid in ids if qid != question.id)
    return plans, inside


def emit_loop(
    parent: ET.Element, owner: Question, body: list[Question], build: SurveyBuild
) -> list[CoverageItem]:
    """Program a Decipher loop: the body questions once per item.

    Items are the loop's own list, or the answers of ``loop.source`` with each item
    shown only to respondents who chose it there. The placeholder in the wording
    (such as "[INSERT CATEGORY]") becomes the loop variable.

    Args:
        parent: Survey or block element.
        owner: Question that starts the loop (or a loop header).
        body: Questions asked once per item.
        build: Shared build state.

    Returns:
        Coverage for the loop header (when it is one) and every body question.
    """
    from app.services.special_options import is_extra

    loop = spec_of(owner).loop
    assert loop is not None
    # Reason: a loop header is itself in the questionnaire, so the loop keeps its label.
    label = (
        build.labels[owner.id] if owner.type == "loop" else safe_label(f"L_{owner.id}", build.used)
    )
    condition = _condition(owner, build) if owner.type == "loop" else None
    node = add_element(
        parent,
        "loop",
        label=label,
        vars=LOOP_VAR,
        randomizeChildren="1" if loop.randomize else None,
        cond=condition,
    )
    if owner.type == "loop":
        _notes(parent, owner)
        _titles(node, owner, build)
    block = add_element(node, "block", label=safe_label(f"BLK_{label}", build.used))
    items: list[CoverageItem] = []
    # Reason: Decipher copies the loop body once per item, so each looped question's label
    # carries the item ("Q6_[loopvar: label]" becomes Q6_1, Q6_2...), as our programmers write
    # it. A plain label is defined once per item and rejected as a duplicate. References to it
    # inside the loop use the same label; the plain label is restored for the rest of the survey.
    plain = {question.id: build.labels[question.id] for question in body}
    for question in body:
        build.labels[question.id] = looped_label(plain[question.id])
    try:
        for question in body:
            items.append(emit_question(block, _with_loop_var(question, loop.placeholder), build))
            add_element(block, "suspend")
    finally:
        build.labels.update(plain)
    warnings: list[str] = []
    source = build.questions.get(loop.source or "")
    source_label = build.labels.get(loop.source or "")
    variable = build.variables.get(loop.source or "")
    punches: list[Punch] = []
    if variable is not None and source is None and source_label:
        # Reason: a loop over a hidden variable's values ("each activation assigned"):
        # each value is an item, shown when the respondent has that value.
        rows = build.rows.get(variable.id, {})
        for value in variable.values:
            row = rows.get(str(value.code))
            looprow = add_element(
                node,
                "looprow",
                label=_loop_label(value.code),
                cond=f"{source_label}.{row}" if row else None,
            )
            add_element(looprow, "loopvar", value.label, name=LOOP_VAR)
            punches.append(
                Punch(code=str(value.code), label=value.label, row_label=_loop_label(value.code))
            )
    elif loop.source and (source is None or source_label is None):
        warnings.append(
            f"{owner.id}: the loop's items come from {loop.source}, which is not a question in this survey"
        )
    elif source is not None:
        rows = build.rows.get(source.id, {})
        # Reason: Other, None and Don't know are left out of a loop over a question's answers,
        # unless the plan lists one as a loop item ("loop once per brand, including Other").
        listed = {str(item.code): item for item in loop.items}
        for option in source.options:
            if is_extra(option) and str(option.code) not in listed:
                continue
            row = rows.get(str(option.code))
            text = listed[str(option.code)].label if is_extra(option) else option.label
            looprow = add_element(
                node,
                "looprow",
                label=_loop_label(option.code),
                cond=f"{source_label}.{row}" if row else None,
            )
            add_element(looprow, "loopvar", text, name=LOOP_VAR)
            punches.append(
                Punch(code=str(option.code), label=text, row_label=_loop_label(option.code))
            )
    else:
        options = loop.items or (owner.options if owner.type == "loop" else [])
        if not options:
            warnings.append(
                f"{owner.id}: the loop has no items; list them or name the question they come from"
            )
        labels = [_loop_label(option.code) for option in options]
        if len(set(labels)) != len(labels):
            # Reason: looprow labels must be unique; repeated codes are numbered by position.
            labels = [str(index) for index in range(1, len(options) + 1)]
            warnings.append(
                f"{owner.id}: the loop items repeat codes, so they are numbered 1 to {len(options)}"
            )
        for option, row_label in zip(options, labels, strict=True):
            looprow = add_element(node, "looprow", label=row_label)
            add_element(looprow, "loopvar", option.label, name=LOOP_VAR)
            punches.append(Punch(code=str(option.code), label=option.label, row_label=row_label))
    if loop.placeholder and not any(loop.placeholder in _wording(question) for question in body):
        warnings.append(
            f"{owner.id}: the placeholder {loop.placeholder} is not in the looped questions' wording"
        )
    if body:
        warnings.append(
            f"{owner.id}: Decipher stores each looped question once per item "
            f"(for example {build.labels[body[0].id]}_{punches[0].row_label if punches else '1'}); "
            "conditions after the loop that use these answers need the per-item names"
        )
    for message in warnings:
        _warn(build, message)
        node.append(
            ET.Comment(f" PROGRAMMER TODO: {message} ")
            if "not" in message
            else ET.Comment(f" {message} ")
        )
    if owner.type == "loop":
        items.insert(
            0,
            _item(
                owner,
                build,
                "loop",
                "partial" if any("not" in w for w in warnings) else "programmed",
                warnings,
                punches,
            ),
        )
    elif items:
        items[0] = items[0].model_copy(update={"warnings": [*items[0].warnings, *warnings]})
    return items


LOOP_ITEM = "[loopvar: label]"


def loop_items(
    owner: Question, document: Questionnaire
) -> tuple[list[tuple[str, str]], str | None]:
    """The items ``emit_loop`` programs for a loop, and the question or variable choosing them.

    Returns:
        (code, looprow label) per item, and the id of the question or derived variable
        whose answer must hold an item's code for that pass to be asked (None for a
        fixed list).
    """
    from app.services.special_options import is_extra

    loop = spec_of(owner).loop
    assert loop is not None
    questions = {question.id: question for question in document.questions}
    variables = {variable.id: variable for variable in document.derived_variables}
    source = questions.get(loop.source or "")
    if source is None and loop.source in variables:
        values = variables[loop.source or ""].values
        return [(str(v.code), _loop_label(v.code)) for v in values], loop.source
    if source is not None:
        listed = {str(item.code) for item in loop.items}
        kept = [o for o in source.options if not is_extra(o) or str(o.code) in listed]
        return [(str(o.code), _loop_label(o.code)) for o in kept], source.id
    options = loop.items or (owner.options if owner.type == "loop" else [])
    labels = [_loop_label(option.code) for option in options]
    if len(set(labels)) != len(labels):
        labels = [str(index) for index in range(1, len(options) + 1)]
    return [(str(o.code), label) for o, label in zip(options, labels, strict=True)], None


def looped_label(label: str) -> str:
    """The label of a question inside a loop: ``Q6`` becomes ``Q6_[loopvar: label]``."""
    return label if LOOP_ITEM in label else f"{label}_{LOOP_ITEM}"


def _loop_label(code: object) -> str:
    """Looprow label: the item's code when it is a number, as Decipher programmers write it."""
    text = str(code)
    return text if text.isdigit() else safe_label(text, set())


def _wording(question: Question) -> str:
    return " ".join(
        [
            question.text,
            question.instruction or "",
            *(o.label for o in question.options),
            *question.matrix_items,
        ]
    )


def _with_loop_var(question: Question, placeholder: str) -> Question:
    """The question with the placeholder replaced by the loop variable in its wording."""
    if not placeholder:
        return question
    marker = f"[loopvar: {LOOP_VAR}]"

    def swap(text: str | None) -> str | None:
        return text.replace(placeholder, marker) if text else text

    def swap_bold(text: str | None) -> str | None:
        # Reason: piped text in the question wording shows in bold, as B3 scripters write it.
        return text.replace(placeholder, f"<b>{marker}</b>") if text else text

    return question.model_copy(
        update={
            "text": swap_bold(question.text),
            "instruction": swap(question.instruction),
            "options": [o.model_copy(update={"label": swap(o.label)}) for o in question.options],
            "matrix_items": [swap(item) or item for item in question.matrix_items],
        }
    )
