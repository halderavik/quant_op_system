"""MaxDiff and conjoint design routes: list exercises, generate, upload, and example files."""

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.engines.choice_design import example_workbook
from app.errors import AppError
from app.repositories.records import ProjectRepository
from app.services.choice_designs import DesignRequest, generate, list_exercises, upload

router = APIRouter()
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/projects/{project_id}/choice-designs")
def list_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """List the MaxDiff and conjoint questions with their designs.

    Args:
        project_id: Project id.
        db: Session.

    Returns:
        Exercises in questionnaire order.
    """
    ProjectRepository(db).get(project_id)
    return list_exercises(db, project_id)


@router.post("/projects/{project_id}/choice-designs/{question_id}/generate")
def generate_route(
    project_id: str,
    question_id: str,
    body: DesignRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    """Generate a design for one exercise and rebuild the XML (nothing is uploaded).

    Args:
        project_id: Project id.
        question_id: MaxDiff or conjoint question.
        body: Items or concepts per task, tasks, versions, seed.
        request: Current request.
        db: Session.

    Returns:
        The exercises and a summary.
    """
    ProjectRepository(db).get(project_id)
    state = request.app.state
    return generate(db, state.storage, state.settings, project_id, question_id, body)


@router.post("/projects/{project_id}/choice-designs/{question_id}/upload")
async def upload_route(
    project_id: str,
    question_id: str,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Read an uploaded .xlsx design for one exercise and rebuild the XML.

    Args:
        project_id: Project id.
        question_id: MaxDiff or conjoint question.
        request: Current request.
        file: The design file.
        db: Session.

    Returns:
        The exercises and a summary.
    """
    ProjectRepository(db).get(project_id)
    state = request.app.state
    data = await file.read()
    if len(data) > state.settings.max_upload_mb * 1024 * 1024:
        raise AppError("This design file is larger than the upload limit.", "invalid_request", 413)
    name = file.filename or "design.xlsx"
    if not name.lower().endswith(".xlsx"):
        raise AppError("Upload the design as an .xlsx file.", "invalid_request", 422)
    return upload(db, state.storage, state.settings, project_id, question_id, name, data)


@router.get("/choice-designs/example/{kind}")
def example_route(kind: str) -> Response:
    """Download an example design file showing the upload layout.

    Args:
        kind: ``maxdiff`` or ``conjoint``.

    Returns:
        The .xlsx file.
    """
    name = {"maxdiff": "maxdiff-design-example.xlsx", "conjoint": "cbc-design-example.xlsx"}.get(
        kind
    )
    if name is None:
        raise AppError("Choose maxdiff or conjoint.", "not_found", 404)
    return Response(
        example_workbook(kind),
        media_type=_XLSX,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
