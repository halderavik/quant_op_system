"""Replay benchmark: rerun past agent work under a policy and score it against what people accepted.

A change to prompts, models, or learned rules is only an improvement if it would
have saved people corrections on real work. A replay answers that before the change
reaches anyone: each **case** is a piece of past work with the agent's input and the
version a person accepted. The agent runs again on the input under the policy being
tested, and the result is scored by how many corrections it would still need.

Suites:

* ``programming_plan``: turning a questionnaire's written instructions into survey
  logic. The input is the questionnaire just before the planner ran; the accepted
  version is the final one of the planner draft's episode, once the project went on
  to be programmed in Decipher or a person reacted to the draft. Corrections are the
  logic changes ``correction_pairs`` finds (the same measure as the learned rules).

Policies are plain dicts: ``{"lessons": "active" | "none", "models": {role: model id}}``.
A rule learned from a case's own project is never shown on that case, so a replay
cannot score well by remembering the answer.
"""

import hashlib
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.learning.lessons import correction_pairs
from app.learning.provenance import start_trace
from app.learning.reward import episodes_for
from app.models.tables import Artifact, ArtifactRevision, ProgrammingLesson, ReplayRun, utcnow
from app.schemas.questionnaire import Questionnaire
from app.util import new_id

logger = logging.getLogger(__name__)

SUITES = ("programming_plan",)
PLANNER = "decipher_planner"
POLICIES: dict[str, dict[str, Any]] = {
    "current": {"lessons": "active"},
    "no_lessons": {"lessons": "none"},
}


# ------------------------------------------------------------------ cases


def split_of(artifact_id: str) -> str:
    """A fixed split per artifact: one in five is kept for tuning, the rest held out."""
    bucket = int(hashlib.sha256(artifact_id.encode("utf-8")).hexdigest(), 16) % 5
    return "tuning" if bucket == 0 else "holdout"


def programming_cases(db: Session, split: str = "all") -> list[dict[str, Any]]:
    """Past programming plans that a person went on to accept.

    Args:
        db: Session.
        split: ``all``, ``holdout``, or ``tuning``.

    Returns:
        Cases with project, artifact, input version, draft version, and accepted version.
    """
    programmed = set(
        db.scalars(select(Artifact.project_id).where(Artifact.type == "decipher_survey"))
    )
    cases = []
    for artifact in db.scalars(select(Artifact).where(Artifact.type == "questionnaire")):
        if split != "all" and split_of(artifact.id) != split:
            continue
        for episode in episodes_for(db, artifact):
            if episode["drafted_by"] != PLANNER or episode["draft_version"] < 2:
                continue
            if not (episode["observed"] or artifact.project_id in programmed):
                continue
            cases.append(
                {
                    "id": f"{artifact.id}:{episode['draft_version']}",
                    "project_id": artifact.project_id,
                    "artifact_id": artifact.id,
                    "input_version": episode["draft_version"] - 1,
                    "draft_version": episode["draft_version"],
                    "accepted_version": episode["final_version"],
                }
            )
    return cases


def _content(db: Session, artifact_id: str, version: int) -> dict[str, Any]:
    row = db.scalar(
        select(ArtifactRevision).where(
            ArtifactRevision.artifact_id == artifact_id, ArtifactRevision.version == version
        )
    )
    return dict(row.content or {}) if row else {}


def logic_corrections(candidate: Questionnaire, accepted: Questionnaire) -> int:
    """Logic changes a person would still make to ``candidate`` to reach ``accepted``."""
    return sum(
        1 for pair in correction_pairs(candidate, accepted) if pair["stage"] == "programming"
    )


# ------------------------------------------------------------------ policies


