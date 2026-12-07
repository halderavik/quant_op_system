"""Decipher modules a survey programmer reaches for: autosuggest lists and lookup tables.

**Autosuggest** (Decipher "Customizing the Autosuggest Element"): a long list is typed into
a box that suggests answers from an uploaded tab-delimited file, instead of shown in full::

    <text label="Q5" uses="autosuggest.4" autosuggest:filename="Q5_list.dat"
          autosuggest:uniqueKey="uniqueKey" autosuggest:answerKey="answerKey">
      <title>Which car do you drive?</title>
      <col label="c1">Key</col><col label="c2">Answer</col>
    </text>

The data holds the chosen answer's code (``Q5c1``) and the text (``Q5c2``), so a question
built this way is a text question in the data. That is why the build only does it when
nothing in the survey reads the question's answers. Checked live on selfserve/563/261233
at compat 153: autosuggest.4 is accepted, and picking "Honda Civic" stored ``Q5c1=2``,
``Q5c2=Honda Civic``.

**Lookups** (Decipher "Importing External Offline Data with File()"): a table (ZIP code to
region) is uploaded as a tab-delimited ``.dat`` file to the survey root, loaded once with
``File(name, key column)`` in an init exec, and read after the question it keys on, which
sets a hidden question that quotas and conditions can use. Checked live: ZIP 94105 set the
region to West in the data download.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from app.engines.decipher_virtual import _mentions, _owner
from app.schemas.questionnaire import DerivedVariable, LookupTable, Question, Questionnaire

AUTOSUGGEST = "autosuggest.4"
AUTOSUGGEST_URI = "http://decipherinc.com/autosuggest"
ET.register_namespace("autosuggest", AUTOSUGGEST_URI)
UNIQUE_KEY = "uniqueKey"
ANSWER_KEY = "answerKey"
# A list longer than this is easier to type into than to read.
LONG_LIST = 100
_CHOICE_TYPES = {"single_select", "screener", "multi_select"}
_MAX_BOXES = 10


def _attr(name: str) -> str:
    return f"{{{AUTOSUGGEST_URI}}}{name}"


def _cell(text: str) -> str:
    """One field of a tab-delimited file: no tabs or line breaks inside."""
    return " ".join(str(text).replace("\t", " ").split())


def answer_list_name(label: str) -> str:
    """The answer file of an autosuggest question."""
    return f"{label}_list.dat"


def answer_file(question: Question) -> str:
    """The autosuggest answer file: each answer's code and text, tab-delimited."""
    lines = [f"{UNIQUE_KEY}\t{ANSWER_KEY}"]
    lines += [
        f"{_cell(option.code)}\t{_cell(option.label)}"
        for option in question.options
        if not option.open_text
    ]
    return "\n".join(lines) + "\n"


