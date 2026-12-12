"""Questionnaire package: quota file, clarification log, media zip and instructions at once."""

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.errors import AppError
from app.repositories.records import ProjectRepository

router = APIRouter()
_MAX_FILES = 20


class Decision(BaseModel):
    """accept, reject or reopen."""

    decision: str


@router.get("/projects/{project_id}/package")
def package_view_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """The quota file, clarifications and missing inputs uploaded for the project."""
    from app.services.project_package import package_view

    ProjectRepository(db).get(project_id)
    return package_view(db, project_id)


@router.post("/projects/{project_id}/package")
async def upload_package_route(
    project_id: str,
    request: Request,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Upload the package's files; each is recognised by what it holds."""
    from app.services.project_package import upload_package

    ProjectRepository(db).get(project_id)
    if len(files) > _MAX_FILES:
        raise AppError(f"Upload at most {_MAX_FILES} files at once.", "bad_request", 400)
    settings = request.app.state.settings
    limit = int(settings.max_upload_mb * 1024 * 1024)
    read = [(item.filename or "file", await item.read(limit + 1)) for item in files]
    return upload_package(db, request.app.state.storage, settings, project_id, read)


@router.post("/projects/{project_id}/package/clarifications/{clarification_id}")
def decide_route(
    project_id: str, clarification_id: str, body: Decision, db: Session = Depends(get_db)
) -> dict:
    """Accept, reject or reopen one clarification."""
    from app.services.project_package import decide_clarification

    ProjectRepository(db).get(project_id)
    return decide_clarification(db, project_id, clarification_id, body.decision)


@router.post("/projects/{project_id}/package/clarifications/{clarification_id}/apply")
async def apply_route(
    project_id: str, clarification_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Build one accepted clarification into the survey."""
    from app.services.project_package import apply_clarification

    ProjectRepository(db).get(project_id)
    return await apply_clarification(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        clarification_id,
    )


@router.post("/projects/{project_id}/decipher/plan-tests")
def plan_tests_route(
    project_id: str, respondents: int = 200, db: Session = Depends(get_db)
) -> dict:
    """Run the checks generated from the plan, and a coverage run, on the survey XML."""
    from app.services.plan_testing import plan_test_report

    ProjectRepository(db).get(project_id)
    return plan_test_report(db, project_id, respondents)


@router.post("/projects/{project_id}/decipher/plan-tests/live")
async def live_plan_tests_route(
    project_id: str, request: Request, limit: int = 12, db: Session = Depends(get_db)
) -> dict:
    """Take the generated checks' respondents through the uploaded test survey."""
    from app.services.plan_testing import live_plan_tests

    ProjectRepository(db).get(project_id)
    return await live_plan_tests(db, project_id, limit, request.app.state.settings)


@router.post("/projects/{project_id}/package/outputs")
def package_outputs_route(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    """Test the survey and write the client summary PDF and the accuracy report."""
    from app.services.plan_testing import build_outputs

    ProjectRepository(db).get(project_id)
    return build_outputs(db, request.app.state.storage, project_id)
