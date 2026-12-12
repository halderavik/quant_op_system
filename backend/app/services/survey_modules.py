"""Autosuggest boxes, lookup tables and typing tools for the Decipher survey, set from the Reporting tab."""

from __future__ import annotations

import csv
import re
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.decipher_modules import LONG_LIST, autosuggest_problem, normal_key
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.questionnaire import DerivedValue, LookupTable, Questionnaire
from app.services.reporting_setup import _document

_CHOICES = {"single_select", "screener", "multi_select"}
MAX_TABLE_ROWS = 200_000
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,30}$")


def modules_state(db: Session, project_id: str, artifact_id: str | None = None) -> dict[str, Any]:
    """Lists that could be autosuggest boxes, typed questions a lookup can read, and lookups."""
    document = _document(db, project_id)
    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    warnings = (
        [str(item) for item in ((survey.content or {}).get("warnings") or [])] if survey else []
    )
    return {
        "artifact_id": artifact_id,
        "lists": [
            {
                "id": question.id,
                "text": question.text[:120],
                "answers": len(question.options),
                "long": len(question.options) > LONG_LIST,
                "autosuggest": bool(question.programming and question.programming.autosuggest),
                "kept": next(
                    (w for w in warnings if w.startswith(f"{question.id} stays a list")), None
                ),
            }
            for question in document.questions
            if question.type in _CHOICES and not question.matrix_items and question.options
        ],
        "typed": [
            {"id": question.id, "text": question.text[:120]}
            for question in document.questions
            if question.type == "text"
        ],
        "lookups": [
            {
                "id": table.id,
                "label": table.label,
                "question": table.question,
                "digits": table.digits,
                "values": [value.label for value in table.values],
                "rows": len(table.table),
            }
            for table in document.lookups
        ],
        "typing_tools": [_typing_view(tool, document, warnings) for tool in document.typing_tools],
        "typing_questions": [
            {"id": question.id, "text": question.text[:120], "type": question.type}
            for question in document.questions
            if question.type
            in {"single_select", "screener", "rating", "grid", "matrix", "multi_select", "numeric"}
        ],
    }


def _typing_view(tool: Any, document: Questionnaire, warnings: list[str]) -> dict[str, Any]:
    from app.engines.typing_tool import placed_after

    return {
        "id": tool.id,
        "label": tool.label,
        "source": tool.source,
        "accuracy": tool.accuracy,
        "after": placed_after(tool, document.questions),
        "segments": [value.label for value in tool.values],
        "inputs": [
            {"name": item.name, "question": item.question, "row": item.row} for item in tool.inputs
        ],
        "warnings": [
            w
            for w in warnings
            if w.startswith(f"Typing tool {tool.id}") or w.startswith(f"{tool.id}: ")
        ],
    }


def set_autosuggest(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    question_id: str,
    on: bool,
) -> dict[str, Any]:
    """Make a list an autosuggest box (or a full list again), then rebuild the XML."""
    document = _document(db, project_id)
    question = next((item for item in document.questions if item.id == question_id), None)
    if question is None:
        raise AppError(f"There is no question {question_id}.", "bad_request", 400)
    spec = (question.programming or _empty_spec()).model_copy(update={"autosuggest": on})
    changed = question.model_copy(update={"programming": spec})
    if on:
        problem = autosuggest_problem(changed)
        if problem:
            raise AppError(problem, "bad_request", 400)
    questions = [changed if item.id == question_id else item for item in document.questions]
    word = "an autosuggest box" if on else "a full list"
    return _rebuild(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"questions": questions}),
        f"{question_id} is now {word}.",
    )


def read_lookup(content: bytes) -> list[tuple[str, str]]:
    """Key and value pairs from a CSV or tab-delimited file with a header row.

    Raises:
        AppError: Not text, fewer than two columns, no rows, or too many rows.
    """
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError("The lookup table must be a CSV or text file.", "bad_request", 400) from exc
    lines = text.splitlines()
    if len(lines) < 2:
        raise AppError(
            "The lookup table needs a header row and at least one row.", "bad_request", 400
        )
    delimiter = "\t" if "\t" in lines[0] else ","
    rows = list(csv.reader(lines[1:], delimiter=delimiter))
    pairs = [(row[0].strip(), row[1].strip()) for row in rows if len(row) >= 2 and row[0].strip()]
    if not pairs or any(len(row) < 2 for row in rows if row and row[0].strip()):
        raise AppError(
            "Each row of the lookup table needs a key and a value (two columns).",
            "bad_request",
            400,
        )
    if len(pairs) > MAX_TABLE_ROWS:
        raise AppError(
            f"The lookup table has more than {MAX_TABLE_ROWS:,} rows.", "bad_request", 400
        )
    return pairs


def lookup_from_pairs(
    pairs: list[tuple[str, str]], *, name: str, label: str, question: str, digits: int | None
) -> LookupTable:
    """A lookup table whose values are the file's distinct values, coded 1, 2, ... in order."""
    codes: dict[str, int] = {}
    table: dict[str, str] = {}
    conflicts: list[str] = []
    for key, value in pairs:
        code = codes.setdefault(value, len(codes) + 1)
        normal = normal_key(key, digits)
        if normal in table and table[normal] != str(code):
            conflicts.append(normal)
            continue
        table[normal] = str(code)
    if conflicts:
        raise AppError(
            f"Key {conflicts[0]} has two different values in the table.", "bad_request", 400
        )
    values = [DerivedValue(code=code, label=value[:120]) for value, code in codes.items()]
    return LookupTable(
        id=name, label=label, question=question, digits=digits, values=values, table=table
    )


