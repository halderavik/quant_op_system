"""Reporting tab routes: virtual questions, reporting labels, autosuggest lists, lookups and typing tools."""

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.errors import AppError
from app.repositories.records import ProjectRepository

router = APIRouter()
_MAX_LOOKUP_BYTES = 20 * 1024 * 1024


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


class AutosuggestIn(BaseModel):
    """Make one list an autosuggest box, or a full list again."""

    question: str
    on: bool


@router.get("/projects/{project_id}/decipher/modules")
def modules_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Lists that could be autosuggest boxes, typed questions, and lookup tables."""
    from app.services.survey_modules import modules_state

    ProjectRepository(db).get(project_id)
    return modules_state(db, project_id)


@router.put("/projects/{project_id}/decipher/modules/autosuggest")
def autosuggest_route(
    project_id: str, body: AutosuggestIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Turn autosuggest on or off for one list, then rebuild the XML."""
    from app.services.survey_modules import set_autosuggest

    ProjectRepository(db).get(project_id)
    return set_autosuggest(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        body.question,
        body.on,
    )


@router.post("/projects/{project_id}/decipher/lookups")
async def add_lookup_route(
    project_id: str,
    request: Request,
    name: str = Form(...),
    question: str = Form(...),
    label: str = Form(""),
    digits: int | None = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Add a lookup table (a CSV of key and value) read after a typed question."""
    from app.services.survey_modules import add_lookup

    ProjectRepository(db).get(project_id)
    content = await file.read(_MAX_LOOKUP_BYTES + 1)
    if len(content) > _MAX_LOOKUP_BYTES:
        raise AppError("The lookup table is larger than 20 MB.", "bad_request", 400)
    return add_lookup(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        name=name.strip(),
        label=label[:120],
        question=question.strip(),
        digits=digits,
        content=content,
    )


@router.delete("/projects/{project_id}/decipher/lookups/{name}")
def remove_lookup_route(
    project_id: str, name: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Remove a lookup table, then rebuild the XML."""
    from app.services.survey_modules import remove_lookup

    ProjectRepository(db).get(project_id)
    return remove_lookup(
        db, request.app.state.storage, request.app.state.settings, project_id, name
    )


class TypingFromSegmentsIn(BaseModel):
    """A segmentation's typing tool to program into the survey."""

    artifact_id: str
    name: str = Field(default="hSEG", max_length=31)
    label: str = Field(default="", max_length=120)
    k: int | None = None
    # Data column -> "Q5" or "Q5:1" (question, then row) for columns no question matches.
    mapping: dict[str, str] = Field(default_factory=dict)


@router.post("/projects/{project_id}/decipher/typing-tools/from-segmentation")
def typing_from_segmentation_route(
    project_id: str, body: TypingFromSegmentsIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Program the chosen segmentation solution's typing tool, then rebuild the XML."""
    from app.services.survey_modules import add_typing_from_segmentation

    ProjectRepository(db).get(project_id)
    return add_typing_from_segmentation(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        artifact_id=body.artifact_id,
        name=body.name.strip(),
        label=body.label.strip(),
        k=body.k,
        mapping=body.mapping,
    )


@router.post("/projects/{project_id}/decipher/typing-tools/from-weights")
async def typing_from_weights_route(
    project_id: str,
    request: Request,
    name: str = Form("hSEG"),
    label: str = Form(""),
    mapping: str = Form("{}"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Program a client's typing tool from a sheet of weights (Excel or CSV)."""
    import json

    from app.services.survey_modules import add_typing_from_weights

    ProjectRepository(db).get(project_id)
    content = await file.read(_MAX_LOOKUP_BYTES + 1)
    if len(content) > _MAX_LOOKUP_BYTES:
        raise AppError("The weights sheet is larger than 20 MB.", "bad_request", 400)
    try:
        given = json.loads(mapping or "{}")
    except ValueError as exc:
        raise AppError("The question mapping is not valid JSON.", "bad_request", 400) from exc
    if not isinstance(given, dict):
        raise AppError("The question mapping must map names to questions.", "bad_request", 400)
    return add_typing_from_weights(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        name=name.strip(),
        label=label.strip()[:120],
        filename=file.filename or "weights.xlsx",
        content=content,
        mapping={str(k): str(v) for k, v in given.items()},
    )


@router.delete("/projects/{project_id}/decipher/typing-tools/{name}")
def remove_typing_route(
    project_id: str, name: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Remove a typing tool, then rebuild the XML."""
    from app.services.survey_modules import remove_typing

    ProjectRepository(db).get(project_id)
    return remove_typing(
        db, request.app.state.storage, request.app.state.settings, project_id, name
    )
