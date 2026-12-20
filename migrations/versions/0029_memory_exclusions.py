"""Disable legacy text removals and persist source exclusions (D457)."""

from alembic import context, op

from aureus.common.memory_exclusions_schema import DISABLE_LEGACY, EXCLUSIONS_SCHEMA
from aureus.core.schema_matching import matches_definition

revision = "0029_memory_exclusions"
down_revision = "0028_owner_grants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Migrate reversible text flags without discarding content or edits."""
    key = ("table", "memory_exclusions")
    if not context.is_offline_mode():
        existing = (
            op.get_bind()
            .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
            .scalar_one_or_none()
        )
        if existing is not None:
            if not matches_definition(key, existing, (EXCLUSIONS_SCHEMA,)):
                raise ValueError("Unexpected memory exclusion table definition")
            return
    op.execute(EXCLUSIONS_SCHEMA)
    # The earliest edit schema predates the reversible removal column.
    if (
        context.is_offline_mode()
        or op.get_bind()
        .exec_driver_sql("SELECT 1 FROM pragma_table_info('memory_edits') WHERE name='is_removed'")
        .first()
    ):
        op.execute(DISABLE_LEGACY)


def downgrade() -> None:
    """Do not downgrade through irreversible exclusions."""
    if (
        not context.is_offline_mode()
        and op.get_bind().exec_driver_sql("SELECT 1 FROM memory_exclusions LIMIT 1").first()
    ):
        raise ValueError("Permanent memory exclusions cannot be discarded")
    op.drop_table("memory_exclusions")
