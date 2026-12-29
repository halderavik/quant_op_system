"""Take the uploaded Decipher survey as a scripted or random respondent, in a headless browser.

The offline walker (``engines/request_check.py``) reads the XML and cannot follow
loops, code outside its object model, or pages a direct link cannot reach. This module
answers the real survey page by page from the first page, so those paths are checked
too. What it records has the same shape as the offline walker's ``Run``, so a request's
expectations are judged by the same ``request_check._expect`` either way.

How Decipher names its inputs (checked live on selfserve/563/261233, compat 153):

* every question is a ``div.question`` with id ``question_LABEL``; its error text is in
  ``.question-error-text``;
* inputs are ``ans{N}.{col}.{row}``, where ``row`` and ``col`` are the 0-based positions
  of the XML's ``<row>`` and ``<col>`` elements;
* a radio question without columns has one radio group whose value is the row position;
  a radio grid has one group per row whose value is the column position;
* checkboxes are one input per cell; number and text boxes are one input per row (or one
  ``ans{N}.0.0`` without rows);
* an Other box is a text input named ``oe...`` whose ``data-cell`` is ``LABEL_rowlabel``;
* the real radio and checkbox inputs are hidden (``fir-hidden``), so they are set from
  page script rather than clicked.

Runs started from the survey's test link are Decipher test records. Nothing outside the
survey is touched.

Hidden values (a segment, a looked-up region, an assignment) are not on any page. A
respondent whose check expects one is sent with ``qos_run=<id>`` added to the link;
Decipher keeps the whole link in the record's ``url`` field (checked live on
selfserve/563/261207, with nothing declared in the XML), so the record is found in the
data afterwards and the value is judged from it.
"""

from __future__ import annotations

import random
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.engines.request_check import (
    Answer,
    Labels,
    QuestionDef,
    Run,
    Shown,
    Survey,
    _expect,
)
from app.errors import AppError
from app.schemas.programming_request import (
    Cell,
    CheckResult,
    OpenText,
    RequestCheck,
    ScriptedAnswer,
)

MAX_PAGES = 200
_LOAD_MS = 30_000
_INPUT_ID = re.compile(r"^ans\d+\.(\d+)\.(\d+)$")
_LOOP_VAR = re.compile(r"\[loopvar:\s*[^\]]+\]")
_RANGE = re.compile(r"range\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)")
_ROW_REF = re.compile(r"\b([A-Za-z_][\w]*)\.(r\w+)\b")
# Reason: Decipher's end pages (checked live on selfserve/563/261233) both say "Survey
# Completed - Thank You"; only the exit message differs. The compiler's samplesource
# writes them ("...Your efforts are greatly appreciated!" for a complete); these are the
# fallback when a survey has no <exit> of its own.
_COMPLETE = re.compile(r"greatly appreciated", re.I)
_OVER_QUOTA = re.compile(r"over\s*quota|quota.{0,40}(full|reached|closed)", re.I)

READ_PAGE = """() => {
  const questions = [...document.querySelectorAll('div.question')].map(q => ({
    label: q.id.replace(/^question_/, ''),
    title: ((q.querySelector('.question-text') || {}).innerText || '').trim(),
    error: [...q.querySelectorAll('.question-error-text')].map(e => e.innerText.trim())
      .filter(Boolean).join(' '),
    inputs: [...q.querySelectorAll('input,select,textarea')]
      .filter(e => e.type !== 'hidden' && e.type !== 'submit' && e.type !== 'button')
      .map(e => ({
        id: e.id, name: e.name, tag: e.tagName.toLowerCase(), type: e.type || '',
        value: e.value, disabled: !!e.disabled, cell: e.dataset ? (e.dataset.cell || '') : '',
        options: e.tagName === 'SELECT' ? [...e.options].map(o => o.value) : [],
      })),
  }));
  const top = document.querySelector('.survey-error-text');
  const exit = document.querySelector('.exit-message-text');
  return {
    questions,
    exit: exit ? exit.innerText.trim() : null,
    error: top ? top.innerText.trim() : '',
    next: !!document.querySelector('#btn_continue, .survey-buttons .button.continue'),
    text: (document.body ? document.body.innerText : '').slice(0, 2000),
  };
}"""

APPLY = """(ops) => {
  const missing = [];
  for (const op of ops) {
    const e = document.getElementById(op.id);
    if (!e) { missing.push(op.id); continue; }
    if (op.action === 'check') { e.checked = !!op.value; }
    else { e.value = String(op.value); }
    e.dispatchEvent(new Event('input', {bubbles: true}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
  }
  return missing;
}"""

SUBMIT = """() => {
  const b = document.querySelector('#btn_continue, .survey-buttons .button.continue');
  if (b) b.click();
  return !!b;
}"""


@dataclass
class Op:
    """One change to a page input: check a box or set a value."""

    id: str
    action: str
    value: Any

    def plain(self) -> dict[str, Any]:
        return {"id": self.id, "action": self.action, "value": self.value}


@dataclass
class LiveRun:
    """What one respondent did on the live survey."""

    run: Run = field(default_factory=Run)
    answers: dict[str, ScriptedAnswer] = field(default_factory=dict)
    ending: str = ""
    ending_text: str = ""
    problem: str = ""
    pages: int = 0
    screenshot: bytes | None = None
    # The ``qos_run`` value the respondent was sent with, to find their record in the data.
    tag: str = ""


class Templates:
    """Matches a page's question label to its XML question, loops included.

    A looped question's XML label has a ``[loopvar: ...]`` placeholder (``L1_[loopvar:
    label]``); its pages show the filled-in label (``L1_1``).
    """

    def __init__(self, survey: Survey) -> None:
        self.survey = survey
        self.patterns: list[tuple[re.Pattern[str], str]] = []
        for label in survey.questions:
            if _LOOP_VAR.search(label):
                parts = _LOOP_VAR.split(label)
                pattern = "(.+?)".join(re.escape(part) for part in parts)
                self.patterns.append((re.compile(f"^{pattern}$"), label))

    def find(self, page_label: str) -> QuestionDef | None:
        found = self.survey.questions.get(page_label)
        if found is not None and found.loop_base in self.survey.questions:
            # Reason: answers and labels are keyed by the looped question, not each copy.
            return self.survey.questions[found.loop_base or ""]
        if found is not None:
            return found
        for pattern, label in self.patterns:
            if pattern.match(page_label):
                return self.survey.questions[label]
        return None


