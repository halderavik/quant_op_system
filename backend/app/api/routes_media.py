"""Images, videos and audio shown in survey questions."""

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.errors import AppError
from app.repositories.records import ProjectRepository

router = APIRouter()


@router.get("/projects/{project_id}/media")
def list_media(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Questions, the places a file can go, and the media already added.

    Args:
        project_id: Project id.
        db: Session.

    Returns:
        The media view.
    """
    from app.services.survey_media import media_view

    ProjectRepository(db).get(project_id)
    return media_view(db, project_id)


@router.post("/projects/{project_id}/media")
async def add_media_route(
    project_id: str,
    request: Request,
    question_id: str = Form(...),
    place: str = Form("question"),
    code: str | None = Form(None),
    position: str = Form("after"),
    alt: str = Form(""),
    width: int | None = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Attach an image, video or audio file to a question, then rebuild the XML.

    Args:
        project_id: Project id.
        request: Current request.
        question_id: Question.
        place: question, instruction, answer or column.
        code: Answer or column code.
        position: after or before the text.
        alt: Text for screen readers.
        width: Largest width in pixels.
        file: The media file.
        db: Session.

    Returns:
        The media view and a summary.

    Raises:
        AppError: The file is too large or not a supported type.
    """
    from app.services.survey_media import add_media

    ProjectRepository(db).get(project_id)
    state = request.app.state
    data = await file.read()
    if len(data) > state.settings.max_upload_mb * 1024 * 1024:
        raise AppError(
            f"The file is larger than {state.settings.max_upload_mb} MB.", "file_too_large", 413
        )
    result = add_media(
        db,
        state.storage,
        state.settings,
        project_id,
        question_id=question_id,
        filename=file.filename or "media",
        data=data,
        place=place,
        code=code or None,
        position=position,
        alt=alt,
        width=width,
    )
    db.commit()
    return result


class MediaLink(BaseModel):
    """Hosted media to show in a question."""

    question_id: str
    url: str
    place: str = "question"
    code: str | None = None
    position: str = "after"
    alt: str = ""
    width: int | None = None


@router.post("/projects/{project_id}/media/link")
def add_link_route(
    project_id: str, body: MediaLink, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Show an MP4, YouTube or Vimeo video, an image or audio from its link; rebuild the XML.

    Args:
        project_id: Project id.
        body: The link and where it goes.
        request: Current request.
        db: Session.

    Returns:
        The media view and a summary.
    """
    from app.services.survey_media import add_link

    ProjectRepository(db).get(project_id)
    state = request.app.state
    result = add_link(db, state.storage, state.settings, project_id, **body.model_dump())
    db.commit()
    return result


@router.delete("/projects/{project_id}/media/{media_id}")
def remove_media_route(
    project_id: str, media_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Take a file off its question and rebuild the XML.

    Args:
        project_id: Project id.
        media_id: Media item id.
        request: Current request.
        db: Session.

    Returns:
        The media view and a summary.
    """
    from app.services.survey_media import remove_media

    ProjectRepository(db).get(project_id)
    state = request.app.state
    result = remove_media(db, state.storage, state.settings, project_id, media_id)
    db.commit()
    return result