def resolve_policy(name: str, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """A named policy with any overrides applied."""
    policy = dict(POLICIES.get(name, {"lessons": "active"}))
    policy.update(overrides or {})
    if policy.get("lessons") not in ("active", "none"):
        policy["lessons"] = "active"
    return policy


def policy_lessons(db: Session, policy: dict[str, Any], project_id: str) -> list[dict[str, Any]]:
    """Active programming rules under a policy, without those learned from ``project_id``."""
    if policy.get("lessons") == "none":
        return []
    from app.learning.lessons import active_lessons

    own = set(
        db.scalars(
            select(ProgrammingLesson.id).where(ProgrammingLesson.source_project_id == project_id)
        )
    )
    return [lesson for lesson in active_lessons(db) if lesson["id"] not in own]


def policy_settings(settings: Settings, policy: dict[str, Any]) -> Settings:
    """Settings with the policy's model ids in place of the configured ones."""
    models = policy.get("models") or {}
    update = {
        f"model_{role}": model
        for role, model in models.items()
        if hasattr(settings, f"model_{role}")
    }
    return settings.model_copy(update=update) if update else settings


# ------------------------------------------------------------------ running

Planner = Callable[..., Any]


async def _default_planner(
    settings: Settings, document: Questionnaire, lessons: list[dict]
) -> Questionnaire:
    from app.services.program_review import build_reviewed_program

    planned, _program, _fixed = await build_reviewed_program(
        settings, document, session_id="", on_stage=lambda _message: None, lessons=lessons
    )
    return planned


def create_run(
    db: Session, suite: str, policy_name: str, policy: dict[str, Any], split: str
) -> ReplayRun:
    """Queue one replay run."""
    run = ReplayRun(
        id=new_id(),
        suite=suite,
        policy_name=policy_name,
        policy=policy,
        status="queued",
        split=split,
    )
    db.add(run)
    db.flush()
    return run


async def execute_run(
    session_factory: sessionmaker,
    settings: Settings,
    run_id: str,
    *,
    planner: Planner | None = None,
    limit: int | None = None,
) -> None:
    """Replay every case of a run and store per-case scores and a summary.

    Args:
        session_factory: Session factory; the database is released during model calls.
        settings: Application settings.
        run_id: Replay run id.
        planner: The agent step to replay; tests pass a stand-in.
        limit: Most cases to replay.
    """
    plan = planner or _default_planner
    db: Session = session_factory()
    try:
        run = db.get(ReplayRun, run_id)
        if run is None:
            return
        run.status = "running"
        run.updated_at = utcnow()
        cases = programming_cases(db, run.split)[: limit or None]
        policy = dict(run.policy or {})
        db.commit()
        active = policy_settings(settings, policy)
        results = []
        for case in cases:
            results.append(await _replay_case(db, active, plan, policy, case))
            run = db.get(ReplayRun, run_id)
            run.cases = list(results)
            run.updated_at = utcnow()
            db.commit()
        run = db.get(ReplayRun, run_id)
        run.summary = summarize_run(results)
        run.status = "completed"
        run.updated_at = utcnow()
        db.commit()
    except Exception as exc:  # noqa: BLE001 - a failed replay is reported on its row
        logger.exception("Replay run %s failed", run_id)
        db.rollback()
        run = db.get(ReplayRun, run_id)
        if run is not None:
            run.status = "failed"
            run.error = str(exc)[:2000]
            run.updated_at = utcnow()
            db.commit()
    finally:
        db.close()


async def _replay_case(
    db: Session, settings: Settings, plan: Planner, policy: dict[str, Any], case: dict[str, Any]
) -> dict[str, Any]:
    """Run one case and score it against the accepted version and the original draft."""
    try:
        source = Questionnaire.model_validate(
            _content(db, case["artifact_id"], case["input_version"])
        )
        draft = Questionnaire.model_validate(
            _content(db, case["artifact_id"], case["draft_version"])
        )
        accepted = Questionnaire.model_validate(
            _content(db, case["artifact_id"], case["accepted_version"])
        )
        lessons = policy_lessons(db, policy, case["project_id"])
        db.commit()  # Reason: release the SQLite write lock while the model works.
        trace = start_trace(None, replay=case["id"])
        candidate = await plan(settings, source, lessons)
        questions = max(len(accepted.questions), 1)
        historical = logic_corrections(draft, accepted)
        replayed = logic_corrections(candidate, accepted)
        return {
            **case,
            "status": "scored",
            "questions": len(accepted.questions),
            "lessons_shown": len(trace["lessons"]),
            "historical_corrections": historical,
            "replay_corrections": replayed,
            "historical_per_question": round(historical / questions, 4),
            "replay_per_question": round(replayed / questions, 4),
        }
    except Exception as exc:  # noqa: BLE001 - one bad case must not stop the run
        logger.exception("Replay case %s failed", case["id"])
        return {**case, "status": "failed", "error": str(exc)[:500]}


def summarize_run(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals for a run: corrections still needed now versus when the work was first done."""
    scored = [item for item in results if item.get("status") == "scored"]
    if not scored:
        return {"cases": len(results), "scored": 0}
    replay = sum(item["replay_corrections"] for item in scored)
    historical = sum(item["historical_corrections"] for item in scored)
    questions = sum(max(item["questions"], 1) for item in scored)
    return {
        "cases": len(results),
        "scored": len(scored),
        "failed": len(results) - len(scored),
        "replay_corrections": replay,
        "historical_corrections": historical,
        "replay_per_question": round(replay / questions, 4),
        "historical_per_question": round(historical / questions, 4),
        "better": sum(
            1 for item in scored if item["replay_corrections"] < item["historical_corrections"]
        ),
        "worse": sum(
            1 for item in scored if item["replay_corrections"] > item["historical_corrections"]
        ),
        "same": sum(
            1 for item in scored if item["replay_corrections"] == item["historical_corrections"]
        ),
    }


def compare_runs(baseline: ReplayRun, candidate: ReplayRun) -> dict[str, Any]:
    """Case-by-case comparison of two runs of the same suite, on the cases both scored."""
    first = {item["id"]: item for item in baseline.cases or [] if item.get("status") == "scored"}
    second = {item["id"]: item for item in candidate.cases or [] if item.get("status") == "scored"}
    shared = sorted(first.keys() & second.keys())
    deltas = [
        second[key]["replay_corrections"] - first[key]["replay_corrections"] for key in shared
    ]
    return {
        "baseline": baseline.id,
        "candidate": candidate.id,
        "shared_cases": len(shared),
        "baseline_corrections": sum(first[key]["replay_corrections"] for key in shared),
        "candidate_corrections": sum(second[key]["replay_corrections"] for key in shared),
        "candidate_better": sum(1 for delta in deltas if delta < 0),
        "candidate_worse": sum(1 for delta in deltas if delta > 0),
        "per_case": [
            {"id": key, "delta": delta} for key, delta in zip(shared, deltas, strict=True)
        ],
    }


def run_payload(run: ReplayRun, include_cases: bool = False) -> dict[str, Any]:
    """API shape of a replay run."""
    payload = {
        "id": run.id,
        "suite": run.suite,
        "policy_name": run.policy_name,
        "policy": run.policy,
        "status": run.status,
        "split": run.split,
        "summary": run.summary,
        "error": run.error,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
    }
    if include_cases:
        payload["cases"] = run.cases
    return payload
