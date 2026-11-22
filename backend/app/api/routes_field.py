"""Field monitor routes: pull data from Decipher, schedule pulls, and read fieldwork status."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repositories.records import ProjectRepository
from app.services import field_monitor
from app.services.field_monitor import MonitorSettings

router = APIRouter()


@router.get("/projects/{project_id}/field-monitor")
def get_monitor(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The field monitor: settings, last pull, snapshot and first-completes check.

    Args:
        project_id: Project id.
        request: Current request.
        db: Session.

    Returns:
        Monitor state.
    """
    ProjectRepository(db).get(project_id)
    app = request.app
    return field_monitor.view(db, app.state.storage, app.state.settings, project_id)


@router.put("/projects/{project_id}/field-monitor")
def put_settings(
    project_id: str, body: MonitorSettings, request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Save the survey path, schedule, quota cells and targets.

    Args:
        project_id: Project id.
        body: New settings.
        request: Current request.
        db: Session.

    Returns:
        Monitor state.
    """
    ProjectRepository(db).get(project_id)
    app = request.app
    field_monitor.update_settings(app.state.storage, project_id, body)
    return field_monitor.view(db, app.state.storage, app.state.settings, project_id)


@router.post("/projects/{project_id}/field-monitor/pull")
async def pull_now(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pull the survey's data from Decipher now.

    Args:
        project_id: Project id.
        request: Current request.
        db: Session.

    Returns:
        Monitor state.
    """
    ProjectRepository(db).get(project_id)
    app = request.app
    await field_monitor.pull(
        db,
        app.state.storage,
        app.state.settings,
        project_id,
        session_factory=app.state.session_factory,
        transport=getattr(app.state, "decipher_transport", None),
    )
    db.commit()
    return field_monitor.view(db, app.state.storage, app.state.settings, project_id)
