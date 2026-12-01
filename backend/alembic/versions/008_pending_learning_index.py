"""Mark handled learning events in an indexed column instead of a JSON flag.

Revision ID: 008_pending_learning_index
Revises: 007_bandits_and_calls
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "008_pending_learning_index"
down_revision = "007_bandits_and_calls"
branch_labels = None
depends_on = None

_KINDS = ("questionnaire_edit", "report_edit", "artifact_edit", "analysis_followup", "feedback")


def upgrade() -> None:
    """Add ``distilled_at`` and its index, then copy the old ``payload.distilled`` flag."""
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("learning_events")}
    if "distilled_at" not in columns:
        op.add_column(
            "learning_events",
            sa.Column("distilled_at", sa.DateTime(timezone=True), nullable=True),
        )
    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("learning_events")}
    if "ix_learning_events_pending" not in indexes:
        op.create_index("ix_learning_events_pending", "learning_events", ["distilled_at", "kind"])
    events = sa.table(
        "learning_events",
        sa.column("id", sa.String),
        sa.column("kind", sa.String),
        sa.column("payload", sa.JSON),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("distilled_at", sa.DateTime(timezone=True)),
    )
    rows = bind.execute(
        sa.select(events.c.id, events.c.payload, events.c.created_at).where(
            events.c.kind.in_(_KINDS), events.c.distilled_at.is_(None)
        )
    ).all()
    for row_id, payload, created_at in rows:
        if (payload or {}).get("distilled"):
            bind.execute(
                sa.update(events).where(events.c.id == row_id).values(distilled_at=created_at)
            )


def downgrade() -> None:
    """Drop the index and column."""
    op.drop_index("ix_learning_events_pending", table_name="learning_events")
    op.drop_column("learning_events", "distilled_at")
