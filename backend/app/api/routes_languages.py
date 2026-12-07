"""Languages tab routes: the survey's other languages and their translations."""

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.errors import AppError
from app.repositories.records import ProjectRepository

router = APIRouter()
MAX_SHEET_BYTES = 10 * 1024 * 1024


class LanguagesIn(BaseModel):
    """Languages to run the survey in, and the shared-text setting; None leaves it as it is."""

    languages: list[str] | None = Field(default=None, max_length=40)
    use_resources: bool | None = None


class FromTranslationIn(BaseModel):
    """The project's questionnaire translation to fill a language from."""

    translation_id: str = Field(min_length=1)


@router.get("/projects/{project_id}/decipher/languages")
def languages_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """The survey's languages, how much of each is translated, and the languages on offer."""
    from app.services.survey_languages import language_state

    ProjectRepository(db).get(project_id)
    return language_state(db, project_id)


@router.put("/projects/{project_id}/decipher/languages")
def set_languages_route(
    project_id: str, body: LanguagesIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Set the other languages or the shared-text setting, then rebuild the XML."""
    from app.services.survey_languages import set_languages

    ProjectRepository(db).get(project_id)
    return set_languages(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        body.languages,
        body.use_resources,
    )


@router.get("/projects/{project_id}/decipher/languages/{language}/sheet")
def export_sheet_route(
    project_id: str, language: str, only_needed: bool = False, db: Session = Depends(get_db)
) -> Response:
    """Download a translator sheet (Resource, Primary Language, Translation) for a language."""
    from app.services.survey_languages import export_sheet

    ProjectRepository(db).get(project_id)
    name, data = export_sheet(db, project_id, language, only_needed)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/projects/{project_id}/decipher/languages/{language}/sheet")
async def import_sheet_route(
    project_id: str,
    language: str,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Read a returned translator sheet, keep its translations, and rebuild."""
    from app.services.survey_languages import import_sheet

    ProjectRepository(db).get(project_id)
    data = await file.read(MAX_SHEET_BYTES + 1)
    if len(data) > MAX_SHEET_BYTES:
        raise AppError("The sheet is larger than 10 MB.", "bad_request", 400)
    return import_sheet(
        db, request.app.state.storage, request.app.state.settings, project_id, language, data
    )


@router.post("/projects/{project_id}/decipher/languages/{language}/draft")
async def draft_route(
    project_id: str, language: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Machine-translate missing and outdated texts, marked for review."""
    from app.services.survey_languages import draft_translations

    ProjectRepository(db).get(project_id)
    return await draft_translations(
        db, request.app.state.storage, request.app.state.settings, project_id, language
    )


@router.post("/projects/{project_id}/decipher/languages/{language}/live")
async def live_language_route(
    project_id: str, language: str, db: Session = Depends(get_db)
) -> dict:
    """Take a respondent through the uploaded survey in the language, on desktop and phone."""
    from app.services.survey_languages import live_language_check

    ProjectRepository(db).get(project_id)
    return await live_language_check(db, project_id, language)


@router.post("/projects/{project_id}/decipher/languages/{language}/from-translation")
def from_translation_route(
    project_id: str,
    language: str,
    body: FromTranslationIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    """Fill the language's texts from the project's questionnaire translation."""
    from app.services.survey_languages import from_translation

    ProjectRepository(db).get(project_id)
    return from_translation(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        language,
        body.translation_id,
    )
