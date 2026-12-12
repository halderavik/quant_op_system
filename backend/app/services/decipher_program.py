"""Program the saved questionnaire as a Decipher survey artifact."""

import hashlib
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.engines.decipher import compile_decipher
from app.engines.decipher_quota import quota_workbook
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.decipher import MediaFile, QuotaSheet
from app.schemas.questionnaire import Questionnaire
from app.services.decipher_ai_fix import Reference, ai_repair
from app.services.decipher_launch import _uploaded_message, launcher_from_settings
from app.services.storage import Storage
from app.services.stored_files import _write_export


def program_decipher_survey(
    db: Session,
    storage: Storage,
    project_id: str,
    settings: Settings | None = None,
    confirmed: bool = False,
    replace_edits: bool = True,
) -> dict:
    """Compile the latest questionnaire and store the XML; upload only when ``confirmed``.

    Without confirmation the XML is saved with ``launch`` set to ``awaiting_confirmation``
    and the summary says whether an upload would create a new survey or replace the test
    survey at the stored path. ``upload_prepared_survey`` then uploads it.

    Args:
        db: Session.
        storage: Storage service.
        project_id: Project id.
        settings: Server settings. The API key is read here and is not returned.
        confirmed: Upload after building.
        replace_edits: Rebuild even when the stored XML was changed after it was
            programmed. Automatic rebuilds (after a media, design or to-do change) pass
            False, so those changes are not wiped.

    Returns:
        Summary, status, artifact id, and file id.

    Raises:
        AppError: There is no questionnaire, the survey XML failed validation, or the
            stored XML was changed after programming and ``replace_edits`` is False
            (``xml_edited``).
    """
    if not replace_edits:
        survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
        if survey is not None and xml_changed_after_programming(survey):
            raise AppError(EDITED_XML, "xml_edited", 409)
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError(
            "There is no questionnaire in this project yet. Generate one, then ask to program it in Decipher.",
            "clarification_needed",
        )
    document = Questionnaire.model_validate(current.content)
    from app.services.choice_designs import designs_for

    program = compile_decipher(document, designs_for(db, project_id))
    if program.validation_status == "failed":
        detail = (
            " ".join(program.issues)
            if program.issues
            else "The Decipher survey could not be programmed."
        )
        raise AppError(detail, "decipher_invalid")
    existing = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    replaced = existing is not None and xml_changed_after_programming(existing)
    stored_path = _stored_path(existing.content if existing else None)
    if existing is not None and (existing.content or {}).get("source") == "uploaded_xml":
        # Reason: that path holds a survey someone else programmed; never overwrite it
        # with this questionnaire.
        stored_path = None
    active = settings or get_settings()
    tracking_id = _tracking_id(db, project_id)
    if tracking_id:
        from app.engines.decipher_tracking import add_tracking, survey_token
        from app.services.quality_rules import get_rules, survey_rules

        program = program.model_copy(
            update={
                "xml": add_tracking(
                    program.xml,
                    tracking_id,
                    active.bot_detection_api_base,
                    token=survey_token(tracking_id, active.bot_detection_token_secret),
                    rules=survey_rules(get_rules(db, project_id)),
                ),
                "tracking_survey_id": tracking_id,
            }
        )
    quota_files = _quota_files(program.quota_sheets)
    if confirmed or not active.decipher_api_key.strip():
        sent = _upload(
            active,
            program.xml,
            document.title,
            stored_path,
            {
                **quota_files,
                **_language_bytes(program.data_files),
                **_language_bytes(program.language_files),
            },
            static_files=_media_bytes(db, storage, project_id, program.media_files),
        )
        xml, launch_status, launch_message = sent.xml, sent.status, sent.message
        survey_path, survey_url, fixes = sent.survey_path, sent.survey_url, sent.fixes
        launch_errors, ai_needs = sent.errors, sent.needs
    else:
        # Reason: an upload creates or replaces a real Decipher survey, so it waits for a click.
        xml, launch_status, survey_path, survey_url, fixes = (
            program.xml,
            "awaiting_confirmation",
            stored_path,
            None,
            [],
        )
        launch_errors, ai_needs = [], []
        launch_message = upload_target(stored_path)
    file_id = _write_export(
        db,
        storage,
        project_id,
        "survey.xml",
        xml.encode("utf-8"),
        "application/xml",
    )
    quota_file_id = (
        _write_export(
            db,
            storage,
            project_id,
            "quota.xls",
            quota_files["quota.xls"],
            "application/vnd.ms-excel",
        )
        if quota_files
        else None
    )
    warnings = [*program.warnings, *[f"Decipher correction: {fix}" for fix in fixes]]
    validation = program.validation_status
    if fixes and validation == "passed":
        validation = "passed_with_warnings"
    stored = program.model_copy(
        update={
            "xml": xml,
            "warnings": warnings,
            "validation_status": validation,
            "file_id": file_id,
            "quota_file_id": quota_file_id,
            "questionnaire_artifact_id": current.artifact_id,
            "questionnaire_version": current.version,
            "launch": launch_status,
            "launch_message": launch_message,
            "launch_errors": launch_errors,
            "ai_needs": ai_needs,
            "survey_path": survey_path,
            "survey_url": survey_url,
            "programmed_xml_sha256": xml_sha256(xml),
        }
    )
    revision = ArtifactRepository(db).create(
        project_id=project_id,
        artifact_type="decipher_survey",
        name=f"Decipher: {document.title}"[:300],
        content=stored.model_dump(mode="json"),
        content_schema="decipher/1",
        created_by="decipher",
        derived_from=[
            {
                "id": current.artifact_id,
                "version": current.version,
                "type": "questionnaire",
            }
        ],
        validation_status=stored.validation_status,
        artifact_id=existing.artifact_id if existing else None,
        expected_version=existing.version if existing else None,
    )
    status = "completed" if stored.validation_status == "passed" else "completed_with_warnings"
    if launch_status == "failed":
        status = "completed_with_warnings"
    summary = _summary(
        document.title,
        len(document.questions),
        len(program.warnings),
        launch_status,
        survey_path,
        launch_message,
    )
    quota_note = _quota_summary(program.quota_calls)
    if quota_note:
        summary += f" {quota_note}"
    if replaced:
        summary += (
            " This replaced changes made to the XML after it was last programmed; "
            "the earlier version is kept in the survey's history."
        )
    if tracking_id:
        summary += (
            f" Live bot and fraud tracking is on (tracking id {tracking_id}); "
            "results appear under Live quality as people take the survey."
        )
    return {
        "summary": summary,
        "status": status,
        "artifact_id": revision.artifact_id,
        "version": revision.version,
        "file_id": file_id,
        "validation_status": stored.validation_status,
        "survey_path": survey_path,
        "survey_url": survey_url,
    }


