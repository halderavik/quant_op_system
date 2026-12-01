"""Correction cost: how much work a person did before accepting what an agent produced.

This is the reward signal for the learning loop. It is computed from history that is
already stored, so it needs no extra input from anyone:

* An **episode** starts with every revision an agent wrote. The edits a person then
  made (panel saves, and changes asked for in chat) belong to it, until an agent
  writes a fresh draft.
* **Edit share** is the part of the draft the person changed, from 0 (kept as is)
  to 1 (rewritten). It compares the draft with the episode's final revision, field
  by field, and gives partial credit for reworded text.
* **Follow-ups** are chat requests to redo or correct the work.
* **Ratings** and **downloads** say whether the person kept the result.

``cost = min(1, edit_share + 0.25 * follow-ups + 0.5 if rated not helpful)``, and
``reward = 1 - cost``. An episode with no human reaction at all is ``unobserved``:
its cost is 0 only because nobody has looked yet, so averages leave it out.
"""

import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.models.tables import Artifact, ArtifactRevision, LearningEvent, RevisionProvenance

FOLLOWUP_COST = 0.25
NOT_HELPFUL_COST = 0.5
_LIST_KEYS = ("id", "key", "variable", "name", "code")
# Reason: these change on every save without the person changing the work.
_IGNORED_KEYS = {"generated_at", "created_at", "updated_at", "unresolved"}
_TEXT_LIMIT = 2000
_EDIT_KINDS = {"questionnaire_edit", "report_edit", "artifact_edit"}


# ------------------------------------------------------------------ edit share


def flatten(content: Any, prefix: str = "") -> dict[str, Any]:
    """Leaf values of JSON content by path.

    Lists of objects that each carry a unique ``id`` (or key, variable, name, code)
    are keyed by it, so inserting or moving one item is a small change rather than
    a shift of every item after it. A list of plain values (such as question ids in
    a module) is one leaf, compared as a sequence.
    """
    leaves: dict[str, Any] = {}
    if isinstance(content, list) and not any(isinstance(item, (dict, list)) for item in content):
        leaves[prefix] = content
        return leaves
    if isinstance(content, dict):
        for key, value in content.items():
            if key in _IGNORED_KEYS or key.endswith("file_id"):
                continue
            leaves.update(flatten(value, f"{prefix}.{key}" if prefix else str(key)))
        return leaves
    if isinstance(content, list):
        label = _list_key(content)
        for index, item in enumerate(content):
            name = f"{label}={item[label]}" if label else str(index)
            leaves.update(flatten(item, f"{prefix}[{name}]"))
        return leaves
    leaves[prefix] = content
    return leaves


def _list_key(items: list[Any]) -> str | None:
    if not items or not all(isinstance(item, dict) for item in items):
        return None
    for key in _LIST_KEYS:
        values = [item.get(key) for item in items]
        if all(isinstance(value, (str, int)) and value != "" for value in values) and len(
            set(map(str, values))
        ) == len(values):
            return key
    return None


def _unset(value: Any) -> bool:
    """None, False, and empty values all mean "not set" in agent and saved content."""
    return value is None or value is False or value == "" or value == [] or value == {}


def same_value(before: Any, after: Any) -> bool:
    """Equal, or both unset (a save that fills in a default is not an edit)."""
    return before == after or (_unset(before) and _unset(after))


def _leaf_change(before: Any, after: Any) -> float:
    if same_value(before, after):
        return 0.0
    if isinstance(before, str) and isinstance(after, str):
        ratio = SequenceMatcher(
            None, before[:_TEXT_LIMIT], after[:_TEXT_LIMIT], autojunk=False
        ).ratio()
        return 1.0 - ratio
    if isinstance(before, list) and isinstance(after, list):
        ratio = SequenceMatcher(None, list(map(str, before)), list(map(str, after))).ratio()
        return 1.0 - ratio
    return 1.0


