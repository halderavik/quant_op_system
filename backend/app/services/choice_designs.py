"""MaxDiff and conjoint designs of a project: list, generate, upload, and use when programming.

Each exercise's design is its own ``choice_design`` artifact (one per question), with
an Excel copy to download. Generating or uploading a design rebuilds the survey XML
when the survey has been programmed already; nothing is uploaded to Decipher.
"""

from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.choice_design import (
    design_workbook,
    generate_conjoint,
    generate_maxdiff,
    read_design,
    recommended_tasks,
)
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.choice import ChoiceDesign, ChoiceSetup
from app.schemas.questionnaire import Question, Questionnaire
from app.services.storage import Storage
from app.services.stored_files import _write_export

ARTIFACT = "choice_design"
_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_CONJOINT_VERSIONS = 100
_MAXDIFF_VERSIONS = 10


class DesignRequest(BaseModel):
    """Settings for a generated design; anything left out comes from the question."""

    per_task: int | None = Field(default=None, ge=2, le=10)
    tasks: int | None = Field(default=None, ge=1, le=40)
    versions: int | None = Field(default=None, ge=1, le=1000)
    seed: int | None = None


def designs_for(db: Session, project_id: str) -> dict[str, ChoiceDesign]:
    """The latest design of every exercise, by question id.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        Designs keyed by question id.
    """
    found: dict[str, ChoiceDesign] = {}
    repo = ArtifactRepository(db)
    for artifact in repo.list_project(project_id):
        if artifact.type != ARTIFACT:
            continue
        revision = repo.latest(artifact.id)
        if revision is not None and isinstance(revision.content, dict):
            design = ChoiceDesign.model_validate(revision.content)
            found[design.question_id] = design
    return found


def list_exercises(db: Session, project_id: str) -> dict[str, Any]:
    """Every MaxDiff and conjoint question with its setup and its design, if any.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        Exercises in questionnaire order.
    """
    document = _questionnaire(db, project_id, required=False)
    if document is None:
        return {"exercises": []}
    designs = designs_for(db, project_id)
    files = _design_files(db, project_id)
    exercises = []
    for question in document.questions:
        if question.type not in {"maxdiff", "conjoint"}:
            continue
        setup = _setup(question)
        design = designs.get(question.id)
        exercises.append(
            {
                "question_id": question.id,
                "kind": question.type,
                "text": question.text[:300],
                "items": [option.label for option in question.options],
                "attributes": [attribute.model_dump() for attribute in setup.attributes],
                "setup": {
                    **setup.model_dump(include={"none_option"}),
                    **_defaults(question, setup),
                },
                "design": None
                if design is None or design.kind != question.type
                else {
                    "source": design.source,
                    "filename": design.filename,
                    "versions": design.versions,
                    "tasks": design.tasks,
                    "per_task": design.per_task,
                    "attributes": [attribute.name for attribute in design.attributes],
                    "stats": design.stats.model_dump(),
                    "file_id": files.get(question.id),
                },
            }
        )
    return {"exercises": exercises}


def generate(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    question_id: str,
    request: DesignRequest,
) -> dict[str, Any]:
    """Generate a design for one exercise, store it, and rebuild the XML.

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        question_id: MaxDiff or conjoint question.
        request: Items or concepts per task, tasks, versions, and an optional seed.

    Returns:
        The exercises and a summary.

    Raises:
        AppError: The question is not an exercise, or the settings do not make a design.
    """
    question = _exercise(db, project_id, question_id)
    setup = _setup(question)
    sizes = {**_defaults(question, setup), **request.model_dump(exclude_none=True)}
    if question.type == "maxdiff":
        design = generate_maxdiff(
            question.id,
            [option.code for option in question.options],
            [option.label for option in question.options],
            sizes["per_task"],
            sizes["tasks"],
            sizes["versions"],
            seed=request.seed,
        )
    else:
        if not setup.attributes:
            raise AppError(
                f"{question.id} has no attributes and levels yet. Add them to the question, "
                "or upload a design file with an Attributes sheet.",
                "clarification_needed",
            )
        design = generate_conjoint(
            question.id,
            setup.attributes,
            sizes["per_task"],
            sizes["tasks"],
            sizes["versions"],
            none_option=setup.none_option,
            seed=request.seed,
        )
    return _store(db, storage, settings, project_id, design, "Generated")


def upload(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    question_id: str,
    filename: str,
    data: bytes,
) -> dict[str, Any]:
    """Read an uploaded design file for one exercise, store it, and rebuild the XML.

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        question_id: MaxDiff or conjoint question.
        filename: Uploaded file name.
        data: .xlsx bytes.

    Returns:
        The exercises and a summary.

    Raises:
        AppError: The file is not in the design layout or does not fit the question.
    """
    question = _exercise(db, project_id, question_id)
    setup = _setup(question)
    design = read_design(
        data,
        filename,
        question.id,
        question.type,
        item_codes=[option.code for option in question.options],
        item_labels=[option.label for option in question.options],
        attributes=setup.attributes,
        none_option=setup.none_option,
    )
    return _store(db, storage, settings, project_id, design, f"Read {filename}:")


