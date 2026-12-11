"""为联想待办保留重要度、意图和来源独白。"""

from alembic import op

from aureus.core.open_loops_schema import (
    OPEN_LOOP_OBJECTS,
    THOUGHT_TODO_COLUMNS,
    THOUGHT_TODO_OBJECTS,
)

revision = "0020_thought_todos"
down_revision = "0019_profile_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """旧未完事项无需改写，只有新联想待办会登记来源。"""
    for column in THOUGHT_TODO_COLUMNS:
        op.execute(f"ALTER TABLE open_loops ADD COLUMN {column}")
    op.drop_index("uq_open_loops_active")
    op.execute(THOUGHT_TODO_OBJECTS["index", "uq_open_loops_active"])


def downgrade() -> None:
    """旧版无法保存联想待办的来源与重要度。"""
    existing = op.get_bind().exec_driver_sql(
        "SELECT 1 FROM open_loops WHERE intent IS NOT NULL LIMIT 1"
    )
    if existing.first():
        raise ValueError("旧版无法表示已有的联想待办")
    op.drop_index("uq_open_loops_active")
    for column in reversed(THOUGHT_TODO_COLUMNS):
        op.drop_column("open_loops", column.split()[0])
    op.execute(OPEN_LOOP_OBJECTS["index", "uq_open_loops_active"])
