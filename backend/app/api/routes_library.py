"""Artifact, file, dataset, and questionnaire routes."""

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.engines.decipher import compile_decipher
from app.engines.decipher_preview import step_preview
from app.engines.flow import validate_questionnaire
from app.engines.tabspec_excel import export_tabspec
from app.errors import AppError
from app.repositories.records import (
    ArtifactRepository,
    DatasetRepository,
    FileRepository,
    ProjectRepository,
)
from app.schemas.artifact import RevisionCreate, SemanticPatch
from app.schemas.preview import PreviewRequest
from app.schemas.questionnaire import Questionnaire
from app.schemas.tabspec import TabSpec
from app.services.documents import export_questionnaire_file, save_questionnaire
from app.services.execute import ingest_spss, load_frame, validation_for_report_artifact
from app.services.patch import apply_semantic_patch
from app.services.revisions import prepare_revision
from app.services.storage import Storage
from app.services.stored_files import _write_export
from app.services.tabbook_store import revision_for_list
from app.util import new_id, sha256_bytes

router = APIRouter()


@router.get("/projects/{project_id}/artifacts")
def list_artifacts(project_id: str, db: Session = Depends(get_db)) -> list[dict]:
    """List artifacts with their latest revision.

    Args:
        project_id: Project id.
        db: Session.

    Returns:
        Artifacts.
    """
    repo = ArtifactRepository(db)
    payload = []
    for artifact in repo.list_project(project_id):
        latest = revision_for_list(db, artifact.id)
        payload.append(_artifact(artifact, latest))
    return payload


@router.post("/projects/{project_id}/artifacts", status_code=201)
def create_artifact(project_id: str, body: dict, db: Session = Depends(get_db)) -> dict:
    """Create an artifact revision from canonical JSON.

    Args:
        project_id: Project id.
        body: Type, name, and content.
        db: Session.

    Returns:
        Revision summary.
    """
    revision = ArtifactRepository(db).create(
        project_id=project_id,
        artifact_type=body["type"],
        name=body.get("name") or body["type"],
        content=body["content"],
        content_schema=body.get("content_schema") or f"{body['type']}/1",
        created_by=body.get("created_by") or "user",
        artifact_id=body.get("artifact_id"),
        expected_version=body.get("expected_version"),
        validation_status=body.get("validation_status") or "pending",
    )
    return {
        "artifact_id": revision.artifact_id,
        "version": revision.version,
        "content_hash": revision.content_hash,
    }


@router.post("/artifacts/{artifact_id}/revisions", status_code=201)
def add_revision(artifact_id: str, body: RevisionCreate, db: Session = Depends(get_db)) -> dict:
    """Save a full new revision with an optimistic version check.

    Args:
        artifact_id: Artifact id.
        body: Content and expected version.
        db: Session.

    Returns:
        Revision summary.
    """
    from app.models import Artifact

    artifact = db.get(Artifact, artifact_id)
    if artifact is None:
        raise AppError("Artifact not found", "not_found", 404)
    content, status, validation = prepare_revision(db, artifact, body.content)
    revision = ArtifactRepository(db).create(
        project_id=artifact.project_id,
        artifact_type=artifact.type,
        name=body.name or artifact.name,
        content=content,
        content_schema=ArtifactRepository(db).latest(artifact_id).content_schema,
        created_by=body.created_by,
        artifact_id=artifact_id,
        expected_version=body.expected_version,
        validation_status=status,
    )
    return {
        "artifact_id": artifact_id,
        "version": revision.version,
        "stale": revision.stale,
        "validation_status": revision.validation_status,
        "validation": validation,
        "content": revision.content,
    }


@router.post("/artifacts/{artifact_id}/patch", status_code=201)
def patch_artifact(artifact_id: str, body: SemanticPatch, db: Session = Depends(get_db)) -> dict:
    """Apply a semantic patch as a new revision.

    Args:
        artifact_id: Artifact id.
        body: Patch.
        db: Session.

    Returns:
        Revision summary.
    """
    from app.models import Artifact

    artifact = db.get(Artifact, artifact_id)
    latest = ArtifactRepository(db).latest(artifact_id)
    if artifact is None or latest is None:
        raise AppError("Artifact not found", "not_found", 404)
    content = apply_semantic_patch(latest.content, body)
    revision = ArtifactRepository(db).create(
        project_id=artifact.project_id,
        artifact_type=artifact.type,
        name=artifact.name,
        content=content,
        content_schema=latest.content_schema,
        created_by=body.created_by,
        artifact_id=artifact_id,
        expected_version=body.expected_version,
    )
    return {"artifact_id": artifact_id, "version": revision.version, "content": revision.content}


