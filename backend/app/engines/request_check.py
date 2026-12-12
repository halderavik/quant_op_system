"""Run a programming request's checks: scripted respondents taken through the survey XML.

Each check names what a respondent answers, by question id and answer code, and what
must happen. The walker takes that respondent through the XML the way Decipher would:

* ``cond`` attributes, ``block`` conditions, ``goto`` and ``term`` elements decide the path;
* ``exec`` code runs where it stands (init code first), and ``validate`` code when a
  question is submitted, through ``decipher_exec.Interpreter``, which evaluates the
  code itself and never hands it to Python;
* Decipher's own checks run too: ``atleast``, ``atmost``, ``exactly``, ``verify="range"``,
  ``amount`` and exclusive rows;
* row ``cond``, ``rowCond`` and rows an exec disables decide the rows shown;
  ``shuffle="rows"`` (rows with ``randomize="0"`` stay in place) and exec code that sets
  ``rows.order`` decide their order;
* ``${...}`` in the wording is filled in, so piped text can be checked.

Checks are run with several random seeds, so a rule about a shuffle must hold for every
draw. Questions inside a ``loop`` and code outside what the interpreter models are
reported as not simulated rather than guessed.
"""

from __future__ import annotations

import random
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

from app.engines.decipher_exec import (
    CodeFailure,
    Interpreter,
    NotSimulated,
    Persistent,
    SurveyError,
)
from app.engines.decipher_modules import offline_file
from app.engines.decipher_virtual import is_virtual, virtual_code
from app.schemas.decipher import DecipherProgram, QuotaSheet
from app.schemas.programming_request import CheckResult, Expectation, RequestCheck
from app.schemas.questionnaire import Questionnaire

SEEDS = 12
_QUESTION_TAGS = {"radio", "checkbox", "number", "float", "text", "textarea", "select"}
_PIPE = re.compile(r"\$\{(.*?)\}", re.S)
_RANGE = re.compile(r"range\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)")


@dataclass
class Part:
    """A row, column, or drop-down choice of a question."""

    label: str
    kind: str
    text: str
    index: int
    element: ET.Element
    value: str | None


@dataclass
class QuestionDef:
    """A question as the XML defines it."""

    label: str
    tag: str
    element: ET.Element
    rows: list[Part]
    cols: list[Part]
    choices: list[Part]
    hidden: bool
    # A loop's template (label with ``[loopvar: ...]``); the walk asks its copies instead.
    in_loop: bool = False
    # ``<noanswer>`` boxes ("Prefer not to answer" beside a number or text box).
    noanswers: list[Part] = field(default_factory=list)
    # A loop copy (``Q6_2``): the template's label, whose scripted answer applies to every pass.
    loop_base: str | None = None
    # The copy's loop shows its items in random order, so passes may differ from a live run.
    loop_shuffled: bool = False


@dataclass
class Step:
    """One element the respondent passes, with the conditions of the blocks around it."""

    kind: str
    element: ET.Element
    blocks: list[str]
    question: QuestionDef | None = None


@dataclass
class Answer:
    """What is stored for one question."""

    single: str | None = None
    multi: set[str] = field(default_factory=set)
    value: Any = None
    cells: dict[str, Any] = field(default_factory=dict)
    open: dict[str, str] = field(default_factory=dict)
    # The ``<noanswer>`` box ticked instead of an answer.
    noanswer: str | None = None


@dataclass
class Shown:
    """What the respondent saw at one question."""

    title: str
    rows: list[str]
    order: list[str]


@dataclass
class Run:
    """One respondent's way through the survey."""

    asked: list[str] = field(default_factory=list)
    shown: dict[str, Shown] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    terminated: str | None = None
    terminated_after: str | None = None
    completed: bool = False
    unsimulated: dict[str, str] = field(default_factory=dict)
    custom_unsimulated: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    state: dict[str, Answer] = field(default_factory=dict)