def add_lookup(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    *,
    name: str,
    label: str,
    question: str,
    digits: int | None,
    content: bytes,
) -> dict[str, Any]:
    """Add (or replace) a lookup table read after a typed question, then rebuild the XML."""
    document = _document(db, project_id)
    if not _NAME.match(name):
        raise AppError(
            "A lookup name starts with a letter and has only letters, digits and _.",
            "bad_request",
            400,
        )
    target = next((item for item in document.questions if item.id == question), None)
    if target is None or target.type != "text":
        raise AppError(
            f"{question} is not a text question in the questionnaire.", "bad_request", 400
        )
    taken = {item.id for item in document.questions} | {
        item.id for item in document.derived_variables
    }
    if name in taken:
        raise AppError(f"{name} is already a question or variable.", "bad_request", 400)
    if digits is not None and not 1 <= digits <= 20:
        raise AppError("Keep between 1 and 20 characters of the answer.", "bad_request", 400)
    table = lookup_from_pairs(
        read_lookup(content),
        name=name,
        label=label.strip() or name,
        question=question,
        digits=digits,
    )
    if len(table.values) > 200:
        raise AppError("A lookup can have at most 200 different values.", "bad_request", 400)
    lookups = [item for item in document.lookups if item.id != name] + [table]
    return _rebuild(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"lookups": lookups}),
        f"Lookup {name}: {len(table.table):,} keys from {question} to {len(table.values)} values.",
    )


def remove_lookup(
    db: Session, storage: Any, settings: Settings, project_id: str, name: str
) -> dict[str, Any]:
    """Remove a lookup table, then rebuild the XML."""
    document = _document(db, project_id)
    if name not in {item.id for item in document.lookups}:
        raise AppError(f"There is no lookup {name}.", "not_found", 404)
    lookups = [item for item in document.lookups if item.id != name]
    return _rebuild(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"lookups": lookups}),
        f"Removed lookup {name}.",
    )


def _check_typing_name(document: Questionnaire, name: str) -> None:
    if not _NAME.match(name):
        raise AppError(
            "A segment variable name starts with a letter and has only letters, digits and _.",
            "bad_request",
            400,
        )
    taken = (
        {item.id for item in document.questions}
        | {item.id for item in document.derived_variables}
        | {item.id for item in document.lookups}
    )
    if name in taken:
        raise AppError(f"{name} is already a question or variable.", "bad_request", 400)


def _save_typing(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    document: Questionnaire,
    tool: Any,
) -> dict[str, Any]:
    from app.engines.typing_tool import typing_problem

    problem = typing_problem(tool, document.questions)
    if problem:
        raise AppError(problem, "bad_request", 400)
    tools = [item for item in document.typing_tools if item.id != tool.id] + [tool]
    reads = ", ".join(dict.fromkeys(item.question for item in tool.inputs))
    return _rebuild(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"typing_tools": tools}),
        f"Typing tool {tool.id}: {len(tool.values)} segments from {reads} ({tool.source}).",
    )


def add_typing_from_segmentation(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    *,
    artifact_id: str,
    name: str,
    label: str,
    k: int | None,
    mapping: dict[str, str],
) -> dict[str, Any]:
    """Program the segmentation's typing tool into the survey, then rebuild the XML."""
    from app.engines.typing_tool import from_segmentation
    from app.services.segmentation_run import _latest

    document = _document(db, project_id)
    _check_typing_name(document, name)
    content = _latest(db, project_id, artifact_id).content
    tool = from_segmentation(content, document, name=name, label=label, k=k, mapping=mapping)
    return _save_typing(db, storage, settings, project_id, document, tool)


def add_typing_from_weights(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    *,
    name: str,
    label: str,
    filename: str,
    content: bytes,
    mapping: dict[str, str],
) -> dict[str, Any]:
    """Program a client's typing tool from its sheet of weights, then rebuild the XML."""
    from app.engines.quota_file import read_workbook
    from app.engines.typing_tool import from_weights

    document = _document(db, project_id)
    _check_typing_name(document, name)
    sheets = read_workbook(content, filename)
    tool = from_weights(
        sheets,
        document,
        name=name,
        label=label,
        mapping=mapping,
        source=f"client weights ({filename})",
    )
    return _save_typing(db, storage, settings, project_id, document, tool)


def remove_typing(
    db: Session, storage: Any, settings: Settings, project_id: str, name: str
) -> dict[str, Any]:
    """Remove a typing tool, then rebuild the XML."""
    document = _document(db, project_id)
    if name not in {item.id for item in document.typing_tools}:
        raise AppError(f"There is no typing tool {name}.", "not_found", 404)
    tools = [item for item in document.typing_tools if item.id != name]
    return _rebuild(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"typing_tools": tools}),
        f"Removed typing tool {name}.",
    )


def _empty_spec() -> Any:
    from app.schemas.questionnaire import ProgrammingSpec

    return ProgrammingSpec()


def _rebuild(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    document: Questionnaire,
    summary: str,
) -> dict[str, Any]:
    from app.services.programmer_todos import _save_and_rebuild

    saved = _save_and_rebuild(db, storage, settings, project_id, document, summary)
    return {**modules_state(db, project_id, saved.get("artifact_id")), "summary": summary}


__all__ = [
    "add_lookup",
    "add_typing_from_segmentation",
    "add_typing_from_weights",
    "remove_typing",
    "lookup_from_pairs",
    "modules_state",
    "read_lookup",
    "remove_lookup",
    "set_autosuggest",
]
