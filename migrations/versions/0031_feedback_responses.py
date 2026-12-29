"""Keep verified replies to delivered QQ messages across restart (R69)."""

from alembic import context, op

from aureus.common.feedback_response_schema import FEEDBACK_RESPONSE_SCHEMA
from aureus.core.schema_matching import matches_definition

revision = "0031_feedback_responses"
down_revision = "0030_qq_moderation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Legacy observations contain no reliable links to original replies."""
    key = ("table", "feedback_responses")
    if not context.is_offline_mode():
        existing = (
            op.get_bind()
            .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
            .scalar_one_or_none()
        )
        if existing is not None:
            if not matches_definition(key, existing, (FEEDBACK_RESPONSE_SCHEMA,)):
                raise ValueError("Unexpected feedback response table definition")
            return
    op.execute(FEEDBACK_RESPONSE_SCHEMA)


def downgrade() -> None:
    """Removing links would count settled responses twice after restart."""
    if (
        not context.is_offline_mode()
        and op.get_bind().exec_driver_sql("SELECT 1 FROM feedback_responses LIMIT 1").first()
    ):
        raise ValueError("Feedback response evidence cannot be discarded")
    op.drop_table("feedback_responses")