class Survey:
    """The parsed survey: its steps in order and its questions by label."""

    def __init__(
        self,
        xml: str,
        files: dict[str, str] | None = None,
        quotas: list[QuotaSheet] | None = None,
    ) -> None:
        from app.engines.decipher_modules import file_tables
        from app.engines.decipher_res import resolve_resources

        self.root = resolve_resources(ET.fromstring(xml))
        # Data files the survey reads with File() (lookup tables, autosuggest lists).
        self.files = file_tables(files or {})
        # quota.xls by sheet: each table's cell count to pick and its (marker, condition).
        self.quotas = quota_tables(quotas or [])
        self.questions: dict[str, QuestionDef] = {}
        self.steps: list[Step] = []
        self.block_starts: dict[str, int] = {}
        self.init: list[ET.Element] = []
        # Virtual questions by label: computed after the interview, for reports.
        self.virtuals: dict[str, ET.Element] = {
            node.get("label") or "": node
            for node in self.root.iter()
            if node.tag in _QUESTION_TAGS and node.get("label") and is_virtual(node)
        }
        # Values the survey link carries: Decipher's ``list`` (one per sample source) and the
        # variables each sample source declares with ``<var>``.
        self.list_values: list[str] = [
            node.get("list") or "" for node in self.root.iter("samplesource") if node.get("list")
        ]
        self.link_names: set[str] = {"list"} | {
            node.get("name") or "" for node in self.root.iter("var") if node.get("name")
        }
        # Randomized loops: each pass's span of steps, shuffled per respondent.
        self.shuffled_loops: list[list[tuple[int, int]]] = []
        self._flatten(self.root, [], False)

    def steps_for(self, rng: random.Random) -> list[Step]:
        """The steps one respondent passes: a randomized loop's passes in a random order."""
        if not self.shuffled_loops:
            return self.steps
        steps = list(self.steps)
        for spans in self.shuffled_loops:
            start, end = spans[0][0], spans[-1][1]
            passes = [self.steps[a:b] for a, b in spans]
            rng.shuffle(passes)
            steps[start:end] = [step for one in passes for step in one]
        return steps

    def _loop(self, loop: ET.Element, blocks: list[str]) -> None:
        """One copy of the loop body per ``looprow``, as Decipher runs it.

        ``[loopvar: name]`` is filled in everywhere (labels, conditions, code, wording);
        ``[loopvar: label]`` is the looprow's label, so ``Q6_[loopvar: label]`` is ``Q6_1``.
        A label without a placeholder gets ``_`` and the looprow label, as Decipher stores it.
        The loop's ``cond`` and each looprow's ``cond`` decide whether a pass is asked.
        """
        body = [child for child in loop if child.tag not in {"looprow", "title", "comment"}]
        templates = {
            node.get("label") or "": node
            for child in body
            for node in child.iter()
            if node.tag in _QUESTION_TAGS and node.get("label")
        }
        for name, node in templates.items():
            question = _question(node, True)
            self.questions[name] = question
        outer = [*blocks, loop.get("cond")] if loop.get("cond") else blocks
        spans: list[tuple[int, int]] = []
        for looprow in loop.findall("looprow"):
            values = {
                node.get("name") or "": "".join(node.itertext()).strip()
                for node in looprow.findall("loopvar")
            }
            values["label"] = looprow.get("label") or ""
            holder = ET.Element("block")
            for child in body:
                text = ET.tostring(child, encoding="unicode")
                filled = _LOOPVAR.sub(
                    lambda m: _xml_escape(values.get(m.group(1).strip(), m.group(0))), text
                )
                holder.append(ET.fromstring(filled))
            for node in holder.iter():
                if node.tag in _QUESTION_TAGS and node.get("label") in templates:
                    node.set("label", f"{node.get('label')}_{values['label']}")
            start = len(self.steps)
            before = set(self.questions)
            condition = looprow.get("cond")
            self._flatten(holder, [*outer, condition] if condition else outer, False)
            for label in set(self.questions) - before:
                base = next((name for name in templates if _template_matches(name, label)), None)
                self.questions[label].loop_base = base
                self.questions[label].loop_shuffled = loop.get("randomizeChildren") == "1"
            spans.append((start, len(self.steps)))
        if loop.get("randomizeChildren") == "1" and len(spans) > 1:
            self.shuffled_loops.append(spans)

    def _flatten(self, element: ET.Element, blocks: list[str], in_loop: bool) -> None:
        for child in list(element):
            tag = child.tag
            if tag == "samplesources":
                continue
            if tag == "exec":
                if child.get("when") in {"init", "started"}:
                    self.init.append(child)
                elif not in_loop:
                    self.steps.append(Step("exec", child, blocks))
            elif tag in _QUESTION_TAGS or tag == "html":
                question = _question(child, in_loop)
                if question.label:
                    self.questions[question.label] = question
                if not in_loop:
                    self.steps.append(Step("question", child, blocks, question))
            elif tag in {"term", "goto", "quota"}:
                if not in_loop:
                    self.steps.append(Step(tag, child, blocks))
            elif tag == "loop":
                self._loop(child, blocks)
            elif tag == "block":
                # Reason: goto may target a block; it starts at the block's first step.
                if child.get("label"):
                    self.block_starts.setdefault(child.get("label") or "", len(self.steps))
                condition = child.get("cond")
                self._flatten(child, [*blocks, condition] if condition else blocks, in_loop)

    def index_of(self, label: str) -> int | None:
        for index, step in enumerate(self.steps):
            if step.element.get("label") == label:
                return index
        if label in self.block_starts:
            return self.block_starts[label]
        return None


# Characters Decipher turns into HTML entities in what a respondent types, before survey
# code reads it (checked live on selfserve/563/261207): "05/2020" is "05&#47;2020".
_TYPED_ESCAPES = {
    "&": "&amp;",
    "/": "&#47;",
    "'": "&#39;",
    '"': "&quot;",
    "<": "&lt;",
    ">": "&gt;",
    "(": "&#40;",
    ")": "&#41;",
}


def typed_text(value: Any, question: QuestionDef) -> Any:
    """A typed answer as survey code sees it; a hidden question's value is code-set, not typed."""
    if not isinstance(value, str) or question.hidden:
        return value
    return "".join(_TYPED_ESCAPES.get(char, char) for char in value)


def _xml_escape(text: str) -> str:
    """Text safe inside serialized XML, in an attribute or between tags."""
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


_LOOPVAR = re.compile(r"\[loopvar:\s*([^\]]+)\]")


def _template_matches(template: str, label: str) -> bool:
    """Whether ``label`` is a copy of the looped question ``template`` (``Q6_[loopvar: label]``)."""
    parts = _LOOPVAR.split(template)
    pattern = "(.+?)".join(re.escape(part) for part in parts[::2])
    if len(parts) == 1:
        pattern = re.escape(template) + "_(.+?)"
    return re.fullmatch(pattern, label) is not None


def _question(element: ET.Element, in_loop: bool) -> QuestionDef:
    def parts(tag: str) -> list[Part]:
        found = [child for child in element if child.tag == tag]
        return [
            Part(
                label=child.get("label") or "",
                kind=tag,
                text=" ".join("".join(child.itertext()).split()),
                index=position,
                element=child,
                value=child.get("value"),
            )
            for position, child in enumerate(found)
        ]

    return QuestionDef(
        label=element.get("label") or "",
        tag=element.tag,
        element=element,
        rows=parts("row"),
        cols=parts("col"),
        choices=parts("choice"),
        hidden="execute" in (element.get("where") or "") or is_virtual(element),
        in_loop=in_loop,
        noanswers=parts("noanswer"),
    )


class _Device:
    """Decipher's ``device``: desktop unless the walk says otherwise."""

    def __init__(self, kind: str = "desktop") -> None:
        self.kind = kind

    def get_attr(self, name: str) -> bool:
        return name == self.kind


