"""Add images, videos and audio to questions, for the Decipher survey."""

import re
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.decipher_expr import grid_row_labels, punch_maps
from app.engines.decipher_media import SAFE_NAME, link_kind, media_kind
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.questionnaire import Question, QuestionMedia, Questionnaire
from app.services.storage import Storage
from app.services.stored_files import _write_export
from app.util import new_id

_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "m4a": "audio/mp4",
}
_GRIDS = {"grid", "matrix"}
_VIDEO = {"mp4", "webm", "mov", "avi", "mkv", "m4v", "wmv"}


def media_view(db: Session, project_id: str) -> dict[str, Any]:
    """Questions with the places media can go, and the media already added.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        ``questions`` (id, text, type, answers, columns, media) and ``total``.
    """
    document = _latest(db, project_id)
    by_id = {question.id: question for question in document.questions}
    rows, cols = punch_maps(document)
    media: dict[str, list[dict]] = {}
    for item in document.media:
        media.setdefault(item.question_id, []).append(item.model_dump(mode="json"))
    questions = []
    for question in document.questions:
        answers, columns = _places(question, by_id, rows, cols)
        questions.append(
            {
                "id": question.id,
                "text": question.text,
                "type": question.type,
                "answers": answers,
                "columns": columns,
                "media": media.get(question.id, []),
            }
        )
    return {"questions": questions, "total": len(document.media)}


def _places(
    question: Question,
    by_id: dict[str, Question],
    rows: dict[str, dict[str, str]],
    cols: dict[str, dict[str, str]],
) -> tuple[list[dict], list[dict]]:
    """The answers (or grid rows) and grid columns a file can sit beside, by code."""
    if question.type in _GRIDS:
        codes = list(grid_row_labels(question, by_id))
        answers = [
            {"code": code, "label": item}
            for code, item in zip(codes, question.matrix_items, strict=False)
        ]
        columns = [
            {"code": str(option.code), "label": option.label}
            for option in question.options
            if str(option.code) in cols.get(question.id, {})
        ]
        return answers, columns
    answers = [
        {"code": str(option.code), "label": option.label}
        for option in question.options
        if str(option.code) in rows.get(question.id, {})
    ]
    return answers, []


def add_media(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    *,
    question_id: str,
    filename: str,
    data: bytes,
    place: str = "question",
    code: str | None = None,
    position: str = "after",
    alt: str = "",
    width: int | None = None,
) -> dict[str, Any]:
    """Store a file, attach it to one place of a question, and rebuild the XML.

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        question_id: Question the file belongs to.
        filename: Uploaded file name.
        data: File bytes.
        place: ``question``, ``instruction``, ``answer`` or ``column``.
        code: Answer or column code, for ``answer`` and ``column``.
        position: ``after`` or ``before`` the text.
        alt: Text read out for an image, or a label for a player.
        width: Largest width in pixels.

    Returns:
        The media view, and a summary.

    Raises:
        AppError: The file type, size, question, place or code is not usable.
    """
    document = _latest(db, project_id)
    kind = media_kind(filename)
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if kind is None and extension in _VIDEO:
        raise AppError(
            f"Decipher does not accept video files in a survey, so {filename} cannot be "
            "uploaded. Host the video (an MP4 link, YouTube or Vimeo) and add it as a link.",
            "unsupported_file",
        )
    if kind is None:
        raise AppError(
            f"Decipher's survey folder does not take {filename}. Use a PNG, JPG, GIF or SVG "
            "image or an MP3, or add the file as a link.",
            "unsupported_file",
        )
    if not data:
        raise AppError(f"{filename} is empty.", "unsupported_file")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(
            f"{filename} is larger than {settings.max_upload_mb} MB.", "file_too_large", 413
        )
    code = _check_place(document, question_id, place, code)
    name = _unique_name(_safe_name(filename), document.media)
    file_id = _write_export(
        db,
        storage,
        project_id,
        name,
        data,
        _TYPES.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream"),
    )
    item = QuestionMedia(
        id=f"m{new_id()[:8]}",
        question_id=question_id,
        file_id=file_id,
        filename=name,
        kind=kind,
        place=place,
        code=str(code) if code is not None else None,
        position="before" if position == "before" else "after",
        alt=alt.strip()[:300],
        width=width,
    )
    where = _where(item)
    return _save(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"media": [*document.media, item]}),
        f"Added {name} to {question_id} ({where}).",
    )


