"""The Reporting tab: virtual questions (from the report plan or by hand) and datamap labels."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.decipher_virtual import datamap_issues
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.expression import Comparison
from app.schemas.questionnaire import DerivedValue, DerivedVariable, Questionnaire
from app.schemas.tabspec import TabSpec


def _document(db: Session, project_id: str) -> Questionnaire:
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError("There is no questionnaire in this project yet.", "not_found", 404)
    return Questionnaire.model_validate(current.content)


def _tabspec(db: Session, project_id: str) -> TabSpec | None:
    row = ArtifactRepository(db).latest_of_type(project_id, "tabspec")
    if row is None or not isinstance(row.content, dict):
        return None
    try:
        return TabSpec.model_validate(row.content)
    except ValueError:
        return None


def _name(raw: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Za-z0-9_]", "_", raw).strip("_") or "vBANNER"
    if not base[0].isalpha():
        base = "v" + base
    base = base[:28]
    name, number = base, 2
    while name.lower() in taken:
        name, number = f"{base}_{number}", number + 1
    return name


def virtual_suggestions(document: Questionnaire, spec: TabSpec | None) -> list[DerivedVariable]:
    """Banners of the report plan that group a survey question's codes and are not variables yet.

    Args:
        document: Questionnaire.
        spec: The project's tab specification, if any.

    Returns:
        One virtual derived variable per such banner, with a value per banner column.
    """
    if spec is None:
        return []
    questions = {question.id: question for question in document.questions}
    taken = {question.id.lower() for question in document.questions} | {
        variable.id.lower() for variable in document.derived_variables
    }
    suggestions: list[DerivedVariable] = []
    for banner in spec.banners:
        source = banner.source_variable or ""
        question = questions.get(source)
        if question is None or question.matrix_items or not banner.categories:
            continue
        if (banner.variable_name or "").lower() in taken:
            continue
        known = {str(option.code) for option in question.options}
        values = []
        for number, category in enumerate(banner.categories, start=1):
            codes = [code for code in category.codes if str(code) in known]
            if not codes:
                break
            values.append(
                DerivedValue(
                    code=number,
                    label=category.label,
                    when=Comparison(ref=source, op="in", value=codes),
                )
            )
        else:
            name = _name(banner.variable_name or f"v{banner.label}", taken)
            taken.add(name.lower())
            suggestions.append(
                DerivedVariable(
                    id=name,
                    label=banner.label,
                    definition=f"{banner.label}: {', '.join(v.label for v in values)} from {source}",
                    after=source,
                    multiple=_overlaps(values),
                    values=values,
                    virtual=True,
                )
            )
    return suggestions


def _overlaps(values: list[DerivedValue]) -> bool:
    seen: set[str] = set()
    for value in values:
        codes = {str(code) for code in (value.when.value if value.when else [])}
        if codes & seen:
            return True  # a net that shares codes with another column: several values apply
        seen |= codes
    return False


def reporting_state(db: Session, project_id: str, artifact_id: str | None = None) -> dict[str, Any]:
    """Derived variables (and which are virtual), report-plan suggestions, and label checks."""
    document = _document(db, project_id)
    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    warnings = (
        [str(item) for item in ((survey.content or {}).get("warnings") or [])]
        if survey is not None
        else []
    )
    return {
        "artifact_id": artifact_id,
        "variables": [
            {
                "id": variable.id,
                "label": variable.label,
                "definition": variable.definition,
                "virtual": variable.virtual,
                "values": [value.label for value in variable.values],
                "kept_hidden": next(
                    (w for w in warnings if w.startswith(f"{variable.id} stays a hidden")), None
                ),
            }
            for variable in document.derived_variables
        ],
        "suggestions": [
            {
                "id": item.id,
                "label": item.label,
                "definition": item.definition,
                "values": [value.label for value in item.values],
            }
            for item in virtual_suggestions(document, _tabspec(db, project_id))
        ],
        "labels": {question.id: question.report_label or "" for question in document.questions},
        "datamap": datamap_issues(document),
    }


def update_reporting(
    db: Session,
    storage: Any,
    settings: Settings,
    project_id: str,
    *,
    add: list[str],
    virtual: dict[str, bool],
    labels: dict[str, str],
) -> dict[str, Any]:
    """Add suggested virtual questions, mark variables virtual or not, set reporting labels."""
    from app.services.programmer_todos import _save_and_rebuild

    document = _document(db, project_id)
    suggestions = {
        item.id: item for item in virtual_suggestions(document, _tabspec(db, project_id))
    }
    unknown = [name for name in add if name not in suggestions]
    if unknown:
        raise AppError(f"No report-plan suggestion called {unknown[0]}.", "bad_request", 400)
    known = {variable.id for variable in document.derived_variables}
    missing = [name for name in virtual if name not in known]
    if missing:
        raise AppError(f"There is no derived variable {missing[0]}.", "bad_request", 400)
    questions = {question.id for question in document.questions}
    if [name for name in labels if name not in questions]:
        raise AppError(
            "Reporting labels are for questions in the questionnaire.", "bad_request", 400
        )
    variables = [
        variable.model_copy(update={"virtual": virtual[variable.id]})
        if variable.id in virtual
        else variable
        for variable in document.derived_variables
    ]
    variables.extend(suggestions[name] for name in add)
    updated = [
        question.model_copy(update={"report_label": labels[question.id].strip() or None})
        if question.id in labels
        else question
        for question in document.questions
    ]
    summary = []
    if add:
        summary.append(f"added virtual questions {', '.join(add)}")
    if virtual:
        summary.append("changed which variables are virtual")
    if labels:
        summary.append(f"set {len(labels)} reporting labels")
    if not summary:
        return reporting_state(db, project_id)
    saved = _save_and_rebuild(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"derived_variables": variables, "questions": updated}),
        "Reporting setup: " + "; ".join(summary) + ".",
    )
    return reporting_state(db, project_id, saved.get("artifact_id"))


__all__ = ["reporting_state", "update_reporting", "virtual_suggestions"]
