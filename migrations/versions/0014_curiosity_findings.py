"""保留探索收获的真实兴趣或未完之事来源（D344）。"""

from alembic import op

from aureus.core.migration_schema import CANONICAL_OBJECTS
from aureus.core.open_loops_schema import CURIOSITY_FINDINGS_TABLE, CURIOSITY_FINDINGS_TRIGGER

revision = "0014_curiosity_findings"
down_revision = "0013_open_loops"
branch_labels = None
depends_on = None

_COLUMNS = "id, interest_id, text, page_title, page_url, created_at, shared_at, shared_record_id"


def _rebuild(table: str, rewrite: str) -> None:
    op.rename_table("findings", "findings_d344_previous")
    op.execute(table)
    op.execute(f"INSERT INTO findings ({_COLUMNS}) SELECT {_COLUMNS} FROM findings_d344_previous")
    op.drop_table("findings_d344_previous")
    for name in ("no_delete_findings", "no_replace_findings"):
        statement = CANONICAL_OBJECTS[("trigger", name)]
        assert statement is not None
        op.execute(statement)
    op.execute(rewrite)


def upgrade() -> None:
    """保留原始收获，允许新增未完之事来源。"""
    _rebuild(CURIOSITY_FINDINGS_TABLE, CURIOSITY_FINDINGS_TRIGGER)


def downgrade() -> None:
    """旧版无法表示好奇来源时拒绝降级，避免丢失收获。"""
    existing = op.get_bind().exec_driver_sql(
        "SELECT 1 FROM findings WHERE open_loop_id IS NOT NULL LIMIT 1"
    )
    if existing.first():
        raise ValueError("旧版无法表示已有的好奇探索收获")
    original = CANONICAL_OBJECTS[("table", "findings")]
    rewrite = CANONICAL_OBJECTS[("trigger", "no_rewrite_findings")]
    assert original is not None and rewrite is not None
    _rebuild(original, rewrite)
