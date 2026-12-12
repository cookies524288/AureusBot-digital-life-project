"""保留来源会话不明的联想待办的私有属性。"""

from alembic import op

from aureus.core.open_loops_schema import (
    INTERNAL_THOUGHT_COLUMN,
    INTERNAL_THOUGHT_OBJECTS,
    THOUGHT_TODO_OBJECTS,
)

revision = "0021_internal_thoughts"
down_revision = "0020_thought_todos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """旧事项保留其原有的会话范围。"""
    op.execute(f"ALTER TABLE open_loops ADD COLUMN {INTERNAL_THOUGHT_COLUMN}")
    op.drop_index("uq_open_loops_active")
    op.execute(INTERNAL_THOUGHT_OBJECTS["index", "uq_open_loops_active"])


def downgrade() -> None:
    """有仅限内部的待办时，旧结构不能表达其范围。"""
    existing = op.get_bind().exec_driver_sql("SELECT 1 FROM open_loops WHERE internal_only LIMIT 1")
    if existing.first():
        raise ValueError("旧版无法表示仅供自己回想的待办")
    op.drop_index("uq_open_loops_active")
    op.drop_column("open_loops", "internal_only")
    op.execute(THOUGHT_TODO_OBJECTS["index", "uq_open_loops_active"])
