"""Bandit arms for learned choices, and model calls kept for fine-tuning.

Revision ID: 007_bandits_and_calls
Revises: 006_learned_rules
Create Date: 2026-11-30
"""

from alembic import op

from app.db.base import Base
from app.models import tables as _tables  # noqa: F401

revision = "007_bandits_and_calls"
down_revision = "006_learned_rules"
branch_labels = None
depends_on = None

TABLES = ("bandit_arms", "call_records")


def upgrade() -> None:
    """Create the bandit and call tables if they are missing."""
    for name in TABLES:
        Base.metadata.tables[name].create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Drop the bandit and call tables."""
    for name in reversed(TABLES):
        Base.metadata.tables[name].drop(bind=op.get_bind(), checkfirst=True)
