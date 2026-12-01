"""Record what produced each system-written revision, so outcomes can be traced to causes.

A trace is collected per chat task (or per replay case): every model call adds its
agent name, role, model id, and a hash of its instructions, and every block of
learned rules added to a prompt adds the rule ids. When a system revision is saved,
the trace so far is stored beside it with a short ``policy_key``. Two revisions with
the same key were produced the same way, which is what later comparisons group by.

Only ids and hashes are stored. Prompt text can quote uploaded files or open ends,
so it is never kept. Like capture, recording never breaks the work it observes.
"""

import hashlib
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy.orm import Session

from app.models.tables import Artifact, ArtifactRevision, RevisionProvenance

logger = logging.getLogger(__name__)

POLICY_VERSION = 1

_TRACE: ContextVar[dict[str, Any] | None] = ContextVar("learning_trace", default=None)


def start_trace(task_id: str | None = None, **labels: Any) -> dict[str, Any]:
    """Begin a trace for the current task; model calls and rule blocks are added to it.

    Args:
        task_id: Chat task id, if any.
        labels: Extra plain labels such as the route or a replay policy name.

    Returns:
        The trace, also stored in the current context.
    """
    trace: dict[str, Any] = {"task_id": task_id, "labels": labels, "calls": {}, "lessons": {}}
    _TRACE.set(trace)
    return trace


@contextmanager
def trace_scope(task_id: str | None = None, **labels: Any) -> Iterator[dict[str, Any]]:
    """A fresh trace for one unit of work, ending with it.

    Whatever trace the caller had, it is restored on exit, so background work awaited
    inline never writes into the calling task's trace, and a finished task's trace is
    not left behind for later calls in the same context.

    Args:
        task_id: Chat task id, if any.
        labels: Plain labels, such as ``background="report_plan_refresh"``.

    Yields:
        The new trace.
    """
    trace: dict[str, Any] = {"task_id": task_id, "labels": labels, "calls": {}, "lessons": {}}
    token = _TRACE.set(trace)
    try:
        yield trace
    finally:
        _TRACE.reset(token)


def clear_trace() -> None:
    """End the current trace, so later calls in this context record nothing."""
    _TRACE.set(None)


def current_trace() -> dict[str, Any] | None:
    """The trace of the current task, or None outside one."""
    return _TRACE.get()


def prompt_hash(text: str) -> str:
    """A short, stable hash of prompt text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def record_call(
    *,
    name: str,
    role: str,
    model: str,
    instructions: str,
    backup: bool = False,
    cached: bool = False,
    prompt: str | None = None,
    output: Any = None,
) -> None:
    """Add one model call to the current trace. Calls of the same kind are counted once.

    When the trace keeps prompts (LEARNING_STORE_PROMPTS) and the agent is one whose
    prompts carry briefs rather than respondent answers, the masked instructions,
    prompt, and output are queued and saved with the next system revision.
    """
    try:
        trace = _TRACE.get()
        if trace is None:
            return
        if (
            trace.get("store_prompts")
            and name in STORED_AGENTS
            and prompt is not None
            and not cached
        ):
            trace.setdefault("pending_calls", []).append(
                {
                    "name": name,
                    "role": role,
                    "model": model,
                    "instructions": _mask(instructions),
                    "prompt": _mask(prompt),
                    "output": _jsonable(output),
                }
            )
        key = f"{name}|{role}|{model}|{prompt_hash(instructions)}"
        entry = trace["calls"].setdefault(
            key,
            {
                "name": name,
                "role": role,
                "model": model,
                "instructions": prompt_hash(instructions),
                "count": 0,
                "backup": False,
                "cached": 0,
            },
        )
        entry["count"] += 1
        entry["backup"] = entry["backup"] or backup
        entry["cached"] += int(cached)
    except Exception:
        logger.exception("Recording a model call for provenance failed")


# Agents whose prompts hold briefs, questionnaires, and aggregate results, never respondent answers.
STORED_AGENTS = frozenset(
    {
        "Questionnaire specialist",
        "Report planner",
        "Report writer",
        "Survey translator",
        "Sample specialist",
    }
)


def _mask(text: str) -> str:
    from app.engines.pii import redact

    try:
        return str(redact(text))
    except Exception:  # noqa: BLE001
        return text


def _jsonable(output: Any) -> dict[str, Any]:
    if hasattr(output, "model_dump"):
        output = output.model_dump(mode="json")
    if isinstance(output, dict):
        return json.loads(json.dumps(output, default=str))
    return {"value": json.loads(json.dumps(output, default=str))}


def record_lessons(lessons: list[dict[str, Any]]) -> None:
    """Add learned rules that were put into a prompt to the current trace."""
    try:
        trace = _TRACE.get()
        if trace is None:
            return
        for lesson in lessons:
            lesson_id = str(lesson.get("id") or "")
            if lesson_id:
                trace["lessons"][lesson_id] = str(lesson.get("rule_key") or "")
    except Exception:
        logger.exception("Recording learned rules for provenance failed")


def policy_snapshot(trace: dict[str, Any] | None) -> dict[str, Any]:
    """The policy described by a trace, in a stable order."""
    if trace is None:
        return {"version": POLICY_VERSION, "calls": [], "lessons": [], "labels": {}}
    calls = sorted(
        trace["calls"].values(), key=lambda call: (call["name"], call["role"], call["model"])
    )
    return {
        "version": POLICY_VERSION,
        "calls": [dict(call) for call in calls],
        "lessons": sorted(trace["lessons"]),
        "labels": dict(trace.get("labels") or {}),
        "decisions": dict(trace.get("decisions") or {}),
        "held_back": sorted(set(trace.get("held_back") or []) - set(trace["lessons"])),
    }


def policy_key(policy: dict[str, Any]) -> str:
    """Hash of what decides behaviour: the agents, models, prompts, and rules used.

    Call counts, cache hits, and labels are left out: the same prompts and rules
    run twice are the same policy.
    """
    basis = {
        "version": policy.get("version"),
        "calls": sorted(
            {
                (call["name"], call["role"], call["model"], call["instructions"])
                for call in policy.get("calls", [])
            }
        ),
        "lessons": sorted(policy.get("lessons", [])),
    }
    if policy.get("decisions"):
        # Reason: only when there are any, so keys from before decisions existed stay the same.
        basis["decisions"] = sorted(policy["decisions"].items())
    return hashlib.sha256(json.dumps(basis, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def record_revision_provenance(db: Session, artifact: Artifact, revision: ArtifactRevision) -> None:
    """Store the current trace beside a system-written revision."""
    try:
        trace = _TRACE.get()
        policy = policy_snapshot(trace)
        policy["call_ids"] = _save_calls(db, trace, revision.id)
        db.add(
            RevisionProvenance(
                revision_id=revision.id,
                artifact_id=artifact.id,
                project_id=artifact.project_id,
                task_id=(trace or {}).get("task_id"),
                created_by=revision.created_by,
                policy_key=policy_key(policy),
                policy=policy,
            )
        )
        db.flush()
    except Exception:
        logger.exception("Recording provenance for revision %s failed", revision.id)


def _save_calls(db: Session, trace: dict[str, Any] | None, revision_id: str) -> list[str]:
    """Save the calls queued since the last system revision and return their ids."""
    if not trace or not trace.get("pending_calls"):
        return []
    import uuid

    from app.models.tables import CallRecord

    ids = []
    for call in trace.pop("pending_calls"):
        record = CallRecord(
            id=str(uuid.uuid4()), task_id=trace.get("task_id"), revision_id=revision_id, **call
        )
        db.add(record)
        ids.append(record.id)
    return ids