@router.get("/artifacts/{artifact_id}/revisions")
def list_revisions(artifact_id: str, db: Session = Depends(get_db)) -> list[dict]:
    """Return version history.

    Args:
        artifact_id: Artifact id.
        db: Session.

    Returns:
        Revisions without duplicating large content in the list... content is included so the panel can restore.
    """
    return [
        {
            "version": row.version,
            "parent_version": row.parent_version,
            "content_hash": row.content_hash,
            "stale": row.stale,
            "validation_status": row.validation_status,
            "created_by": row.created_by,
            "content": row.content,
        }
        for row in ArtifactRepository(db).history(artifact_id)
    ]


@router.post("/projects/{project_id}/files", status_code=201)
async def upload_file(
    project_id: str,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    """Store an upload and ingest SPSS files.

    Args:
        project_id: Project id.
        request: Current request.
        file: Upload.
        db: Session.

    Returns:
        File metadata and dataset id when ingested.
    """
    ProjectRepository(db).get(project_id)
    data = await file.read()
    settings = request.app.state.settings
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(
            "This file is larger than the configured limit. Raise MAX_UPLOAD_MB or upload a smaller extract.",
            "file_too_large",
        )
    storage: Storage = request.app.state.storage
    safe = Storage.safe_filename(file.filename or "upload.bin")
    suffix = safe.lower().rsplit(".", 1)[-1]
    allowed = {"sav", "zsav", "xlsx", "csv", "docx", "pdf", "txt", "md", "json", "xml"}
    if suffix not in allowed:
        raise AppError(f"Unsupported file type '.{suffix}'.", "unsupported_file")
    relative = f"uploads/{new_id()}-{safe}"
    storage.write_bytes(project_id, relative, data)
    row = FileRepository(db).add(
        project_id=project_id,
        filename=safe,
        media_type=file.content_type or "application/octet-stream",
        sha256=sha256_bytes(data),
        storage_relpath=relative,
        size_bytes=len(data),
    )
    dataset_id = None
    workbook = None
    live_quality = None
    if suffix in {"sav", "zsav"}:
        dataset = ingest_spss(db, storage, settings, project_id, row.id)
        dataset_id = dataset.id
        from app.services.quality_merge import merge_into_dataset

        # Reason: a tracked Decipher export carries QOS_SESSION; add the Live quality flags
        # as LQ_ variables so they can be tabbed and filtered. Never blocks the upload.
        live_quality = await merge_into_dataset(
            db, storage, settings, project_id, dataset, new_version=False
        )
        if live_quality["status"] == "no_tracking":
            live_quality = None
        db.commit()
        from app.services.report_triggers import schedule_data_stage

        # Reason: new survey data updates the report plan (cleaning, then bases) when one exists.
        await schedule_data_stage(
            settings, request.app.state.session_factory, storage, db, project_id
        )
    elif suffix == "xlsx":
        from app.services.workbook_ingest import ingest_workbook

        workbook = ingest_workbook(db, storage, project_id, data)
    return {
        "file_id": row.id,
        "filename": row.filename,
        "sha256": row.sha256,
        "dataset_id": dataset_id,
        "workbook": workbook,
        "live_quality": live_quality,
    }


@router.get("/files/{file_id}/download")
def download_file(file_id: str, request: Request, db: Session = Depends(get_db)) -> FileResponse:
    """Download a real stored file.

    Args:
        file_id: File id.
        request: Current request.
        db: Session.

    Returns:
        File response.
    """
    row = FileRepository(db).get(file_id)
    path = request.app.state.storage.resolve(row.project_id, row.storage_relpath)
    from app.learning.capture import record_download

    record_download(db, row)
    db.commit()
    return FileResponse(path, filename=row.filename, media_type=row.media_type)


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: str, db: Session = Depends(get_db)) -> dict:
    """Return dataset metadata.

    Args:
        dataset_id: Dataset id.
        db: Session.

    Returns:
        Metadata.
    """
    row = DatasetRepository(db).get(dataset_id)
    return {
        "id": row.id,
        "row_count": row.row_count,
        "variables": row.variables,
        "weight_candidates": row.weight_candidates,
        "source_sha256": row.source_sha256,
        "format": row.format,
    }


