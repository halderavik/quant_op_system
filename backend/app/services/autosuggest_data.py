"""Put autosuggest answers back into the dataset as the coded question the plan expects.

An autosuggest box stores the chosen answer's code (``Qc1``, or "No Match") and the text
typed (``Qc2``); a multiple choice box stores them per row (``Qr1c1``, ``Qr1c2``). Decipher's
SPSS download leaves text questions out (checked live), so the pulled dataset has nothing for
the question. The JSON rows the field pull reads do have them, matched to the SPSS records by
``uuid``. From those this adds what the plain list would have stored: ``Q`` with the codes
for a single choice, or one 1/0 column per answer (``Qr1``, ``Qr2`` ...) for a multiple
choice, with the questionnaire's labels, plus ``Q_TEXT`` with what was typed. Text typed that
is not in the list gets the question's Other (specify) code when it has one; text typed in
full that is a list answer gets that answer's code even when Decipher recorded no match.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

NO_MATCH = "No Match"


@dataclass
class AutosuggestQuestion:
    """An autosuggest question of the built survey, with the codes of its plain list."""

    label: str
    title: str
    multiple: bool
    boxes: list[str]
    # Answer code to the row label the plain list used (r1, r2 ...), and to its text.
    rows: dict[str, str] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)
    other: str | None = None


def autosuggest_questions(
    xml: str, items: list[dict[str, Any]], document: Any | None = None
) -> list[AutosuggestQuestion]:
    """The survey's autosuggest questions, with codes from the coverage items.

    Args:
        xml: Built survey XML.
        items: Coverage items stored with the XML (their punches give codes and rows).
        document: The questionnaire, for the question type and its Other (specify) code.
    """
    try:
        root = ET.fromstring(xml.split("?>", 1)[1] if xml.lstrip().startswith("<?xml") else xml)
    except ET.ParseError:
        return []
    by_label = {str(item.get("label")): item for item in items}
    by_id = {question.id: question for question in getattr(document, "questions", [])}
    found = []
    for node in root.iter("text"):
        label = node.get("label") or ""
        if not (node.get("uses") or "").startswith("autosuggest") or label not in by_label:
            continue
        item = by_label[label]
        punches = item.get("punches") or []
        question = by_id.get(str(item.get("question_id")))
        other = (
            next((str(o.code) for o in question.options if o.open_text), None)
            if question is not None
            else None
        )
        rows = [row.get("label") or "" for row in node.findall("row")]
        found.append(
            AutosuggestQuestion(
                label=label,
                title=" ".join("".join(node.find("title").itertext()).split())
                if node.find("title") is not None
                else label,
                multiple=bool(rows),
                boxes=rows,
                rows={str(p.get("code")): str(p.get("row_label") or "") for p in punches},
                texts={str(p.get("code")): str(p.get("label") or "") for p in punches},
                other=other,
            )
        )
    return found


def _code(value: Any, known: dict[str, str], other: str | None, typed: Any) -> str | None:
    key = "" if value is None else str(value).strip()
    if key.endswith(".0"):
        key = key[:-2]
    if key in known:
        return key
    text = " ".join(str(typed or "").split()).casefold()
    if not text:
        return None
    # Reason: Decipher records "No Match" when a list answer is typed in full without being
    # picked; that answer is still the list's code.
    exact = next((code for code, label in known.items() if label.casefold() == text), None)
    return exact or other


def _variable(name: str, label: str, values: dict[str, str] | None, text: bool) -> dict[str, Any]:
    return {
        "name": name,
        "label": label,
        "kind": "text" if text else "numeric",
        "measurement": "nominal",
        "value_labels": values or {},
        "user_missing_values": [],
        "is_text": text,
    }


def add_autosuggest_columns(
    frame: pd.DataFrame,
    variables: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    questions: list[AutosuggestQuestion],
) -> tuple[pd.DataFrame, list[dict[str, Any]], list[str]]:
    """Add each autosuggest question's coded columns and its typed text.

    Args:
        frame: Dataset read from Decipher's SPSS file (has ``uuid``).
        variables: Dataset variable entries.
        rows: Decipher's JSON rows (have ``uuid`` and ``Qc1``/``Qc2``).
        questions: The survey's autosuggest questions.

    Returns:
        The frame, the variable entries, and the names added.
    """
    if not questions or "uuid" not in frame.columns:
        return frame, variables, []
    by_uuid = {str(row.get("uuid")): row for row in rows if row.get("uuid") is not None}
    keys = frame["uuid"].astype(str)
    frame = frame.copy()
    added: list[dict[str, Any]] = []
    for question in questions:
        boxes = question.boxes or [""]
        cells = [
            [
                (
                    by_uuid.get(uuid, {}).get(f"{question.label}{box}c1"),
                    by_uuid.get(uuid, {}).get(f"{question.label}{box}c2"),
                )
                for box in boxes
            ]
            for uuid in keys
        ]
        values = {code: text for code, text in question.texts.items()}
        texts = [
            "; ".join(str(typed).strip() for _, typed in person if str(typed or "").strip())
            for person in cells
        ]
        if question.multiple:
            for code, row in question.rows.items():
                name = f"{question.label}{row}"
                frame[name] = [
                    (
                        float(any(_code(k, values, question.other, t) == code for k, t in person))
                        if any(str(t or "").strip() for _, t in person)
                        else float("nan")
                    )
                    for person in cells
                ]
                added.append(
                    _variable(
                        name,
                        f"{question.label}: {values.get(code, code)}",
                        {"0": "Not selected", "1": "Selected"},
                        False,
                    )
                )
        else:
            frame[question.label] = [
                float(code)
                if (code := _code(person[0][0], values, question.other, person[0][1]))
                and code.lstrip("-").isdigit()
                else float("nan")
                for person in cells
            ]
            added.append(
                _variable(question.label, f"{question.label}: {question.title}", values, False)
            )
        frame[f"{question.label}_TEXT"] = texts
        added.append(
            _variable(f"{question.label}_TEXT", f"{question.label}: typed answer", None, True)
        )
    names = {entry["name"] for entry in added}
    kept = [entry for entry in variables if entry.get("name") not in names]
    return frame, kept + added, [entry["name"] for entry in added]


__all__ = ["AutosuggestQuestion", "add_autosuggest_columns", "autosuggest_questions"]
