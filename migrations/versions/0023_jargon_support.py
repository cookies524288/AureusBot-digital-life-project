"""Keep the evidence keys supporting each jargon decision (D401)."""

from alembic import op

from aureus.core.post_baseline_schema import POST_BASELINE_OBJECTS

revision = "0023_jargon_support"
down_revision = "0022_qzone_messages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve previous decisions without guessing their source keys."""
    op.execute(POST_BASELINE_OBJECTS["table", "language_jargon_support"])


def downgrade() -> None:
    """Losing evidence keys would let a withdrawn example invalidate a later decision."""
    if op.get_bind().exec_driver_sql("SELECT 1 FROM language_jargon_support LIMIT 1").first():
        raise ValueError("旧版无法保留黑话释义的证据来源。")
    op.drop_table("language_jargon_support")
