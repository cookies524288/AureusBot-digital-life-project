"""Canonical SQLite schema baseline (D270)."""

from alembic import op

from aureus.core.migration_schema import create_schema

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Build the supported schema for a fresh database."""
    create_schema(op.get_bind())


def downgrade() -> None:
    """The canonical baseline contains user data structures and is irreversible."""
    raise RuntimeError("canonical baseline 不支持降级")