class Respondent:
    """The answers and per-respondent state the interpreter's objects read and change."""

    def __init__(
        self,
        survey: Survey,
        seed: int,
        device: str = "desktop",
        link: dict[str, str] | None = None,
    ) -> None:
        self.survey = survey
        self.device = device
        # Link values; ``list`` is the default sample source's when the link leaves it out.
        default_list = survey.root.find("samplesources")
        self.link = {
            "list": (default_list.get("default") if default_list is not None else None) or "0",
            **(link or {}),
        }
        self.answers: dict[str, Answer] = {}
        self.disabled: dict[str, set[str]] = {}
        self.orders: dict[str, list[int]] = {}
        self.markers: set[str] = set()
        self.rng = random.Random(seed)
        self.persistent = Persistent()
        # Reason: Decipher lists the quota cells a respondent was put in as /Sheet/marker.
        self.persistent.values["markers"] = []
        self.interpreter = Interpreter(
            self.lookup,
            rng=self.rng,
            persistent=self.persistent,
            functions={
                "setMarker": lambda name: self.markers.add(str(name)),
                "hasMarker": lambda name: str(name) in self.markers,
                "File": offline_file(survey.files),
            },
        )

    def lookup(self, name: str) -> Any:
        question = self.survey.questions.get(name)
        if question is None and name == "device":
            return _Device(self.device)
        if question is None and (name in self.survey.link_names or name in self.link):
            # Reason: a variable the link leaves out reads as an empty string in Decipher.
            return self.link.get(name, "")
        return QuestionView(self, question) if question is not None else None

    def answer(self, label: str) -> Answer:
        return self.answers.setdefault(label, Answer())


def _number(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int | float):
        return value
    try:
        text = str(value).strip()
        return float(text) if "." in text else int(text)
    except ValueError:
        return None


class QuestionView:
    """A question as Decipher code sees it: ``Q1.val``, ``Q1.r2``, ``Q1.rows`` ..."""

    def __init__(self, respondent: Respondent, question: QuestionDef) -> None:
        self.respondent = respondent
        self.question = question

    @property
    def state(self) -> Answer:
        return self.respondent.answer(self.question.label)

    def _kind(self) -> str:
        question = self.question
        if question.tag == "radio":
            if question.rows and question.cols:
                return "radio_grid"
            return "radio_cols" if question.cols and not question.rows else "radio"
        if question.tag == "checkbox":
            return "checkbox_grid" if question.rows and question.cols else "checkbox"
        if question.tag == "select":
            # A drop-down per row (a ranking): each row holds the choice picked for it.
            return "select_grid" if question.rows and question.choices else "select"
        if question.tag == "text" and question.rows and question.cols:
            return "text_grid"
        if question.tag in {"number", "float", "text", "textarea"}:
            return "list" if question.rows else "value"
        return "other"

    def part(self, label: str) -> Part | None:
        question = self.question
        for part in [*question.rows, *question.cols, *question.choices, *question.noanswers]:
            if part.label == label:
                return part
        return None

    def options(self) -> list[Part]:
        kind = self._kind()
        if kind == "radio_cols":
            return self.question.cols
        if kind == "select":
            return self.question.choices
        return self.question.rows

    def get_attr(self, name: str) -> Any:
        part = self.part(name)
        if part is not None:
            return PartView(self, part)
        kind = self._kind()
        state = self.state
        if name in {"val", "unsafe_val"}:
            if kind in {"radio", "radio_cols", "select"}:
                chosen = self.part(state.single) if state.single else None
                return chosen.index if chosen is not None else None
            if kind == "value":
                if name == "val" and self.question.tag in {"text", "textarea"}:
                    return typed_text(state.value, self.question)
                return state.value
            if kind == "checkbox":
                raise NotSimulated(f"{self.question.label}.val on a checkbox")
            raise NotSimulated(f"{self.question.label}.val on a question with rows")
        if name == "ival":
            value = self.get_attr("val")
            number = _number(value)
            return number if number is not None or value is None else value
        if name == "any":
            return self.answered()
        if name == "count":
            if kind == "checkbox":
                return len(state.multi)
            if kind in {"radio", "radio_cols", "select"}:
                return 1 if state.single else 0
            return len([value for value in state.cells.values() if value not in (None, "", set())])
        if name == "selected":
            if kind in {"radio", "radio_cols", "select"} and state.single:
                part = self.part(state.single)
                return PartView(self, part) if part else None
            if kind in {"radio", "radio_cols", "select"}:
                return None
            raise NotSimulated(f"{self.question.label}.selected on this question")
        if name in {"rows", "cols", "choices"}:
            return PartList(self, name[:-1] if name != "choices" else "choice")
        if name == "label":
            return self.question.label
        if name == "displayed":
            return self.question.label in self.respondent.answers
        raise NotSimulated(f"{self.question.label}.{name}")

    def call_method(self, method: str, args: list[Any]) -> PartView:
        """``Q.attr('r2')``: a row, column or choice by its label."""
        if method != "attr" or len(args) != 1:
            raise NotSimulated(f"{self.question.label}.{method}()")
        part = self.part(str(_unwrap(args[0])))
        if part is None:
            raise CodeFailure(AttributeError(f"{self.question.label} has no {args[0]}"))
        return PartView(self, part)

    def answered(self) -> bool:
        state = self.state
        return bool(
            state.noanswer
            or state.single
            or state.multi
            or state.value not in (None, "")
            or any(value not in (None, "", set()) for value in state.cells.values())
        )

    def set_attr(self, name: str, value: Any) -> None:
        kind = self._kind()
        part = self.part(name)
        if part is not None:
            PartView(self, part).set_attr("val", value)
            return
        if name != "val":
            raise NotSimulated(f"setting {self.question.label}.{name}")
        value = _unwrap(value)
        if kind in {"radio", "radio_cols", "select"}:
            options = self.options()
            if value is None:
                self.state.single = None
            elif isinstance(value, int) and 0 <= value < len(options):
                self.state.single = options[value].label
            else:
                raise CodeFailure(ValueError(f"{self.question.label}.val = {value!r}"))
        elif kind == "value":
            self.state.value = value
        else:
            raise NotSimulated(f"setting {self.question.label}.val on this question")

    def get_item(self, key: Any) -> Any:
        if isinstance(key, PartView):
            part = self.part(key.part.label)
            return PartView(self, part) if part is not None else None
        if isinstance(key, int):
            options = self.question.rows or self.options()
            return PartView(self, options[key])
        if isinstance(key, str) and self.part(key) is not None:
            return PartView(self, self.part(key))
        raise NotSimulated(f"{self.question.label}[...]")

    def iterate(self) -> list[PartView]:
        return [PartView(self, part) for part in self.question.rows]

    def plain(self) -> Any:
        try:
            return self.get_attr("val")
        except NotSimulated:
            return self.answered()

    def __bool__(self) -> bool:
        return self.answered()