def read_table(text: str) -> list[dict[str, str]]:
    """Rows of a tab-delimited file, by lower-case column header (as Decipher's File())."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    header = [name.strip().lower() for name in lines[0].split("\t")]
    return [dict(zip(header, line.split("\t"), strict=False)) for line in lines[1:]]


def autosuggest_problem(question: Question) -> str | None:
    """Why the question cannot be an autosuggest box, or None when it can."""
    spec = question.programming
    if spec is None or not spec.autosuggest:
        return None
    if question.type not in _CHOICE_TYPES or question.matrix_items:
        return f"{question.id}: autosuggest fits a single or multiple choice list, not a {question.type} question."
    if not [option for option in question.options if not option.open_text]:
        return f"{question.id} has no answers to suggest."
    if spec.dropdown or spec.style is not None:
        return f"{question.id} has a drop-down or style, so it cannot also be an autosuggest box."
    return None


def long_list_hints(document: Questionnaire) -> list[str]:
    """Suggest autosuggest for lists too long to read, when nobody decided yet."""
    hints = []
    for question in document.questions:
        spec = question.programming
        if (
            question.type in _CHOICE_TYPES
            and not question.matrix_items
            and len(question.options) > LONG_LIST
            and (spec is None or spec.autosuggest is None)
        ):
            hints.append(
                f"{question.id} lists {len(question.options)} answers; consider an autosuggest box "
                "(respondents type and pick), or keep the full list."
            )
    return hints


def apply_autosuggest(
    survey: ET.Element, document: Questionnaire, labels: dict[str, str]
) -> tuple[list[str], dict[str, str]]:
    """Turn questions marked ``autosuggest`` into Decipher autosuggest boxes.

    Args:
        survey: Built survey element (before resources and languages).
        document: Questionnaire.
        labels: Question ids to XML labels.

    Returns:
        Warnings (a question kept as a list, and why) and the answer files to upload.
    """
    warnings: list[str] = []
    files: dict[str, str] = {}
    parents = {child: parent for parent in survey.iter() for child in parent}
    for question in document.questions:
        spec = question.programming
        if spec is None or not spec.autosuggest:
            continue
        problem = autosuggest_problem(question)
        if problem:
            warnings.append(problem + " It stays a list.")
            continue
        name = labels.get(question.id, question.id)
        node = next(
            (
                item
                for item in survey.iter()
                if item.get("label") == name and item.tag in {"radio", "checkbox", "select"}
            ),
            None,
        )
        parent = parents.get(node) if node is not None else None
        if node is None or parent is None:
            warnings.append(
                f"{question.id} was not built as a list, so it is not an autosuggest box."
            )
            continue
        own = set(node.iter())
        users = sorted(
            {
                _owner(item, parents)
                for item in survey.iter()
                if item not in own and _mentions(item, name)
            }
        )
        if users:
            warnings.append(
                f"{question.id} stays a list, not an autosuggest box: the survey uses its answers "
                f"({', '.join(users[:4])}), and an autosuggest box stores text."
            )
            continue
        parent.insert(list(parent).index(node), _autosuggest_node(node, question, name))
        parent.remove(node)
        files[answer_list_name(name)] = answer_file(question)
        dropped = [option.label for option in question.options if option.open_text]
        if dropped:
            warnings.append(
                f"{question.id}: '{dropped[0]}' is not suggested; an answer typed that is not in "
                "the list is kept as typed (Decipher records it as no match)."
            )
        if document.languages:
            warnings.append(f"{question.id}: the autosuggest list is in the primary language only.")
    return warnings, files


def _autosuggest_node(old: ET.Element, question: Question, name: str) -> ET.Element:
    multiple = question.type == "multi_select"
    spec = question.programming
    boxes = min(spec.max_choices or 3, _MAX_BOXES) if multiple and spec else 1
    node = ET.Element(
        "text",
        {
            "label": name,
            "optional": "1" if multiple else old.get("optional") or "0",
            "uses": AUTOSUGGEST,
            _attr("filename"): answer_list_name(name),
            _attr("uniqueKey"): UNIQUE_KEY,
            _attr("answerKey"): ANSWER_KEY,
        },
    )
    for key in ("cond", "alt"):
        if old.get(key):
            node.set(key, old.get(key) or "")
    title = old.find("title")
    node.append(title if title is not None else _element("title", question.text))
    comment = old.find("comment")
    if comment is not None:
        node.append(comment)
    node.append(_element("col", "Key", label="c1"))
    node.append(_element("col", "Answer", label="c2"))
    if multiple:
        for index in range(1, boxes + 1):
            node.append(_element("row", f"Answer {index}", label=f"r{index}"))
        node.append(
            _element(
                "validate",
                "\nif not any(row[1].val for row in this.rows):\n"
                '    error("Please provide an answer.")\n',
            )
        )
    return node


def _element(tag: str, text: str, **attrs: str) -> ET.Element:
    element = ET.Element(tag, attrs)
    element.text = text
    return element


# Lookups.


def lookup_file_name(name: str) -> str:
    """The data file of a lookup (Decipher wants lower-case names and headers)."""
    return f"lookup_{name.lower()}.dat"


def normal_key(text: str, digits: int | None) -> str:
    """A key as the survey compares it: no spaces, upper case, first ``digits`` characters."""
    key = "".join(str(text).split()).upper()
    return key[:digits] if digits else key


def with_lookups(document: Questionnaire) -> Questionnaire:
    """The questionnaire with each lookup table as a derived variable set after its question."""
    if not document.lookups:
        return document
    known = {variable.id for variable in document.derived_variables}
    added = [
        DerivedVariable(
            id=table.id,
            label=table.label or table.id,
            definition=f"{table.label or table.id} looked up from {table.question}",
            after=table.question,
            values=table.values,
            lookup=table,
        )
        for table in document.lookups
        if table.id not in known
    ]
    return document.model_copy(update={"derived_variables": [*document.derived_variables, *added]})


def lookup_problem(table: LookupTable, questions: list[Question]) -> str | None:
    """Why a lookup cannot be built from these questions, or None."""
    question = next((item for item in questions if item.id == table.question), None)
    if question is None:
        return f"Lookup {table.id} reads {table.question}, which is not in the questionnaire."
    if question.type not in {"text", "numeric"}:
        return f"Lookup {table.id} reads {table.question}, a {question.type} question; it needs a typed answer."
    if not table.values or not table.table:
        return f"Lookup {table.id} has no values or no table rows."
    codes = {str(value.code) for value in table.values}
    unknown = sorted({code for code in table.table.values() if str(code) not in codes})
    if unknown:
        return f"Lookup {table.id} has table rows with codes that are not its values: {', '.join(unknown[:5])}."
    return None


def lookup_data(table: LookupTable) -> str:
    """The lookup's data file: each key with the row index of its value, tab-delimited."""
    index = {str(value.code): position for position, value in enumerate(table.values)}
    lines = ["key\tcode\tindex"]
    seen: set[str] = set()
    for key, code in table.table.items():
        normal = normal_key(key, table.digits)
        if not normal or normal in seen:
            continue
        seen.add(normal)
        lines.append(f"{_cell(normal)}\t{_cell(code)}\t{index[str(code)]}")
    return "\n".join(lines) + "\n"


