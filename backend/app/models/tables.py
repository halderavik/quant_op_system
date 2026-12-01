"""SQLite tables for projects, chat, artifacts, datasets, and jobs."""

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utcnow() -> datetime:
    """Return the current timezone-aware UTC time.

    Returns:
        UTC timestamp.
    """
    return datetime.now(timezone.utc)


class Project(Base):
    """A named local research project."""

    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    active_dataset_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    default_weight_variable: Mapped[str | None] = mapped_column(String(200), nullable=True)
    study_context: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Conversation(Base):
    """A persistent chat thread inside a project."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    title: Mapped[str] = mapped_column(String(200), default="Research chat")
    sdk_session_id: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    messages: Mapped[list["Message"]] = relationship(back_populates="conversation")


class Message(Base):
    """One stored chat message."""

    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"))
    role: Mapped[str] = mapped_column(String(32))
    content: Mapped[str] = mapped_column(Text)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sequence: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Task(Base):
    """A tracked unit of work created from a user turn."""

    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"))
    status: Mapped[str] = mapped_column(String(40), default="queued")
    contract: Mapped[dict] = mapped_column(JSON, default=dict)
    validation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    repair_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TaskEvent(Base):
    """A durable sequenced progress event for SSE replay."""

    __tablename__ = "task_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id"))
    sequence: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Artifact(Base):
    """Identity of a versioned research artifact."""

    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    type: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ArtifactRevision(Base):
    """Immutable JSON revision of an artifact."""

    __tablename__ = "artifact_revisions"
    __table_args__ = (UniqueConstraint("artifact_id", "version", name="uq_artifact_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("artifacts.id"))
    version: Mapped[int] = mapped_column(Integer)
    parent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_schema: Mapped[str] = mapped_column(String(80))
    content: Mapped[dict] = mapped_column(JSON)
    derived_from: Mapped[list] = mapped_column(JSON, default=list)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)
    validation_status: Mapped[str] = mapped_column(String(40), default="pending")
    content_hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(80), default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StoredFile(Base):
    """An uploaded file stored under the project root."""

    __tablename__ = "files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    filename: Mapped[str] = mapped_column(String(300))
    media_type: Mapped[str] = mapped_column(String(120))
    sha256: Mapped[str] = mapped_column(String(64))
    storage_relpath: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Dataset(Base):
    """SPSS dataset metadata plus a pointer to the columnar snapshot."""

    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    source_file_id: Mapped[str] = mapped_column(ForeignKey("files.id"))
    source_sha256: Mapped[str] = mapped_column(String(64))
    format: Mapped[str] = mapped_column(String(16))
    row_count: Mapped[int] = mapped_column(Integer)
    variables: Mapped[list] = mapped_column(JSON, default=list)
    weight_candidates: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    parquet_relpath: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    """A sandbox or worker execution record."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(40), default="queued")
    isolation: Mapped[str] = mapped_column(String(40), default="subprocess_fallback")
    warning: Mapped[str | None] = mapped_column(Text, nullable=True)
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)
    log_relpath: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LearningEvent(Base):
    """One signal SRAS can learn from: a user edit, a follow-up, a download, or a rating.

    Rows hold structure, wording, and settings. They never hold respondent rows.
    """

    __tablename__ = "learning_events"
    # Reason: the rule writer asks for "not yet written up" events of a few kinds.
    __table_args__ = (Index("ix_learning_events_pending", "distilled_at", "kind"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    artifact_type: Mapped[str] = mapped_column(String(40), default="")
    # Reason: questionnaire_edit, analysis_run, analysis_followup, report_edit,
    # artifact_edit, download, or feedback.
    kind: Mapped[str] = mapped_column(String(40), index=True)
    # Reason: "user" for panel saves, "chat" for edits asked for in chat.
    actor: Mapped[str] = mapped_column(String(40), default="user")
    from_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    instruction: Mapped[str] = mapped_column(Text, default="")
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Reason: set once the rule writer has handled the event (written up or judged a one-off).
    distilled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConnectorAccount(Base):
    """One connected external tool (an MCP server) and its encrypted credentials.

    ``secret`` holds encrypted tokens. It is never returned by the API.
    """

    __tablename__ = "connector_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Reason: google_drive, slack, microsoft_365, or custom.
    catalog_id: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(200))
    server_url: Mapped[str] = mapped_column(String(500), default="")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    secret: Mapped[str] = mapped_column(Text, default="")
    # Reason: disconnected, connected, or error.
    status: Mapped[str] = mapped_column(String(40), default="disconnected")
    tools: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConnectorAction(Base):
    """A connector call that changes something outside Quant OS and waits for approval."""

    __tablename__ = "connector_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    account_id: Mapped[str] = mapped_column(String(36))
    tool: Mapped[str] = mapped_column(String(200))
    arguments: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[str] = mapped_column(Text, default="")
    # Reason: pending, done, failed, or cancelled.
    status: Mapped[str] = mapped_column(String(40), default="pending")
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProgrammingLesson(Base):
    """A rule learned from a person correcting planned survey logic before it was programmed.

    Rows hold questionnaire instructions and logic only, never respondent data.
    """

    __tablename__ = "programming_lessons"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Reason: active lessons guide planning; disabled ones are kept for the record.
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # Reason: "extraction" lessons teach reading the questionnaire file; "programming" ones the logic.
    stage: Mapped[str] = mapped_column(String(20), default="programming", index=True)
    rule: Mapped[str] = mapped_column(Text)
    rule_key: Mapped[str] = mapped_column(String(200), index=True)
    field: Mapped[str] = mapped_column(String(60), default="")
    question_type: Mapped[str] = mapped_column(String(40), default="")
    example_instruction: Mapped[str] = mapped_column(Text, default="")
    example_before: Mapped[dict] = mapped_column(JSON, default=dict)
    example_after: Mapped[dict] = mapped_column(JSON, default=dict)
    support: Mapped[int] = mapped_column(Integer, default=1)
    source_project_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RevisionProvenance(Base):
    """What produced one system-written revision: the model calls, prompts, and learned rules.

    Lets the learning loop tie a good or bad outcome back to the choices that caused it.
    Holds model ids, prompt hashes, and rule ids only, never prompt text or respondent data.
    """

    __tablename__ = "revision_provenance"

    revision_id: Mapped[str] = mapped_column(ForeignKey("artifact_revisions.id"), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(String(36), index=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str] = mapped_column(String(80), default="")
    # Reason: a short hash of the models, prompts, and rules used; equal keys mean the same policy.
    policy_key: Mapped[str] = mapped_column(String(32), index=True, default="")
    policy: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReplayRun(Base):
    """One replay of past accepted work under a policy, scored against what people accepted."""

    __tablename__ = "replay_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Reason: the kind of work replayed, such as programming_plan.
    suite: Mapped[str] = mapped_column(String(40), index=True)
    # Reason: a named variant such as "current" or "no_lessons".
    policy_name: Mapped[str] = mapped_column(String(80))
    policy: Mapped[dict] = mapped_column(JSON, default=dict)
    # Reason: queued, running, completed, or failed.
    status: Mapped[str] = mapped_column(String(20), default="queued")
    split: Mapped[str] = mapped_column(String(20), default="holdout")
    cases: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LearnedRule(Base):
    """A rule for one agent, learned from how people corrected its work.

    Programming and questionnaire-reading rules live in ``programming_lessons``; these
    cover every other agent. A rule starts scoped to the project it came from and widens
    only as other projects confirm it. Rows hold wording and settings, never respondent data.
    """

    __tablename__ = "learned_rules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Reason: active rules are used; disabled (by a person) and retired (by attribution) are kept.
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # Reason: the artifact type the rule is for, such as questionnaire, analysis, or report.
    stage: Mapped[str] = mapped_column(String(40), index=True)
    rule: Mapped[str] = mapped_column(Text)
    rule_key: Mapped[str] = mapped_column(String(200), index=True)
    applies_when: Mapped[str] = mapped_column(Text, default="")
    # Reason: project, study_type, or house; widened by evidence, never by one project.
    scope: Mapped[str] = mapped_column(String(20), default="project")
    # Reason: the model judged the rule specific to one client, brand, or survey.
    specific: Mapped[bool] = mapped_column(Boolean, default=False)
    projects: Mapped[list] = mapped_column(JSON, default=list)
    study_types: Mapped[list] = mapped_column(JSON, default=list)
    support: Mapped[int] = mapped_column(Integer, default=1)
    example: Mapped[str] = mapped_column(Text, default="")
    source_events: Mapped[list] = mapped_column(JSON, default=list)
    retired_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RuleStats(Base):
    """Attribution for one rule: correction cost on drafts that used it versus drafts that did not."""

    __tablename__ = "rule_stats"

    rule_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # Reason: learned (learned_rules) or programming (programming_lessons).
    source: Mapped[str] = mapped_column(String(20), default="learned")
    shown: Mapped[int] = mapped_column(Integer, default=0)
    observed_with: Mapped[int] = mapped_column(Integer, default=0)
    observed_without: Mapped[int] = mapped_column(Integer, default=0)
    cost_with: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_without: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Reason: cost_with minus cost_without; below zero means the rule saves corrections.
    delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BanditArm(Base):
    """Reward so far for one option of a learned choice, such as one model for one agent role."""

    __tablename__ = "bandit_arms"

    # Reason: a decision such as "model:analysis".
    decision: Mapped[str] = mapped_column(String(80), primary_key=True)
    arm: Mapped[str] = mapped_column(String(120), primary_key=True)
    pulls: Mapped[int] = mapped_column(Integer, default=0)
    observed: Mapped[int] = mapped_column(Integer, default=0)
    mean_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CallRecord(Base):
    """One model call kept for fine-tuning: instructions, prompt, and output.

    Kept only when LEARNING_STORE_PROMPTS is on, only for agents whose prompts carry
    briefs and questionnaires rather than respondent answers, with emails and phone
    numbers masked.
    """

    __tablename__ = "call_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    revision_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))
    instructions: Mapped[str] = mapped_column(Text)
    prompt: Mapped[str] = mapped_column(Text)
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
