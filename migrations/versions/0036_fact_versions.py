"""Bind verified dependencies and preserve the chronology of corrected facts (D516)."""

from alembic import context, op

from aureus.common.fact_version_schema import FACT_VERSION_OBJECTS
from aureus.core.schema_matching import matches_definition

revision = "0036_fact_versions"
down_revision = "0035_fact_supports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Do not infer effective times for legacy rows without evidence timestamps."""
    for key, statement in FACT_VERSION_OBJECTS.items():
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
    """Refuse downgrades through live version and dependency records."""
    for kind, name in reversed(FACT_VERSION_OBJECTS):
        if kind == "table":
            if (
                not context.is_offline_mode()
                and op.get_bind().exec_driver_sql(f"SELECT 1 FROM {name} LIMIT 1").first()
            ):
                raise ValueError("旧版无法保留事实修订与依据关联")
            op.drop_table(name)
        elif name == "ix_fact_support_person":
            op.drop_index(name)
