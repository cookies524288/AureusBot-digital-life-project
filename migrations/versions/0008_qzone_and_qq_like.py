"""QQ 空间读到的动态与平台行动账本（D300）。"""

from alembic import op

revision = "0008_qzone_and_qq_like"
down_revision = "0007_session_prompts_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """加入空间去重记录和两类行动账本。"""
    op.execute("""CREATE TABLE qzone_feeds (
    feed_id TEXT PRIMARY KEY,
    author_account_id TEXT NOT NULL,
    author_name TEXT NOT NULL,
    content TEXT NOT NULL,
    published_at TEXT,
    first_seen_at TEXT NOT NULL,
    liked_by_me INTEGER NOT NULL DEFAULT 0,
    commented_by_me INTEGER NOT NULL DEFAULT 0
)""")
    op.execute("""CREATE TABLE qzone_action_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_kind TEXT NOT NULL,
    target_id TEXT NOT NULL DEFAULT '',
    budget_day TEXT NOT NULL,
    outcome TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
)""")
    op.execute(
        """CREATE INDEX idx_qzone_ledger_day ON qzone_action_ledger(budget_day, action_kind)"""
    )
    op.execute("""CREATE TABLE qq_like_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_account_id TEXT NOT NULL,
    times INTEGER NOT NULL,
    budget_day TEXT NOT NULL,
    outcome TEXT NOT NULL,
    recorded_at TEXT NOT NULL
)""")
    op.execute("""CREATE INDEX idx_qq_like_day ON qq_like_ledger(budget_day, target_account_id)""")


def downgrade() -> None:
    """移除 D300 新增的三张表及从属索引。"""
    op.execute("DROP TABLE qq_like_ledger")
    op.execute("DROP TABLE qzone_action_ledger")
    op.execute("DROP TABLE qzone_feeds")