@router.get("/datasets/{dataset_id}/preview")
def preview_dataset(
    dataset_id: str, request: Request, limit: int = 20, db: Session = Depends(get_db)
) -> dict:
    """Return a short data preview.

    Args:
        dataset_id: Dataset id.
        request: Current request.
        limit: Row limit, capped at 50.
        db: Session.

    Returns:
        Column names and rows.
    """
    row = DatasetRepository(db).get(dataset_id)
    frame = load_frame(request.app.state.storage, row).head(min(limit, 50))
    return {
        "columns": list(frame.columns),
        "rows": frame.where(frame.notna(), None).to_dict(orient="records"),
    }


@router.post("/projects/{project_id}/questionnaires")
def post_questionnaire(project_id: str, body: Questionnaire, db: Session = Depends(get_db)) -> dict:
    """Validate and store a questionnaire.

    Args:
        project_id: Project id.
        body: Questionnaire.
        db: Session.

    Returns:
        Save result.
    """
    if "quotas" not in body.model_fields_set:
        # Reason: an editor that does not know the quota plan must not erase it.
        current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
        if current is not None:
            body = body.model_copy(
                update={"quotas": Questionnaire.model_validate(current.content).quotas}
            )
    return save_questionnaire(db, project_id, body, created_by="user")


@router.post("/projects/{project_id}/questionnaires/export/{kind}")
def export_questionnaire(
    project_id: str, kind: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Export the latest questionnaire.

    Args:
        project_id: Project id.
        kind: docx, pdf, md, or json.
        request: Current request.
        db: Session.

    Returns:
        File id.
    """
    file_id = export_questionnaire_file(db, request.app.state.storage, project_id, kind)
    return {"file_id": file_id}


@router.post("/projects/{project_id}/tabspecs/export")
def export_tabspec_route(
    project_id: str, body: dict, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Store the posted tab spec as the analyst workbook.

    Args:
        project_id: Project id.
        body: Tab spec content, including unsaved editor edits.
        request: Current request.
        db: Session.

    Returns:
        File id of the workbook.
    """
    ProjectRepository(db).get(project_id)
    try:
        spec = TabSpec.model_validate(body)
    except ValidationError as exc:
        raise AppError("The tab spec is not valid.", "bad_tabspec") from exc
    payload = export_tabspec(spec)
    file_id = _write_export(
        db,
        request.app.state.storage,
        project_id,
        "crosstab-plan.xlsx",
        payload,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    return {"file_id": file_id}


@router.post("/projects/{project_id}/questionnaires/decipher")
def program_decipher_route(
    project_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Program the latest questionnaire as Decipher XML.

    Args:
        project_id: Project id.
        request: Current request.
        db: Session.

    Returns:
        Artifact id, file id, and summary.
    """
    from app.services.decipher_program import program_decipher_survey

    return program_decipher_survey(
        db, request.app.state.storage, project_id, request.app.state.settings
    )


@router.get("/projects/{project_id}/decipher/live-check")
def live_check_route(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    """Whether the Decipher survey is live, and what an upload would do to its data."""
    from app.services.live_edit import live_check

    ProjectRepository(db).get(project_id)
    return live_check(db, project_id, request.app.state.settings)


@router.post("/projects/{project_id}/decipher/upload")
def upload_decipher_route(
    project_id: str,
    request: Request,
    live_edit: Literal["check", "repair", "override"] = "check",
    db: Session = Depends(get_db),
) -> dict:
    """Upload the survey XML saved by the last programming run, after the person confirmed it.

    Args:
        project_id: Project id.
        request: Current request.
        live_edit: For a live survey: check, repair damaging changes, or override them.
        db: Session.

    Returns:
        Summary, status, artifact id, file id, and survey path.
    """
    from app.services.decipher_program import upload_prepared_survey

    outcome = upload_prepared_survey(
        db,
        request.app.state.storage,
        project_id,
        request.app.state.settings,
        live_edit=live_edit,
    )
    db.commit()
    return outcome


@router.post("/projects/{project_id}/decipher/ai-fix")
async def ai_fix_decipher_route(
    project_id: str,
    request: Request,
    note: str = Form(""),
    send_files: bool = Form(False),
    files: list[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
) -> dict:
    """Fix the rejected survey XML with AI, using the programmer's note and files, then upload again.

    Args:
        project_id: Project id.
        request: Current request.
        note: What the programmer knows about the error or wants changed.
        send_files: Also put the attached files in the Decipher survey folder.
        files: Reference or missing files.
        db: Session.

    Returns:
        Summary, status, artifact id, file id, survey path, and launch status.

    Raises:
        AppError: No AI model is set up, or the files are too large.
    """
    from starlette.concurrency import run_in_threadpool

    from app.services.decipher_ai_fix import read_attachments
    from app.services.decipher_program import upload_prepared_survey

    ProjectRepository(db).get(project_id)
    settings = request.app.state.settings
    if not settings.llm_configured:
        raise AppError(
            "No AI model is set up, so the XML cannot be fixed with AI.", "llm_not_configured", 400
        )
    limit = settings.max_upload_mb * 1024 * 1024
    raw: list[tuple[str, bytes]] = []
    total = 0
    for upload in files:
        data = await upload.read()
        total += len(data)
        if total > limit:
            raise AppError(
                f"The attached files are larger than {settings.max_upload_mb} MB.",
                "file_too_large",
                413,
            )
        raw.append((upload.filename or "attachment", data))
    references, extra = read_attachments(raw, send_files)
    outcome = await run_in_threadpool(
        upload_prepared_survey,
        db,
        request.app.state.storage,
        project_id,
        settings,
        note,
        references,
        extra,
    )
    db.commit()
    return outcome


@router.post("/projects/{project_id}/questionnaires/decipher/preview-source")
def preview_decipher_source(
    project_id: str, body: Questionnaire, db: Session = Depends(get_db)
) -> dict:
    """Compile a draft to survey XML without saving it.

    Args:
        project_id: Project id.
        body: Questionnaire draft.
        db: Session.

    Returns:
        Compiled XML, status, and any programming issues.
    """
    ProjectRepository(db).get(project_id)
    program = compile_decipher(body)
    return {
        "xml": program.xml,
        "title": program.title,
        "warnings": program.warnings,
        "validation_status": program.validation_status,
        "issues": program.issues,
        "media_files": [item.model_dump() for item in program.media_files],
    }


@router.post("/projects/{project_id}/questionnaires/decipher/preview")
def preview_decipher(project_id: str, body: PreviewRequest, db: Session = Depends(get_db)) -> dict:
    """Return the next respondent screen for a survey XML file.

    Args:
        project_id: Project id.
        body: XML, answers so far, and the question just answered.
        db: Session.

    Returns:
        The next screen. This route does not write a revision.
    """
    ProjectRepository(db).get(project_id)
    return step_preview(body.xml, body.answers, body.current_label).model_dump(mode="json")


@router.post("/artifacts/{artifact_id}/validate")
def validate_artifact(artifact_id: str, db: Session = Depends(get_db)) -> dict:
    """Re-run the deterministic validator for an analysis artifact.

    Args:
        artifact_id: Artifact id.
        db: Session.

    Returns:
        Validation report.
    """
    latest = ArtifactRepository(db).latest(artifact_id)
    if latest is None:
        raise AppError("Artifact not found", "not_found", 404)
    if "report" not in latest.content or "result" not in latest.content:
        raise AppError("This artifact has no bound analysis report to validate.", "bad_request")
    report = validation_for_report_artifact(latest.content)
    latest.validation_status = report.status
    return report.model_dump(mode="json")


def _artifact(artifact: object, latest: object) -> dict:
    """Serialize an artifact and its latest revision.

    Args:
        artifact: Artifact identity.
        latest: Latest revision or None.

    Returns:
        Dictionary.
    """
    return {
        "id": artifact.id,
        "type": artifact.type,
        "name": artifact.name,
        "latest": (
            None
            if latest is None
            else {
                "version": latest.version,
                "content": latest.content,
                "stale": latest.stale,
                "validation_status": latest.validation_status,
                "content_hash": latest.content_hash,
                "content_schema": latest.content_schema,
                "validation": _questionnaire_flow(artifact, latest),
            }
        ),
    }


def _questionnaire_flow(artifact: object, latest: object) -> dict | None:
    """Return the live flow report for a questionnaire revision.

    Args:
        artifact: Artifact identity.
        latest: Latest revision.

    Returns:
        Flow report, or None when the artifact is not a questionnaire.
    """
    if getattr(artifact, "type", None) != "questionnaire" or latest is None:
        return None
    try:
        document = Questionnaire.model_validate(latest.content)
    except ValidationError:
        return None
    return validate_questionnaire(document).model_dump(mode="json")
