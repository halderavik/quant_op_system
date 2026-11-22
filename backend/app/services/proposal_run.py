"""Proposals: fill the inputs from what the project knows, price it, export it, accept it.

A ``proposal`` artifact holds the inputs, the worked-out tasks, timeline and price
(``engines/proposal.py``), and its status: draft, sent, or accepted. Accepting it
writes the study set-up into the project: objectives, audience, markets, sample
size, interview length, incidence, and the milestone dates, so the rest of the
study (questionnaire, sample, sign-off) starts from what the client agreed.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.engines.proposal import ProposalInputs, build
from app.errors import AppError
from app.repositories.records import ArtifactRepository, ProjectRepository
from app.services.storage import Storage

ARTIFACT = "proposal"


def defaults(db: Session, project_id: str) -> dict[str, Any]:
    """Proposal inputs filled from the project: brief, questionnaire and sample quote.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        Inputs ready to edit, and where each pre-filled value came from.
    """
    project = ProjectRepository(db).get(project_id)
    context = project.study_context or {}
    repo = ArtifactRepository(db)
    inputs = ProposalInputs(title=project.name)
    sources: dict[str, str] = {}
    if context.get("objectives"):
        inputs.objectives = list(context["objectives"])
        sources["objectives"] = "project brief"
    if context.get("audience"):
        inputs.audience = str(context["audience"])
        sources["audience"] = "project brief"
    if context.get("market"):
        inputs.markets = [str(context["market"])]
    questionnaire = repo.latest_of_type(project_id, "questionnaire")
    if questionnaire is not None:
        content = questionnaire.content or {}
        inputs.title = str(content.get("title") or inputs.title)
        inputs.questions = len(content.get("questions") or [])
        sources["questions"] = f"questionnaire v{questionnaire.version}"
        minutes = content.get("estimated_minutes")
        if minutes:
            inputs.loi_minutes = max(1, round(float(minutes)))
            sources["loi_minutes"] = f"questionnaire v{questionnaire.version} (estimate)"
        if not inputs.objectives:
            inputs.objectives = [
                str(o.get("description"))
                for o in content.get("objectives") or []
                if o.get("description")
            ]
            if inputs.objectives:
                sources["objectives"] = f"questionnaire v{questionnaire.version}"
    sample = repo.latest_of_type(project_id, "sample_purchase")
    if sample is not None:
        content = sample.content or {}
        size = int(content.get("sample_size") or 0)
        total = content.get("total_cost_cents")
        if size and total:
            inputs.sample_size = size
            inputs.cost_per_complete = round(float(total) / 100 / size, 2)
            inputs.currency = str(content.get("currency") or inputs.currency)
            inputs.sample_note = "Prolific quote, fees included"
            sources["cost_per_complete"] = f"Prolific quote v{sample.version}"
            sources["sample_size"] = f"Prolific quote v{sample.version}"
        if content.get("estimated_minutes") and "loi_minutes" not in sources:
            inputs.loi_minutes = int(content["estimated_minutes"])
            sources["loi_minutes"] = f"Prolific quote v{sample.version}"
    translations = [a for a in repo.list_project(project_id) if a.type == "translation"]
    if translations:
        languages = []
        for artifact in translations:
            latest = repo.latest(artifact.id)
            if latest is not None and latest.content.get("language"):
                languages.append(str(latest.content["language"]))
        inputs.markets = [*inputs.markets, *languages]
        sources["markets"] = "questionnaire languages"
    return {"inputs": inputs.model_dump(mode="json"), "sources": sources}


def save_proposal(
    db: Session, project_id: str, inputs: ProposalInputs, artifact_id: str | None = None
) -> dict[str, Any]:
    """Work out the proposal and save it as a draft (a new version when it exists).

    Args:
        db: Session.
        project_id: Project id.
        inputs: Proposal inputs.
        artifact_id: Existing proposal to update; None makes the first one.

    Returns:
        The saved proposal.
    """
    repo = ArtifactRepository(db)
    existing = (
        _latest(db, project_id, artifact_id)
        if artifact_id
        else repo.latest_of_type(project_id, ARTIFACT)
    )
    if existing is not None and (existing.content or {}).get("status") == "accepted":
        raise AppError(
            "This proposal was accepted; make changes as a new proposal.", "conflict", 409
        )
    content = {
        "inputs": inputs.model_dump(mode="json"),
        **build(inputs),
        "status": "draft",
        "accepted_by": "",
        "accepted_at": "",
    }
    revision = repo.create(
        project_id=project_id,
        artifact_type=ARTIFACT,
        name=f"Proposal: {inputs.title}"[:300],
        content=content,
        content_schema="proposal/1",
        created_by="proposal",
        validation_status="passed",
        artifact_id=existing.artifact_id if existing is not None else None,
        expected_version=existing.version if existing is not None else None,
    )
    return _public(revision)


def get_proposal(db: Session, project_id: str) -> dict[str, Any] | None:
    """The project's latest proposal, or None."""
    latest = ArtifactRepository(db).latest_of_type(project_id, ARTIFACT)
    return _public(latest) if latest else None


