"""给精选工作记忆记录增加来源类型复合主键。"""

from alembic import op

revision = "0017_focus_memory_source_kind"
down_revision = "0016_ledger_budget_index"
branch_labels = None
depends_on = None


def _rebuild(table: str, columns: str, copy_columns: str) -> None:
    op.execute(f"ALTER TABLE {table} RENAME TO {table}_old")
    op.execute(f"CREATE TABLE {table} ({columns})")
    op.execute(
        f"INSERT INTO {table} (source_kind, {copy_columns}) "
        f"SELECT 'timeline', {copy_columns} FROM {table}_old"
    )
    op.drop_table(f"{table}_old")


def upgrade() -> None:
    """保留现有 timeline 项，并为三张表建立来源复合主键。"""
    _rebuild(
        "working_memory_focus_items",
        "source_kind TEXT NOT NULL DEFAULT 'timeline', record_id INTEGER NOT NULL, "
        "source TEXT NOT NULL, why TEXT NOT NULL, scope_label TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL, PRIMARY KEY (source_kind, record_id)",
        "record_id, source, why, scope_label, created_at",
    )
    _rebuild(
        "working_memory_focus_seen",
        "source_kind TEXT NOT NULL DEFAULT 'timeline', record_id INTEGER NOT NULL, "
        "seen_at TEXT NOT NULL, PRIMARY KEY (source_kind, record_id)",
        "record_id, seen_at",
    )
    _rebuild(
        "working_memory_focus_archive",
        "source_kind TEXT NOT NULL DEFAULT 'timeline', record_id INTEGER NOT NULL, "
        "summary_id INTEGER NOT NULL, PRIMARY KEY (source_kind, record_id)",
        "record_id, summary_id",
    )


def downgrade() -> None:
    """回退到原有 timeline 单编号主键。"""
    for table in (
        "working_memory_focus_items",
        "working_memory_focus_seen",
        "working_memory_focus_archive",
    ):
        existing = op.get_bind().exec_driver_sql(
            f"SELECT 1 FROM {table} WHERE source_kind != 'timeline' LIMIT 1"
        )
        if existing.first() is not None:
            raise ValueError("旧版无法表示已有的 inbox 精选工作记忆")
    for table, columns in (
        (
            "working_memory_focus_archive",
            "record_id INTEGER PRIMARY KEY, summary_id INTEGER NOT NULL",
        ),
        (
            "working_memory_focus_seen",
            "record_id INTEGER PRIMARY KEY, seen_at TEXT NOT NULL",
        ),
        (
            "working_memory_focus_items",
            "record_id INTEGER PRIMARY KEY, source TEXT NOT NULL, why TEXT NOT NULL, "
            "scope_label TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL",
        ),
    ):
        if table.endswith("archive"):
            copy_columns = "record_id, summary_id"
        elif table.endswith("seen"):
            copy_columns = "record_id, seen_at"
        else:
            copy_columns = "record_id, source, why, scope_label, created_at"
        op.execute(f"ALTER TABLE {table} RENAME TO {table}_new")
        op.execute(f"CREATE TABLE {table} ({columns})")
        op.execute(
            f"INSERT INTO {table} ({copy_columns}) SELECT {copy_columns} "
            f"FROM {table}_new WHERE source_kind = 'timeline'"
        )
        op.drop_table(f"{table}_new")
