"""Persist language maintenance cadence and review cursors (D447)."""

from alembic import context, op

from aureus.common.language_maintenance_schema import LANGUAGE_MAINTENANCE_SCHEMA
from aureus.core.schema_matching import matches_definition

revision = "0027_language_maintenance"
down_revision = "0026_inbox_heard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve existing progress when a standalone language store is adopted."""
    key = ("table", "language_maintenance")
    if not context.is_offline_mode():
        existing = (
            op.get_bind()
            .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
            .scalar_one_or_none()
        )
        if existing is not None:
            if not matches_definition(key, existing, (LANGUAGE_MAINTENANCE_SCHEMA,)):
                raise ValueError("Unexpected language maintenance table definition")
            return
    op.execute(LANGUAGE_MAINTENANCE_SCHEMA)


def downgrade() -> None:
    """Drop scheduling state without changing original learning records."""
    op.drop_table("language_maintenance")
