"""Run the tests generated from the plan against the survey's current XML."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.engines.decipher import compile_decipher
from app.engines.plan_tests import COVERAGE_RESPONDENTS, run_plan_tests
from app.errors import AppError
from app.repositories.records import ArtifactRepository
from app.schemas.decipher import DecipherProgram
from app.schemas.questionnaire import Questionnaire


def plan_test_report(
    db: Session, project_id: str, respondents: int = COVERAGE_RESPONDENTS
) -> dict[str, Any]:
    """Generated checks and a coverage run on the XML that would go to Decipher.

    The stored XML is tested when there is one (it may hold changes made after it was
    programmed); otherwise the questionnaire is compiled first.

    Args:
        db: Session.
        project_id: Project id.
        respondents: Random respondents for the coverage run (20 to 1000).

    Returns:
        The test report (checks, coverage, requests, reminder, summary).
    """
    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError("Import the questionnaire first.", "clarification_needed", 400)
    document = Questionnaire.model_validate(current.content)
    program, stored = current_program(db, project_id, document)
    report = run_plan_tests(document, program, max(20, min(respondents, 1000)))
    report["tested"] = "stored XML" if stored else "compiled questionnaire"
    return report


def current_program(
    db: Session, project_id: str, document: Questionnaire
) -> tuple[DecipherProgram, bool]:
    """The stored survey (True), or the questionnaire compiled when none is stored (False)."""
    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    if survey is not None and isinstance(survey.content, dict) and survey.content.get("xml"):
        try:
            program = DecipherProgram.model_validate(survey.content)
        except ValueError:
            program = None
        if program is not None:
            return program, True
    from app.services.choice_designs import designs_for

    return compile_decipher(document, designs_for(db, project_id)), False


async def live_plan_tests(
    db: Session, project_id: str, limit: int = 12, settings: Any = None
) -> dict[str, Any]:
    """Take the generated checks' respondents through the uploaded test survey.

    Live answers are read back the way the live respondent runner reads them (the pages
    a respondent saw and how they ended); test completes count toward least-fill quotas.

    Args:
        db: Session.
        project_id: Project id.
        limit: Most checks to run live (1 to 30), in order.
        settings: Server settings; with a Decipher key, stored values (a segment, a
            looked-up region) are checked in the respondent's data record.

    Returns:
        Results per check, the reset reminder and a summary.
    """
    from urllib.parse import urlparse

    from app.engines.plan_tests import RESET_REMINDER, plan_checks
    from app.services.live_respondent import data_reader, labels_from_content, run_live_checks

    repo = ArtifactRepository(db)
    survey = repo.latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey is not None else {}
    url = content.get("survey_url") or ""
    if not url or not content.get("xml"):
        raise AppError("Upload the survey to Decipher first.", "not_uploaded", 400)
    if urlparse(url).scheme != "https":
        raise AppError("The survey link is not an https address.", "bad_request", 400)
    current = repo.latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError("Import the questionnaire first.", "clarification_needed", 400)
    document = Questionnaire.model_validate(current.content)
    checks = plan_checks(document)[: max(1, min(limit, 30))]
    if not checks:
        return {"checks": [], "reminder": RESET_REMINDER, "summary": "No generated checks to run."}
    labels = labels_from_content(document, content)
    db.commit()
    results, _ = await run_live_checks(
        url,
        content["xml"],
        checks,
        labels,
        files=content.get("data_files") or {},
        read_rows=data_reader(settings, url),
    )
    passed = sum(1 for result in results if result.status == "passed")
    return {
        "checks": [
            {"name": check.name, "status": result.status, "detail": result.detail}
            for check, result in zip(checks, results, strict=False)
        ],
        "reminder": RESET_REMINDER,
        "summary": f"Live: {passed} of {len(results)} generated checks passed. {RESET_REMINDER}",
    }


def build_outputs(
    db: Session, storage: Any, project_id: str, respondents: int = COVERAGE_RESPONDENTS
) -> dict[str, Any]:
    """Test the survey, then write the client summary PDF and the accuracy report.

    Args:
        db: Session.
        storage: Storage service.
        project_id: Project id.
        respondents: Random respondents for the coverage run.

    Returns:
        File ids of both documents, and the test summary.
    """
    from app.engines.package_report import accuracy_report, client_summary_pdf
    from app.services.stored_files import _write_export

    current = ArtifactRepository(db).latest_of_type(project_id, "questionnaire")
    if current is None:
        raise AppError("Import the questionnaire first.", "clarification_needed", 400)
    document = Questionnaire.model_validate(current.content)
    program, _stored = current_program(db, project_id, document)
    tests = run_plan_tests(document, program, max(20, min(respondents, 1000)))
    stem = "".join(ch if ch.isalnum() else "_" for ch in document.title)[:60].strip("_") or "survey"
    summary_id = _write_export(
        db,
        storage,
        project_id,
        f"{stem}_programming_summary.pdf",
        client_summary_pdf(document, program, tests),
        "application/pdf",
    )
    report_id = _write_export(
        db,
        storage,
        project_id,
        f"{stem}_accuracy_report.md",
        accuracy_report(document, program, tests).encode("utf-8"),
        "text/markdown",
    )
    db.commit()
    return {"client_summary": summary_id, "accuracy_report": report_id, "summary": tests["summary"]}


__all__ = ["build_outputs", "current_program", "live_plan_tests", "plan_test_report"]
