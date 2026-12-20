"""Separate owner grants from account ownership (D455)."""

from alembic import context, op

from aureus.common.owner_grants_schema import OWNER_GRANTS_SCHEMA, VERIFIED_OWNER_LINKS
from aureus.core.schema_matching import matches_definition

revision = "0028_owner_grants"
down_revision = "0027_language_maintenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Only a recorded private confirmation proves independent verification."""
    key = ("table", "owner_grants")
    if not context.is_offline_mode():
        existing = (
            op.get_bind()
            .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
            .scalar_one_or_none()
        )
        if existing is not None:
            if not matches_definition(key, existing, (OWNER_GRANTS_SCHEMA,)):
                raise ValueError("Unexpected owner grants table definition")
            return
    op.execute(OWNER_GRANTS_SCHEMA)
    # Only migrate on creation. Old timeline records must never revive a revoked grant.
    op.execute(VERIFIED_OWNER_LINKS)


def downgrade() -> None:
    """Keep the effective account mapping on downgrade."""
    op.drop_table("owner_grants")