EDITED_XML = (
    "The survey XML was changed after it was programmed, so it was not rebuilt and those "
    "changes are kept. Program the survey again to rebuild it from the questionnaire; that "
    "replaces the changes."
)


def xml_sha256(xml: str) -> str:
    """The SHA-256 of survey XML, for telling programmed XML from changed XML."""
    return hashlib.sha256(xml.encode("utf-8")).hexdigest()


def xml_changed_after_programming(revision: Any) -> bool:
    """Whether the stored survey XML is no longer the XML built from the questionnaire.

    Args:
        revision: The latest ``decipher_survey`` revision.

    Returns:
        True when the XML differs from the programmed XML. A revision stored before the
        fingerprint was kept counts as changed when someone other than the programmer
        saved it.
    """
    content = revision.content if isinstance(revision.content, dict) else {}
    if not content.get("xml") or content.get("source") == "uploaded_xml":
        return False
    wanted = content.get("programmed_xml_sha256")
    if wanted:
        return xml_sha256(str(content["xml"])) != wanted
    return revision.created_by != "decipher"


def _tracking_id(db: Session, project_id: str) -> str | None:
    """Return the live-quality tracking id when tracking is on for the project.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        Tracking survey id, or None.
    """
    from app.services.live_quality import remember_survey_id, tracking_settings

    settings = tracking_settings(db, project_id)
    if not settings["enabled"]:
        return None
    remember_survey_id(db, project_id, settings["survey_id"])
    return settings["survey_id"]


