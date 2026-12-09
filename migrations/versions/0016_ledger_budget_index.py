"""为月度预算统计增加覆盖索引（D348）。"""

from alembic import op

revision = "0016_ledger_budget_index"
down_revision = "0015_working_memory_focus"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建月度账本求和所需的覆盖索引。"""
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_ledger_month_tokens "
        "ON ledger(timestamp, prompt_tokens, completion_tokens, organ_id)"
    )


def downgrade() -> None:
    """移除月度账本覆盖索引。"""
    op.execute("DROP INDEX IF EXISTS idx_ledger_month_tokens")