class PartView:
    """A row, column, or choice: ``Q1.r2``, ``Q1.r2.c3``, ``row.index`` ..."""

    def __init__(self, owner: QuestionView, part: Part, row: Part | None = None) -> None:
        self.owner = owner
        self.part = part
        self.row = row  # a cell: this column of that row

    def _selected(self) -> bool:
        owner, part = self.owner, self.part
        state = owner.state
        kind = owner._kind()
        if part.kind == "noanswer":
            return state.noanswer == part.label
        if self.row is not None:
            value = state.cells.get(self.row.label)
            return part.label in value if isinstance(value, set) else value == part.label
        if kind in {"radio", "radio_cols", "select"}:
            return state.single == part.label
        if kind == "checkbox":
            return part.label in state.multi
        if part.kind == "row":
            value = state.cells.get(part.label)
            return value not in (None, "", set())
        if part.kind == "col":
            return any(
                part.label in value if isinstance(value, set) else value == part.label
                for value in state.cells.values()
            )
        return False

    def get_attr(self, name: str) -> Any:
        owner, part = self.owner, self.part
        if name == "index":
            return part.index
        if name == "label":
            return part.label
        if name == "text":
            return part.text
        if name == "value":
            # Reason: the row's value attribute; a row without one has its position.
            number = _number(part.value) if part.value is not None else None
            return number if number is not None else (part.value or part.index)
        if name == "disabled":
            return part.label in owner.respondent.disabled.get(owner.question.label, set())
        if name == "open":
            return owner.state.open.get(part.label)
        if name in {"val", "ival"}:
            kind = owner._kind()
            state = owner.state
            if part.kind == "noanswer":
                return 1 if self._selected() else 0
            if self.row is not None and kind == "text_grid":
                typed = state.cells.get(self.row.label) or {}
                return typed.get(part.label) if isinstance(typed, dict) else None
            if self.row is not None or kind in {"radio", "radio_cols", "select", "checkbox"}:
                return 1 if self._selected() else 0
            value = state.cells.get(part.label)
            if kind in {"radio_grid", "select_grid"} and part.kind == "row":
                chosen = owner.part(value) if value else None
                if chosen is None and kind == "select_grid":
                    # Reason: Decipher gives a drop-down row left blank -1, not None
                    # (checked live on selfserve/563/261207 with a rank sort).
                    return -1
                return chosen.index if chosen is not None else None
            if kind == "checkbox_grid":
                raise NotSimulated("a row's .val on a checkbox grid")
            return _number(value) if name == "ival" else value
        if name == "any":
            if owner._kind() == "text_grid":
                typed = owner.state.cells.get((self.row or part).label) or {}
                if self.row is not None:
                    return typed.get(part.label) not in (None, "")
                return any(value not in (None, "") for value in typed.values())
            return self._selected()
        if part.kind == "row" and self.row is None:
            column = owner.part(name)
            if column is not None and column.kind == "col":
                return PartView(owner, column, part)
        raise NotSimulated(f"{owner.question.label}.{part.label}.{name}")

    def call_method(self, method: str, args: list[Any]) -> PartView:
        """``row.attr('c2')``: one cell of a row, by its column label."""
        if method != "attr" or len(args) != 1 or self.part.kind != "row" or self.row is not None:
            raise NotSimulated(f"{self.owner.question.label}.{self.part.label}.{method}()")
        label = str(_unwrap(args[0]))
        column = self.owner.part(label)
        if column is None or column.kind != "col":
            raise CodeFailure(
                AttributeError(f"{self.owner.question.label}.{self.part.label} has no {label}")
            )
        return PartView(self.owner, column, self.part)

    def set_attr(self, name: str, value: Any) -> None:
        owner, part = self.owner, self.part
        value = _unwrap(value)
        if name == "disabled":
            hidden = owner.respondent.disabled.setdefault(owner.question.label, set())
            if value:
                hidden.add(part.label)
            else:
                hidden.discard(part.label)
            return
        if name == "open":
            owner.state.open[part.label] = str(value)
            return
        if name != "val":
            raise NotSimulated(f"setting {owner.question.label}.{part.label}.{name}")
        kind = owner._kind()
        state = owner.state
        if part.kind == "noanswer":
            state.noanswer = part.label if value else None
            return
        if kind == "checkbox" and self.row is None:
            if value:
                state.multi.add(part.label)
            else:
                state.multi.discard(part.label)
        elif kind in {"radio", "radio_cols", "select"}:
            state.single = part.label if value else None
        elif kind in {"radio_grid", "select_grid"} and part.kind == "row":
            columns = owner.question.cols if kind == "radio_grid" else owner.question.choices
            if value is None:
                state.cells.pop(part.label, None)
            elif isinstance(value, int) and 0 <= value < len(columns):
                state.cells[part.label] = columns[value].label
            else:
                raise CodeFailure(ValueError(f"{part.label}.val = {value!r}"))
        elif kind == "list":
            state.cells[part.label] = value
        else:
            raise NotSimulated(f"setting {owner.question.label}.{part.label}.val")

    def get_item(self, key: Any) -> Any:
        if self.part.kind == "col" and isinstance(key, PartView):
            row = self.owner.part(key.part.label)
            if row is None:
                return False
            return PartView(self.owner, self.part, row)
        raise NotSimulated(f"{self.part.label}[...]")

    def plain(self) -> Any:
        kind = self.owner._kind()
        if self.row is None and kind == "list":
            return self.owner.state.cells.get(self.part.label)
        return self._selected()

    def __bool__(self) -> bool:
        return bool(self.plain())

    def __eq__(self, other: object) -> bool:
        if isinstance(other, PartView):
            return (self.owner.question.label, self.part.label) == (
                other.owner.question.label,
                other.part.label,
            )
        return self.plain() == other

    def __hash__(self) -> int:
        return hash((self.owner.question.label, self.part.label))


