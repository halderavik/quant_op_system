"""Fine-tuning datasets from people's corrections (learning phase 4).

When LEARNING_STORE_PROMPTS is on, model calls of brief-level agents are kept
(masked) beside the drafts they produced. Joined with correction cost, they give:

* **SFT** examples: the call's instructions and prompt, with the version a person
  kept as the answer. A draft kept unchanged teaches the model's own output; an
  edited draft teaches the person's final version.
* **DPO** pairs: the same prompt with the person's final version preferred over
  the agent's draft, for every draft a person edited.

An example is used only when the kept artifact has the same shape as the model's
output (otherwise the answer would teach a format the agent never writes), and
only when an automatic grader does not score the person's version below the draft.
Files are in OpenAI's chat fine-tuning and preference formats. Nothing is sent
anywhere from here: a person downloads the file and decides.
"""

import json
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.learning.provenance import STORED_AGENTS
from app.learning.reward import project_episodes
from app.learning.rules import RULE_AGENTS
from app.models.tables import ArtifactRevision, CallRecord, RevisionProvenance

# Reason: OpenAI accepts 10, but fewer than 50 good examples rarely moves a model.
RECOMMENDED = 50
SHAPE_MATCH = 0.8


# ------------------------------------------------------------------ graders


def grade_questionnaire(content: dict[str, Any]) -> float | None:
    """1 for a questionnaire with no routing or structure problems, less per problem."""
    from app.engines.flow import validate_questionnaire
    from app.schemas.questionnaire import Questionnaire

    try:
        report = validate_questionnaire(Questionnaire.model_validate(content))
    except Exception:  # noqa: BLE001 - an invalid document scores zero
        return 0.0
    errors = sum(1 for issue in report.issues if issue.severity == "error")
    warnings = sum(1 for issue in report.issues if issue.severity == "warning")
    return round(max(0.0, 1.0 - 0.25 * errors - 0.05 * warnings), 4)


# Reason: the translator is told to keep these exactly as written.
_KEPT = re.compile(r"\[[^\]]+\]|\$\{[^}]+\}|</?[A-Za-z][^>]*>")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _kept_tokens(text: str) -> Counter:
    return Counter(_KEPT.findall(text)) + Counter(
        re.sub(r"[.,]", "", number) for number in _NUMBER.findall(_KEPT.sub(" ", text))
    )


def grade_translation(content: dict[str, Any]) -> float | None:
    """Share of segments translated with placeholders, tags, and numbers kept exactly.

    A segment fails when it has no text, or when its placeholders ([INSERT S11],
    ${...}), HTML tags, or numbers differ from the source's. None when there are no
    segments. Fluency is not judged here; only what the translator must keep.
    """
    segments = [item for item in content.get("segments") or [] if str(item.get("source") or "")]
    if not segments:
        return None
    good = sum(
        1
        for item in segments
        if str(item.get("text") or "").strip()
        and _kept_tokens(str(item["source"])) == _kept_tokens(str(item["text"]))
    )
    return round(good / len(segments), 4)


def grade_report_plan(content: dict[str, Any]) -> float | None:
    """1 for a report plan whose storyline holds together, less per problem.

    Errors (0.25 each): an invalid plan, a repeated slide id, a slide naming an
    objective the plan does not have, an objective no kept slide answers.
    Warnings (0.05 each): an empty section, a coverage row with neither a slide nor
    a reason, a coverage row pointing at a slide that does not exist.
    """
    from app.schemas.report_plan import ReportPlan

    try:
        plan = ReportPlan.model_validate(content)
    except Exception:  # noqa: BLE001 - an invalid plan scores zero
        return 0.0
    slides = [slide for slide in plan.all_slides() if slide.status != "dropped"]
    ids = [slide.id for slide in plan.all_slides()]
    objectives = {objective.id for objective in plan.objectives}
    answered = {oid for slide in slides for oid in slide.objective_ids}
    errors = len(ids) - len(set(ids))
    errors += sum(1 for slide in slides for oid in slide.objective_ids if oid not in objectives)
    errors += len(objectives - answered)
    warnings = sum(1 for section in plan.sections if not section.slides)
    for row in plan.coverage:
        if not row.slide_ids and not row.reason.strip():
            warnings += 1
        warnings += sum(1 for slide_id in row.slide_ids if slide_id not in set(ids))
    return round(max(0.0, 1.0 - 0.25 * errors - 0.05 * warnings), 4)


GRADERS: dict[str, Callable[[dict[str, Any]], float | None]] = {
    "questionnaire": grade_questionnaire,
    "translation": grade_translation,
    "report_plan": grade_report_plan,
}


def grade(stage: str, content: dict[str, Any]) -> float | None:
    """An automatic score from 0 to 1 for a stage that has a grader, else None."""
    grader = GRADERS.get(stage)
    return grader(content) if grader else None


# ------------------------------------------------------------------ examples


def shape_matches(output: dict[str, Any], content: dict[str, Any]) -> bool:
    """Whether the model's output and the saved artifact share most top-level fields."""
    left, right = set(output or {}), set(content or {})
    if not left or not right:
        return False
    return len(left & right) / len(left | right) >= SHAPE_MATCH


