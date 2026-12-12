"""Hidden variables the quota file implies: least-fill selections and the device quota.

A quota file often counts or chooses through variables the questionnaire never names:
``FIRST_BLOCK_LF`` (which block comes first, by least fill), ``Q26_LF_1_Quota``
(three brands by least fill among those the respondent knows), ``HidDevices`` (the
respondent's device). This module builds the ones that can be built without guessing:

* a choose table whose cells are open to everyone, or to answers the questionnaire has,
  becomes a least-fill derived variable (``pick`` values when the table is
  ``#cells:N``), programmed by ``engines.decipher`` on its own quota sheet;
* a count table over a hidden variable whose every value is a device (mobile, tablet,
  desktop) becomes that variable, set from Decipher's ``device``, so the file's own
  device tables can be programmed.

Anything else (sample source from a link value, choices that read other hidden
variables) stays listed for the researcher: a cell no respondent can enter would screen
everyone out.
"""

from __future__ import annotations

import re

from app.engines.decipher import device_kind
from app.engines.quota_file import _Answers, _read_condition, _Unreadable
from app.schemas.package import QuotaFile, QuotaSelection
from app.schemas.questionnaire import DerivedValue, DerivedVariable

_ROW_REF = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\.r(\d+)\b")
_NAME = re.compile(r"[^A-Za-z0-9_]+")


def implied_variables(quota_file: QuotaFile, document: object) -> list[DerivedVariable]:
    """Derived variables the matched quota file needs and the questionnaire lacks.

    Args:
        quota_file: A quota file already matched with ``map_quota_file``.
        document: The questionnaire.

    Returns:
        New variables; none whose id the questionnaire already uses.
    """
    taken = {question.id.lower() for question in getattr(document, "questions", [])} | {
        variable.id.lower() for variable in getattr(document, "derived_variables", [])
    }
    found: list[DerivedVariable] = []
    for variable in [
        *_device_variables(quota_file, document),
        *_sample_variables(quota_file, document),
        *_selection_variables(quota_file, document),
    ]:
        if variable.id.lower() in taken:
            continue
        taken.add(variable.id.lower())
        found.append(variable)
    return found


def selection_variable_id(selection: QuotaSelection, document: object | None = None) -> str:
    """The hidden variable a least-fill selection table is programmed as.

    An assigned variable the plan already has for the same choice (as many values, and a
    word of the table's name in its own, as ``HV_BlockOrder`` for ``FIRST_BLOCK_LF``) is
    used instead of a second one.
    """
    existing = _existing_variable(selection, document) if document is not None else None
    if existing:
        return existing
    core = _NAME.sub("_", selection.table).strip("_") or "Selection"
    return f"h{core}"[:31]


_SKIP_WORDS = {"quota", "first", "display", "hidden", "least", "fill", "table", "cell", "cells"}


