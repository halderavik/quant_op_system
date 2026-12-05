"""Read MaxDiff and conjoint exercises back out of programmed survey XML, without running it.

``decipher_choice`` writes each exercise as an init exec holding the design as Python
literals, a hidden ``v<label>`` version question, and a loop with one task per pass.
The logic test, synthetic data and the studio preview need to know, for a version and
a task, which items or concepts Decipher shows and in what order. The literals are read
with ``ast.literal_eval`` and the row conditions by pattern, so XML from anywhere is
never executed.
"""

from __future__ import annotations

import ast
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

_ASSIGN = re.compile(r"^(\w+) = (.+)$")
_DEF = re.compile(r"^def (\w+)\(")
_ROW_COND = re.compile(r"^(.+) in (\w+)\[(\w+)\.selected\.index\]\[\[loopvar: task\] - 1\]$")
_CONCEPT = re.compile(r"^\$\{(\w+)\((\w+)\.selected\.index, \[loopvar: task\], (\d+)\)\}$")
_ORDER = re.compile(r"^(\w+)\((.+?), (\w+)\.selected\.index, \[loopvar: task\]\)$")
_PICK = re.compile(r"^(\w+)\.val = random\.randrange\(len\((\w+)\)\)$")


@dataclass
class Exercise:
    """One programmed exercise, as the XML holds it."""

    label: str  # the loop's label, which is the question's
    kind: str  # maxdiff or conjoint
    version_label: str = ""
    versions: list[str] = field(default_factory=list)  # version row labels, in order
    version_values: list[str] = field(default_factory=list)
    random_version: bool = False  # the hidden question draws from every version
    design: list = field(default_factory=list)  # [version][task] -> codes or concepts
    tasks: int = 0  # loop rows
    task_label: str = ""  # the task question, such as Q10_[loopvar: label]
    # MaxDiff: rows by label with the item code each shows, the order map, whether the
    # task question orders its rows from the design, and its attributes.
    item_of_row: dict[str, Any] = field(default_factory=dict)
    row_of_item: dict[Any, str] = field(default_factory=dict)
    ordered: bool = False
    attributes: dict[str, str] = field(default_factory=dict)
    row_values: dict[str, str] = field(default_factory=dict)
    # Conjoint: attribute names and level text, concept rows, and the None row's value.
    levels: list = field(default_factory=list)
    concepts: list[str] = field(default_factory=list)
    none_value: str | None = None

    def items(self, version: int, task: int) -> list:
        """MaxDiff: the item codes a respondent with this version (0-based) sees in a task."""
        return list(self.design[version][task - 1])

    def shown(self, version: int, task: int) -> list:
        """MaxDiff: the item codes the XML shows, in the order it shows them.

        The rows whose condition holds, ordered as the order exec orders them (the design's
        order through the row map); without that exec, in the XML's row order.
        """
        wanted = self.design[version][task - 1]
        visible = [code for code in self.item_of_row.values() if code in wanted]
        if not self.ordered:
            return visible
        placed = [code for code in wanted if self.row_of_item.get(code) in self.item_of_row]
        return placed + [code for code in visible if code not in placed]

    def concept_text(self, version: int, task: int, concept: int) -> str:
        """Conjoint: a concept's text as the init function writes it."""
        chosen = self.design[version][task - 1][concept - 1]
        return "<br/>".join(
            f"{name}: {labels[level - 1]}"
            for (name, labels), level in zip(self.levels, chosen, strict=False)
        )


def read_exercises(root: ET.Element) -> dict[str, Exercise]:
    """Every MaxDiff and conjoint exercise in a survey, keyed by its loop label.

    Args:
        root: Survey root, before its loops are expanded.

    Returns:
        Exercises. XML that does not follow the programmed shape is left out.
    """
    literals, functions = _init_literals(root)
    found: dict[str, Exercise] = {}
    for loop in root.iter("loop"):
        block = loop.find("block")
        task = block.find("radio") if block is not None else None
        if task is None:
            continue
        exercise = _maxdiff(loop, task, literals, functions) or _conjoint(
            loop, task, literals, functions
        )
        if exercise is None:
            continue
        exercise.tasks = len(loop.findall("looprow"))
        exercise.task_label = task.get("label") or ""
        _version(root, exercise)
        found[exercise.label] = exercise
    return found