def _media_bytes(
    db: Session, storage: Storage, project_id: str, media: list[MediaFile]
) -> dict[str, bytes]:
    """Read each media file the survey shows, by its name in the static folder.

    Raises:
        AppError: A media file is missing from the project.
    """
    from app.repositories.records import FileRepository

    files: dict[str, bytes] = {}
    for item in media:
        row = FileRepository(db).get(item.file_id)
        if row.project_id != project_id:
            raise AppError(f"{item.filename} belongs to another project.", "unsupported_file")
        files[item.filename] = storage.read_bytes(project_id, row.storage_relpath)
    return files


def _language_bytes(files: dict[str, str]) -> dict[str, bytes]:
    """Text files (translations, lookup tables, answer lists) as UTF-8 bytes for the upload."""
    return {name: str(text).encode("utf-8") for name, text in files.items()}


def _quota_files(sheets: list[QuotaSheet]) -> dict[str, bytes]:
    """quota.xls for the upload, or nothing when the survey has no quotas."""
    return {"quota.xls": quota_workbook(sheets)} if sheets else {}


def _quota_summary(calls: list) -> str:
    """One sentence naming the quota tables the survey checks."""
    tables = [table for call in calls for table in call.tables]
    if not tables:
        return ""
    noun = "table" if len(tables) == 1 else "tables"
    return f"Quotas are programmed in quota.xls ({len(tables)} {noun}: {', '.join(tables)})."


# Model fixes tried after the fixed rules give up, each followed by another upload.
_AI_ROUNDS = 2


@dataclass
class _Sent:
    """Outcome of an upload, with every correction made on the way."""

    xml: str
    status: str
    message: str | None
    survey_path: str | None
    survey_url: str | None
    fixes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)


def _upload(
    settings: Settings,
    xml: str,
    title: str,
    stored_path: str | None,
    files: dict[str, bytes] | None = None,
    note: str = "",
    references: list[Reference] | None = None,
    known_errors: list[str] | None = None,
    static_files: dict[str, bytes] | None = None,
) -> _Sent:
    """Upload the survey when an API key is set, correcting what Decipher rejects.

    The launcher first applies the fixed repair rules. When Decipher still rejects the
    XML with validation errors and a model is set up, the model proposes edits from the
    errors (and the programmer's note and files), and the survey is uploaded again, up to
    ``_AI_ROUNDS`` times.

    Args:
        settings: Server settings.
        xml: Compiled survey XML.
        title: Research Hub name.
        stored_path: Path from an earlier program of this project.
        files: Other survey files (quota.xls, attached files), uploaded before survey.xml.
        note: The programmer's note for the AI fix.
        references: Files the programmer attached, as text, for the AI fix.
        known_errors: Errors from an earlier rejected upload; the AI fix runs on them first.
        static_files: Images, videos and audio for the survey's static folder.

    Returns:
        XML to save, launch status, message, path, URL, corrections, last errors, and needs.
    """
    if not settings.decipher_api_key.strip():
        return _Sent(xml, "not_configured", None, stored_path, None)
    launcher = launcher_from_settings(settings)
    extra: dict[str, dict[str, bytes]] = {"files": files} if files else {}
    if static_files:
        extra["static_files"] = static_files
    current, path, url = xml, stored_path, None
    fixes: list[str] = []
    needs: list[str] = []
    if known_errors or note.strip():
        first = ai_repair(settings, current, known_errors or [], note, references)
        needs = first.needs
        if first.repair.changed:
            current = first.repair.xml
            fixes.extend(first.repair.fixes)
    for attempt in range(_AI_ROUNDS + 1):
        try:
            result = launcher.launch(current, title, survey_path=path, **extra)
        except AppError as exc:
            repaired = getattr(exc, "xml", None)
            if isinstance(repaired, str) and repaired.strip():
                current = repaired
            fixes.extend(item for item in getattr(exc, "fixes", []) if isinstance(item, str))
            path = getattr(exc, "survey_path", None) or path
            url = getattr(exc, "survey_url", None) or url
            errors = [item for item in getattr(exc, "errors", []) if isinstance(item, str)]
            failed = _Sent(current, "failed", exc.message, path, url, fixes, errors, needs)
            if (
                attempt == _AI_ROUNDS
                or getattr(exc, "decipher_status", 0) != 400
                or not errors
                # Reason: a refused media or quota file is not fixed by editing the XML.
                or getattr(exc, "file", None)
            ):
                return _failed(failed)
            ai = ai_repair(settings, current, errors, note, references)
            failed.needs = needs = ai.needs or needs
            if not ai.repair.changed:
                return _failed(failed)
            current = ai.repair.xml
            fixes.extend(ai.repair.fixes)
            continue
        fixes.extend(result.fixes)
        accepted_path = result.survey_path or path or ""
        return _Sent(
            result.xml or current,
            "uploaded",
            _uploaded_message(accepted_path, fixes),
            result.survey_path,
            result.survey_url,
            fixes,
            [],
            [],
        )
    raise AssertionError("unreachable")  # pragma: no cover