def _words(text: str) -> set[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return {
        word
        for word in re.findall(r"[a-z]+", spaced.lower())
        if len(word) >= 4 and word not in _SKIP_WORDS
    }


def _existing_variable(selection: QuotaSelection, document: object) -> str | None:
    wanted = _words(selection.table)
    if not wanted:
        return None
    matches = [
        variable.id
        for variable in getattr(document, "derived_variables", [])
        if variable.assign
        and len(variable.values) == len(selection.cells)
        and (variable.pick or 1) == selection.pick
        and wanted & _words(f"{variable.id} {variable.label}")
    ]
    return matches[0] if len(matches) == 1 else None


def _selection_variables(quota_file: QuotaFile, document: object) -> list[DerivedVariable]:
    answers = _Answers(document)
    order = {
        question.id: index for index, question in enumerate(getattr(document, "questions", []))
    }
    variables: list[DerivedVariable] = []
    for selection in quota_file.selections:
        if selection.purpose != "choose" or not selection.cells:
            continue
        if _existing_variable(selection, document):
            continue
        values: list[DerivedValue] = []
        reads: set[str] = set()
        for number, cell in enumerate(selection.cells, start=1):
            condition = cell.condition.strip()
            when = None
            if condition.lower() not in {"", "plus", "1"}:
                try:
                    when, _, unknown = _read_condition(condition, cell.label, answers)
                except _Unreadable:
                    break
                if unknown:
                    break
                reads.update(ref for ref, _ in _ROW_REF.findall(condition))
            values.append(DerivedValue(code=number, label=cell.label or cell.marker, when=when))
        else:
            known = [answers.find(ref) for ref in reads]
            after = max((ref for ref in known if ref in order), key=order.get, default=None)
            pick = min(selection.pick, len(values))
            variables.append(
                DerivedVariable(
                    id=selection_variable_id(selection, document),
                    label=selection.table,
                    definition=(
                        f"Least fill from quota file table {selection.table}: "
                        f"{pick} of {len(values)}."
                    ),
                    multiple=pick > 1,
                    pick=pick if pick > 1 else None,
                    after=after,
                    values=values,
                    assign="least_fill",
                    unresolved=[
                        f"Set from the quota file's {selection.table} table; check the "
                        "questions it drives read this variable."
                    ],
                )
            )
    return variables


def _device_variables(quota_file: QuotaFile, document: object) -> list[DerivedVariable]:
    answers = _Answers(document)
    defines = {define.name: define for define in quota_file.defines}
    hidden: dict[str, dict[int, str]] = {}
    for define in quota_file.defines:
        for ref, row in _ROW_REF.findall(define.condition):
            if answers.find(ref) is None:
                hidden.setdefault(ref, {})[int(row)] = define.label
    variables: list[DerivedVariable] = []
    for ref, rows in hidden.items():
        kinds = {code: device_kind(label) for code, label in rows.items()}
        if not rows or None in kinds.values() or len(set(kinds.values())) != len(kinds):
            continue
        if "desktop" not in kinds.values():
            continue
        values = [DerivedValue(code=code, label=rows[code]) for code in sorted(rows)]
        variables.append(
            DerivedVariable(
                id=ref,
                label="Device",
                definition="The respondent's device, for the quota file's device tables.",
                values=values,
                device=True,
            )
        )
    del defines
    return variables


_SAMPLE = re.compile(r"sample|source|panel|supplier|vendor", re.I)
SAMPLE_LINK = "list"


def _hidden_rows(quota_file: QuotaFile, document: object) -> dict[str, dict[int, str]]:
    """Variables the quota file's defines read that the questionnaire lacks, by row."""
    answers = _Answers(document)
    hidden: dict[str, dict[int, str]] = {}
    for define in quota_file.defines:
        for ref, row in _ROW_REF.findall(define.condition):
            if answers.find(ref) is None:
                hidden.setdefault(ref, {})[int(row)] = define.label
    return hidden


def _sample_variables(quota_file: QuotaFile, document: object) -> list[DerivedVariable]:
    """A sample-source variable (``hSample.r8``) set from the panel link's ``list`` value.

    Reason: in a Decipher quota file the sample-source rows are numbered after the
    links' list values (r8, r9, r14 for list=8, 9, 14), which is why they are not
    consecutive. That is a convention, so the researcher is asked to confirm it.
    """
    variables: list[DerivedVariable] = []
    for ref, rows in _hidden_rows(quota_file, document).items():
        if not _SAMPLE.search(ref) or not rows:
            continue
        if any(device_kind(label) for label in rows.values()):
            continue
        variables.append(
            DerivedVariable(
                id=ref,
                label="Sample source",
                definition=(
                    f"The sample source, from the panel link's {SAMPLE_LINK}= value; "
                    "each row number is its list value."
                ),
                link_variable=SAMPLE_LINK,
                values=[
                    DerivedValue(code=code, label=rows[code], link_values=[str(code)])
                    for code in sorted(rows)
                ],
            )
        )
    return variables


def sample_confirmation(variable: DerivedVariable) -> str:
    """The line asking the researcher to confirm the list values of a sample variable."""
    pairs = ", ".join(f"{value.label} = {SAMPLE_LINK}={value.code}" for value in variable.values)
    return (
        f"{variable.id}: sample sources are read from the link's {SAMPLE_LINK}= value as "
        f"numbered in the quota file ({pairs}); confirm these match the panel links."
    )


__all__ = [
    "implied_variables",
    "sample_confirmation",
    "selection_variable_id",
]