def accept(db: Session, project_id: str, artifact_id: str, accepted_by: str) -> dict[str, Any]:
    """Record the client's acceptance and set the project up from the proposal.

    Args:
        db: Session.
        project_id: Project id.
        artifact_id: Proposal artifact id.
        accepted_by: Who accepted it for the client.

    Returns:
        The accepted proposal and what was set on the project.
    """
    if not accepted_by.strip():
        raise AppError("Give the name of the person who accepted the proposal.", "bad_request", 400)
    latest = _latest(db, project_id, artifact_id)
    content = dict(latest.content)
    if content.get("status") == "accepted":
        raise AppError("This proposal is already accepted.", "conflict", 409)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    content.update(
        {"status": "accepted", "accepted_by": accepted_by.strip()[:120], "accepted_at": now}
    )
    revision = ArtifactRepository(db).create(
        project_id=project_id,
        artifact_type=ARTIFACT,
        name=f"Proposal: {content['inputs'].get('title', '')}"[:300],
        content=content,
        content_schema="proposal/1",
        created_by="proposal",
        validation_status="passed",
        artifact_id=latest.artifact_id,
        expected_version=latest.version,
    )
    inputs = content["inputs"]
    project = ProjectRepository(db).get(project_id)
    context = dict(project.study_context or {})
    context["objectives"] = list(inputs.get("objectives") or context.get("objectives") or [])
    context["audience"] = inputs.get("audience") or context.get("audience")
    context["market"] = ", ".join(inputs.get("markets") or []) or context.get("market")
    context["plan"] = {
        "proposal_id": latest.artifact_id,
        "proposal_version": revision.version,
        "accepted_by": content["accepted_by"],
        "accepted_at": now,
        "sample_size": inputs.get("sample_size"),
        "loi_minutes": inputs.get("loi_minutes"),
        "incidence": inputs.get("incidence"),
        "markets": inputs.get("markets"),
        "total": content["price"]["total"],
        "currency": content["price"]["currency"],
        "milestones": content["timeline"],
    }
    project.study_context = context
    flag_modified(project, "study_context")
    db.flush()
    return {
        **_public(revision),
        "summary": (
            f"Proposal accepted by {content['accepted_by']}. The project now carries its objectives, "
            f"audience, {inputs.get('sample_size')} completes at {inputs.get('loi_minutes')} minutes, "
            f"and {len(content['timeline'])} milestone dates."
        ),
    }


def export_docx(db: Session, storage: Storage, project_id: str, artifact_id: str) -> str:
    """The proposal as a Word document.

    Args:
        db: Session.
        storage: Storage service.
        project_id: Project id.
        artifact_id: Proposal artifact id.

    Returns:
        File id of the document.
    """
    from docx import Document
    from docx.shared import Pt

    from app.services.stored_files import _write_export

    content = _latest(db, project_id, artifact_id).content
    inputs = content["inputs"]
    price = content["price"]
    money = lambda value: f"{price['currency']} {value:,.2f}"  # noqa: E731
    document = Document()
    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    document.add_heading(f"Proposal: {inputs['title']}", level=0)
    if inputs.get("client"):
        document.add_paragraph(f"Prepared for {inputs['client']}")
    if inputs.get("objectives"):
        document.add_heading("What the study will answer", level=1)
        for objective in inputs["objectives"]:
            document.add_paragraph(objective, style="List Bullet")
    document.add_heading("Approach", level=1)
    document.add_paragraph(
        f"An online survey of {inputs['sample_size']:,} {inputs.get('audience') or 'respondents'} per market "
        f"in {', '.join(inputs['markets'])}, about {inputs['loi_minutes']} minutes long."
    )
    deliver = inputs["deliverables"]
    items = [
        ("Questionnaire design", deliver["questionnaire_design"]),
        ("Survey programming and testing", deliver["programming"]),
        ("Weighting to population targets", deliver["weighting"]),
        ("Tab book", deliver["tab_book"]),
        (f"Coding of {deliver['open_ends']} open-ended question(s)", deliver["open_ends"] > 0),
        ("Report and presentation", deliver["report"]),
        (f"{deliver['tracking_waves']} waves", deliver["tracking_waves"] > 1),
    ]
    document.add_heading("Deliverables", level=1)
    for text, included in items:
        if included:
            document.add_paragraph(text, style="List Bullet")
    document.add_heading("Timeline", level=1)
    table = document.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(
        table.rows[0].cells, ["Phase", "Business days", "Start", "End"], strict=True
    ):
        cell.text = text
    for phase in content["timeline"]:
        row = table.add_row().cells
        row[0].text = phase["phase"] + (" (client)" if phase["owner"] == "client" else "")
        row[1].text = str(phase["days"])
        row[2].text = phase["start"]
        row[3].text = phase["end"]
    document.add_heading("Price", level=1)
    table = document.add_table(rows=1, cols=3)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ["Item", "Detail", "Amount"], strict=True):
        cell.text = text
    for line in price["lines"]:
        row = table.add_row().cells
        row[0].text, row[1].text, row[2].text = line["item"], line["detail"], money(line["amount"])
    for label, value in [
        ("Subtotal", price["subtotal"]),
        (f"Contingency ({price['contingency_rate']:.0%})", price["contingency"]),
        ("Total", price["total"]),
    ]:
        row = table.add_row().cells
        row[0].text, row[2].text = label, money(value)
    document.add_heading("Assumptions", level=1)
    for note in content["assumptions"]:
        document.add_paragraph(note, style="List Bullet")
    buffer = io.BytesIO()
    document.save(buffer)
    slug = "".join(c if c.isalnum() else "_" for c in inputs["title"])[:40].strip("_") or "proposal"
    return _write_export(
        db,
        storage,
        project_id,
        f"Proposal_{slug}.docx",
        buffer.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def _latest(db: Session, project_id: str, artifact_id: str | None) -> Any:
    repo = ArtifactRepository(db)
    artifact = next(
        (a for a in repo.list_project(project_id) if a.id == artifact_id and a.type == ARTIFACT),
        None,
    )
    latest = repo.latest(artifact.id) if artifact else None
    if latest is None:
        raise AppError("That proposal was not found.", "not_found", 404)
    return latest


def _public(revision: Any) -> dict[str, Any]:
    return {"artifact_id": revision.artifact_id, "version": revision.version, **revision.content}


__all__ = ["accept", "defaults", "export_docx", "get_proposal", "save_proposal"]
