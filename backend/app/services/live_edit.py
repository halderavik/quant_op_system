"""Whether the project's Decipher survey is live, and what an upload would change for its data."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.engines.live_edit_check import EditReport, check_live_edit, live_state
from app.errors import AppError
from app.repositories.records import ArtifactRepository

LIVE_STATES = {"live", "closed"}
_STATUS = {"1": "terminated", "2": "over_quota", "3": "completed", "4": "partial"}


def live_status(settings: Settings, survey_path: str) -> dict[str, Any]:
    """The deployed survey's state, its respondents by status, and its survey.xml.

    A survey is live when Decipher runs it in the live or closed state; respondents taken
    while it was in testing are counted but do not make it live.
    """
    from app.services.decipher_data import DecipherDataClient

    client = DecipherDataClient(settings)
    try:
        xml = client.survey_xml(survey_path)
    except AppError as exc:
        return {"live": False, "state": "", "respondents": {}, "xml": "", "note": exc.message}
    state = live_state(xml)
    try:
        counts = Counter(
            _STATUS.get(str(row.get("status")), "other") for row in client.rows(survey_path)
        )
    except AppError:
        counts = Counter()
    return {
        "live": state in LIVE_STATES,
        "state": state,
        "respondents": dict(counts),
        "xml": xml,
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def live_check(db: Session, project_id: str, settings: Settings | None = None) -> dict[str, Any]:
    """What uploading the saved build would do to the live survey's data.

    Returns:
        ``live`` and the survey's state and respondent counts; for a live survey the edit
        report (block, warn, safe and a change log for the client).
    """
    from app.services.decipher_program import _stored_path

    active = settings or get_settings()
    survey = ArtifactRepository(db).latest_of_type(project_id, "decipher_survey")
    content = (survey.content or {}) if survey is not None else {}
    if not content.get("xml"):
        raise AppError("Nothing has been programmed yet.", "clarification_needed")
    path = _stored_path(content)
    if not path or not active.decipher_api_key.strip():
        return {"live": False, "state": "", "respondents": {}, "report": None}
    status = live_status(active, path)
    report = check_live_edit(status["xml"], content["xml"]).plain() if status["live"] else None
    return {**{k: v for k, v in status.items() if k != "xml"}, "path": path, "report": report}


def blocked_message(report: EditReport) -> str:
    """Why an upload to a live survey was stopped, and what to do."""
    first = "; ".join(change.message for change in report.blocked[:3])
    more = len(report.blocked) - 3
    return (
        f"The survey is live and this update would damage data already collected: {first}"
        + (f" (and {more} more)" if more > 0 else "")
        + ". Repair the changes, or upload with them overridden."
    )


__all__ = ["LIVE_STATES", "blocked_message", "live_check", "live_status"]