class PartList:
    """``Q1.rows``: iterable, indexable, with ``order`` read and set by exec code."""

    def __init__(self, owner: QuestionView, kind: str) -> None:
        self.owner = owner
        self.kind = kind

    def _parts(self) -> list[Part]:
        question = self.owner.question
        return {"row": question.rows, "col": question.cols, "choice": question.choices}[self.kind]

    def iterate(self) -> list[PartView]:
        return [PartView(self.owner, part) for part in self._parts()]

    def size(self) -> int:
        return len(self._parts())

    def get_item(self, key: Any) -> PartView:
        parts = self._parts()
        if isinstance(key, int) and -len(parts) <= key < len(parts):
            return PartView(self.owner, parts[key])
        raise CodeFailure(IndexError(f"{self.owner.question.label}.rows[{key!r}]"))

    def get_attr(self, name: str) -> Any:
        if name == "order" and self.kind == "row":
            order = self.owner.respondent.orders.get(self.owner.question.label)
            parts = self._parts()
            indices = order if order is not None else list(range(len(parts)))
            return [PartView(self.owner, parts[index]) for index in indices]
        raise NotSimulated(f"{self.owner.question.label}.{self.kind}s.{name}")

    def set_attr(self, name: str, value: Any) -> None:
        if name != "order" or self.kind != "row":
            raise NotSimulated(f"setting {self.owner.question.label}.{self.kind}s.{name}")
        parts = self._parts()
        indices = [item.part.index if isinstance(item, PartView) else item for item in value]
        if sorted(indices) != list(range(len(parts))) and not set(indices) <= set(
            range(len(parts))
        ):
            raise CodeFailure(ValueError("rows.order has indices the question does not have"))
        rest = [index for index in range(len(parts)) if index not in indices]
        self.owner.respondent.orders[self.owner.question.label] = [*indices, *rest]

    def plain(self) -> Any:
        return self.iterate()


def _unwrap(value: Any) -> Any:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, PartView | QuestionView):
        return value.plain()
    return value


# Answers.


@dataclass
class Labels:
    """How question ids and answer codes become XML labels."""

    questions: dict[str, str]
    rows: dict[str, dict[str, str]]
    cols: dict[str, dict[str, str]]


def labels_for(document: Questionnaire, program: DecipherProgram) -> Labels:
    """The labels the compiler gave the questionnaire's questions, answers and variables.

    Args:
        document: Questionnaire the XML was built from.
        program: The built program.

    Returns:
        Labels for running checks written with question ids and answer codes.
    """
    from app.engines.decipher_expr import punch_maps

    rows, cols = punch_maps(document)
    questions = {item.question_id: item.label for item in program.items}
    for variable in document.derived_variables:
        questions.setdefault(variable.id, variable.id)
    for question in document.questions:
        questions.setdefault(question.id, question.id)
    return Labels(questions=questions, rows=rows, cols=cols)


def _apply_answer(
    respondent: Respondent, question: QuestionDef, scripted: Any, labels: Labels, qid: str
) -> None:
    view = QuestionView(respondent, question)
    kind = view._kind()
    state = respondent.answer(question.label)
    rows = labels.rows.get(qid, {})
    cols = labels.cols.get(qid, {})

    def row_label(code: str) -> str:
        return rows.get(str(code)) or (str(code) if view.part(str(code)) else f"r{code}")

    def col_label(code: str) -> str:
        return cols.get(str(code)) or (str(code) if view.part(str(code)) else f"c{code}")

    chosen = view.part(row_label(scripted.codes[0])) if scripted.codes else None
    if chosen is not None and chosen.kind == "noanswer":
        state.noanswer = chosen.label
        return
    if kind in {"radio", "select"} and scripted.codes:
        state.single = row_label(scripted.codes[0])
    elif kind == "radio_cols" and scripted.codes:
        state.single = col_label(scripted.codes[0])
    elif kind == "checkbox":
        state.multi = {row_label(code) for code in scripted.codes}
    elif kind == "value" and scripted.value is not None:
        state.value = (
            _number(scripted.value) if question.tag in {"number", "float"} else str(scripted.value)
        )
    for cell in scripted.cells:
        row = row_label(cell.row)
        if kind == "radio_grid":
            state.cells[row] = col_label(cell.value)
        elif kind == "select_grid":
            value = str(cell.value)
            state.cells[row] = value if view.part(value) else f"ch{value}"
        elif kind == "text_grid" and cell.col:
            column = col_label(cell.col)
            typed = state.cells.setdefault(row, {})
            if isinstance(typed, dict):
                typed[column] = str(cell.value)
        elif kind == "checkbox_grid":
            state.cells.setdefault(row, set()).add(col_label(cell.value))
        elif kind == "list":
            state.cells[row] = (
                _number(cell.value) if question.tag in {"number", "float"} else str(cell.value)
            )
    for item in scripted.open:
        state.open[row_label(item.code)] = item.text