def _failed(sent: _Sent) -> _Sent:
    """Add the AI corrections and the open questions to a rejection message."""
    ai_fixes = [fix for fix in sent.fixes if fix.startswith("AI fix:")]
    message = sent.message or "Decipher rejected survey.xml."
    if ai_fixes and "AI fix:" not in message:
        message += " Tried with AI before the last attempt: " + "; ".join(ai_fixes)
    if sent.needs:
        message += " The AI fix needs: " + " ".join(sent.needs)
    sent.message = message
    return sent


def upload_target(stored_path: str | None) -> str:
    """What an upload would do, in one sentence."""
    if stored_path:
        return f"Ready to upload: this replaces the Decipher test survey at {stored_path}."
    return "Ready to upload: this creates a new Decipher survey."


def upload_prepared_survey(
    db: Session,
    storage: Storage,
    project_id: str,
    settings: Settings | None = None,
    note: str = "",
    references: list[Reference] | None = None,
    extra_files: dict[str, bytes] | None = None,
    live_edit: Literal["check", "repair", "override"] = "check",
) -> dict:
    """Upload the XML saved by the last programming run, after the person confirmed it.

    Args:
        db: Session.
        storage: Storage service.
        project_id: Project id.
        settings: Server settings.
        note: The programmer's note for the AI fix (Fix with AI and upload again).
        references: Attached files as text, for the AI fix.
        extra_files: Attached files to put in the survey folder before survey.xml.
        live_edit: For a live survey: check (refuse changes that damage collected data),
            repair them first, or override (upload anyway; recorded).

    Returns:
        Summary, status, artifact id, version, file id, survey path, and launch status.

    Raises:
        AppError: Nothing has been programmed yet, no Decipher key is set, or the survey
            is live and the update would damage its data (``live_edit_blocked``, 409).
    """
    active = settings or get_settings()
    existing = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    content = existing.content if existing and isinstance(existing.content, dict) else None
    if not content or not content.get("xml"):
        raise AppError(
            "Nothing has been programmed yet. Ask to program the survey in Decipher first.",
            "clarification_needed",
        )
    if not active.decipher_api_key.strip():
        raise AppError(
            "DECIPHER_API_KEY is not set, so the XML can only be downloaded.",
            "missing_api_key",
            503,
        )
    title = str(content.get("title") or "Survey")
    stored_path = _stored_path(content)
    sheets = [QuotaSheet.model_validate(sheet) for sheet in content.get("quota_sheets") or []]
    files = {
        **(extra_files or {}),
        **_quota_files(sheets),
        **_language_bytes(content.get("data_files") or {}),
        **_language_bytes(content.get("language_files") or {}),
    }
    xml_to_send, live_record = _live_gate(active, stored_path, content["xml"], live_edit)
    asked = bool(note.strip() or references or extra_files)
    known = [str(item) for item in content.get("launch_errors") or []]
    if asked and not known and content.get("launch") == "failed" and content.get("launch_message"):
        known = [str(content["launch_message"])]
    sent = _upload(
        active,
        xml_to_send,
        title,
        stored_path,
        files,
        note=note,
        references=references,
        known_errors=known if asked else None,
        static_files=_media_bytes(
            db,
            storage,
            project_id,
            [MediaFile.model_validate(item) for item in content.get("media_files") or []],
        ),
    )
    xml, launch_status, launch_message = sent.xml, sent.status, sent.message
    survey_path, survey_url, fixes = sent.survey_path, sent.survey_url, sent.fixes
    file_id = _write_export(
        db, storage, project_id, "survey.xml", xml.encode("utf-8"), "application/xml"
    )
    warnings = [
        *(content.get("warnings") or []),
        *[f"Decipher correction: {fix}" for fix in fixes],
    ]
    updated = {
        **content,
        "xml": xml,
        "warnings": warnings,
        "file_id": file_id,
        "launch": launch_status,
        "launch_message": launch_message,
        "launch_errors": sent.errors,
        "ai_needs": sent.needs,
        "survey_path": survey_path,
        "survey_url": survey_url,
        **({"live_edit": live_record} if live_record else {}),
    }
    revision = ArtifactRepository(db).create(
        project_id=project_id,
        artifact_type="decipher_survey",
        name=f"Decipher: {title}"[:300],
        content=updated,
        content_schema="decipher/1",
        created_by="decipher",
        validation_status=existing.validation_status,
        artifact_id=existing.artifact_id,
        expected_version=existing.version,
    )
    if launch_status == "uploaded":
        summary = launch_message or f"Uploaded to Decipher at {survey_path}."
        status = "completed"
    else:
        summary = f"Decipher did not accept the survey. {launch_message or ''}".strip()
        status = "completed_with_warnings"
    return {
        "summary": summary,
        "status": status,
        "artifact_id": revision.artifact_id,
        "version": revision.version,
        "file_id": file_id,
        "survey_path": survey_path,
        "launch": launch_status,
    }


