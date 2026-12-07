"""Reporting tab routes: virtual questions and reporting labels for the Decipher survey."""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repositories.records import ProjectRepository

router = APIRouter()


class ReportingIn(BaseModel):
    """Suggestions to add, variables to mark virtual or not, and reporting labels by question."""

    add: list[str] = Field(default_factory=list, max_length=50)
    virtual: dict[str, bool] = Field(default_factory=dict)
    labels: dict[str, str] = Field(default_factory=dict)


@router.get("/projects/{project_id}/decipher/reporting")
def reporting_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Derived variables, report-plan suggestions for virtual questions, and label checks."""
    from app.services.reporting_setup import reporting_state

    ProjectRepository(db).get(project_id)
    return reporting_state(db, project_id)


@router.put("/projects/{project_id}/decipher/reporting")
def update_reporting_route(
    project_id: str, body: ReportingIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Apply the reporting changes, then rebuild the XML."""
    from app.services.reporting_setup import update_reporting

    ProjectRepository(db).get(project_id)
    return update_reporting(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        add=body.add,
        virtual=body.virtual,
        labels={key: value[:250] for key, value in body.labels.items()},
    )
