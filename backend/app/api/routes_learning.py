"""Ratings, captured learning events, correction cost, provenance, and replay runs."""

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.errors import AppError
from app.learning.capture import record_feedback
from app.models.tables import Artifact, LearningEvent, ProgrammingLesson

router = APIRouter()


class FeedbackIn(BaseModel):
    """A rating on the latest version of an artifact, with an optional reason."""

    rating: Literal["up", "down"]
    note: str = Field(default="", max_length=2000)


@router.post("/artifacts/{artifact_id}/feedback", status_code=201)
def add_feedback(artifact_id: str, body: FeedbackIn, db: Session = Depends(get_db)) -> dict:
    """Record a helpful or not helpful rating.

    Args:
        artifact_id: Artifact id.
        body: Rating and note.
        db: Session.

    Returns:
        The stored event id, or no id with ``recorded`` false when the project opted out.
    """
    artifact = db.get(Artifact, artifact_id)
    if artifact is None:
        raise AppError("Artifact not found", "not_found", 404)
    event = record_feedback(db, artifact, body.rating, body.note)
    db.commit()
    return {"id": event.id if event else None, "rating": body.rating, "recorded": bool(event)}


@router.get("/projects/{project_id}/learning-events")
def list_learning_events(
    project_id: str, kind: str | None = None, limit: int = 200, db: Session = Depends(get_db)
) -> list[dict]:
    """List captured events for one project, newest first.

    Args:
        project_id: Project id.
        kind: Optional event kind filter.
        limit: Maximum rows, up to 1000.
        db: Session.

    Returns:
        Events.
    """
    query = select(LearningEvent).where(LearningEvent.project_id == project_id)
    if kind:
        query = query.where(LearningEvent.kind == kind)
    rows = db.scalars(
        query.order_by(LearningEvent.created_at.desc()).limit(max(1, min(limit, 1000)))
    ).all()
    return [
        {
            "id": row.id,
            "kind": row.kind,
            "actor": row.actor,
            "artifact_id": row.artifact_id,
            "artifact_type": row.artifact_type,
            "from_version": row.from_version,
            "to_version": row.to_version,
            "instruction": row.instruction,
            "context": row.context,
            "payload": row.payload,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


class LessonStatusIn(BaseModel):
    """Turn a learned programming rule on or off."""

    status: Literal["active", "disabled"]


@router.get("/learning/programming-lessons")
def list_programming_lessons(limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    """Rules learned from corrected survey logic, most-confirmed first.

    Args:
        limit: Maximum rows, up to 1000.
        db: Session.

    Returns:
        Lessons with their rule, example instruction, and how often they were confirmed.
    """
    from app.learning.rules import stats_payload
    from app.models.tables import RuleStats

    rows = db.scalars(
        select(ProgrammingLesson)
        .order_by(ProgrammingLesson.support.desc(), ProgrammingLesson.updated_at.desc())
        .limit(max(1, min(limit, 1000)))
    ).all()
    stats = {row.rule_id: row for row in db.scalars(select(RuleStats))}
    return [
        {
            "id": row.id,
            "status": row.status,
            "stage": row.stage,
            "rule": row.rule,
            "field": row.field,
            "question_type": row.question_type,
            "example_instruction": row.example_instruction,
            "example_before": row.example_before,
            "example_after": row.example_after,
            "support": row.support,
            "updated_at": row.updated_at.isoformat(),
            "attribution": stats_payload(stats.get(row.id)),
        }
        for row in rows
    ]


@router.patch("/learning/programming-lessons/{lesson_id}")
def set_programming_lesson(
    lesson_id: str, body: LessonStatusIn, db: Session = Depends(get_db)
) -> dict:
    """Switch a learned rule off (or back on) when it is wrong.

    Args:
        lesson_id: Lesson id.
        body: New status.
        db: Session.

    Returns:
        The lesson id and status.
    """
    lesson = db.get(ProgrammingLesson, lesson_id)
    if lesson is None:
        raise AppError("Lesson not found", "not_found", 404)
    lesson.status = body.status
    db.commit()
    return {"id": lesson.id, "status": lesson.status}


@router.get("/learning/quality-trend")
def learning_quality_trend(limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    """Per-survey counts over time: parts re-read on import and corrections before programming.

    Args:
        limit: Most recent measurements to return, up to 1000.
        db: Session.

    Returns:
        Measurements, oldest first.
    """
    from app.learning.lessons import quality_trend

    return quality_trend(db, max(1, min(limit, 1000)))


# ------------------------------------------------------------------ correction cost and provenance


@router.get("/learning/episodes")
def list_episodes(
    project_id: str | None = None,
    artifact_type: str | None = None,
    observed_only: bool = False,
    limit: int = 500,
    db: Session = Depends(get_db),
) -> list[dict]:
    """Agent drafts with the correction cost people paid on them, newest first.

    Args:
        project_id: One project, or every project when left out.
        artifact_type: Optional artifact type filter.
        observed_only: Leave out drafts nobody has reacted to yet.
        limit: Maximum rows, up to 5000.
        db: Session.

    Returns:
        Episodes; see ``app.learning.reward``.
    """
    from app.learning.reward import project_episodes

    episodes = [
        episode
        for episode in project_episodes(db, project_id)
        if (not artifact_type or episode["artifact_type"] == artifact_type)
        and (not observed_only or episode["observed"])
    ]
    return list(reversed(episodes))[: max(1, min(limit, 5000))]


@router.get("/learning/correction-cost")
def correction_cost(
    project_id: str | None = None,
    by: Literal["artifact_type", "policy_key", "drafted_by"] = "artifact_type",
    db: Session = Depends(get_db),
) -> dict:
    """Mean correction cost of agent work, overall and per group.

    Args:
        project_id: One project, or every project when left out.
        by: Group by artifact type, policy key, or the agent that drafted.
        db: Session.

    Returns:
        ``overall`` and ``groups``; costs are over drafts a person reacted to.
    """
    from app.learning.reward import project_episodes, summarize

    episodes = project_episodes(db, project_id)
    overall = summarize([{**episode, "scope": "all"} for episode in episodes], by="scope")
    return {
        "overall": overall[0] if overall else None,
        "by": by,
        "groups": summarize(episodes, by=by),
    }


@router.get("/artifacts/{artifact_id}/correction-cost")
def artifact_correction_cost(artifact_id: str, db: Session = Depends(get_db)) -> list[dict]:
    """Every agent draft of one artifact with what people did to it.

    Args:
        artifact_id: Artifact id.
        db: Session.

    Returns:
        Episodes oldest first.
    """
    from app.learning.reward import episodes_for

    artifact = db.get(Artifact, artifact_id)
    if artifact is None:
        raise AppError("Artifact not found", "not_found", 404)
    return episodes_for(db, artifact)


@router.get("/artifacts/{artifact_id}/provenance")
def artifact_provenance(artifact_id: str, db: Session = Depends(get_db)) -> list[dict]:
    """What produced each system-written revision of an artifact: models, prompt hashes, rules.

    Args:
        artifact_id: Artifact id.
        db: Session.

    Returns:
        One row per system revision, oldest first.
    """
    from app.models.tables import ArtifactRevision, RevisionProvenance

    rows = db.execute(
        select(RevisionProvenance, ArtifactRevision.version)
        .join(ArtifactRevision, ArtifactRevision.id == RevisionProvenance.revision_id)
        .where(RevisionProvenance.artifact_id == artifact_id)
        .order_by(ArtifactRevision.version)
    ).all()
    return [
        {
            "version": version,
            "created_by": row.created_by,
            "task_id": row.task_id,
            "policy_key": row.policy_key,
            "policy": row.policy,
            "created_at": row.created_at.isoformat(),
        }
        for row, version in rows
    ]


# ------------------------------------------------------------------ replay benchmark

Split = Literal["all", "holdout", "tuning"]


class ReplayRunIn(BaseModel):
    """Start a replay of past accepted work under a policy."""

    suite: Literal["programming_plan"] = "programming_plan"
    policy_name: str = Field(default="current", max_length=80)
    policy: dict = Field(default_factory=dict)
    split: Split = "all"
    limit: int | None = Field(default=None, ge=1, le=500)


@router.get("/learning/replay-cases")
def list_replay_cases(
    suite: Literal["programming_plan"] = "programming_plan",
    split: Split = "all",
    db: Session = Depends(get_db),
) -> list[dict]:
    """Past work a replay would rerun: the input, the agent's draft, and the accepted version.

    Args:
        suite: Replay suite.
        split: Which cases.
        db: Session.

    Returns:
        Cases.
    """
    from app.learning.replay import programming_cases

    return programming_cases(db, split)


@router.post("/learning/replay-runs", status_code=201)
async def start_replay_run(
    body: ReplayRunIn, request: Request, db: Session = Depends(get_db)
) -> dict:
    """Queue a replay run; it calls the model for every case, so it runs in the background.

    Args:
        body: Suite, policy, split, and case limit.
        request: Current request.
        db: Session.

    Returns:
        The queued run.
    """
    from app.learning.replay import create_run, execute_run, resolve_policy, run_payload

    settings = request.app.state.settings
    if not settings.llm_configured and not settings.anthropic_api_key.strip():
        raise AppError("A model API key is needed to replay past work.", "llm_unavailable", 400)
    policy = resolve_policy(body.policy_name, body.policy)
    run = create_run(db, body.suite, body.policy_name, policy, body.split)
    db.commit()
    job = execute_run(request.app.state.session_factory, settings, run.id, limit=body.limit)
    if settings.run_tasks_inline:
        await job
        db.refresh(run)
    else:
        asyncio.create_task(job)
    return run_payload(run)


@router.get("/learning/replay-runs")
def list_replay_runs(limit: int = 50, db: Session = Depends(get_db)) -> list[dict]:
    """Replay runs, newest first, without per-case rows.

    Args:
        limit: Maximum rows, up to 500.
        db: Session.

    Returns:
        Runs.
    """
    from app.learning.replay import run_payload
    from app.models.tables import ReplayRun

    rows = db.scalars(
        select(ReplayRun).order_by(ReplayRun.created_at.desc()).limit(max(1, min(limit, 500)))
    ).all()
    return [run_payload(row) for row in rows]


@router.get("/learning/replay-runs/compare")
def compare_replay_runs(baseline: str, candidate: str, db: Session = Depends(get_db)) -> dict:
    """Case-by-case comparison of two replay runs.

    Args:
        baseline: Baseline run id.
        candidate: Candidate run id.
        db: Session.

    Returns:
        Totals on shared cases and per-case deltas (negative is better).
    """
    from app.learning.replay import compare_runs
    from app.models.tables import ReplayRun

    first, second = db.get(ReplayRun, baseline), db.get(ReplayRun, candidate)
    if first is None or second is None:
        raise AppError("Replay run not found", "not_found", 404)
    if first.suite != second.suite:
        raise AppError("Only runs of the same suite can be compared.", "invalid_request", 400)
    return compare_runs(first, second)


@router.get("/learning/replay-runs/{run_id}")
def get_replay_run(run_id: str, db: Session = Depends(get_db)) -> dict:
    """One replay run with its per-case scores.

    Args:
        run_id: Run id.
        db: Session.

    Returns:
        The run.
    """
    from app.learning.replay import run_payload
    from app.models.tables import ReplayRun

    run = db.get(ReplayRun, run_id)
    if run is None:
        raise AppError("Replay run not found", "not_found", 404)
    return run_payload(run, include_cases=True)


# ------------------------------------------------------------------ learned rules for every agent


class RuleStatusIn(BaseModel):
    """Switch a learned rule off, or back on (also undoes a retirement)."""

    status: Literal["active", "disabled"]


class DistillIn(BaseModel):
    """Write up pending corrections now, for one project or all."""

    project_id: str | None = None


@router.get("/learning/rules")
def list_learned_rules(
    stage: str | None = None, status: str | None = None, db: Session = Depends(get_db)
) -> list[dict]:
    """Rules learned for every agent, with scope and attribution, most-supported first.

    Args:
        stage: Optional artifact type, such as questionnaire or analysis.
        status: Optional status: active, disabled, or retired.
        db: Session.

    Returns:
        Rules.
    """
    from app.learning.rules import rule_payload
    from app.models.tables import LearnedRule, RuleStats

    query = select(LearnedRule)
    if stage:
        query = query.where(LearnedRule.stage == stage)
    if status:
        query = query.where(LearnedRule.status == status)
    stats = {row.rule_id: row for row in db.scalars(select(RuleStats))}
    rows = db.scalars(query.order_by(LearnedRule.support.desc(), LearnedRule.updated_at.desc()))
    return [rule_payload(row, stats.get(row.id)) for row in rows]


@router.patch("/learning/rules/{rule_id}")
def set_learned_rule(rule_id: str, body: RuleStatusIn, db: Session = Depends(get_db)) -> dict:
    """Switch a learned rule off, or back on.

    Args:
        rule_id: Rule id.
        body: New status.
        db: Session.

    Returns:
        The rule id and status.
    """
    from app.models.tables import LearnedRule, utcnow

    rule = db.get(LearnedRule, rule_id)
    if rule is None:
        raise AppError("Rule not found", "not_found", 404)
    rule.status = body.status
    if body.status == "active":
        rule.retired_reason = ""
    rule.updated_at = utcnow()
    db.commit()
    return {"id": rule.id, "status": rule.status}


@router.post("/learning/rules/distill")
async def distill_rules(body: DistillIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Write up pending corrections as rules now, instead of at the next chat task.

    Args:
        body: Optional project.
        request: Current request.
        db: Session.

    Returns:
        How many corrections were pending and how many rules were created or confirmed.
    """
    from app.learning.rules import distill_pending, model_available, pending_corrections

    settings = request.app.state.settings
    corrections, _events = pending_corrections(db, body.project_id)
    if corrections and not model_available(settings):
        raise AppError("A model API key is needed to write up rules.", "llm_unavailable", 400)
    count = await distill_pending(db, settings, body.project_id)
    return {"pending": len(corrections), "rules": count}


@router.post("/learning/attribution/refresh")
def refresh_rule_attribution(db: Session = Depends(get_db)) -> dict:
    """Recompute every rule's attribution and retire learned rules that clearly hurt.

    Args:
        db: Session.

    Returns:
        How many rules were measured and the ids retired.
    """
    from app.learning.rules import refresh_attribution

    result = refresh_attribution(db)
    db.commit()
    return result


@router.get("/learning/bandits")
def list_bandit_arms(db: Session = Depends(get_db)) -> list[dict]:
    """Learned choices (such as the model per agent role) and how each option has done.

    Args:
        db: Session.

    Returns:
        One row per decision and option: drafts made, drafts reviewed, mean correction cost.
    """
    from app.learning.bandits import arms_payload

    return arms_payload(db)


# ------------------------------------------------------------------ fine-tuning datasets


@router.get("/learning/datasets")
def dataset_readiness(request: Request, db: Session = Depends(get_db)) -> dict:
    """How many fine-tuning examples each brief-level agent has, and whether prompts are kept.

    Args:
        request: Current request.
        db: Session.

    Returns:
        ``storing_prompts`` and one row per agent with SFT and DPO counts.
    """
    from app.learning.datasets import readiness

    settings = request.app.state.settings
    return {
        "storing_prompts": bool(getattr(settings, "learning_store_prompts", False)),
        "agents": readiness(db),
    }


@router.get("/learning/datasets/{stage}")
def export_dataset(
    stage: str, kind: Literal["sft", "dpo"] = "sft", db: Session = Depends(get_db)
) -> Response:
    """Download a fine-tuning file (JSONL) for one agent. Nothing is uploaded anywhere.

    Args:
        stage: Artifact type, such as questionnaire.
        kind: ``sft`` (chat examples) or ``dpo`` (preference pairs).
        db: Session.

    Returns:
        The JSONL file.
    """
    from app.learning.datasets import export_jsonl

    text, count = export_jsonl(db, stage, kind)
    if not count:
        raise AppError("There are no examples of that kind for this agent yet.", "not_found", 404)
    return Response(
        content=text,
        media_type="application/jsonl",
        headers={
            "Content-Disposition": f'attachment; filename="{stage}-{kind}.jsonl"',
            "X-Example-Count": str(count),
        },
    )
