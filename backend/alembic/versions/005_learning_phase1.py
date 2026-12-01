"""Provenance of system revisions and replay runs for the learning loop.

Revision ID: 005_learning_phase1
Revises: 004_programming_lessons
Create Date: 2026-11-30
"""

from alembic import op

from app.db.base import Base
from app.models import tables as _tables  # noqa: F401

revision = "005_learning_phase1"
down_revision = "004_programming_lessons"
branch_labels = None
depends_on = None

TABLES = ("revision_provenance", "replay_runs")


def upgrade() -> None:
    """Create the provenance and replay tables if they are missing."""
    for name in TABLES:
        Base.metadata.tables[name].create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Drop the provenance and replay tables."""
    for name in reversed(TABLES):
        Base.metadata.tables[name].drop(bind=op.get_bind(), checkfirst=True)
