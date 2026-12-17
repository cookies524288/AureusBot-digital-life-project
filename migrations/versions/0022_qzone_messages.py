"""Keep QQ Zone read and reply markers per account and message (D398)."""

from alembic import op

from aureus.core.post_baseline_schema import POST_BASELINE_OBJECTS

revision = "0022_qzone_messages"
down_revision = "0021_internal_thoughts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Existing post-level markers remain in qzone_feeds."""
    op.execute(POST_BASELINE_OBJECTS["table", "qzone_messages"])
    op.execute(POST_BASELINE_OBJECTS["table", "qzone_private_posts"])


def downgrade() -> None:
    """A previous release cannot preserve message-level read and reply state."""
    if op.get_bind().exec_driver_sql("SELECT 1 FROM qzone_messages LIMIT 1").first():
        raise ValueError("旧版无法保留 QQ 空间消息的已读和已回复状态。")
    if op.get_bind().exec_driver_sql("SELECT 1 FROM qzone_private_posts LIMIT 1").first():
        raise ValueError("旧版无法保留 QQ 空间私密说说的可见范围。")
    op.drop_table("qzone_private_posts")
    op.drop_table("qzone_messages")