def edit_share(before: dict[str, Any], after: dict[str, Any]) -> float:
    """The part of ``before`` a person changed to reach ``after``, from 0 to 1."""
    old, new = flatten(before), flatten(after)
    old = {path: value for path, value in old.items() if not _unset(value)}
    new = {path: value for path, value in new.items() if not _unset(value)}
    if not old and not new:
        return 0.0
    changed = sum(_leaf_change(old.get(path), new.get(path)) for path in old.keys() | new.keys())
    return round(min(1.0, changed / max(len(old), len(new), 1)), 4)


# ------------------------------------------------------------------ episodes


def _plan_variables(plan: list[Any]) -> set[str]:
    return {
        str(variable)
        for step in plan
        if isinstance(step, dict)
        for variable in step.get("variables") or []
    }


def followup_is_correction(payload: dict[str, Any]) -> bool:
    """Whether an analysis follow-up redid the previous analysis rather than starting a new one.

    A redo asked for on the result always counts. Otherwise the two plans must share
    most of their variables: a pricing analysis run after a different pricing
    analysis on other questions is new work, not a correction.
    """
    if payload.get("explicit_followup"):
        return True
    before = _plan_variables((payload.get("previous") or {}).get("plan") or [])
    after = _plan_variables(payload.get("plan") or [])
    if not before or not after:
        return False
    return len(before & after) / len(before | after) >= 0.5


def _is_chat_correction(revision: ArtifactRevision, chat_edits: set[int]) -> bool:
    """An agent revision asked for in chat corrects the work before it."""
    return revision.version in chat_edits


def episodes_for(
    db: Session, artifact: Artifact, downloaded: set[str] | None = None
) -> list[dict[str, Any]]:
    """Every agent draft of one artifact with what people did to it.

    Only the first and last revision of each episode are read in full; the rest are
    needed for their author alone.

    Args:
        db: Session.
        artifact: The artifact.
        downloaded: File ids downloaded in the project, when the caller already has them.

    Returns:
        Episodes oldest first; see the module notes for the fields.
    """
    revisions = list(
        db.scalars(
            select(ArtifactRevision)
            .options(defer(ArtifactRevision.content))
            .where(ArtifactRevision.artifact_id == artifact.id)
            .order_by(ArtifactRevision.version)
        )
    )
    if not revisions:
        return []
    events = list(db.scalars(select(LearningEvent).where(LearningEvent.artifact_id == artifact.id)))
    chat_edits = {
        event.to_version
        for event in events
        if event.kind in _EDIT_KINDS and event.actor == "chat" and event.to_version
    }
    followups: dict[int, int] = defaultdict(int)
    for event in events:
        previous = (event.payload or {}).get("previous") or {}
        if (
            event.kind == "analysis_followup"
            and previous.get("artifact_id") == artifact.id
            and followup_is_correction(event.payload or {})
        ):
            followups[int(previous.get("version") or 0)] += 1
    ratings = {
        event.to_version: (event.payload or {}).get("rating")
        for event in events
        if event.kind == "feedback"
    }
    provenance = {
        row.revision_id: row
        for row in db.scalars(
            select(RevisionProvenance).where(RevisionProvenance.artifact_id == artifact.id)
        )
    }
    if downloaded is None:
        downloaded = _downloaded_file_ids(db, artifact.project_id)

    groups: list[list[ArtifactRevision]] = []
    for revision in revisions:
        starts = revision.created_by != "user" and not _is_chat_correction(revision, chat_edits)
        if starts or not groups:
            groups.append([revision])
        else:
            groups[-1].append(revision)

    result = []
    for group in groups:
        draft, final = group[0], group[-1]
        versions = {revision.version for revision in group}
        follow = sum(followups.get(version, 0) for version in versions)
        follow += sum(1 for revision in group[1:] if revision.version in chat_edits)
        rating = next(
            (
                ratings[version]
                for version in sorted(versions, reverse=True)
                if ratings.get(version)
            ),
            None,
        )
        was_downloaded = bool(downloaded) and any(
            _mentions(revision.content or {}, downloaded)
            for revision in {id(r): r for r in (draft, final)}.values()
        )
        share = edit_share(draft.content or {}, final.content or {}) if final is not draft else 0.0
        human_edits = len(group) - 1
        cost = min(
            1.0,
            share + FOLLOWUP_COST * follow + (NOT_HELPFUL_COST if rating == "down" else 0.0),
        )
        evidence = [
            label
            for label, present in (
                ("edited", human_edits > 0),
                ("follow_up", follow > 0),
                ("rated_helpful", rating == "up"),
                ("rated_not_helpful", rating == "down"),
                ("downloaded", was_downloaded),
            )
            if present
        ]
        source = provenance.get(draft.id)
        result.append(
            {
                "artifact_id": artifact.id,
                "artifact_type": artifact.type,
                "project_id": artifact.project_id,
                "draft_version": draft.version,
                "final_version": final.version,
                "drafted_by": draft.created_by,
                "drafted_at": _iso(draft.created_at),
                "human_edits": human_edits,
                "edit_share": share,
                "follow_ups": follow,
                "rating": rating,
                "downloaded": was_downloaded,
                "observed": bool(evidence),
                "evidence": evidence,
                "correction_cost": round(cost, 4),
                "reward": round(1.0 - cost, 4),
                "policy_key": source.policy_key if source else None,
                "rules": list((source.policy or {}).get("lessons") or []) if source else [],
                "held_back": list((source.policy or {}).get("held_back") or []) if source else [],
                "decisions": dict((source.policy or {}).get("decisions") or {}) if source else {},
            }
        )
    # Reason: a person's own document is not an agent draft, so it has nothing to score.
    return [episode for episode in result if episode["drafted_by"] != "user"]


