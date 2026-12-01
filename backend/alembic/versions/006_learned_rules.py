"""Rules learned for every agent, with scopes, and per-rule attribution.

Revision ID: 006_learned_rules
Revises: 005_learning_phase1
Create Date: 2026-11-30
"""

from alembic import op

from app.db.base import Base
from app.models import tables as _tables  # noqa: F401

revision = "006_learned_rules"
down_revision = "005_learning_phase1"
branch_labels = None
depends_on = None

TABLES = ("learned_rules", "rule_stats")


def upgrade() -> None:
    """Create the rule and attribution tables if they are missing."""
    for name in TABLES:
        Base.metadata.tables[name].create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Drop the rule and attribution tables."""
    for name in reversed(TABLES):
        Base.metadata.tables[name].drop(bind=op.get_bind(), checkfirst=True)
