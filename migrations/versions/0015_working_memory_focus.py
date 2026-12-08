"""保存 focus 精选工作记忆与自我行为轨迹（D345）。"""

from alembic import op

revision = "0015_working_memory_focus"
down_revision = "0014_curiosity_findings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建精选缓冲、审阅游标和活动记录。"""
    op.execute("""CREATE TABLE working_memory_focus_items (
        record_id INTEGER PRIMARY KEY, source TEXT NOT NULL, why TEXT NOT NULL,
        scope_label TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)""")
    op.execute("""CREATE TABLE working_memory_focus_seen (
        record_id INTEGER PRIMARY KEY, seen_at TEXT NOT NULL)""")
    op.execute("""CREATE TABLE working_memory_focus_archive (
        record_id INTEGER PRIMARY KEY, summary_id INTEGER NOT NULL)""")
    op.execute("""CREATE TABLE working_memory_activity_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL,
        kind TEXT NOT NULL, summary TEXT NOT NULL, scope_label TEXT)""")


def downgrade() -> None:
    """移除精选工作记忆表。"""
    op.drop_table("working_memory_activity_log")
    op.drop_table("working_memory_focus_seen")
    op.drop_table("working_memory_focus_archive")
    op.drop_table("working_memory_focus_items")
