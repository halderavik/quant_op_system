"""Edit quota limits from the Decipher panel, and send them to the Decipher survey.

Limits live on the questionnaire's quota plan. Saving new limits stores a new
questionnaire version and rebuilds the XML and quota.xls (nothing is uploaded).
Applying them sets the limits on the Decipher survey through its quota editor,
which works on a live survey too; that is a separate click.
"""

from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.decipher_quota import sheet_limits
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.decipher import QuotaSheet
from app.schemas.questionnaire import Questionnaire, QuotaPlan
from app.services.storage import Storage


class CellLimit(BaseModel):
    """New limit of one cell: a count (None for no limit) or a percentage."""

    limit: int | None = Field(default=None, ge=0)
    percent: float | None = Field(default=None, ge=0, le=100)


class TableLimits(BaseModel):
    """New limits of one table's cells, in the table's order."""

    id: str
    cells: list[CellLimit]


class QuotaLimits(BaseModel):
    """New overall total and cell limits."""

    total: int | None = Field(default=None, gt=0)
    tables: list[TableLimits] = Field(default_factory=list)


def quota_view(db: Session, project_id: str) -> dict[str, Any]:
    """The quota plan as the panel edits it, and whether the survey is in Decipher.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        Total, tables with readable cells, the Decipher path, and whether the XML is
        built from this questionnaire version.
    """
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    plan = Questionnaire.model_validate(current.content).quotas if current else None
    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey else {}
    labels = {marker.id: marker.label or marker.id for marker in (plan.markers if plan else [])}
    return {
        "total": plan.total if plan else None,
        "tables": [
            {
                "id": table.id,
                "title": table.title or table.id,
                "percent": bool(table.cells) and table.cells[0].percent is not None,
                "table_total": table.total,
                "cells": [
                    {
                        "groups": [labels.get(name, name) for name in cell.markers],
                        "limit": cell.limit,
                        "percent": cell.percent,
                    }
                    for cell in table.cells
                ],
            }
            for table in (plan.tables if plan else [])
        ],
        "survey_path": content.get("survey_path"),
        # Reason: a rebuild after an upload waits for its own upload, but the survey is
        # still in Decipher at this path, so its limits can be set.
        "in_decipher": bool(content.get("survey_path")),
        "xml_current": bool(current)
        and survey is not None
        and content.get("questionnaire_version") == current.version,
    }


def save_limits(
    db: Session, storage: Storage, settings: Settings, project_id: str, limits: QuotaLimits
) -> dict[str, Any]:
    """Store new limits on the quota plan and rebuild the XML and quota.xls.

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        limits: New total and cell limits.

    Returns:
        The updated view, a summary, and the rebuilt Decipher artifact id.

    Raises:
        AppError: There is no quota plan, or the limits do not match its tables.
    """
    from app.services.programmer_todos import _latest, _save_and_rebuild

    document = _latest(db, project_id)
    plan = document.quotas
    if plan is None or not (plan.tables or plan.total):
        raise AppError("This questionnaire has no quotas to edit.", "not_found", 404)
    updated = _apply(plan, limits)
    if updated == plan:
        return {**quota_view(db, project_id), "summary": "The quota limits are unchanged."}
    result = _save_and_rebuild(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"quotas": updated}),
        "Saved the new quota limits and rebuilt the XML and quota.xls.",
    )
    return {
        **quota_view(db, project_id),
        "summary": result["summary"],
        "artifact_id": result.get("artifact_id"),
    }


def apply_limits(db: Session, settings: Settings, project_id: str) -> dict[str, Any]:
    """Set the rebuilt quota.xls limits on the Decipher survey.

    Args:
        db: Session.
        settings: Server settings with the Decipher key.
        project_id: Project id.

    Returns:
        A summary and how many limits were sent.

    Raises:
        AppError: The survey is not in Decipher, is out of date, or has no quotas.
    """
    from app.services.decipher_launch import set_quota_limits

    view = quota_view(db, project_id)
    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey else {}
    if not view["in_decipher"]:
        raise AppError(
            "This survey is not in Decipher yet. Upload it first; the new limits go with it.",
            "clarification_needed",
        )
    if not view["xml_current"]:
        raise AppError(
            "The XML is older than the questionnaire. Program the survey again, then apply the limits.",
            "clarification_needed",
        )
    sheets = [QuotaSheet.model_validate(sheet) for sheet in content.get("quota_sheets") or []]
    limits = sheet_limits(sheets)
    if not limits:
        raise AppError("This survey has no quotas to send.", "not_found", 404)
    set_quota_limits(settings, str(view["survey_path"]), limits)
    return {
        "summary": f"Set {len(limits)} quota limits on the Decipher survey at {view['survey_path']}.",
        "sent": len(limits),
    }


def _apply(plan: QuotaPlan, limits: QuotaLimits) -> QuotaPlan:
    """The plan with the new limits; each table keeps whether it uses counts or percentages."""
    by_id = {table.id: table for table in limits.tables}
    tables = []
    for table in plan.tables:
        change = by_id.get(table.id)
        if change is None:
            tables.append(table)
            continue
        if len(change.cells) != len(table.cells):
            raise AppError(
                f"Quota {table.title or table.id} has {len(table.cells)} cells; refresh and try again.",
                "invalid_request",
                422,
            )
        percent = bool(table.cells) and table.cells[0].percent is not None
        cells = []
        for cell, new in zip(table.cells, change.cells, strict=True):
            if percent:
                if new.percent is None:
                    raise AppError(
                        f"Every cell of quota {table.title or table.id} needs a percentage.",
                        "invalid_request",
                        422,
                    )
                cells.append(cell.model_copy(update={"percent": new.percent}))
            else:
                cells.append(cell.model_copy(update={"limit": new.limit}))
        if percent and abs(sum(cell.percent or 0 for cell in cells) - 100) > 0.5:
            raise AppError(
                f"The percentages of quota {table.title or table.id} must add to 100.",
                "invalid_request",
                422,
            )
        tables.append(table.model_copy(update={"cells": cells}))
    if (
        any(
            table.cells and table.cells[0].percent is not None and not table.total
            for table in tables
        )
        and not limits.total
    ):
        raise AppError("Percentage quotas need an overall total.", "invalid_request", 422)
    return plan.model_copy(update={"total": limits.total, "tables": tables})