def _builtin_error(question: QuestionDef, view: QuestionView, shown: list[str]) -> str | None:
    """Decipher's own checks on a submitted page, or None when the answer passes."""
    element = question.element
    state = view.state
    kind = view._kind()
    chosen = len(state.multi) if kind == "checkbox" else None
    if chosen is not None and chosen:
        for name, test, message in (
            ("atleast", lambda n, c: c < n, "Please select at least {n} answers"),
            ("atmost", lambda n, c: c > n, "Please select no more than {n} answers"),
            ("exactly", lambda n, c: c != n, "Please select exactly {n} answers"),
        ):
            raw = element.get(name)
            if raw and raw.isdigit() and test(int(raw), chosen):
                return message.format(n=raw)
        exclusive = {part.label for part in question.rows if part.element.get("exclusive") == "1"}
        if state.multi & exclusive and len(state.multi) > 1:
            return "An exclusive answer was chosen with other answers"
    verify = element.get("verify") or ""
    match = _RANGE.search(verify)
    if match:
        low, high = float(match.group(1)), float(match.group(2))
        values = (
            [state.value]
            if kind == "value"
            else [state.cells.get(label) for label in shown]
            if kind == "list"
            else []
        )
        for value in values:
            number = _number(value)
            if number is not None and not low <= number <= high:
                return f"Please enter a number from {match.group(1)} to {match.group(2)}"
    amount = element.get("amount")
    if amount and kind == "list":
        total = sum(_number(state.cells.get(label)) or 0 for label in shown)
        if (
            any(state.cells.get(label) not in (None, "") for label in shown)
            and abs(total - float(amount)) > 1e-9
        ):
            return f"Please make sure the numbers total {amount}"
    return None


# The walk.


def quota_tables(sheets: list[QuotaSheet]) -> dict[str, list[tuple[int, list[tuple[str, str]]]]]:
    """Each quota sheet's tables: how many cells a respondent is put in, and the cells.

    A ``#cells:N`` table puts a respondent in N cells; any other table in one. A cross
    table's cell is read by its row marker only.
    """
    import re as _re

    defines: dict[str, str] = {}
    for sheet in sheets:
        if sheet.name.lower() == "defines":
            for row in sheet.rows:
                if row and row[0]:
                    defines[str(row[0])] = str(
                        row[1] if len(row) > 1 and row[1] is not None else ""
                    )
    tables: dict[str, list[tuple[int, list[tuple[str, str]]]]] = {}
    for sheet in sheets:
        if sheet.name.lower() == "defines":
            continue
        current: list[tuple[str, str]] | None = None
        for row in sheet.rows:
            first = str(row[0]).strip() if row and row[0] is not None else ""
            if not first:
                current = None
                continue
            if first.startswith("#"):
                match = _re.match(r"#\s*cells\s*:\s*(\d+)", first, _re.IGNORECASE)
                current = []
                tables.setdefault(sheet.name, []).append(
                    (int(match.group(1)) if match else 1, current)
                )
                continue
            if current is not None:
                current.append((first, defines.get(first, "plus")))
    return tables


def _enter_quota(respondent: Respondent, survey: Survey, sheet: str, holds: Any) -> None:
    """Put the respondent in quota cells, as Decipher does: least fill is drawn at random here."""
    chosen = respondent.persistent.values.setdefault("markers", [])
    for pick, cells in survey.quotas.get(sheet, []):
        open_cells = [
            marker
            for marker, condition in cells
            if condition.strip().lower() in {"", "plus", "1"} or holds(condition, owner=sheet)
        ]
        if len(open_cells) > pick:
            open_cells = respondent.rng.sample(open_cells, pick)
        for marker in open_cells:
            path = f"/{sheet}/{marker}"
            if path not in chosen:
                chosen.append(path)
            respondent.markers.add(marker)


def walk(
    survey: Survey,
    answers: dict[str, Any],
    labels: Labels,
    seed: int,
    custom: set[str],
    *,
    virtuals: bool = False,
    device: str = "desktop",
    link: dict[str, str] | None = None,
) -> Run:
    """Take one scripted respondent through the survey.

    Args:
        survey: Parsed survey.
        answers: Scripted answers by question label.
        labels: Id and code mapping.
        seed: Random seed for shuffles and random draws.
        custom: The custom code blocks of programming requests (stripped text).
        virtuals: Also run the virtual questions' code for a respondent who completes,
            as Decipher's report would; a failure is listed under the virtual's label.
        device: What Decipher's ``device`` says: desktop, smartphone or tablet.
        link: Values the survey link carries (``list``, ``country``...).

    Returns:
        What happened.
    """
    respondent = Respondent(survey, seed, device, link)
    interpreter = respondent.interpreter
    run = Run(state=respondent.answers)
    ids = {label: qid for qid, label in labels.questions.items()}

    def code_of(element: ET.Element) -> str:
        return (element.text or "").strip()

    def execute(
        element: ET.Element, owner: str, extra: dict[str, Any] | None = None, *, keep: bool = False
    ) -> bool:
        code = code_of(element)
        if not code:
            return True
        try:
            interpreter.run(code, extra, keep=keep)
        except SurveyError:
            raise
        except CodeFailure as exc:
            run.failures.append(f"{owner}: the code would stop the survey with {exc}")
            return False
        except NotSimulated as exc:
            run.unsimulated.setdefault(owner, str(exc))
            if code in custom:
                run.custom_unsimulated.append(f"{owner}: {exc}")
            return False
        return True

    def holds(condition: str | None, extra: dict[str, Any] | None = None, owner: str = "") -> bool:
        if not condition:
            return True
        try:
            return bool(interpreter.expression(condition, extra))
        except NotSimulated as exc:
            run.unsimulated.setdefault(owner or condition, str(exc))
            return False

    for element in survey.init:
        execute(element, "init", keep=True)

    index = 0
    jumps = 0
    last_question: str | None = None
    steps = survey.steps_for(respondent.rng)
    while index < len(steps):
        step = steps[index]
        element = step.element
        label = element.get("label") or ""
        if not all(holds(condition, owner=label) for condition in step.blocks):
            index += 1
            continue
        if step.kind == "exec":
            if holds(element.get("cond"), owner=label or "exec"):
                owner = _next_question(steps, index) or "exec"
                execute(element, owner)
            index += 1
            continue
        if step.kind == "goto":
            if holds(element.get("cond"), owner=label or "goto"):
                target = survey.index_of(element.get("target") or "")
                jumps += 1
                if target is None or jumps > 200:
                    run.failures.append(f"goto {element.get('target')} cannot be followed")
                    return run
                index = target
                continue
            index += 1
            continue
        if step.kind == "quota":
            if holds(element.get("cond"), owner=label or "quota"):
                _enter_quota(respondent, survey, element.get("sheet") or "", holds)
            index += 1
            continue
        if step.kind == "term":
            if holds(element.get("cond"), owner=label or "term"):
                run.terminated = label or "term"
                run.terminated_after = last_question
                return run
            index += 1
            continue
        question = step.question
        assert question is not None
        if not holds(element.get("cond"), owner=question.label):
            index += 1
            continue
        view = QuestionView(respondent, question)
        _order_rows(respondent, question)
        for inner in element.findall("exec"):
            execute(inner, question.label)
        if question.hidden:
            index += 1
            continue
        shown_rows = _shown_rows(respondent, question, run, holds)
        if element.get("rowCond") and question.rows and not shown_rows:
            index += 1
            continue  # Decipher skips a question whose rows are all hidden
        run.asked.append(question.label)
        last_question = question.label
        order = [
            question.rows[position].label
            for position in respondent.orders.get(question.label, list(range(len(question.rows))))
            if question.rows[position].label in shown_rows
        ]
        run.shown[question.label] = Shown(
            title=_wording(element, interpreter, run, question.label),
            rows=shown_rows,
            order=order,
        )
        scripted = answers.get(question.label)
        qid = ids.get(question.label) or ids.get(question.loop_base or "", "")
        if scripted is None and question.loop_base:
            # Reason: an answer for the looped question applies to every pass.
            scripted = answers.get(question.loop_base)
        if scripted is not None:
            _apply_answer(respondent, question, scripted, labels, qid)
        message = _builtin_error(question, view, shown_rows) if scripted is not None else None
        if message is None:
            for validate in element.findall("validate"):
                try:
                    execute(validate, question.label, {"this": view})
                except SurveyError as exc:
                    message = exc.message or "(an error with no text)"
                    break
        if message is not None:
            run.errors[question.label] = message
            return run
        index += 1
    run.completed = True
    if virtuals:
        for label, node in survey.virtuals.items():
            code = virtual_code(node)
            if code:
                holder = ET.Element("virtual")
                holder.text = code
                execute(holder, label)
    return run


