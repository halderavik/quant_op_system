"""Client sign-off: approval steps for the questionnaire, test link, tab spec and report.

Each stage points at one output. A sign-off request is tied to the exact version
under review; comments are tied to the version they were made on (and optionally a
question or slide); the decision records who decided, when, and on which version.
If a newer version is saved after approval, the stage shows that the approval is
out of date until the new version is signed off.

The whole history is one ``signoff`` artifact, saved as a new version on every
change, so nothing is edited in place.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.errors import AppError
from app.repositories.records import ArtifactRepository

ARTIFACT = "signoff"
STAGES: dict[str, dict[str, str]] = {
    "questionnaire": {"label": "Questionnaire", "artifact_type": "questionnaire"},
    "test_link": {"label": "Test link", "artifact_type": "decipher_survey"},
    "tabspec": {"label": "Tab spec", "artifact_type": "tabspec"},
    "report": {"label": "Report", "artifact_type": "report"},
}
DECISIONS = {"approved", "changes_requested"}


def status(db: Session, project_id: str) -> dict[str, Any]:
    """Every stage with its output, current version, and sign-off state.

    States: ``not_ready`` (no output yet), ``not_requested``, ``pending``,
    ``approved``, ``approved_outdated`` (a newer version exists), and
    ``changes_requested``.

    Args:
        db: Session.
        project_id: Project id.

    Returns:
        One row per stage, in workflow order, with its comments and history.
    """
    log = _log(db, project_id)
    rows = []
    for stage, info in STAGES.items():
        current = ArtifactRepository(db).latest_of_type(project_id, info["artifact_type"])
        entry = log.get(stage) or {}
        decision = entry.get("decision") or {}
        if current is None:
            state = "not_ready"
        elif not entry.get("requested_version"):
            state = "not_requested"
        elif decision.get("outcome") == "approved":
            state = (
                "approved" if decision.get("version") == current.version else "approved_outdated"
            )
        elif decision.get("outcome") == "changes_requested":
            state = "changes_requested"
        elif entry["requested_version"] != current.version:
            state = "request_outdated"  # a newer version was saved while waiting
        else:
            state = "pending"
        content = (current.content or {}) if current is not None else {}
        rows.append(
            {
                "stage": stage,
                "label": info["label"],
                "artifact_id": current.artifact_id if current is not None else None,
                "current_version": current.version if current is not None else None,
                "title": str(content.get("title") or content.get("name") or info["label"]),
                "test_link": content.get("survey_url") if stage == "test_link" else None,
                "state": state,
                "requested_version": entry.get("requested_version"),
                "requested_at": entry.get("requested_at"),
                "reviewer": entry.get("reviewer", ""),
                "due": entry.get("due", ""),
                "decision": decision or None,
                "comments": entry.get("comments", []),
                "history": entry.get("history", []),
            }
        )
    return {"stages": rows}


def request(
    db: Session, project_id: str, stage: str, reviewer: str = "", due: str = "", note: str = ""
) -> dict[str, Any]:
    """Ask for sign-off on the current version of a stage's output.

    Args:
        db: Session.
        project_id: Project id.
        stage: Stage key.
        reviewer: Who is asked to sign off.
        due: Date the decision is wanted by (YYYY-MM-DD), optional.
        note: Message to the reviewer, kept with the request.

    Returns:
        The updated status.
    """
    current = _current(db, project_id, stage)
    log = _log(db, project_id)
    entry = log.get(stage) or {"comments": [], "history": []}
    if entry.get("requested_version") and entry.get("decision"):
        entry["history"].append(
            {"requested_version": entry["requested_version"], "decision": entry["decision"]}
        )
    entry.update(
        {
            "requested_version": current.version,
            "requested_at": _now(),
            "reviewer": reviewer.strip()[:120],
            "due": due.strip()[:10],
            "decision": None,
        }
    )
    if note.strip():
        entry["comments"].append(_comment(current.version, reviewer or "Research team", note, ""))
    log[stage] = entry
    _save(db, project_id, log)
    return status(db, project_id)


def comment(
    db: Session, project_id: str, stage: str, author: str, text: str, anchor: str = ""
) -> dict[str, Any]:
    """Add a comment on the version currently under review.

    Args:
        db: Session.
        project_id: Project id.
        stage: Stage key.
        author: Who made the comment.
        text: The comment.
        anchor: What it is about, such as a question id or slide number (optional).

    Returns:
        The updated status.
    """
    if not text.strip():
        raise AppError("Write the comment first.", "bad_request", 400)
    current = _current(db, project_id, stage)
    log = _log(db, project_id)
    entry = log.get(stage) or {"comments": [], "history": []}
    entry["comments"].append(_comment(current.version, author, text, anchor))
    log[stage] = entry
    _save(db, project_id, log)
    return status(db, project_id)


def decide(
    db: Session, project_id: str, stage: str, outcome: str, decided_by: str, note: str = ""
) -> dict[str, Any]:
    """Record the client's decision on the requested version.

    Args:
        db: Session.
        project_id: Project id.
        stage: Stage key.
        outcome: ``approved`` or ``changes_requested``.
        decided_by: Who decided (the client's name).
        note: Reason or conditions, kept as a comment.

    Returns:
        The updated status.
    """
    if outcome not in DECISIONS:
        raise AppError("Decide approved or changes_requested.", "bad_request", 400)
    if not decided_by.strip():
        raise AppError("Give the name of the person who decided.", "bad_request", 400)
    current = _current(db, project_id, stage)
    log = _log(db, project_id)
    entry = log.get(stage)
    if not entry or not entry.get("requested_version"):
        raise AppError("Ask for sign-off before recording a decision.", "bad_request", 400)
    if entry["requested_version"] != current.version:
        raise AppError(
            f"Version {current.version} was saved after sign-off was requested on version "
            f"{entry['requested_version']}. Ask for sign-off on the new version first.",
            "conflict",
            409,
        )
    entry["decision"] = {
        "outcome": outcome,
        "by": decided_by.strip()[:120],
        "at": _now(),
        "version": current.version,
    }
    if note.strip():
        entry.setdefault("comments", []).append(_comment(current.version, decided_by, note, ""))
    log[stage] = entry
    _save(db, project_id, log)
    return status(db, project_id)


def _current(db: Session, project_id: str, stage: str) -> Any:
    if stage not in STAGES:
        raise AppError("Unknown sign-off stage.", "bad_request", 400)
    current = ArtifactRepository(db).latest_of_type(project_id, STAGES[stage]["artifact_type"])
    if current is None:
        raise AppError(
            f"There is no {STAGES[stage]['label'].lower()} to sign off yet.", "not_found", 404
        )
    return current


def _comment(version: int, author: str, text: str, anchor: str) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex[:10],
        "at": _now(),
        "author": (author or "Research team").strip()[:120],
        "version": version,
        "anchor": anchor.strip()[:80],
        "text": text.strip()[:4000],
    }


def _log(db: Session, project_id: str) -> dict[str, Any]:
    latest = ArtifactRepository(db).latest_of_type(project_id, ARTIFACT)
    return dict((latest.content or {}).get("stages") or {}) if latest else {}


def _save(db: Session, project_id: str, log: dict[str, Any]) -> None:
    existing = ArtifactRepository(db).latest_of_type(project_id, ARTIFACT)
    ArtifactRepository(db).create(
        project_id=project_id,
        artifact_type=ARTIFACT,
        name="Client sign-off",
        content={"stages": log},
        content_schema="signoff/1",
        created_by="signoff",
        validation_status="passed",
        artifact_id=existing.artifact_id if existing is not None else None,
        expected_version=existing.version if existing is not None else None,
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


__all__ = ["DECISIONS", "STAGES", "comment", "decide", "request", "status"]