def lookup_code(table: LookupTable, name: str, question_label: str) -> tuple[str, str]:
    """The init code that loads the table and the exec that sets the hidden question."""
    variable = f"lookup_{name}"
    cut = f"[:{table.digits}]" if table.digits else ""
    init = f'{variable} = File("{lookup_file_name(name)}", "key")'
    lines = (
        f"found = {variable}.get(''.join(str({question_label}.val or '').split()).upper(){cut})\n"
        f"if found:\n    {name}.val = int(found['index'])"
    )
    return init, lines


def file_tables(files: dict[str, str]) -> dict[str, list[dict[str, str]]]:
    """Each data file's rows, for the offline walker's ``File()``."""
    return {name: read_table(text) for name, text in files.items()}


def offline_file(tables: dict[str, list[dict[str, str]]]) -> Any:
    """Decipher's ``File(name, key)`` for the offline walker: a dict of rows by key."""

    def load(name: Any, key: Any) -> dict[str, dict[str, str]]:
        from app.engines.decipher_exec import NotSimulated

        rows = tables.get(str(name))
        if rows is None:
            raise NotSimulated(f"the file {name}, which the build did not make")
        column = str(key).lower()
        return {row.get(column, ""): row for row in rows}

    return load


__all__ = [
    "AUTOSUGGEST",
    "LONG_LIST",
    "answer_file",
    "answer_list_name",
    "apply_autosuggest",
    "autosuggest_problem",
    "file_tables",
    "long_list_hints",
    "lookup_code",
    "lookup_data",
    "lookup_file_name",
    "lookup_problem",
    "normal_key",
    "offline_file",
    "read_table",
    "with_lookups",
]
