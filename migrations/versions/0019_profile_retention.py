"""将既有自动画像正文收敛为每人最新三份，保留审计引用。"""

from alembic import op

from aureus.common.profile_retention import PROFILE_RETENTION

revision = "0019_profile_retention"
down_revision = "0018_inbox_media_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """旧版正文在备份后按人物与版本号裁剪。"""
    op.execute(PROFILE_RETENTION)


def downgrade() -> None:
    """正文裁剪不逆向生成历史内容，审计与结构仍兼容旧版。"""