def project_episodes(db: Session, project_id: str | None = None) -> list[dict[str, Any]]:
    """Episodes for one project, or for all projects when ``project_id`` is None."""
    query = select(Artifact)
    if project_id:
        query = query.where(Artifact.project_id == project_id)
    episodes: list[dict[str, Any]] = []
    downloads: dict[str, set[str]] = {}
    for artifact in db.scalars(query):
        if artifact.project_id not in downloads:
            downloads[artifact.project_id] = _downloaded_file_ids(db, artifact.project_id)
        episodes.extend(episodes_for(db, artifact, downloads[artifact.project_id]))
    episodes.sort(key=lambda episode: episode["drafted_at"] or "")
    return episodes


def summarize(
    episodes: Iterable[dict[str, Any]], by: str = "artifact_type"
) -> list[dict[str, Any]]:
    """Mean correction cost of observed episodes, grouped by a field such as the artifact type.

    Args:
        episodes: From ``project_episodes``.
        by: Field to group by: ``artifact_type``, ``policy_key``, or ``drafted_by``.

    Returns:
        One row per group, with episode counts, observed counts, and mean cost and edit share.
    """
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for episode in episodes:
        groups[str(episode.get(by) or "unknown")].append(episode)
    rows = []
    for key, items in sorted(groups.items()):
        observed = [item for item in items if item["observed"]]
        rows.append(
            {
                by: key,
                "episodes": len(items),
                "observed": len(observed),
                "accepted_as_is": sum(1 for item in observed if item["correction_cost"] == 0),
                "mean_cost": _mean(item["correction_cost"] for item in observed),
                "mean_edit_share": _mean(item["edit_share"] for item in observed),
            }
        )
    return rows


# ------------------------------------------------------------------ helpers


def _mentions(content: Any, file_ids: set[str]) -> bool:
    """Whether content refers to any of the file ids (uuids, so a text search is exact enough)."""
    text = json.dumps(content, default=str)
    return any(file_id in text for file_id in file_ids)


def _downloaded_file_ids(db: Session, project_id: str) -> set[str]:
    rows = db.scalars(
        select(LearningEvent).where(
            LearningEvent.project_id == project_id, LearningEvent.kind == "download"
        )
    )
    return {str((row.payload or {}).get("file_id") or "") for row in rows} - {""}


def _mean(values: Iterable[float]) -> float | None:
    items = list(values)
    return round(sum(items) / len(items), 4) if items else None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
