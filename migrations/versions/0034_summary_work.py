"""Fence pre-upgrade chat originals and preserve resumable window progress (D516)."""

from alembic import context, op

from aureus.common.summary_work_schema import SUMMARY_WORK_OBJECTS
from aureus.core.schema_matching import matches_definition

revision = "0034_summary_work"
down_revision = "0033_memo_revisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Capture native high-water marks once, without enumerating routes or messages."""
    for key, statement in SUMMARY_WORK_OBJECTS.items():
        if not context.is_offline_mode():
            existing = (
                op.get_bind()
                .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
                .scalar_one_or_none()
            )
            if existing is not None:
                if not matches_definition(key, existing, (statement,)):
                    raise ValueError(f"Unexpected {key[0]} definition for {key[1]}")
                continue
        op.execute(statement)

    # A stamped legacy database may never have had QQ enabled. A cleared one may
    # have no remaining rows even though its high-water mark is nonzero.
    inbox = ["0", "0"]
    for index, (table, column) in enumerate(
        (("inbox_messages", "id"), ("inbox_message_sequence", "high_water"))
    ):
        if (
            context.is_offline_mode()
            or op.get_bind()
            .exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,))
            .first()
        ):
            inbox[index] = f"coalesce((SELECT max({column}) FROM {table}),0)"
    op.execute(
        f"""INSERT INTO memory_summary_cutover(family,sequence) VALUES
            ('inbox',max({inbox[0]},{inbox[1]})),
            ('timeline',coalesce((SELECT max(id) FROM timeline),0))
            ON CONFLICT(family) DO NOTHING"""
    )


def downgrade() -> None:
    """Refuse to lose work or move a pre-upgrade fence during a downgrade."""
    if (
        not context.is_offline_mode()
        and op.get_bind()
        .exec_driver_sql(
            """SELECT 1 FROM memory_summary_cutover WHERE sequence>0
           UNION ALL SELECT 1 FROM memory_summary_progress
           UNION ALL SELECT 1 FROM memory_summary_work LIMIT 1"""
        )
        .first()
    ):
        raise ValueError("旧版无法保留会话整理范围和进度")
    for kind, name in reversed(SUMMARY_WORK_OBJECTS):
        if kind == "table":
            op.drop_table(name)
