"""Preserve independent observations of canonical facts and first deliveries (D516)."""

from alembic import context, op

from aureus.common.fact_support_schema import FACT_SUPPORT_OBJECTS
from aureus.core.schema_matching import matches_definition

revision = "0035_fact_supports"
down_revision = "0034_summary_work"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Legacy evidence stays in its original row until a new observation is attached."""
    for key, statement in FACT_SUPPORT_OBJECTS.items():
        if not context.is_offline_mode():
            existing = (
                op.get_bind()
                .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
                .scalar_one_or_none()
            )
            if existing is not None:
                if not matches_definition(key, existing, (statement,)):
                    raise ValueError(f"Unexpected {key[0]} definition for {key[1]}")
                continue
        op.execute(statement)


def downgrade() -> None:
    """Never downgrade through an active receipt, evidence group or removal."""
    for kind, name in reversed(FACT_SUPPORT_OBJECTS):
        if kind == "table":
            if (
                not context.is_offline_mode()
                and op.get_bind().exec_driver_sql(f"SELECT 1 FROM {name} LIMIT 1").first()
            ):
                raise ValueError("旧版无法保留独立事实证据和回复回执")
            op.drop_table(name)
