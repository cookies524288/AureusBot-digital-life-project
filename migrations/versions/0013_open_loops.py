"""创建自主未完之事存储（D343）。"""

from alembic import op

from aureus.core.open_loops_schema import OPEN_LOOP_OBJECTS

revision = "0013_open_loops"
down_revision = "0012_body_vital_signs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建未完之事和活跃条目唯一索引。"""
    for statement in OPEN_LOOP_OBJECTS.values():
        op.execute(statement)



def downgrade() -> None:
    """移除未完之事存储。"""
    op.drop_table("open_loops")