def _live_gate(
    settings: Settings, path: str | None, xml: str, mode: str
) -> tuple[str, dict[str, Any] | None]:
    """Check an update to a live survey: refuse, repair or record what would damage its data.

    Returns:
        The XML to upload (with the live state kept, and repairs applied when asked) and a
        record of the check for the artifact, or None when the survey is not live.
    """
    from app.engines.live_edit_check import check_live_edit, keep_state, repair
    from app.services.live_edit import blocked_message, live_status

    if not path:
        return xml, None
    status = live_status(settings, path)
    if not status["live"]:
        return xml, None
    # Reason: the build says state="testing"; a live survey must stay live.
    xml = keep_state(xml, status["state"])
    report = check_live_edit(status["xml"], xml)
    repairs: list[str] = []
    if report.blocked and mode == "repair":
        try:
            xml, repairs = repair(status["xml"], xml)
        except ValueError as exc:
            raise AppError(str(exc), "live_edit_blocked", 409) from exc
        report = check_live_edit(status["xml"], xml)
    if report.blocked and mode != "override":
        raise AppError(blocked_message(report), "live_edit_blocked", 409)
    from datetime import UTC, datetime

    return xml, {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": mode,
        "state": status["state"],
        "respondents": status["respondents"],
        "overridden": [change.message for change in report.blocked],
        "repairs": repairs,
        "change_log": report.plain()["change_log"],
    }


def _stored_path(content: object) -> str | None:
    """Read a previously stored Decipher path.

    Args:
        content: Saved artifact content.

    Returns:
        Survey path, or None when this project has not uploaded yet.
    """
    if not isinstance(content, dict):
        return None
    path = content.get("survey_path")
    if isinstance(path, str) and path.strip():
        return path.strip()
    return None


def _summary(
    title: str,
    question_count: int,
    warning_count: int,
    launch_status: str,
    survey_path: str | None,
    launch_message: str | None,
) -> str:
    """Describe the programmed survey for the chat reply.

    Args:
        title: Questionnaire title.
        question_count: Number of questions read.
        warning_count: Programming warnings.
        launch_status: ``not_configured``, ``uploaded``, or ``failed``.
        survey_path: Decipher path when one exists.
        launch_message: Decipher's message when the upload did not succeed.

    Returns:
        User-facing summary.
    """
    if warning_count:
        noun = "warning" if warning_count == 1 else "warnings"
        programmed = f"Programmed {title} as Decipher XML with {warning_count} programming {noun}."
    else:
        programmed = f"Programmed {title} as Decipher XML ({question_count} questions)."
    if launch_status == "uploaded" and survey_path:
        detail = launch_message or f"Uploaded to Decipher at {survey_path}."
        return f"{programmed} {detail}"
    if launch_status == "awaiting_confirmation":
        return (
            f"{programmed} {launch_message} Click Upload to Decipher in the side panel, or reply "
            "'upload it'. Choose Keep XML only to just download it."
        )
    if launch_status == "failed":
        detail = launch_message or "Decipher did not accept the survey."
        return f"{programmed} The XML is in the side panel. {detail}"
    return (
        f"{programmed} The XML is in the side panel. "
        "Direct launch in Decipher is not connected. Download the XML and import it."
    )
