"""Quota limit routes for the Decipher panel."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repositories.records import ProjectRepository
from app.services.quota_edit import QuotaLimits, apply_limits, quota_view, save_limits

router = APIRouter()


@router.get("/projects/{project_id}/decipher/quotas")
def quota_view_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Show the quota plan's tables and limits.

    Args:
        project_id: Project id.
        db: Session.

    Returns:
        Total, tables, and the Decipher survey's state.
    """
    ProjectRepository(db).get(project_id)
    return quota_view(db, project_id)


@router.put("/projects/{project_id}/decipher/quotas")
def save_limits_route(
    project_id: str, body: QuotaLimits, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Save new quota limits and rebuild the XML and quota.xls, without uploading.

    Args:
        project_id: Project id.
        body: New total and cell limits.
        request: Current request.
        db: Session.

    Returns:
        The updated view and a summary.
    """
    ProjectRepository(db).get(project_id)
    return save_limits(db, request.app.state.storage, request.app.state.settings, project_id, body)


@router.post("/projects/{project_id}/decipher/quotas/apply")
def apply_limits_route(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    """Set the saved limits on the Decipher survey (after the person clicked to apply them).

    Args:
        project_id: Project id.
        request: Current request.
        db: Session.

    Returns:
        A summary and how many limits were sent.
    """
    ProjectRepository(db).get(project_id)
    return apply_limits(db, request.app.state.settings, project_id)
