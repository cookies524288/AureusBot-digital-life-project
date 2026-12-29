"""${message}"""

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade() -> None:
    """执行本版本的增量 SQL。"""
    raise NotImplementedError("请先实现此数据库迁移")


def downgrade() -> None:
    """数据库变更只允许向前升级。"""
    raise RuntimeError("数据库迁移不支持降级")
