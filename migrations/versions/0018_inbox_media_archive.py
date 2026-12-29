"""建立会话图片原件目录和消息关联。"""

from alembic import op

from aureus.common.inbox_media_schema import MEDIA_OBJECTS

revision = "0018_inbox_media_archive"
down_revision = "0017_focus_memory_source_kind"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """给已有收件箱新增图片关联，保留平台标识和图注。"""
    for (kind, _), statement in MEDIA_OBJECTS.items():
        op.execute(
            statement.replace(f"CREATE {kind.upper()} ", f"CREATE {kind.upper()} IF NOT EXISTS ", 1)
        )


def downgrade() -> None:
    """拒绝丢弃已有的本地图片关联。"""
    if op.get_bind().exec_driver_sql("SELECT 1 FROM inbox_media_assets LIMIT 1").first():
        raise ValueError("旧版无法表示已有的会话媒体归档")
    for kind, name in reversed(MEDIA_OBJECTS):
        op.execute(f"DROP {kind.upper()} {name}")
