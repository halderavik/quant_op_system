"""Project business routes: proposals, client sign-off, and data deliveries."""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.engines.proposal import ProposalInputs
from app.repositories.records import ProjectRepository

router = APIRouter()


# ---------------------------------------------------------------- proposals


class ProposalIn(BaseModel):
    """Proposal inputs, and the proposal to update."""

    inputs: ProposalInputs
    artifact_id: str | None = None


class AcceptIn(BaseModel):
    """Who accepted the proposal for the client."""

    accepted_by: str = Field(min_length=1, max_length=120)


@router.get("/projects/{project_id}/proposal")
def proposal_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """The latest proposal (or null), and inputs pre-filled from the project."""
    from app.services.proposal_run import defaults, get_proposal

    ProjectRepository(db).get(project_id)
    return {"proposal": get_proposal(db, project_id), "defaults": defaults(db, project_id)}


@router.post("/projects/{project_id}/proposal")
def save_proposal_route(project_id: str, body: ProposalIn, db: Session = Depends(get_db)) -> dict:
    """Work out the tasks, timeline and price, and save the proposal as a draft."""
    from app.services.proposal_run import save_proposal

    ProjectRepository(db).get(project_id)
    return save_proposal(db, project_id, body.inputs, body.artifact_id)


@router.post("/projects/{project_id}/proposal/{artifact_id}/accept")
def accept_proposal_route(
    project_id: str, artifact_id: str, body: AcceptIn, db: Session = Depends(get_db)
) -> dict:
    """Record the client's acceptance and set the project up from the proposal."""
    from app.services.proposal_run import accept

    return accept(db, project_id, artifact_id, body.accepted_by)


@router.post("/projects/{project_id}/proposal/{artifact_id}/export")
def export_proposal_route(
    project_id: str, artifact_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """The proposal as a Word document."""
    from app.services.proposal_run import export_docx

    return {"file_id": export_docx(db, request.app.state.storage, project_id, artifact_id)}


# ---------------------------------------------------------------- sign-off


class SignoffRequestIn(BaseModel):
    """Ask for sign-off on a stage."""

    reviewer: str = Field(default="", max_length=120)
    due: str = Field(default="", max_length=10)
    note: str = Field(default="", max_length=4000)


class CommentIn(BaseModel):
    """A comment on the version under review."""

    author: str = Field(default="", max_length=120)
    text: str = Field(min_length=1, max_length=4000)
    anchor: str = Field(default="", max_length=80)


class DecisionIn(BaseModel):
    """The client's decision."""

    outcome: str
    decided_by: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=4000)


@router.get("/projects/{project_id}/signoff")
def signoff_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """Every sign-off stage and its state."""
    from app.services.signoff import status

    ProjectRepository(db).get(project_id)
    return status(db, project_id)


@router.post("/projects/{project_id}/signoff/{stage}/request")
def signoff_request_route(
    project_id: str, stage: str, body: SignoffRequestIn, db: Session = Depends(get_db)
) -> dict:
    """Ask for sign-off on the current version of a stage's output."""
    from app.services.signoff import request

    return request(db, project_id, stage, body.reviewer, body.due, body.note)


@router.post("/projects/{project_id}/signoff/{stage}/comments")
def signoff_comment_route(
    project_id: str, stage: str, body: CommentIn, db: Session = Depends(get_db)
) -> dict:
    """Add a comment tied to the version under review."""
    from app.services.signoff import comment

    return comment(db, project_id, stage, body.author, body.text, body.anchor)


@router.post("/projects/{project_id}/signoff/{stage}/decision")
def signoff_decision_route(
    project_id: str, stage: str, body: DecisionIn, db: Session = Depends(get_db)
) -> dict:
    """Record approval or a request for changes."""
    from app.services.signoff import decide

    return decide(db, project_id, stage, body.outcome, body.decided_by, body.note)


# ---------------------------------------------------------------- data deliveries


class DeliveryIn(BaseModel):
    """Who receives the data, why, and in what form."""

    recipient: str = Field(min_length=1, max_length=200)
    purpose: str = Field(default="", max_length=500)
    keep_linkage: bool = False
    file_format: str = "sav"
    delivered_by: str = Field(default="", max_length=120)


@router.get("/projects/{project_id}/deliveries")
def deliveries_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """The project's delivery log, newest first."""
    from app.services.data_delivery import delivery_log

    ProjectRepository(db).get(project_id)
    return {"deliveries": delivery_log(db, project_id)}


@router.get("/projects/{project_id}/deliveries/scan")
def delivery_scan_route(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    """What a delivery of the active dataset would remove."""
    from app.services.data_delivery import scan_project

    return scan_project(db, request.app.state.storage, project_id)


@router.post("/projects/{project_id}/deliveries", status_code=201)
def deliver_route(
    project_id: str, body: DeliveryIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Write a scrubbed copy of the active dataset and log the delivery."""
    from app.services.data_delivery import deliver

    return deliver(
        db,
        request.app.state.storage,
        project_id,
        recipient=body.recipient,
        purpose=body.purpose,
        keep_linkage=body.keep_linkage,
        file_format=body.file_format,
        delivered_by=body.delivered_by,
    )