def _content(db: Session, artifact_id: str, version: int) -> dict[str, Any]:
    row = db.scalar(
        select(ArtifactRevision).where(
            ArtifactRevision.artifact_id == artifact_id, ArtifactRevision.version == version
        )
    )
    return dict(row.content or {}) if row else {}


def training_examples(db: Session, stage: str | None = None) -> list[dict[str, Any]]:
    """Reviewed drafts that have a kept model call, with what each can teach.

    Args:
        db: Session.
        stage: One artifact type, or all.

    Returns:
        One entry per draft: stage, call, draft and final content, grades, and whether it
        can be an SFT example and a DPO pair (with the reason when it cannot).
    """
    agents_by_stage = {RULE_AGENTS[name]: name for name in STORED_AGENTS if name in RULE_AGENTS}
    episodes = [
        episode
        for episode in project_episodes(db)
        if episode["observed"]
        and episode["artifact_type"] in agents_by_stage
        and (stage is None or episode["artifact_type"] == stage)
    ]
    examples = []
    for episode in episodes:
        draft_row = db.scalar(
            select(ArtifactRevision).where(
                ArtifactRevision.artifact_id == episode["artifact_id"],
                ArtifactRevision.version == episode["draft_version"],
            )
        )
        source = db.get(RevisionProvenance, draft_row.id) if draft_row else None
        call_ids = list(((source.policy or {}).get("call_ids") or []) if source else [])
        if not call_ids:
            continue
        agent = agents_by_stage[episode["artifact_type"]]
        calls = [
            call
            for call in db.scalars(select(CallRecord).where(CallRecord.id.in_(call_ids)))
            if call.name == agent
        ]
        if not calls:
            continue
        call = max(calls, key=lambda item: item.created_at)
        draft = dict(draft_row.content or {})
        final = _content(db, episode["artifact_id"], episode["final_version"])
        edited = episode["human_edits"] > 0 and final != draft
        matches = shape_matches(call.output, draft)
        draft_grade, final_grade = (
            grade(episode["artifact_type"], draft),
            grade(episode["artifact_type"], final),
        )
        worse = draft_grade is not None and final_grade is not None and final_grade < draft_grade
        reason = ""
        if not matches:
            reason = "The model's output and the saved artifact differ in shape."
        elif worse:
            reason = "The automatic check scores the person's version below the draft."
        examples.append(
            {
                "stage": episode["artifact_type"],
                "artifact_id": episode["artifact_id"],
                "draft_version": episode["draft_version"],
                "final_version": episode["final_version"],
                "correction_cost": episode["correction_cost"],
                "call": call,
                "draft": draft,
                "final": final,
                "draft_grade": draft_grade,
                "final_grade": final_grade,
                "sft": not reason and (edited or episode["correction_cost"] == 0),
                "dpo": not reason and edited,
                "skipped": reason,
            }
        )
    return examples


def readiness(db: Session) -> list[dict[str, Any]]:
    """Per agent: how many SFT examples and DPO pairs exist, against the recommended number."""
    counts: dict[str, dict[str, Any]] = {
        RULE_AGENTS[name]: {
            "stage": RULE_AGENTS[name],
            "agent": name,
            "sft": 0,
            "dpo": 0,
            "skipped": 0,
        }
        for name in sorted(STORED_AGENTS)
        if name in RULE_AGENTS
    }
    for example in training_examples(db):
        row = counts[example["stage"]]
        row["sft"] += int(example["sft"])
        row["dpo"] += int(example["dpo"])
        row["skipped"] += int(bool(example["skipped"]))
    for row in counts.values():
        row["recommended"] = RECOMMENDED
        row["ready"] = row["sft"] >= RECOMMENDED or row["dpo"] >= RECOMMENDED
    return sorted(counts.values(), key=lambda row: row["stage"])


def _messages(call: CallRecord) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": call.instructions},
        {"role": "user", "content": call.prompt},
    ]


def _answer(content: dict[str, Any]) -> str:
    return json.dumps(content, ensure_ascii=False, sort_keys=True)


def export_jsonl(db: Session, stage: str, kind: str) -> tuple[str, int]:
    """Lines of an SFT or DPO file for one stage, and how many examples it holds.

    Args:
        db: Session.
        stage: Artifact type, such as questionnaire.
        kind: ``sft`` or ``dpo``.

    Returns:
        JSONL text and the example count.
    """
    lines = []
    for example in training_examples(db, stage):
        if not example[kind]:
            continue
        call = example["call"]
        if kind == "sft":
            kept = example["final"] if example["final"] != example["draft"] else call.output
            record = {
                "messages": [*_messages(call), {"role": "assistant", "content": _answer(kept)}]
            }
        else:
            record = {
                "input": {"messages": _messages(call)},
                "preferred_output": [{"role": "assistant", "content": _answer(example["final"])}],
                "non_preferred_output": [
                    {"role": "assistant", "content": _answer(example["draft"])}
                ],
            }
        lines.append(json.dumps(record, ensure_ascii=False))
    return ("\n".join(lines) + "\n" if lines else ""), len(lines)
