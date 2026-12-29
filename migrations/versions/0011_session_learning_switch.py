"""会话级学习开关：在 session_settings 中新增默认关闭的 learning_enabled 列（D337）。"""

from alembic import op

revision = "0011_session_learning_switch"
down_revision = "0010_qq_group_badges"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """为既有与新建会话补充默认关闭的学习开关。"""
    op.execute(
        "ALTER TABLE session_settings ADD COLUMN learning_enabled INTEGER NOT NULL DEFAULT 0"
    )


def downgrade() -> None:
    """回退 D337 新增的会话学习开关列。"""
    op.execute("ALTER TABLE session_settings DROP COLUMN learning_enabled")