def _next_question(steps: list[Step], index: int) -> str | None:
    for step in steps[index + 1 :]:
        if step.question is not None:
            return step.question.label
    return None


def _order_rows(respondent: Respondent, question: QuestionDef) -> None:
    """Shuffle the rows when the question asks for it; rows with randomize="0" stay put.

    An order an exec set before the question is kept: Decipher then does not shuffle again
    (checked live on P#16126).
    """
    shuffle = question.element.get("shuffle") or ""
    if "rows" in shuffle and question.label in respondent.orders:
        return
    count = len(question.rows)
    order = list(range(count))
    if "rows" in shuffle:
        movable = [
            position
            for position, part in enumerate(question.rows)
            if part.element.get("randomize") != "0"
        ]
        drawn = movable[:]
        respondent.rng.shuffle(drawn)
        for slot, position in zip(movable, drawn, strict=True):
            order[slot] = position
    respondent.orders[question.label] = order


def _shown_rows(respondent: Respondent, question: QuestionDef, run: Run, holds: Any) -> list[str]:
    view = QuestionView(respondent, question)
    row_condition = question.element.get("rowCond")
    disabled = respondent.disabled.get(question.label, set())
    shown: list[str] = []
    for part in question.rows:
        bound = {"row": PartView(view, part)}
        if part.label in disabled:
            continue
        if not holds(part.element.get("cond"), bound, question.label):
            continue
        if row_condition and not holds(row_condition, bound, question.label):
            continue
        shown.append(part.label)
    return shown


def _wording(element: ET.Element, interpreter: Interpreter, run: Run, owner: str) -> str:
    title = element.find("title")
    text = " ".join("".join(title.itertext()).split()) if title is not None else ""

    def fill(match: re.Match[str]) -> str:
        try:
            value = interpreter.expression(match.group(1))
        except NotSimulated as exc:
            run.unsimulated.setdefault(owner, f"piped text: {exc}")
            return match.group(0)
        plain = value.plain() if hasattr(value, "plain") else value
        return "" if plain is None else str(plain)

    return _PIPE.sub(fill, text)


# Checks.


def run_checks(
    xml: str,
    checks: list[RequestCheck],
    labels: Labels,
    custom: set[str],
    seeds: int = SEEDS,
    files: dict[str, str] | None = None,
    quotas: list[QuotaSheet] | None = None,
) -> list[CheckResult]:
    """Run every check against the XML.

    Args:
        xml: Survey XML.
        checks: Scripted respondents and expectations.
        labels: Question id and answer code mapping.
        custom: Custom code blocks (stripped) of the requests.
        seeds: Draws per check.
        files: Data files the survey reads (lookup tables), by name.
        quotas: quota.xls sheets, so least-fill assignments are drawn.

    Returns:
        One result per check.
    """
    try:
        survey = Survey(xml, files, quotas)
    except ET.ParseError as exc:
        return [
            CheckResult(name=check.name, status="failed", detail=f"The XML does not parse: {exc}")
            for check in checks
        ]
    return [_one(survey, check, labels, custom, seeds) for check in checks]


def _one(
    survey: Survey, check: RequestCheck, labels: Labels, custom: set[str], seeds: int
) -> CheckResult:
    answers: dict[str, Any] = {}
    for scripted in check.answers:
        label = labels.questions.get(scripted.question, scripted.question)
        answers[label] = scripted
    for expectation in check.expect:
        label = labels.questions.get(expectation.question, expectation.question)
        question = survey.questions.get(label)
        if expectation.question and question is not None and question.in_loop:
            return CheckResult(
                name=check.name,
                status="not_simulated",
                detail=f"{expectation.question} is inside a loop; check it on the live survey.",
            )
    for seed in range(seeds):
        run = walk(survey, answers, labels, seed, custom, link=check.link)
        if run.failures:
            return CheckResult(name=check.name, status="failed", detail=run.failures[0])
        if run.custom_unsimulated:
            return CheckResult(
                name=check.name,
                status="not_simulated",
                detail=f"The custom code uses {run.custom_unsimulated[0]}, which this check "
                "cannot run; check it on the live survey.",
            )
        for expectation in check.expect:
            label = labels.questions.get(expectation.question, expectation.question)
            if label in run.unsimulated:
                return CheckResult(
                    name=check.name,
                    status="not_simulated",
                    detail=f"{expectation.question}: {run.unsimulated[label]} is not simulated.",
                )
            problem = _expect(survey, expectation, label, run, labels)
            if problem:
                draw = f" (draw {seed + 1})" if seed else ""
                return CheckResult(name=check.name, status="failed", detail=problem + draw)
    return CheckResult(name=check.name, status="passed")