def task_number(exercise: Exercise, label: str) -> int | None:
    """The task a looped copy's label stands for (``Q10_3`` is task 3), or None."""
    prefix = exercise.task_label.replace("[loopvar: label]", "")
    rest = label[len(prefix) :] if prefix and label.startswith(prefix) else ""
    return int(rest) if rest.isdigit() and 1 <= int(rest) <= exercise.tasks else None


def version_index(exercise: Exercise, facts: dict[str, Any]) -> int:
    """The respondent's version (0-based) from answer facts; the first when none is set."""
    chosen = facts.get(f"{exercise.version_label}.val")
    if chosen in exercise.versions:
        return exercise.versions.index(chosen)
    return 0


def _init_literals(root: ET.Element) -> tuple[dict[str, Any], dict[str, str]]:
    """Names assigned literals in init execs, and each function with the init text it is in."""
    literals: dict[str, Any] = {}
    functions: dict[str, str] = {}
    for node in root.iter("exec"):
        if node.get("when") != "init" or not node.text:
            continue
        for line in node.text.splitlines():
            if match := _ASSIGN.match(line):
                try:
                    literals[match.group(1)] = ast.literal_eval(match.group(2))
                except (ValueError, SyntaxError):
                    continue
            elif match := _DEF.match(line):
                functions[match.group(1)] = node.text
    return literals, functions


def _maxdiff(loop, task, literals, functions) -> Exercise | None:
    rows = task.findall("row")
    conds = [_ROW_COND.match(row.get("cond") or "") for row in rows]
    if not rows or not all(conds):
        return None
    data, version = conds[0].group(2), conds[0].group(3)
    if data not in literals:
        return None
    exercise = Exercise(label=loop.get("label") or "", kind="maxdiff", version_label=version)
    exercise.design = literals[data]
    for row, match in zip(rows, conds, strict=True):
        try:
            code = ast.literal_eval(match.group(1))
        except (ValueError, SyntaxError):
            return None
        exercise.item_of_row[row.get("label") or ""] = code
        if row.get("value") is not None:
            exercise.row_values[row.get("label") or ""] = row.get("value") or ""
    exercise.attributes = {key: task.get(key) or "" for key in ("adim", "unique", "shuffle")}
    statement = task.find("exec")
    order = _ORDER.match((statement.text or "").strip()) if statement is not None else None
    rows_map = literals.get(f"{data}_ROWS")
    if (
        order
        and order.group(2) == task.get("label")
        and data in functions.get(order.group(1), "")
        and isinstance(rows_map, dict)
    ):
        exercise.ordered = True
        exercise.row_of_item = rows_map
    return exercise


def _conjoint(loop, task, literals, functions) -> Exercise | None:
    rows = task.findall("row")
    concepts = [row for row in rows if _CONCEPT.match((row.text or "").strip())]
    if not concepts:
        return None
    first = _CONCEPT.match((concepts[0].text or "").strip())
    writer, version = first.group(1), first.group(2)
    data = next(
        (
            name
            for name in literals
            if f"{name}_LEVELS" in literals and name in functions.get(writer, "")
        ),
        None,
    )
    if data is None:
        return None
    exercise = Exercise(label=loop.get("label") or "", kind="conjoint", version_label=version)
    exercise.design = literals[data]
    exercise.levels = literals[f"{data}_LEVELS"]
    exercise.concepts = [row.get("label") or "" for row in concepts]
    for row in rows:
        if row not in concepts:
            exercise.none_value = row.get("value")
    return exercise


def _version(root: ET.Element, exercise: Exercise) -> None:
    """Fill the version question's rows and whether it draws from every version."""
    for node in root.iter("radio"):
        if node.get("label") != exercise.version_label:
            continue
        rows = node.findall("row")
        exercise.versions = [row.get("label") or "" for row in rows]
        exercise.version_values = [row.get("value") or "" for row in rows]
        statement = node.find("exec")
        match = _PICK.match((statement.text or "").strip()) if statement is not None else None
        exercise.random_version = bool(match and match.group(1) == exercise.version_label)
        return
