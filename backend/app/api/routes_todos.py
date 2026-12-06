"""Programmer to-do, XML comparison, and logic test routes for the Decipher survey."""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repositories.records import ProjectRepository

router = APIRouter()


class TodoIds(BaseModel):
    """The to-dos an action applies to."""

    ids: list[str] = Field(min_length=1, max_length=500)


class MarkTodos(TodoIds):
    """Mark to-dos done, or reopen them."""

    done: bool = True


class ReferenceXml(BaseModel):
    """Survey XML to compare with; it is not stored."""

    xml: str = Field(min_length=1)


@router.get("/projects/{project_id}/decipher/todos")
def list_todos_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """List the programmer to-dos of the latest questionnaire.

    Args:
        project_id: Project id.
        db: Session.

    Returns:
        To-do rows, counts, and whether the saved XML is out of date.
    """
    from app.services.programmer_todos import list_todos

    ProjectRepository(db).get(project_id)
    return list_todos(db, project_id)


@router.post("/projects/{project_id}/decipher/todos/mark")
def mark_todos_route(
    project_id: str, body: MarkTodos, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Mark to-dos done or reopen them, then rebuild the XML without uploading.

    Args:
        project_id: Project id.
        body: To-do ids and the done flag.
        request: Current request.
        db: Session.

    Returns:
        The new to-do list and a summary.
    """
    from app.services.programmer_todos import mark_todos

    ProjectRepository(db).get(project_id)
    return mark_todos(
        db, request.app.state.storage, request.app.state.settings, project_id, body.ids, body.done
    )


@router.post("/projects/{project_id}/decipher/todos/fix")
async def fix_todos_route(
    project_id: str, body: TodoIds, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Fix question to-dos with the AI planner, check them with the reviewer, rebuild the XML.

    Args:
        project_id: Project id.
        body: To-do ids.
        request: Current request.
        db: Session.

    Returns:
        The new to-do list, how many were fixed, and a summary.
    """
    from app.services.programmer_todos import fix_todos

    ProjectRepository(db).get(project_id)
    return await fix_todos(
        db, request.app.state.storage, request.app.state.settings, project_id, body.ids
    )


@router.post("/projects/{project_id}/decipher/replan")
async def replan_route(project_id: str, request: Request, db: Session = Depends(get_db)) -> dict:
    """Plan every question's logic again with the latest rules, then rebuild the XML.

    Args:
        project_id: Project id.
        request: Current request.
        db: Session.

    Returns:
        The new to-do list, open counts before and after, and a summary.
    """
    from app.services.programmer_todos import replan_all

    ProjectRepository(db).get(project_id)
    return await replan_all(db, request.app.state.storage, request.app.state.settings, project_id)


@router.post("/projects/{project_id}/decipher/compare")
def compare_xml_route(project_id: str, body: ReferenceXml, db: Session = Depends(get_db)) -> dict:
    """Compare the generated XML with an edited or reference XML, question by question.

    Args:
        project_id: Project id.
        body: Reference XML.
        db: Session.

    Returns:
        Match scores and one row per question with both XML snippets and the checks.
    """
    from app.services.xml_compare import compare_with_reference

    ProjectRepository(db).get(project_id)
    return compare_with_reference(db, project_id, body.xml)


class LogicQaIn(BaseModel):
    """How many respondents to simulate."""

    respondents: int = Field(default=400, ge=50, le=2000)


@router.post("/projects/{project_id}/decipher/qa")
def logic_qa_route(project_id: str, body: LogicQaIn, db: Session = Depends(get_db)) -> dict:
    """Simulate respondents through the survey XML and check every base and terminate.

    Args:
        project_id: Project id.
        body: Respondent count.
        db: Session.

    Returns:
        Agreement, issues with example answers, per-question counts, and warnings.
    """
    from app.services.logic_qa_run import logic_qa

    ProjectRepository(db).get(project_id)
    return logic_qa(db, project_id, body.respondents)


class LiveRespondentsIn(BaseModel):
    """How many random respondents to take through the live survey."""

    respondents: int = Field(default=5, ge=1, le=20)


@router.post("/projects/{project_id}/decipher/live-respondents")
async def live_respondents_route(
    project_id: str, body: LiveRespondentsIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Take random respondents through the uploaded test survey and replay them offline.

    Args:
        project_id: Project id.
        body: Respondent count.
        request: Current request.
        db: Session.

    Returns:
        Per respondent the live and offline paths and endings, and screenshot file ids.
    """
    from app.services.live_respondent import live_respondents

    ProjectRepository(db).get(project_id)
    return await live_respondents(db, request.app.state.storage, project_id, body.respondents)


class RequestIn(BaseModel):
    """A special case for the programmer: the researcher's words, or chosen to-dos."""

    text: str = Field(default="", max_length=4000)
    questions: list[str] = Field(default_factory=list, max_length=40)
    todo_ids: list[str] = Field(default_factory=list, max_length=20)


@router.get("/projects/{project_id}/decipher/requests")
def list_requests_route(project_id: str, db: Session = Depends(get_db)) -> dict:
    """List the special cases asked of the programmer, with their checks run on the current XML.

    Args:
        project_id: Project id.
        db: Session.

    Returns:
        Requests (newest first) with check results, and counts by status.
    """
    from app.services.programming_requests import list_requests

    ProjectRepository(db).get(project_id)
    return list_requests(db, project_id)


@router.post("/projects/{project_id}/decipher/requests")
async def add_request_route(
    project_id: str, body: RequestIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Build a special case into the survey and test the build against it.

    Args:
        project_id: Project id.
        body: The request text, or the to-dos to build as special cases.
        request: Current request.
        db: Session.

    Returns:
        The request with its checks and results, the listing, and a summary.
    """
    from app.services.programming_requests import requests_from_todos, run_request

    ProjectRepository(db).get(project_id)
    text, questions, source = body.text, body.questions, "panel"
    if body.todo_ids:
        text, questions = requests_from_todos(db, project_id, body.todo_ids)
        source = "todo"
    return await run_request(
        db,
        request.app.state.storage,
        request.app.state.settings,
        project_id,
        text,
        source=source,
        questions=questions,
    )


@router.delete("/projects/{project_id}/decipher/requests/{request_id}")
def remove_request_route(
    project_id: str, request_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Take a special case and its custom code out of the survey, and rebuild the XML.

    Args:
        project_id: Project id.
        request_id: Request id.
        request: Current request.
        db: Session.

    Returns:
        The listing and a summary.
    """
    from app.services.programming_requests import remove_request

    ProjectRepository(db).get(project_id)
    return remove_request(
        db, request.app.state.storage, request.app.state.settings, project_id, request_id
    )


@router.post("/projects/{project_id}/decipher/requests/{request_id}/live")
async def live_check_route(
    project_id: str, request_id: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Run a request's look-and-feel checks on the uploaded test survey in a browser.

    Args:
        project_id: Project id.
        request_id: Request id.
        request: Current request.
        db: Session.

    Returns:
        The request with its live results, and the screenshots taken.
    """
    from app.services.live_style_check import check_live

    ProjectRepository(db).get(project_id)
    return await check_live(
        db, request.app.state.storage, request.app.state.settings, project_id, request_id
    )