def add_link(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    *,
    question_id: str,
    url: str,
    place: str = "question",
    code: str | None = None,
    position: str = "after",
    alt: str = "",
    width: int | None = None,
) -> dict[str, Any]:
    """Show hosted media (an MP4, YouTube or Vimeo video, an image or audio) in a question.

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        question_id: Question it belongs to.
        url: An https address.
        place: ``question``, ``instruction``, ``answer`` or ``column``.
        code: Answer or column code, for ``answer`` and ``column``.
        position: ``after`` or ``before`` the text.
        alt: Text for screen readers.
        width: Largest width in pixels.

    Returns:
        The media view, and a summary.

    Raises:
        AppError: The link is not https, or not a video, image or audio the survey can show.
    """
    document = _latest(db, project_id)
    link = url.strip()
    if (
        not link.lower().startswith("https://")
        or len(link) > 1000
        or any(char in link for char in ' "<>')
    ):
        raise AppError("Use an https link, such as https://youtu.be/... .", "invalid_link")
    kind = link_kind(link)
    if kind is None:
        raise AppError(
            "That link is not a video, image or audio the survey can show. Use YouTube, Vimeo, "
            "or a link that ends in .mp4, .webm, .mp3, .png, .jpg, .gif or .svg.",
            "invalid_link",
        )
    code = _check_place(document, question_id, place, code)
    item = QuestionMedia(
        id=f"m{new_id()[:8]}",
        question_id=question_id,
        url=link,
        kind=kind,
        place=place,
        code=code,
        position="before" if position == "before" else "after",
        alt=alt.strip()[:300],
        width=width,
    )
    return _save(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"media": [*document.media, item]}),
        f"Added the {kind} link to {question_id} ({_where(item)}).",
    )


def _check_place(
    document: Questionnaire, question_id: str, place: str, code: str | None
) -> str | None:
    """The code to keep for this place; refuses an unknown question, place or code.

    Raises:
        AppError: The question, place or code does not exist.
    """
    question = next((item for item in document.questions if item.id == question_id), None)
    if question is None:
        raise AppError(f"There is no question {question_id}.", "not_found", 404)
    if place not in {"question", "instruction", "answer", "column"}:
        raise AppError("Choose where the media go.", "invalid_place")
    if place not in {"answer", "column"}:
        return None
    by_id = {item.id: item for item in document.questions}
    answers, columns = _places(question, by_id, *punch_maps(document))
    choices = answers if place == "answer" else columns
    if str(code) not in {item["code"] for item in choices}:
        noun = "answer" if place == "answer" else "column"
        raise AppError(f"{question_id} has no {noun} with code {code}.", "invalid_place")
    return str(code)


def remove_media(
    db: Session, storage: Storage, settings: Settings, project_id: str, media_id: str
) -> dict[str, Any]:
    """Take a file off its question and rebuild the XML. The stored file stays in the project.

    Raises:
        AppError: There is no such media item.
    """
    document = _latest(db, project_id)
    item = next((entry for entry in document.media if entry.id == media_id), None)
    if item is None:
        raise AppError("That media item is not in the questionnaire.", "not_found", 404)
    kept = [entry for entry in document.media if entry.id != media_id]
    return _save(
        db,
        storage,
        settings,
        project_id,
        document.model_copy(update={"media": kept}),
        f"Removed {item.name} from {item.question_id}.",
    )


def _save(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    document: Questionnaire,
    summary: str,
) -> dict[str, Any]:
    """Save the questionnaire, rebuild the XML when the survey is programmed, and report."""
    from app.services.choice_designs import _rebuild
    from app.services.documents import save_questionnaire

    save_questionnaire(db, project_id, document, created_by="user", summary=summary)
    note, artifact_id = _rebuild(db, storage, settings, project_id)
    if note.startswith(" Program the survey"):
        note = " Program the survey to put it in the XML."
    elif artifact_id:
        note = " The XML is rebuilt; upload it to Decipher from the survey panel to show it."
    return {**media_view(db, project_id), "summary": summary + note, "artifact_id": artifact_id}


def _where(item: QuestionMedia) -> str:
    """Where the file shows, in words."""
    side = "before" if item.position == "before" else "after"
    if item.place == "question":
        return f"{side} the question text"
    if item.place == "instruction":
        return f"{side} the instruction"
    noun = "answer" if item.place == "answer" else "column"
    return f"{side} {noun} {item.code}"


def _safe_name(filename: str) -> str:
    """A file name Decipher's static folder and ``[rel ...]`` accept."""
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    stem, _, extension = base.rpartition(".")
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._-") or "media"
    name = f"{stem[:80]}.{extension.lower()}"
    return name if SAFE_NAME.fullmatch(name) else f"media.{extension.lower()}"


def _unique_name(name: str, media: list[QuestionMedia]) -> str:
    """Add -2, -3... when another file already has this name."""
    taken = {item.filename.lower() for item in media}
    if name.lower() not in taken:
        return name
    stem, _, extension = name.rpartition(".")
    number = 2
    while f"{stem}-{number}.{extension}".lower() in taken:
        number += 1
    return f"{stem}-{number}.{extension}"


def _latest(db: Session, project_id: str) -> Questionnaire:
    """The latest questionnaire.

    Raises:
        AppError: The project has no questionnaire yet.
    """
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError(
            "There is no questionnaire in this project yet.", "clarification_needed", 400
        )
    return Questionnaire.model_validate(current.content)


__all__ = ["add_link", "add_media", "media_view", "remove_media"]