def _store(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    design: ChoiceDesign,
    verb: str,
) -> dict[str, Any]:
    """Save the design and its Excel copy, then rebuild the XML if there is one."""
    file_id = _write_export(
        db, storage, project_id, f"design-{design.question_id}.xlsx", design_workbook(design), _XLSX
    )
    repo = ArtifactRepository(db)
    existing = next(
        (
            artifact
            for artifact in repo.list_project(project_id)
            if artifact.type == ARTIFACT
            and (repo.latest(artifact.id).content or {}).get("question_id") == design.question_id
        ),
        None,
    )
    current = repo.latest(existing.id) if existing else None
    repo.create(
        project_id=project_id,
        artifact_type=ARTIFACT,
        name=f"Design {design.question_id}",
        content={**design.model_dump(mode="json"), "file_id": file_id},
        content_schema="choice_design/1",
        created_by="choice_design",
        validation_status="passed_with_warnings" if design.stats.warnings else "passed",
        artifact_id=existing.id if existing else None,
        expected_version=current.version if current else None,
    )
    noun = "item" if design.kind == "maxdiff" else "concept"
    summary = (
        f"{verb} a {design.versions}-version design for {design.question_id}: {design.tasks} "
        f"tasks of {design.per_task} {noun}s each."
    )
    if design.stats.warnings:
        summary += " " + " ".join(design.stats.warnings)
    note, artifact_id = _rebuild(db, storage, settings, project_id)
    return {**list_exercises(db, project_id), "summary": summary + note, "artifact_id": artifact_id}


def _rebuild(
    db: Session, storage: Storage, settings: Settings, project_id: str
) -> tuple[str, str | None]:
    """Rebuild the XML with the new design when the survey has been programmed already.

    Returns:
        A sentence for the summary, and the rebuilt survey artifact id.
    """
    from app.services.decipher_program import program_decipher_survey

    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    if survey is None or (survey.content or {}).get("source") == "uploaded_xml":
        return " Program the survey to put it in the XML.", None
    try:
        result = program_decipher_survey(
            db, storage, project_id, settings, confirmed=False, replace_edits=False
        )
    except AppError as exc:
        return f" The XML was not rebuilt: {exc.message}", None
    return (
        " The XML is rebuilt with it; upload it to Decipher from the survey panel.",
        result["artifact_id"],
    )


def _defaults(question: Question, setup: ChoiceSetup) -> dict[str, int]:
    """Items or concepts per task, tasks, and versions, from the question or the usual sizes."""
    if question.type == "maxdiff":
        items = len(question.options)
        # Reason: the usual sizes: 3 items a task for short lists, 4 up to 15 items, then 5.
        usual = 3 if items <= 7 else 4 if items <= 15 else 5
        per_task = setup.per_task or max(2, min(usual, items - 1))
        return {
            "per_task": per_task,
            "tasks": setup.tasks or recommended_tasks(items, per_task),
            "versions": setup.versions or _MAXDIFF_VERSIONS,
        }
    return {
        "per_task": setup.per_task or 3,
        "tasks": setup.tasks or 12,
        "versions": setup.versions or _CONJOINT_VERSIONS,
    }


def _setup(question: Question) -> ChoiceSetup:
    return (question.programming.choice if question.programming else None) or ChoiceSetup()


def _exercise(db: Session, project_id: str, question_id: str) -> Question:
    document = _questionnaire(db, project_id, required=True)
    question = next((q for q in document.questions if q.id == question_id), None)
    if question is None or question.type not in {"maxdiff", "conjoint"}:
        raise AppError(f"{question_id} is not a MaxDiff or conjoint question.", "not_found", 404)
    return question


def _questionnaire(db: Session, project_id: str, *, required: bool) -> Questionnaire | None:
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        if required:
            raise AppError("There is no questionnaire in this project yet.", "not_found", 404)
        return None
    return Questionnaire.model_validate(current.content)


def _design_files(db: Session, project_id: str) -> dict[str, str]:
    """The Excel copy of each design, by question id."""
    repo = ArtifactRepository(db)
    files: dict[str, str] = {}
    for artifact in repo.list_project(project_id):
        if artifact.type != ARTIFACT:
            continue
        content = (repo.latest(artifact.id).content or {}) if repo.latest(artifact.id) else {}
        if content.get("question_id") and content.get("file_id"):
            files[str(content["question_id"])] = str(content["file_id"])
    return files