def kind_of(question: QuestionDef) -> str:
    """The answer shape of a question (same names as the offline walker)."""
    if question.tag == "radio":
        if question.rows and question.cols:
            return "radio_grid"
        return "radio_cols" if question.cols and not question.rows else "radio"
    if question.tag == "checkbox":
        return "checkbox_grid" if question.rows and question.cols else "checkbox"
    if question.tag == "select":
        return "select_grid" if question.rows else "select"
    if question.tag in {"number", "float", "text", "textarea"}:
        return "list" if question.rows else "value"
    return "other"


def cells_of(inputs: list[dict[str, Any]]) -> dict[tuple[int, int], dict[str, Any]]:
    """Page inputs by (column, row) position."""
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    for item in inputs:
        match = _INPUT_ID.match(item.get("id") or "")
        if match:
            cells[(int(match.group(1)), int(match.group(2)))] = item
    return cells


def avoid_rows(survey: Survey) -> dict[str, set[str]]:
    """Rows a default answer should not pick: those a screen-out condition names.

    Reason: a respondent with no script for a question should get through the survey;
    the first row is often the one that screens out ("Under 18").
    """
    avoid: dict[str, set[str]] = {}
    for element in survey.root.iter("term"):
        condition = element.get("cond") or ""
        for match in _ROW_REF.finditer(condition):
            before = condition[: match.start()].rstrip()
            if before.endswith("not"):
                continue
            avoid.setdefault(match.group(1), set()).add(match.group(2))
    for element in survey.root.iter("row"):
        if element.get("terminate") == "1" or element.get("exclusive") == "1":
            parent_label = ""
            for question in survey.questions.values():
                if element in question.element:
                    parent_label = question.label
                    break
            if parent_label:
                avoid.setdefault(parent_label, set()).add(element.get("label") or "")
    return avoid


@dataclass
class Plan:
    """How to answer one question on the page."""

    ops: list[Op]
    recorded: ScriptedAnswer
    problem: str = ""


