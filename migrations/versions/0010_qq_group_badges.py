"""保留 QQ 来信原件上的群头衔和等级（D335）。"""

from alembic import context, op

revision = "0010_qq_group_badges"
down_revision = "0009_profile_refresh"
branch_labels = None
depends_on = None

_COLUMNS = ("sender_group_title", "sender_group_level")


def upgrade() -> None:
    """为旧原件增加可空字段，兼容导入已带群资料的数据库。"""
    present = (
        set()
        if context.is_offline_mode()
        else {row[1] for row in op.get_bind().exec_driver_sql("PRAGMA table_info(inbox_messages)")}
    )
    for column in _COLUMNS:
        if column not in present:
            op.execute(f"ALTER TABLE inbox_messages ADD COLUMN {column} TEXT")


def downgrade() -> None:
    """删除群徽标字段，保留消息和已读信息。"""
    for column in reversed(_COLUMNS):
        op.execute(f"ALTER TABLE inbox_messages DROP COLUMN {column}")
