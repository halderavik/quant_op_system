"""Upload a questionnaire's supporting files at once: quota file, clarification log, media zip.

Each file is kept in the project's files and recognised by what it holds:

* a Decipher quota file (a ``defines`` sheet and ``#=`` tables) is matched to the
  questionnaire and programs the survey's quotas instead of quotas planned from notes;
* a clarification log (a sheet with question and item columns) becomes one proposed
  change per row, which the researcher accepts or rejects; accepted changes are built
  by the programmer agent, like any request;
* a media zip's images go to the questions that refer to them; videos need a hosted
  link, and anything missing gets a labelled placeholder and goes on the missing list;
* a questionnaire or instructions document is kept as a study file for the import.

Nothing here sends content anywhere but the project's own storage; accepted changes go
to the model the app already uses, through ``programming_requests``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.engines.package_files import (
    VIDEO_EXTENSIONS,
    is_clarification_log,
    looks_like_questionnaire,
    match_media,
    placeholder_svg,
    read_clarifications,
    read_media_zip,
    zip_table,
)
from app.engines.quota_file import (
    is_quota_file,
    map_quota_file,
    parse_quota_file,
    quota_plan_from_file,
    read_workbook,
)
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.package import Clarification, PackageFile, QuotaFile
from app.schemas.questionnaire import QuestionMedia, Questionnaire
from app.services.storage import Storage
from app.services.stored_files import _file_from_path
from app.util import new_id

_SHEETS = {".xls", ".xlsx", ".xlsm", ".csv"}
_DOCUMENTS = {".docx", ".pdf", ".txt", ".md", ".eml"}
_MEDIA_TYPES = {
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".zip": "application/zip",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".eml": "message/rfc822",
}
PLACEHOLDER_IMAGE = "AD CREATIVE NOT YET SUPPLIED"
PLACEHOLDER_VIDEO = "VIDEO LINK NOT YET SUPPLIED"


def package_view(db: Session, project_id: str) -> dict[str, Any]:
    """The project's quota file, clarification log and missing inputs.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        What was uploaded and how it was matched, for the package panel.
    """
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        return {"questionnaire": False, "quota_file": None, "clarifications": [], "missing": []}
    document = Questionnaire.model_validate(current.content)
    return {
        "questionnaire": True,
        "quota_file": _quota_summary(document),
        "clarifications": [item.model_dump(mode="json") for item in document.clarifications],
        "missing": list(document.missing_inputs),
        "media": [
            {"question_id": item.question_id, "name": item.name, "kind": item.kind}
            for item in document.media
        ],
    }


def upload_package(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    files: list[tuple[str, bytes]],
) -> dict[str, Any]:
    """Keep every file, recognise it, and apply what the questionnaire can use now.

    A quota file, clarification log or media zip needs the questionnaire to match against,
    so they are applied only once it is imported; until then they are kept and reported.

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        files: Upload names and bytes.

    Returns:
        One line per file, the package view and a summary.
    """
    if not files:
        raise AppError("Choose the files to upload.", "bad_request", 400)
    limit = int(settings.max_upload_mb * 1024 * 1024)
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    document = Questionnaire.model_validate(current.content) if current else None
    report: list[PackageFile] = []
    changed = False
    media_items: list[QuestionMedia] = []
    missing: list[str] = []
    for filename, data in files:
        name = Path(filename).name
        suffix = Path(name).suffix.lower()
        if not data:
            report.append(PackageFile(filename=name, kind="unknown", summary="The file is empty."))
            continue
        if len(data) > limit:
            report.append(
                PackageFile(
                    filename=name,
                    kind="unknown",
                    summary=f"Larger than {settings.max_upload_mb} MB; not kept.",
                )
            )
            continue
        file_id = _keep(db, storage, project_id, name, data)
        entry = PackageFile(filename=name, kind="unknown", file_id=file_id)
        report.append(entry)
        if suffix in _SHEETS:
            try:
                sheets = read_workbook(data, name)
            except AppError as exc:
                entry.summary = exc.message
                continue
            found = None if is_quota_file(sheets) else zip_table(sheets)
            if found is not None:
                entry.kind = "lookup"
                if document is None:
                    entry.summary = "ZIP table; import the questionnaire first."
                    continue
                document, entry.summary = attach_zip_table(document, *found)
                changed = True
            elif is_quota_file(sheets):
                entry.kind = "quota"
                quota_file = parse_quota_file(sheets, name)
                if document is None:
                    entry.summary = (
                        f"Quota file with {len(quota_file.tables)} tables; it is matched "
                        "once the questionnaire is imported."
                    )
                    continue
                document = attach_quota_file(document, quota_file)
                entry.summary = _quota_line(document.quota_file, document.quotas)
                changed = True
            elif is_clarification_log(sheets):
                entry.kind = "clarifications"
                if document is None:
                    entry.summary = "Clarification log; import the questionnaire first."
                    continue
                items = read_clarifications(sheets, _ids(document))
                document = document.model_copy(
                    update={"clarifications": _merge_clarifications(document.clarifications, items)}
                )
                entry.summary = (
                    f"{len(items)} clarifications, each a proposed change to accept or reject."
                )
                changed = True
            else:
                entry.summary = (
                    "A spreadsheet that is neither a quota file nor a clarification log."
                )
        elif suffix == ".zip":
            entry.kind = "media"
            if document is None:
                entry.summary = "Media zip; import the questionnaire first, then upload it again."
                continue
            try:
                placed, notes, needs = _media_from_zip(
                    db, storage, project_id, document, data, media_items
                )
            except Exception as exc:  # noqa: BLE001 - a broken zip is reported, not raised
                entry.summary = f"The zip could not be read: {type(exc).__name__}."
                continue
            media_items.extend(placed)
            missing.extend(needs)
            entry.summary = notes
            changed = changed or bool(placed or needs)
        elif suffix in _DOCUMENTS:
            text = _document_text(data, name)
            if looks_like_questionnaire(text):
                entry.kind = "questionnaire"
                entry.summary = (
                    'Questionnaire; import it from chat ("import the questionnaire").'
                    if document is None
                    else "Questionnaire; kept with the study files. Import it again to replace the current one."
                )
            else:
                entry.kind = "instructions"
                entry.summary = "Instructions; kept with the study files the import reads."
        else:
            entry.summary = "Not a file type this upload reads; kept in the project's files."
    summary = "; ".join(f"{item.filename}: {item.summary}" for item in report)
    result: dict[str, Any] = {"files": [item.model_dump(mode="json") for item in report]}
    if document is not None and changed:
        document = document.model_copy(
            update={
                "media": [*document.media, *media_items],
                "missing_inputs": _merge_lines(document.missing_inputs, missing),
            }
        )
        from app.services.survey_media import _save

        saved = _save(db, storage, settings, project_id, document, f"Package upload. {summary}")
        result["artifact_id"] = saved.get("artifact_id")
        summary = saved["summary"]
    return {**result, **package_view(db, project_id), "summary": summary}


_LOOKUP_WORDS = ("state", "region", "division", "county", "dma", "metro", "market")


def attach_zip_table(
    document: Questionnaire, headers: list[str], rows: list[list[str]]
) -> tuple[Questionnaire, str]:
    """Each value column of a ZIP table becomes a lookup from the ZIP question.

    A column goes to the variable it names: a planned hidden variable ("Look up the
    state from the ZIP at S3", left as a to-do because the table was missing), or one
    the quota file counts by (REGION). Values keep that variable's codes where the
    labels match; other values get new codes and are listed. A matched quota file is
    matched again, so its tables over the looked-up variable are programmed.

    Args:
        document: Questionnaire.
        headers: Value column headings.
        rows: ZIP then values, per row.

    Returns:
        The questionnaire and a one-line summary.
    """
    from app.engines.decipher_modules import normal_key
    from app.schemas.questionnaire import DerivedValue, LookupTable

    zip_question = _zip_question(document)
    if zip_question is None:
        return document, "ZIP table, but the questionnaire has no ZIP question to look it up from."
    lookups = {item.id: item for item in document.lookups}
    removed: set[str] = set()
    lines: list[str] = []
    for index, header in enumerate(headers, start=1):
        target, known = _lookup_target(document, header)
        codes = {label.lower(): code for code, label in known}
        values = [DerivedValue(code=code, label=label) for code, label in known]
        added: list[str] = []
        table: dict[str, str] = {}
        for row in rows:
            text = row[index].strip() if index < len(row) else ""
            if not text:
                continue
            code = codes.get(text.lower())
            if code is None:
                code = max([0, *codes.values()]) + 1
                codes[text.lower()] = code
                values.append(DerivedValue(code=code, label=text[:120]))
                added.append(text)
            table[normal_key(row[0], 5)] = str(code)
        if not table:
            continue
        lookups[target] = LookupTable(
            id=target,
            label=header[:120],
            question=zip_question,
            digits=5,
            values=values,
            table=table,
        )
        removed.add(target)
        line = f"{target} looked up from {zip_question} ({len(table):,} ZIPs, {len(values)} values)"
        if known and added:
            line += f"; not in its list, so added: {', '.join(added[:5])}"
        lines.append(line)
    if not lines:
        return document, "ZIP table with no values to look up."
    document = document.model_copy(
        update={
            "lookups": list(lookups.values()),
            "derived_variables": [
                variable for variable in document.derived_variables if variable.id not in removed
            ],
        }
    )
    if document.quota_file is not None:
        document = attach_quota_file(document, document.quota_file)
    return document, "ZIP table: " + "; ".join(lines) + "."


def _zip_question(document: Questionnaire) -> str | None:
    for question in document.questions:
        spec = question.programming
        if spec is not None and spec.text_format == "zip5":
            return question.id
    for question in document.questions:
        if question.type in {"text", "numeric"} and re.search(r"\bzip\b", question.text, re.I):
            return question.id
    return None


def _lookup_target(document: Questionnaire, header: str) -> tuple[str, list[tuple[int, str]]]:
    """The variable a ZIP table column fills, and its known (code, label) values."""
    word = next((item for item in _LOOKUP_WORDS if item in header.lower()), header.lower())
    for variable in document.derived_variables:
        text = f"{variable.id} {variable.label} {variable.definition}".lower()
        if word in text and "zip" in text:
            return variable.id, [(int(v.code), v.label) for v in variable.values if _whole(v.code)]
    quota_file = document.quota_file
    if quota_file is not None:
        rows: dict[str, dict[int, str]] = {}
        for define in quota_file.defines:
            for ref, row in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\.r(\d+)\b", define.condition):
                rows.setdefault(ref, {})[int(row)] = define.label
        for ref, known in rows.items():
            if word in ref.lower():
                return ref, sorted(known.items())
    for lookup in document.lookups:
        if word in lookup.id.lower():
            return lookup.id, [(int(v.code), v.label) for v in lookup.values if _whole(v.code)]
    name = re.sub(r"[^A-Za-z0-9_]", "", header.title())[:28] or "Value"
    return f"h{name}", []


def _whole(code: object) -> bool:
    return str(code).lstrip("-").isdigit()


def attach_quota_file(document: Questionnaire, quota_file: QuotaFile) -> Questionnaire:
    """Match a quota file to the questionnaire and make it the survey's quota plan.

    Args:
        document: Questionnaire.
        quota_file: Parsed quota file.

    Returns:
        The questionnaire with ``quota_file`` and ``quotas`` set.
    """
    from app.engines.quota_patterns import (
        SAMPLE_LINK,
        implied_variables,
        sample_confirmation,
        selection_variable_id,
    )

    mapped = map_quota_file(quota_file, document)
    extra = implied_variables(mapped, document)
    if extra:
        # Reason: a device or sample-source variable makes the file's tables over it
        # programmable, and a least-fill selection becomes its own hidden variable; match
        # the file again.
        document = document.model_copy(
            update={"derived_variables": [*document.derived_variables, *extra]}
        )
        mapped = map_quota_file(quota_file, document)
        confirm = [
            sample_confirmation(variable)
            for variable in extra
            if variable.link_variable == SAMPLE_LINK
        ]
        if confirm:
            mapped = mapped.model_copy(
                update={"confirm": list(dict.fromkeys([*mapped.confirm, *confirm]))}
            )
    # Reason: the quota file is the client's own setup; a choice it makes by least fill
    # is least fill, even where the plan read the questionnaire as random.
    least_fill = {
        selection_variable_id(selection, document)
        for selection in mapped.selections
        if selection.purpose == "choose"
    }
    document = document.model_copy(
        update={
            "derived_variables": [
                variable.model_copy(update={"assign": "least_fill"})
                if variable.id in least_fill and variable.assign == "random"
                else variable
                for variable in document.derived_variables
            ]
        }
    )
    have = {variable.id for variable in document.derived_variables}
    document = _order_rotation(document, mapped, have)
    mapped = mapped.model_copy(
        update={
            "selections": [
                selection.model_copy(
                    update={
                        "variable": selection_variable_id(selection, document)
                        if selection.purpose == "choose"
                        and selection_variable_id(selection, document) in have
                        else None
                    }
                )
                for selection in mapped.selections
            ]
        }
    )
    return document.model_copy(
        update={"quota_file": mapped, "quotas": quota_plan_from_file(mapped, document)}
    )


def _order_rotation(document: Questionnaire, mapped: QuotaFile, have: set[str]) -> Questionnaire:
    """Order the one unordered section rotation by a block-order least-fill table.

    The quota file's "first block" table (FIRST_BLOCK_LF) decides which section comes
    first; it applies only when exactly one rotation has as many sections as the table
    has cells, so nothing is guessed.
    """
    from app.engines.quota_patterns import selection_variable_id

    words = ("block", "section", "order")
    tables = [
        selection
        for selection in mapped.selections
        if selection.purpose == "choose"
        and selection.pick == 1
        and any(word in selection.table.lower() for word in words)
        and selection_variable_id(selection, document) in have
    ]
    open_rotations = [
        index for index, rotation in enumerate(document.rotations) if not rotation.order_by
    ]
    if len(tables) != 1 or len(open_rotations) != 1:
        return document
    index = open_rotations[0]
    rotation = document.rotations[index]
    if len(rotation.groups) != len(tables[0].cells):
        return document
    rotations = list(document.rotations)
    rotations[index] = rotation.model_copy(
        update={"order_by": selection_variable_id(tables[0], document)}
    )
    return document.model_copy(update={"rotations": rotations})


def quotas_from_file(document: Questionnaire) -> Questionnaire | None:
    """The questionnaire with its quota file matched again, or None when it has none.

    Programming calls this instead of planning quotas from the notes, so a re-plan that
    renames codes is matched again rather than keeping a stale plan.
    """
    if document.quota_file is None:
        return None
    return attach_quota_file(document, document.quota_file)


def decide_clarification(
    db: Session, project_id: str, clarification_id: str, decision: str
) -> dict[str, Any]:
    """Accept or reject one clarification, or reopen it.

    Args:
        db: Session.
        project_id: Project id.
        clarification_id: Clarification id (C1, C2...).
        decision: accept, reject or reopen.

    Returns:
        The package view and a summary.
    """
    from app.services.documents import save_questionnaire

    status = {"accept": "accepted", "reject": "rejected", "reopen": "proposed"}.get(decision)
    if status is None:
        raise AppError("Accept, reject or reopen a clarification.", "bad_request", 400)
    document = _latest(db, project_id)
    item = _find(document, clarification_id)
    if item.status == "applied" and status != "proposed":
        raise AppError(f"{clarification_id} is already built into the survey.", "conflict", 409)
    items = [
        entry.model_copy(update={"status": status}) if entry.id == clarification_id else entry
        for entry in document.clarifications
    ]
    summary = f"{clarification_id} {status}."
    save_questionnaire(
        db,
        project_id,
        document.model_copy(update={"clarifications": items}),
        created_by="user",
        summary=summary,
    )
    return {**package_view(db, project_id), "summary": summary}


async def apply_clarification(
    db: Session,
    storage: Storage,
    settings: Settings,
    project_id: str,
    clarification_id: str,
) -> dict[str, Any]:
    """Build one accepted clarification into the survey, as a programming request.

    Args:
        db: Session.
        storage: Storage service.
        settings: Server settings.
        project_id: Project id.
        clarification_id: An accepted clarification.

    Returns:
        The request's outcome, the package view and a summary.
    """
    from app.services.documents import save_questionnaire
    from app.services.programming_requests import run_request

    document = _latest(db, project_id)
    item = _find(document, clarification_id)
    if item.status not in {"accepted", "failed"}:
        raise AppError(f"Accept {clarification_id} before building it.", "bad_request", 400)
    text = (
        "Apply this agreed clarification from the client's clarification log. "
        f"Question: {item.topic}. {item.item}"
        + (f" Agreed answer: {item.resolution}" if item.resolution else "")
    )
    try:
        outcome = await run_request(
            db,
            storage,
            settings,
            project_id,
            text,
            source="clarification",
            questions=item.question_ids or None,
        )
    except AppError as exc:
        status, note, request_id = "failed", exc.message, None
        outcome = {}
    else:
        request = outcome.get("request") or {}
        request_id = request.get("id")
        failed = request.get("status") in {"failed", "needs_input"}
        status = "failed" if failed else "applied"
        note = outcome.get("summary", "")
    document = _latest(db, project_id)
    items = [
        entry.model_copy(update={"status": status, "note": note[:500], "request_id": request_id})
        if entry.id == clarification_id
        else entry
        for entry in document.clarifications
    ]
    summary = f"{clarification_id} {status}: {note}" if note else f"{clarification_id} {status}."
    save_questionnaire(
        db,
        project_id,
        document.model_copy(update={"clarifications": items}),
        created_by="user",
        summary=summary,
    )
    return {
        **package_view(db, project_id),
        "request": outcome.get("request"),
        "artifact_id": outcome.get("artifact_id"),
        "summary": summary,
    }


# Helpers.


def _media_from_zip(
    db: Session,
    storage: Storage,
    project_id: str,
    document: Questionnaire,
    data: bytes,
    earlier: list[QuestionMedia],
) -> tuple[list[QuestionMedia], str, list[str]]:
    """Store the zip's images on their questions, and placeholders for what is missing.

    Returns:
        Media items to add, a one-line summary, and missing-input lines.
    """
    from app.services.survey_media import _TYPES, _safe_name, _unique_name

    files, skipped = read_media_zip(data)
    match = match_media(files, document)
    have = {item.question_id for item in document.media}
    items: list[QuestionMedia] = []
    needs: list[str] = []
    taken = [*document.media, *earlier]

    def store(
        question_id: str,
        filename: str,
        payload: bytes,
        alt: str,
        code: str | None = None,
        place: str | None = None,
    ) -> None:
        name = _unique_name(_safe_name(filename), [*taken, *items])
        extension = name.rsplit(".", 1)[-1].lower()
        file_id = _keep(db, storage, project_id, name, payload, _TYPES.get(extension))
        items.append(
            QuestionMedia(
                id=f"m{new_id()[:8]}",
                question_id=question_id,
                file_id=file_id,
                filename=name,
                kind="audio" if extension == "mp3" else "image",
                place=place or ("answer" if code is not None else "question"),
                code=code,
                alt=alt[:300],
            )
        )

    videos: list[str] = []
    for item in files:
        question_id = match.placed.get(item.name)
        if question_id is None:
            continue
        looped = match.loop_items.get(item.name)
        # Reason: a loop item's creative shows on every question asked for that item.
        where = {"code": looped, "place": "loop_item"} if looped is not None else {}
        item_note = f" (loop item {looped})" if looped is not None else ""
        if item.extension in VIDEO_EXTENSIONS:
            videos.append(item.name)
            stem = Path(item.name).stem
            store(
                question_id,
                f"{stem}_placeholder.svg",
                placeholder_svg(PLACEHOLDER_VIDEO, item.name),
                f"{PLACEHOLDER_VIDEO}: {item.name}",
                **where,
            )
            needs.append(
                f"{question_id}{item_note}: a hosted link (MP4, YouTube or Vimeo) for "
                f"{item.name}; Decipher does not take video files."
            )
            continue
        store(
            question_id,
            item.name,
            item.data,
            Path(item.name).stem.replace("_", " "),
            **(where or {"code": match.answers.get(item.name)}),
        )
    for question_id, code, label in match.loop_missing:
        needs.append(f"{question_id}: the creative for loop item {code} ({label[:60]}).")
    for question_id, kind in match.missing:
        if question_id in have:
            continue
        title = PLACEHOLDER_VIDEO if kind == "video" else PLACEHOLDER_IMAGE
        store(
            question_id,
            f"{question_id}_placeholder.svg",
            placeholder_svg(title, question_id),
            f"{title} ({question_id})",
        )
        needs.append(f"{question_id}: the {kind} the questionnaire shows here.")
    for name in match.unplaced:
        needs.append(f"{name}: no question refers to it by name; add it from the media panel.")
    parts = [f"{len(match.placed) - len(videos)} placed"]
    if match.loop_items:
        parts.append(f"{len(match.loop_items)} on loop items")
    if videos:
        parts.append(f"{len(videos)} video(s) need a hosted link")
    if match.unplaced:
        parts.append(f"{len(match.unplaced)} not placed")
    if match.missing:
        parts.append(f"{len(match.missing)} placeholder(s) for missing media")
    if skipped:
        parts.append(f"{len(skipped)} skipped")
    return items, "Media: " + ", ".join(parts) + ".", needs


def _keep(
    db: Session,
    storage: Storage,
    project_id: str,
    name: str,
    data: bytes,
    media: str | None = None,
) -> str:
    """Store a file in the project's files and return its id."""
    relative = f"package/{new_id()}-{name}"
    storage.write_bytes(project_id, relative, data)
    suffix = Path(name).suffix.lower()
    return _file_from_path(
        db,
        project_id,
        storage.resolve(project_id, relative),
        name,
        media or _MEDIA_TYPES.get(suffix, "application/octet-stream"),
        relative,
    )


def _document_text(data: bytes, name: str) -> str:
    """The text of a document upload, for telling a questionnaire from instructions."""
    if Path(name).suffix.lower() in {".txt", ".md", ".eml"}:
        return data.decode("utf-8", errors="replace")
    from app.services.questionnaire_import import render_file

    try:
        return render_file(data, name)
    except Exception:  # noqa: BLE001 - an unreadable document is still kept
        return ""


def _quota_summary(document: Questionnaire) -> dict[str, Any] | None:
    quota_file = document.quota_file
    if quota_file is None:
        return None
    plan = document.quotas
    return {
        "filename": quota_file.filename,
        "total": quota_file.total,
        "tables": len(quota_file.tables),
        "programmed": [table.title for table in plan.tables] if plan else [],
        "mappings": [item.model_dump(mode="json") for item in quota_file.mappings],
        "confirm": quota_file.confirm,
        "left_out": quota_file.left_out,
        "selections": [item.model_dump(mode="json") for item in quota_file.selections],
        "summary": _quota_line(quota_file, plan),
    }


def _quota_line(quota_file: QuotaFile | None, plan: Any = None) -> str:
    if quota_file is None:
        return ""
    counted = len(plan.tables) if plan is not None else None
    parts = [f"{len(quota_file.tables)} tables read"]
    if counted is not None:
        parts.append(f"{counted} programmed as quotas")
    built = [item for item in quota_file.selections if item.variable]
    if built:
        parts.append(f"{len(built)} least-fill selection(s) programmed as hidden variables")
    waiting = len(quota_file.selections) - len(built)
    if waiting:
        parts.append(f"{waiting} kept for hidden variables the survey does not have yet")
    if quota_file.confirm:
        parts.append(f"{len(quota_file.confirm)} to confirm")
    if quota_file.total:
        parts.append(f"{quota_file.total:,} completes overall")
    return "Quota file: " + ", ".join(parts) + "."


def _merge_clarifications(
    earlier: list[Clarification], new: list[Clarification]
) -> list[Clarification]:
    """Keep decisions on rows already uploaded; add new rows after them."""
    seen = {(item.topic, item.item): item for item in earlier}
    merged = list(earlier)
    number = len(earlier)
    for item in new:
        key = (item.topic, item.item)
        if key in seen:
            old = seen[key]
            if item.resolution and item.resolution != old.resolution and old.status != "applied":
                index = merged.index(old)
                merged[index] = old.model_copy(
                    update={
                        "resolution": item.resolution,
                        "change": item.change,
                        "status": "proposed",
                    }
                )
            continue
        number += 1
        merged.append(item.model_copy(update={"id": f"C{number}"}))
    return merged


def _merge_lines(earlier: list[str], new: list[str]) -> list[str]:
    return [*earlier, *[line for line in new if line not in earlier]]


def _ids(document: Questionnaire) -> list[str]:
    return [question.id for question in document.questions] + [
        variable.id for variable in document.derived_variables
    ]


def _find(document: Questionnaire, clarification_id: str) -> Clarification:
    item = next((entry for entry in document.clarifications if entry.id == clarification_id), None)
    if item is None:
        raise AppError(f"There is no clarification {clarification_id}.", "not_found", 404)
    return item


def _latest(db: Session, project_id: str) -> Questionnaire:
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError("Import the questionnaire first.", "clarification_needed", 400)
    return Questionnaire.model_validate(current.content)


__all__ = [
    "apply_clarification",
    "attach_quota_file",
    "decide_clarification",
    "package_view",
    "quotas_from_file",
    "upload_package",
]