def plan_answer(  # noqa: C901 - one branch per question shape
    question: QuestionDef,
    page_label: str,
    inputs: list[dict[str, Any]],
    scripted: ScriptedAnswer | None,
    rows_by_code: dict[str, str],
    cols_by_code: dict[str, str],
    rng: random.Random | None,
    avoid: set[str],
) -> Plan:
    """Work out the inputs to set for one question.

    Args:
        question: The XML question.
        page_label: The label on the page (a loop's filled-in label).
        inputs: The page's inputs for this question.
        scripted: The scripted answer, or None for a default (or random) answer.
        rows_by_code: Answer code to row label for this question.
        cols_by_code: Answer code to column label.
        rng: Random choices for an unscripted answer; None picks the first allowed one.
        avoid: Row labels a default answer should not pick.

    Returns:
        The input changes, and the answer as row and column labels (so the same answer
        can be replayed offline).
    """
    kind = kind_of(question)
    cells = cells_of(inputs)
    rows_present = sorted({row for (_, row) in cells})
    row_parts = {part.index: part for part in question.rows}
    col_parts = {part.index: part for part in question.cols}
    row_index = {part.label: part.index for part in question.rows}
    col_index = {part.label: part.index for part in question.cols}
    element = question.element
    recorded = ScriptedAnswer(question=question.label)
    ops: list[Op] = []

    def row_of(code: str) -> str:
        code = str(code)
        if code in row_index:
            return code
        return rows_by_code.get(code) or f"r{code}"

    def col_of(code: str) -> str:
        code = str(code)
        if code in col_index:
            return code
        return cols_by_code.get(code) or f"c{code}"

    def pick(candidates: list[int], count: int = 1) -> list[int]:
        allowed = [
            index
            for index in candidates
            if row_parts.get(index) and row_parts[index].label not in avoid
        ] or candidates
        allowed = [
            index
            for index in allowed
            if not (
                row_parts.get(index) is not None and row_parts[index].element.get("open") == "1"
            )
        ] or allowed
        if rng is None:
            return allowed[:count]
        return rng.sample(allowed, min(count, len(allowed)))

    def number_value(low: float, high: float) -> str:
        if rng is None:
            return str(int((low + high) // 2))
        return str(rng.randint(int(low), int(high)))

    verify = element.get("verify") or ""
    span = _RANGE.search(verify)
    low, high = (float(span.group(1)), float(span.group(2))) if span else (1.0, 9.0)

    # Reason: Decipher draws a <noanswer> ("Prefer not to answer") as a checkbox named
    # _v2_na_LABEL.ROW beside the question's boxes (checked live on selfserve/563/261207).
    skipped = {part.label for part in question.noanswers}
    if scripted is not None and scripted.codes and row_of(scripted.codes[0]) in skipped:
        target = row_of(scripted.codes[0])
        box = next(
            (
                item
                for item in inputs
                if str(item.get("id") or "").endswith(f"_na_{page_label}.{target}")
            ),
            None,
        )
        recorded.codes = [target]
        if box is None:
            return Plan([], recorded, f"{page_label}: the {target} box is not on the page.")
        return Plan([Op(box["id"], "check", True)], recorded)

    if kind == "radio":
        if scripted is not None and scripted.codes:
            chosen = [row_index.get(row_of(scripted.codes[0]))]
        else:
            chosen = pick(rows_present)
        target = chosen[0] if chosen else None
        cell = cells.get((0, target)) if target is not None else None
        if cell is None:
            return Plan([], recorded, f"{page_label}: row {target} is not on the page.")
        ops.append(Op(cell["id"], "check", True))
        recorded.codes = [row_parts[target].label]
    elif kind == "radio_cols":
        cols_present = sorted({col for (col, _) in cells})
        if scripted is not None and scripted.codes:
            target = col_index.get(col_of(scripted.codes[0]))
        else:
            target = cols_present[0] if rng is None else rng.choice(cols_present)
        cell = cells.get((target, 0)) if target is not None else None
        if cell is None:
            return Plan([], recorded, f"{page_label}: column {target} is not on the page.")
        ops.append(Op(cell["id"], "check", True))
        recorded.codes = [col_parts[target].label]
    elif kind in {"radio_grid", "checkbox_grid"}:
        wanted: dict[int, set[int]] = {}
        if scripted is not None and scripted.cells:
            for item in scripted.cells:
                row, col = row_index.get(row_of(item.row)), col_index.get(col_of(item.value))
                if row is not None and col is not None:
                    wanted.setdefault(row, set()).add(col)
        else:
            wanted = _grid_choice(question, cells, rng, avoid)
        for (col, row), cell in cells.items():
            ops.append(Op(cell["id"], "check", col in wanted.get(row, set())))
        recorded.cells = [
            Cell(row=row_parts[row].label, value=col_parts[col].label)
            for row, cols in sorted(wanted.items())
            for col in sorted(cols)
            if row in row_parts and col in col_parts
        ]
    elif kind == "checkbox":
        if scripted is not None and (scripted.codes or scripted.open):
            chosen = [
                row_index[row_of(code)] for code in scripted.codes if row_of(code) in row_index
            ]
        else:
            least = int(element.get("atleast") or 1)
            most = int(element.get("atmost") or least)
            count = (
                least
                if rng is None
                else rng.randint(least, max(least, min(most, len(rows_present))))
            )
            chosen = pick(rows_present, count)
        for (_, row), cell in cells.items():
            ops.append(Op(cell["id"], "check", row in chosen))
        recorded.codes = [row_parts[row].label for row in chosen if row in row_parts]
    elif kind == "value":
        cell = cells.get((0, 0)) or next(iter(cells.values()), None)
        if cell is None:
            return Plan([], recorded, f"{page_label}: no entry box on the page.")
        if scripted is not None and scripted.value is not None:
            value = str(scripted.value)
        else:
            value = default_text(question, number_value(low, high))
        ops.append(Op(cell["id"], "fill", value))
        recorded.value = value
    elif kind == "list":
        amount = element.get("amount")
        values: dict[int, str] = {}
        if scripted is not None and scripted.cells:
            for item in scripted.cells:
                row = row_index.get(row_of(item.row))
                if row is not None:
                    values[row] = str(item.value)
        elif amount:
            values = {row: "0" for row in rows_present}
            if rows_present:
                values[rows_present[0] if rng is None else rng.choice(rows_present)] = (
                    str(int(float(amount))) if float(amount).is_integer() else amount
                )
        else:
            for row in rows_present:
                values[row] = default_text(question, number_value(low, high))
        for (_, row), cell in cells.items():
            if row in values:
                ops.append(Op(cell["id"], "fill", values[row]))
        recorded.cells = [
            Cell(row=row_parts[row].label, value=value)
            for row, value in sorted(values.items())
            if row in row_parts
        ]
    elif kind in {"select", "select_grid"}:
        selects = [item for item in inputs if item.get("tag") == "select"]
        choices = question.choices
        if kind == "select":
            if not selects:
                return Plan([], recorded, f"{page_label}: no drop-down on the page.")
            options = [
                value for value in selects[0].get("options") or [] if value not in {"", "-1"}
            ]
            if scripted is not None and scripted.codes:
                label = row_of(scripted.codes[0])
                position = next((part.index for part in choices if part.label == label), None)
                value = (
                    options[position] if position is not None and position < len(options) else None
                )
            else:
                value = (options[0] if rng is None else rng.choice(options)) if options else None
            if value is None:
                return Plan([], recorded, f"{page_label}: the drop-down has no such choice.")
            ops.append(Op(selects[0]["id"], "fill", value))
            position = options.index(value)
            recorded.codes = [choices[position].label] if position < len(choices) else [value]
        elif scripted is not None and scripted.cells:
            # A ranking or a drop-down per row, as scripted: each row's choice by its label
            # or rank number ("2" is ch2).
            by_row = {
                row: item
                for (_, row), item in cells_of(selects).items()
                if not str(item.get("id") or "").startswith("clone")
            }
            for cell in scripted.cells:
                row = row_of(cell.row)
                item = by_row.get(row_index.get(row, -1))
                value = str(cell.value)
                choice = value if any(part.label == value for part in choices) else f"ch{value}"
                position = next((part.index for part in choices if part.label == choice), None)
                options = [
                    option
                    for option in (item or {}).get("options") or []
                    if option not in {"", "-1"}
                ]
                if item is None or position is None or position >= len(options):
                    return Plan([], recorded, f"{page_label}: row {row} cannot take {value}.")
                ops.append(Op(item["id"], "fill", options[position]))
                recorded.cells.append(Cell(row=row, value=choice))
        else:
            # A ranking or a drop-down per row: give each row a different choice.
            needed = int(element.get("minRanks") or len(selects))
            order = list(range(len(selects)))
            if rng is not None:
                rng.shuffle(order)
            row_at = {item["id"]: row for (_, row), item in cells_of(selects).items()}

            def specify(place: int) -> bool:
                part = row_parts.get(row_at.get(selects[place]["id"], -1))
                return part is not None and part.element.get("open") == "1"

            order.sort(key=specify)  # stable: an "Other (specify)" row is ranked last
            for place, item in enumerate(selects):
                options = [value for value in item.get("options") or [] if value not in {"", "-1"}]
                rank = order.index(place)
                if rank < needed and rank < len(options):
                    ops.append(Op(item["id"], "fill", options[rank]))
                    row = row_parts.get(row_at.get(item["id"], -1))
                    if row is not None and rank < len(choices):
                        recorded.cells.append(Cell(row=row.label, value=choices[rank].label))
    else:
        return Plan(
            [], recorded, f"{page_label}: a {question.tag} question cannot be answered yet."
        )

    opens = scripted.open if scripted is not None else []
    for box in (item for item in inputs if (item.get("name") or "").startswith("oe")):
        row_label = (box.get("cell") or "").rsplit("_", 1)[-1]
        text = next((item.text for item in opens if row_of(item.code) == row_label), None)
        selected = row_label in (recorded.codes or []) or any(
            cell.row == row_label for cell in recorded.cells
        )
        if text is None and selected:
            text = "Test answer"
        ops.append(Op(box["id"], "fill", text or ""))
        if text:
            recorded.open.append(OpenText(code=row_label, text=text))
    return Plan(ops, recorded)


def _grid_choice(
    question: QuestionDef,
    cells: dict[tuple[int, int], dict[str, Any]],
    rng: random.Random | None,
    avoid: set[str],
) -> dict[int, set[int]]:
    """A default grid answer from the boxes on the page: one per row, or one per column.

    Columns can be left out for a respondent, and single boxes can be switched off, so
    only what is on the page is picked. A row or column that excludes the rest, and an
    "Other (specify)" row, is picked only when nothing else is there.
    """

    def last_resort(part: Any) -> bool:
        return part.element.get("exclusive") == "1" or part.element.get("open") == "1"

    rows = {part.index: part for part in question.rows}
    cols = {part.index: part for part in question.cols}
    by_column = question.element.get("grouping") == "cols"
    options: dict[int, list[tuple[int, int]]] = {}
    for (col, row), cell in sorted(cells.items()):
        if row in rows and col in cols and not cell.get("disabled"):
            options.setdefault(col if by_column else row, []).append((row, col))
    wanted: dict[int, set[int]] = {}
    for boxes in options.values():
        plain = [
            (row, col)
            for row, col in boxes
            if not last_resort(rows[row]) and not last_resort(cols[col])
        ]
        likely = [box for box in plain if rows[box[0]].label not in avoid] or plain or boxes
        row, col = likely[0] if rng is None else rng.choice(likely)
        wanted.setdefault(row, set()).add(col)
    return wanted


def default_text(question: QuestionDef, number: str) -> str:
    """A valid default for a text or number box."""
    if question.tag in {"number", "float"}:
        return number
    # Reason: the compiler checks text formats in a validate (checked live: a ZIP box
    # with "Test answer" is refused), so its code says which format is wanted.
    verify = " ".join(
        [question.element.get("verify") or ""]
        + [item.text or "" for item in question.element.findall("validate")]
    ).lower()
    if "zip" in verify:
        return "10001"
    if "email" in verify:
        return "test@example.com"
    if "date" in verify or "split('-')" in verify:
        return "2026-01-15"
    if "digits" in verify:
        return "12345"
    return "Test answer"


def exit_messages(survey: Survey) -> dict[str, str]:
    """The survey's own end-page messages by ending, from its ``<exit cond=...>`` elements."""
    found: dict[str, str] = {}
    names = {"qualified": "completed", "terminated": "terminated", "overquota": "over_quota"}
    for element in survey.root.iter("exit"):
        name = names.get((element.get("cond") or "").strip())
        text = " ".join("".join(element.itertext()).split())
        if name and text and name not in found:
            found[name] = text
    return found


def ending_of(exit_message: str | None, text: str = "", exits: dict[str, str] | None = None) -> str:
    """How the survey ended, from the end page's exit message.

    The survey's own ``<exit>`` texts are matched exactly first (the compiler writes a
    different one for a complete); a screen-out and an over-quota with the same text read
    as a screen-out. Without them, Decipher's default English wording is used.
    """
    message = " ".join((exit_message if exit_message is not None else text).split())
    if exits and exit_message is not None:
        for name in ("completed", "terminated", "over_quota"):
            if exits.get(name) == message:
                return name
    if _OVER_QUOTA.search(message):
        return "over_quota"
    if _COMPLETE.search(message):
        return "completed"
    if exit_message is not None:
        return "terminated"
    return "ended"


async def take_survey(
    page: Any,
    survey: Survey,
    answers: dict[str, ScriptedAnswer],
    labels: Labels,
    *,
    rng: random.Random | None = None,
    max_pages: int = MAX_PAGES,
    exits: dict[str, str] | None = None,
    watch: Callable[[Any, dict[str, Any]], Awaitable[None]] | None = None,
) -> LiveRun:
    """Answer the open survey page by page until it ends, shows an error, or is not understood.

    Args:
        page: A Playwright page already on the survey's first page.
        survey: The parsed XML that was uploaded.
        answers: Scripted answers by XML question label (a loop's label with its placeholder
            applies to every pass).
        labels: Question id and answer code mapping.
        rng: Random answers for unscripted questions; None takes the first allowed answer.
        max_pages: Page cap.
        exits: End-page messages by ending when the survey runs in another language
            (the translated ``<exit>`` texts); None reads them from the XML.
        watch: Called with the page and what was read from it, on every page.

    Returns:
        What happened, in the offline walker's shape.
    """
    live = LiveRun()
    templates = Templates(survey)
    avoid = avoid_rows(survey)
    exits = exits if exits is not None else exit_messages(survey)
    ids = {label: qid for qid, label in labels.questions.items()}
    run = live.run
    last_labels: list[str] = []
    for _ in range(max_pages):
        state = await page.evaluate(READ_PAGE)
        live.pages += 1
        if watch is not None:
            await watch(page, state)
        questions = state.get("questions") or []
        errors = {item["label"]: item["error"] for item in questions if item.get("error")}
        if errors or (
            state.get("error") and questions and [q["label"] for q in questions] == last_labels
        ):
            for item in questions:
                question = templates.find(item["label"])
                label = question.label if question else item["label"]
                if item.get("error"):
                    run.errors[label] = item["error"]
                    run.errors.setdefault(item["label"], item["error"])
            if not run.errors and questions:
                run.errors[questions[0]["label"]] = state.get("error") or "(an error)"
            break
        if not questions and state.get("next"):
            # A page of text only (an html element): read it and go on.
            last_labels = []
            async with page.expect_navigation(wait_until="networkidle", timeout=_LOAD_MS):
                await page.evaluate(SUBMIT)
            continue
        if not questions:
            text = state.get("text") or ""
            live.ending_text = text[:500]
            live.ending = ending_of(state.get("exit"), text, exits)
            if live.ending == "completed":
                run.completed = True
            elif live.ending in {"terminated", "over_quota"}:
                run.terminated = live.ending
                run.terminated_after = run.asked[-1] if run.asked else None
            break
        all_ops: list[Op] = []
        typed: list[tuple[str, str]] = []
        for item in questions:
            question = templates.find(item["label"])
            if question is None:
                live.problem = f"The page shows {item['label']}, which is not in the uploaded XML."
                return live
            for label in dict.fromkeys([question.label, item["label"]]):
                if label not in run.asked:
                    run.asked.append(label)
            cells = cells_of(item["inputs"])
            shown_rows = []
            for _, row in sorted(cells, key=lambda key: _dom_position(item["inputs"], cells[key])):
                part = next((part for part in question.rows if part.index == row), None)
                if part is not None and part.label not in shown_rows:
                    shown_rows.append(part.label)
            shown = Shown(title=item.get("title") or "", rows=shown_rows, order=list(shown_rows))
            run.shown.setdefault(question.label, shown)
            run.shown[item["label"]] = shown
            if is_autosuggest(question):
                text = autosuggest_answer(
                    survey, question, answers.get(item["label"]) or answers.get(question.label), rng
                )
                typed.append((item["label"], text))
                recorded = ScriptedAnswer(question=item["label"], value=text)
                live.answers[item["label"]] = recorded
                run.state[item["label"]] = _as_answer(recorded)
                continue
            qid = ids.get(question.label, question.label)
            plan = plan_answer(
                question,
                item["label"],
                item["inputs"],
                answers.get(item["label"]) or answers.get(question.label),
                labels.rows.get(qid, {}),
                labels.cols.get(qid, {}),
                rng,
                avoid.get(question.label, set()),
            )
            if plan.problem:
                live.problem = plan.problem
                return live
            all_ops.extend(plan.ops)
            live.answers[item["label"]] = plan.recorded
            run.state[item["label"]] = _as_answer(plan.recorded)
        missing = await page.evaluate(APPLY, [op.plain() for op in all_ops])
        if missing:
            live.problem = f"Inputs {', '.join(missing[:3])} were not on the page."
            return live
        for label, text in typed:
            problem = await type_autosuggest(page, label, text)
            if problem:
                live.problem = problem
                return live
        if not state.get("next"):
            live.problem = "The page has questions but no Continue button."
            return live
        last_labels = [item["label"] for item in questions]
        async with page.expect_navigation(wait_until="networkidle", timeout=_LOAD_MS):
            await page.evaluate(SUBMIT)
    else:
        live.problem = f"The survey did not end within {max_pages} pages."
    return live


def is_autosuggest(question: QuestionDef) -> bool:
    """A Decipher autosuggest box: typed into, with suggestions from a file."""
    return (question.element.get("uses") or "").startswith("autosuggest")


def autosuggest_answer(
    survey: Survey,
    question: QuestionDef,
    scripted: ScriptedAnswer | None,
    rng: random.Random | None,
) -> str:
    """The answer to type: the scripted text, else one from the question's answer list."""
    if scripted is not None and scripted.value:
        return scripted.value
    from app.engines.decipher_modules import AUTOSUGGEST_URI

    name = question.element.get(f"{{{AUTOSUGGEST_URI}}}filename") or question.element.get(
        "autosuggest:filename"
    )
    answers = [row.get("answerkey", "") for row in survey.files.get(name or "", [])]
    answers = [text for text in answers if text]
    if not answers:
        return "Test answer"
    return rng.choice(answers) if rng is not None else answers[0]


async def type_autosuggest(page: Any, label: str, text: str) -> str:
    """Type into an autosuggest box and pick the first suggestion that appears.

    Checked live: the box is a combobox (``downshift-N-input``) whose suggestions are
    ``downshift-N-item-K``; picking one fills the hidden key and answer inputs, a moment
    after the click. A text with
    no suggestion is left as typed, which Decipher records as no match.

    Returns:
        A problem, or "" when the text was entered.
    """
    box = page.locator(f"#question_{label} input[id^=downshift][id$=-input]").first
    if await box.count() == 0:
        return f"The autosuggest box of {label} was not on the page."
    # Reason: the suggestions are drawn outside the question (checked live), so they are
    # found by the box's own id: downshift-N-input lists downshift-N-item-K.
    prefix = (await box.get_attribute("id") or "downshift-0-input").removesuffix("-input")
    await box.click()
    await box.type(text[:3], delay=60)
    option = page.locator(f"[id^='{prefix}-item-']")
    try:
        await option.first.wait_for(timeout=5000)
    except Exception:  # noqa: BLE001 - no suggestion: type the rest and keep it as typed
        await box.type(text[3:], delay=20)
        await box.press("Escape")
        return ""
    wanted = page.locator(f"[id^='{prefix}-item-']", has_text=text)
    await (wanted.first if await wanted.count() else option.first).click()
    # Reason: the widget fills its hidden key input after the click; submitting before
    # that stores the text with "No Match" (seen live).
    try:
        await page.wait_for_function(
            "label => { const cells = [...document.querySelectorAll("
            "`#question_${label} input.text-input`)];"
            " return cells.length > 1 && cells[0].value && cells[0].value !== 'No Match'; }",
            arg=label,
            timeout=3000,
        )
    except Exception:  # noqa: BLE001 - reported by the data check, not here
        return ""
    return ""


def _dom_position(inputs: list[dict[str, Any]], cell: dict[str, Any]) -> int:
    return next((index for index, item in enumerate(inputs) if item is cell), 0)


def _as_answer(recorded: ScriptedAnswer) -> Answer:
    answer = Answer()
    if recorded.codes:
        answer.single = recorded.codes[0]
        answer.multi = set(recorded.codes)
    if recorded.value is not None:
        answer.value = recorded.value
    for cell in recorded.cells:
        answer.cells[cell.row] = cell.value
    for item in recorded.open:
        answer.open[item.code] = item.text
    return answer


RUN_TAG = "qos_run"
# Decipher can take a few seconds to show a finished record in the data.
DATA_WAIT_SECONDS = 30.0


def tagged(url: str, tag: str) -> str:
    """The survey link with ``qos_run=tag`` added."""
    joiner = "&" if "?" in url else "?"
    return f"{url}{joiner}{RUN_TAG}={tag}"


def with_link(url: str, values: dict[str, str]) -> str:
    """The survey link with these link values added (``list=8``, ``country=US``)."""
    from urllib.parse import urlencode

    if not values:
        return url
    joiner = "&" if "?" in url else "?"
    return f"{url}{joiner}{urlencode(values)}"


def record_for(rows: list[dict[str, Any]], tag: str) -> dict[str, Any] | None:
    """The data row of the respondent sent with this tag (the last one, if retried)."""
    wanted = f"{RUN_TAG}={tag}"
    found = None
    for row in rows:
        link = str(row.get("url") or "")
        if wanted in link and not link.split(wanted, 1)[1][:1].isalnum():
            found = row
    return found


def _same(stored: Any, expected: str) -> bool:
    if stored in (None, ""):
        return expected == ""
    try:
        return float(stored) == float(expected)
    except (TypeError, ValueError):
        return str(stored).strip() == expected.strip()


def stored_value_problem(
    row: dict[str, Any], expectation: Any, label: str, labels: Labels
) -> str | None:
    """Why the data row does not hold the expected value, or None when it does.

    A single choice or number is stored under its label (``hSEG``); a multiple choice as
    one column per answer (``hTYPEr2`` = 1).
    """
    expected = str(expectation.value)
    if label in row:
        if _same(row.get(label), expected):
            return None
        return f"{label} is {row.get(label)!r} in the data, not {expected}."
    rows = labels.rows.get(expectation.question, {})
    column = f"{label}{rows.get(expected, f'r{expected}')}"
    if column in row:
        if _same(row.get(column), "1"):
            return None
        return f"{column} is not ticked in the data."
    return f"The data has no {label} column."


def judge(
    survey: Survey,
    check: RequestCheck,
    live: LiveRun,
    labels: Labels,
    record: dict[str, Any] | None = None,
    data_note: str = "",
) -> CheckResult:
    """A request check's result from one live run, and its data record for stored values."""
    if live.problem:
        return CheckResult(
            name=check.name, status="not_simulated", detail=f"Live run: {live.problem}"
        )
    for expectation in check.expect:
        label = labels.questions.get(expectation.question, expectation.question)
        if expectation.kind == "value":
            if record is None:
                return CheckResult(
                    name=check.name,
                    status="not_simulated",
                    detail=data_note
                    or "A stored value is not shown on the page; the live run cannot read it.",
                )
            problem = stored_value_problem(record, expectation, label, labels)
            if problem:
                return CheckResult(name=check.name, status="failed", detail=f"Live data: {problem}")
            continue
        problem = _expect(survey, expectation, label, live.run, labels)
        if problem:
            return CheckResult(name=check.name, status="failed", detail=f"Live: {problem}")
    stored = " Stored values checked in the data." if record is not None else ""
    return CheckResult(
        name=check.name, status="passed", detail=f"Live: {live.pages} pages.{stored}"
    )


def _records(
    read_rows: Callable[[], list[dict[str, Any]]], tags: list[str], wait: float
) -> tuple[dict[str, dict[str, Any]], str]:
    """Each tag's data row, waiting up to ``wait`` seconds for late records."""
    deadline = time.monotonic() + wait
    found: dict[str, dict[str, Any]] = {}
    while True:
        try:
            rows = read_rows()
        except AppError as exc:
            return found, f"The data could not be read: {exc.message}"
        except Exception as exc:  # noqa: BLE001 - a data failure is reported, not raised
            return found, f"The data could not be read ({exc.__class__.__name__})."
        for tag in tags:
            row = record_for(rows, tag)
            if row is not None:
                found[tag] = row
        if len(found) == len(tags) or time.monotonic() >= deadline:
            note = (
                ""
                if len(found) == len(tags)
                else "The respondent's record was not in the data yet; run the check again."
            )
            return found, note
        time.sleep(3)


def data_reader(settings: Any, url: str) -> Callable[[], list[dict[str, Any]]] | None:
    """Reads the survey's data rows through the Decipher API, or None when it can't.

    Args:
        settings: Server settings with the Decipher key.
        url: The survey link (``.../survey/selfserve/1/2``).
    """
    from urllib.parse import urlparse

    if settings is None or not str(getattr(settings, "decipher_api_key", "") or "").strip():
        return None
    path = urlparse(url).path
    if "/survey/" not in path:
        return None
    survey_path = path.split("/survey/", 1)[1].strip("/")
    if not survey_path:
        return None
    from app.services.decipher_data import DecipherDataClient

    client = DecipherDataClient(settings)
    return lambda: client.rows(survey_path)


async def run_live_checks(
    url: str,
    xml: str,
    checks: list[RequestCheck],
    labels: Labels,
    files: dict[str, str] | None = None,
    read_rows: Callable[[], list[dict[str, Any]]] | None = None,
    wait: float = DATA_WAIT_SECONDS,
) -> tuple[list[CheckResult], list[tuple[str, bytes]]]:
    """Take each request check's scripted respondent through the live survey.

    Args:
        url: Survey link.
        xml: The XML that was uploaded.
        checks: Request checks.
        labels: Question id and code mapping.
        files: Data files the survey reads.
        read_rows: Reads the survey's data rows; with it, a check that expects a stored
            value is judged from the respondent's record (see ``data_reader``).
        wait: Seconds to wait for records to reach the data.

    Returns:
        One result per check, and a screenshot of each respondent's last page.
    """
    survey = Survey(xml, files)
    runs: list[LiveRun] = []
    shots: list[tuple[str, bytes]] = []
    async with _browser() as browser:
        for number, check in enumerate(checks, start=1):
            answers = {
                labels.questions.get(item.question, item.question): item for item in check.answers
            }
            stored = read_rows is not None and any(e.kind == "value" for e in check.expect)
            tag = uuid.uuid4().hex[:16] if stored else ""
            address = with_link(url, check.link)
            live = await _one_respondent(
                browser, tagged(address, tag) if tag else address, survey, answers, labels, None
            )
            live.tag = tag
            runs.append(live)
            if live.screenshot:
                shots.append((f"live-respondent-check-{number}.png", live.screenshot))
    tags = [live.tag for live in runs if live.tag and not live.problem]
    records: dict[str, dict[str, Any]] = {}
    note = ""
    if tags and read_rows is not None:
        import asyncio

        records, note = await asyncio.to_thread(_records, read_rows, tags, wait)
    results = [
        judge(survey, check, live, labels, records.get(live.tag), note if live.tag else "")
        for check, live in zip(checks, runs, strict=True)
    ]
    return results, shots


async def run_live_respondents(
    url: str,
    xml: str,
    labels: Labels,
    count: int,
    seed: int = 7,
    files: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Random respondents on the live survey, each replayed offline to compare the paths.

    Args:
        url: Survey link.
        xml: The XML that was uploaded.
        labels: Question id and code mapping.
        count: Respondents (1 to 20).
        seed: Random seed.

    Returns:
        Per respondent: the live and offline endings, questions asked, and the first
        difference; plus totals and screenshots as (name, PNG bytes).
    """
    from app.engines.request_check import walk

    survey = Survey(xml, files)
    identity = Labels(
        questions={label: label for label in survey.questions},
        rows={},
        cols={},
    )
    rng = random.Random(seed)
    people: list[dict[str, Any]] = []
    shots: list[tuple[str, bytes]] = []
    async with _browser() as browser:
        for number in range(1, count + 1):
            seen: list[str] = []
            live = await _one_respondent(
                browser, url, survey, {}, labels, rng, watch=page_watch(survey, seen)
            )
            offline = walk(survey, dict(live.answers), identity, seed=number, custom=set())
            difference = _difference(survey, live, offline)
            people.append(
                {
                    "respondent": number,
                    "live_ending": live.ending or ("error" if live.run.errors else "stopped"),
                    "offline_ending": _offline_ending(offline),
                    "pages": live.pages,
                    "asked": live.run.asked,
                    "errors": live.run.errors,
                    "problem": live.problem,
                    "agrees": not difference and not live.problem,
                    "difference": difference,
                    "page_problems": seen,
                    "answers": {
                        label: item.model_dump(exclude_defaults=True)
                        for label, item in live.answers.items()
                    },
                }
            )
            if live.screenshot:
                shots.append((f"live-respondent-{number}.png", live.screenshot))
                people[-1]["screenshot"] = f"live-respondent-{number}.png"
    agree = sum(1 for person in people if person["agrees"])
    problems = sorted({problem for person in people for problem in person["page_problems"]})
    return {
        "page_problems": problems,
        "respondents": people,
        "agree": agree,
        "total": len(people),
        "completed": sum(1 for person in people if person["live_ending"] == "completed"),
        "terminated": sum(1 for person in people if person["live_ending"] == "terminated"),
        "screenshots": shots,
    }


# What a respondent's screen shows that a reviewer would reject: images that did not
# load, formatting written as text, placeholders, Decipher's own error page.
PAGE_CHECK = """() => ({
  labels: [...document.querySelectorAll('div.question')].map(q => q.id.replace('question_', '')),
  broken: [...document.images].filter(i => i.complete && i.naturalWidth === 0)
    .map(i => (i.getAttribute('src') || '').split('/').pop()),
  text: document.body.innerText.slice(0, 20000),
})"""
_SHOWN_TAG = re.compile(r"</?(?:b|i|u|em|strong|br)\s*/?>", re.IGNORECASE)
_SHOWN_PLACEHOLDER = re.compile(r"\[(?:INSERT|PIPE|BRAND|loopvar)[^\]]*\]|\$\{", re.IGNORECASE)


def page_problems(survey: Survey, state: dict[str, Any]) -> list[str]:
    """Problems on one live page, from ``PAGE_CHECK``.

    Args:
        survey: The uploaded XML, to tell hidden questions from shown ones.
        state: What ``PAGE_CHECK`` read.

    Returns:
        One sentence per problem.
    """
    labels = [str(label) for label in state.get("labels") or []]
    where = labels[0] if labels else "a page"
    problems = [f"{where}: image {name} did not load." for name in state.get("broken") or [] if name]
    text = str(state.get("text") or "")
    if "Fatal error" in text:
        problems.append(f"Decipher stopped with a fatal error after {where}.")
    found = _SHOWN_TAG.search(text)
    if found:
        problems.append(f"{where}: formatting shows as text ({found.group(0)}).")
    found = _SHOWN_PLACEHOLDER.search(text)
    if found:
        problems.append(f"{where}: placeholder shows to respondents ({found.group(0)}).")
    hidden = [label for label in labels if (q := survey.questions.get(label)) is not None and q.hidden]
    if hidden:
        problems.append(f"{where}: hidden {', '.join(hidden)} is shown to respondents.")
    return problems


def page_watch(
    survey: Survey, found: list[str]
) -> Callable[[Any, dict[str, Any]], Awaitable[None]]:
    """A ``take_survey`` watch that adds each page's problems to ``found``."""

    async def watch(page: Any, _state: dict[str, Any]) -> None:
        try:
            state = await page.evaluate(PAGE_CHECK)
        except Exception:  # noqa: BLE001 - a page that cannot be read is not a finding
            return
        for problem in page_problems(survey, state):
            if problem not in found:
                found.append(problem)

    return watch


def _offline_ending(run: Run) -> str:
    if run.errors:
        return "error"
    if run.terminated:
        return "terminated"
    if run.completed:
        return "completed"
    return "stopped"


def _difference(survey: Survey, live: LiveRun, offline: Run) -> str:
    """The first way the offline walk disagrees with what the live survey did.

    The offline walker expands loops, so loop passes are compared too, except those of a
    loop shown in random order, whose passes may come in another order.
    """
    if live.problem:
        return ""
    templates = Templates(survey)

    def outside_loops(labels: list[str]) -> list[str]:
        kept = []
        for label in labels:
            question = survey.questions.get(label) or templates.find(label)
            if question is not None and (
                question.in_loop or question.loop_shuffled or question.tag == "html"
            ):
                continue
            if question is not None and question.label != label:
                continue
            kept.append(label)
        return kept

    live_asked = outside_loops(live.run.asked)
    offline_asked = outside_loops(offline.asked)
    for position, (left, right) in enumerate(zip(live_asked, offline_asked, strict=False)):
        if left != right:
            return f"Question {position + 1}: live asked {left}, the offline walk asked {right}."
    if len(live_asked) != len(offline_asked):
        live_longer = len(live_asked) > len(offline_asked)
        longer = live_asked if live_longer else offline_asked
        extra = longer[min(len(live_asked), len(offline_asked))]
        return f"Only the {'live' if live_longer else 'offline'} run asked {extra}."
    live_end = live.ending or ("error" if live.run.errors else "stopped")
    offline_end = _offline_ending(offline)
    if live_end in {"completed", "terminated", "error"} and live_end != offline_end:
        return f"Live the survey ended as {live_end}; offline as {offline_end}."
    return ""


def labels_from_content(document: Any, content: dict[str, Any]) -> Labels:
    """Question and code labels for a stored survey: its items, and the questionnaire's codes."""
    from app.engines.decipher_expr import punch_maps

    rows, cols = punch_maps(document)
    questions = {
        str(item.get("question_id")): str(item.get("label"))
        for item in content.get("items") or []
        if item.get("question_id") and item.get("label")
    }
    for question in document.questions:
        questions.setdefault(question.id, question.id)
    return Labels(questions=questions, rows=rows, cols=cols)


async def live_respondents(
    db: Any, storage: Any, project_id: str, count: int, seed: int = 7
) -> dict[str, Any]:
    """Random respondents on the project's uploaded survey, compared with the offline walk.

    Args:
        db: Session.
        storage: Storage service.
        project_id: Project id.
        count: Respondents (1 to 20).
        seed: Random seed.

    Returns:
        The comparison, with screenshot file ids in place of the images.
    """
    from urllib.parse import urlparse

    from app.repositories.records import ArtifactRepository
    from app.schemas.questionnaire import Questionnaire
    from app.services.stored_files import _write_export

    repo = ArtifactRepository(db)
    survey = repo.latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey is not None else {}
    url = content.get("survey_url") or ""
    if not url or not content.get("xml"):
        raise AppError("Upload the survey to Decipher first.", "not_uploaded", 400)
    if urlparse(url).scheme != "https":
        raise AppError("The survey link is not an https address.", "bad_request", 400)
    current = repo.latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError("There is no questionnaire in this project yet.", "not_found", 404)
    labels = labels_from_content(Questionnaire.model_validate(current.content), content)
    db.commit()
    report = await run_live_respondents(
        url,
        content["xml"],
        labels,
        max(1, min(int(count), 20)),
        seed,
        files=content.get("data_files") or {},
    )
    stored = {
        name: _write_export(db, storage, project_id, name, data, "image/png")
        for name, data in report["screenshots"]
    }
    for person in report["respondents"]:
        person["screenshot"] = stored.get(person.get("screenshot") or "", "")
    report["screenshots"] = list(stored.values())
    return report


class _browser:
    """A headless Chromium for one batch of respondents."""

    async def __aenter__(self) -> Any:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise AppError(
                "The browser for live checks is not installed on this server.",
                "browser_missing",
                503,
            ) from exc
        self._kit = await async_playwright().start()
        self._browser = await self._kit.chromium.launch()
        return self._browser

    async def __aexit__(self, *exc: object) -> None:
        await self._browser.close()
        await self._kit.stop()


async def _one_respondent(
    browser: Any,
    url: str,
    survey: Survey,
    answers: dict[str, ScriptedAnswer],
    labels: Labels,
    rng: random.Random | None,
    *,
    viewport: tuple[int, int] = (1366, 900),
    exits: dict[str, str] | None = None,
    watch: Callable[[Any, dict[str, Any]], Awaitable[None]] | None = None,
) -> LiveRun:
    context = await browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
    page = await context.new_page()
    try:
        await page.goto(url, wait_until="networkidle", timeout=_LOAD_MS)
        live = await take_survey(page, survey, answers, labels, rng=rng, exits=exits, watch=watch)
        try:
            live.screenshot = await page.screenshot(full_page=True)
        except Exception:  # noqa: BLE001 - a missing screenshot does not fail the run
            live.screenshot = None
    except Exception as exc:  # noqa: BLE001 - any browser failure is reported, not raised
        live = LiveRun(problem=f"The browser failed ({exc.__class__.__name__}: {str(exc)[:120]}).")
    finally:
        await context.close()
    return live


__all__ = [
    "LiveRun",
    "PAGE_CHECK",
    "page_problems",
    "page_watch",
    "labels_from_content",
    "live_respondents",
    "Op",
    "Plan",
    "Templates",
    "avoid_rows",
    "default_text",
    "ending_of",
    "exit_messages",
    "judge",
    "kind_of",
    "plan_answer",
    "data_reader",
    "record_for",
    "run_live_checks",
    "stored_value_problem",
    "tagged",
    "with_link",
    "run_live_respondents",
    "take_survey",
]