def _expect(  # noqa: C901 - one branch per expectation kind
    survey: Survey, expectation: Expectation, label: str, run: Run, labels: Labels
) -> str | None:
    """The reason an expectation fails, or None when it holds."""
    kind = expectation.kind
    name = expectation.question or label
    if (
        expectation.question
        and label not in survey.questions
        and kind
        not in {
            "terminated",
            "completed",
        }
    ):
        return f"{name} is not in the survey XML."
    stopped = _stopped(run)
    if kind == "asked":
        return None if label in run.asked else f"{name} was not asked{stopped}."
    if kind == "not_asked":
        return f"{name} was asked." if label in run.asked else None
    if kind == "error":
        if label not in run.errors:
            reached = "" if label in run.asked else f" ({name} was not reached{stopped})"
            return f"No error was shown at {name}{reached}."
        wanted = expectation.value.strip().lower()
        shown = run.errors[label]
        if wanted and wanted not in shown.lower():
            return f"The error at {name} says '{shown}', not '{expectation.value}'."
        return None
    if kind == "no_error":
        if label in run.errors:
            return f"{name} showed the error '{run.errors[label]}'."
        return None if label in run.asked else f"{name} was not reached{stopped}."
    if kind == "terminated":
        if run.terminated is None:
            return f"The respondent was not screened out{stopped}."
        if expectation.question and run.terminated_after != label and run.terminated != label:
            return f"The respondent was screened out after {run.terminated_after}, not {name}."
        return None
    if kind == "completed":
        return None if run.completed else f"The respondent did not finish{stopped}."
    if kind == "value":
        return _value_problem(survey, expectation, label, run, labels)
    if kind == "text":
        shown = run.shown.get(label)
        if shown is None:
            return f"{name} was not shown{stopped}."
        if expectation.value.strip().lower() not in shown.title.lower():
            return f"{name} reads '{shown.title[:200]}', without '{expectation.value}'."
        return None
    shown = run.shown.get(label)
    if shown is None:
        return f"{name} was not shown{stopped}."
    wanted = [_row_of(labels, expectation.question, code) for code in expectation.codes]
    if kind == "rows_shown":
        missing = [
            code
            for code, row in zip(expectation.codes, wanted, strict=True)
            if row not in shown.rows
        ]
        return f"{name} did not show {', '.join(missing)}." if missing else None
    if kind == "rows_hidden":
        extra = [
            code for code, row in zip(expectation.codes, wanted, strict=True) if row in shown.rows
        ]
        return f"{name} showed {', '.join(extra)}." if extra else None
    order = shown.order
    if kind == "order_first":
        if order[: len(wanted)] != wanted:
            return (
                f"{name} began with {', '.join(_codes(labels, expectation.question, order[:4]))}."
            )
        return None
    if kind == "order_last":
        if order[-len(wanted) :] != wanted:
            return (
                f"{name} ended with {', '.join(_codes(labels, expectation.question, order[-4:]))}."
            )
        return None
    if kind == "order_together":
        present = [row for row in wanted if row in order]
        if len(present) != len(wanted):
            return f"{name} did not show every one of {', '.join(expectation.codes)}."
        start = order.index(wanted[0])
        if order[start : start + len(wanted)] != wanted:
            listed = ", ".join(_codes(labels, expectation.question, order))
            return f"{name} showed them apart or out of order: {listed}."
        return None
    return f"Unknown check kind {kind}."


def _stopped(run: Run) -> str:
    if run.errors:
        where, message = next(iter(run.errors.items()))
        return f"; the respondent was stopped at {where} by '{message}'"
    if run.terminated:
        return f"; the respondent was screened out after {run.terminated_after}"
    return ""


def _row_of(labels: Labels, qid: str, code: str) -> str:
    return labels.rows.get(qid, {}).get(str(code)) or f"r{code}"


def _codes(labels: Labels, qid: str, rows: list[str]) -> list[str]:
    back = {row: code for code, row in labels.rows.get(qid, {}).items()}
    return [back.get(row, row) for row in rows]


def _value_problem(
    survey: Survey, expectation: Expectation, label: str, run: Run, labels: Labels
) -> str | None:
    question = survey.questions[label]
    state = run.state.get(label, Answer())
    wanted = expectation.value.strip()
    stored: Any
    if question.tag in {"radio", "select"} and not (question.rows and question.cols):
        parts = question.rows or question.cols or question.choices
        chosen = next((part for part in parts if part.label == state.single), None)
        if chosen is None:
            stored = None
        else:
            back = {row: code for code, row in labels.rows.get(expectation.question, {}).items()}
            stored = chosen.value or back.get(chosen.label) or chosen.label.lstrip("rch")
            if wanted in {chosen.label, stored, chosen.text}:
                return None
    elif question.tag == "checkbox":
        back = {row: code for code, row in labels.rows.get(expectation.question, {}).items()}
        codes = sorted(back.get(row, row) for row in state.multi)
        stored = ",".join(codes)
        wanted_codes = sorted(item.strip() for item in wanted.split(",") if item.strip())
        if codes == wanted_codes:
            return None
    else:
        stored = state.value
        number, target = _number(stored), _number(wanted)
        if number is not None and target is not None and abs(float(number) - float(target)) < 1e-9:
            return None
        if stored is not None and str(stored) == wanted:
            return None
    return f"{expectation.question} holds {stored!r}, not {wanted!r}{_stopped(run)}."


__all__ = ["Labels", "Survey", "labels_for", "run_checks", "walk"]
