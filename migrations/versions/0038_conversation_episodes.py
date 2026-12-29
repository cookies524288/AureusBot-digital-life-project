"""Track conversation episodes and their ordered supporting source revisions (D518)."""

from alembic import context, op

from aureus.common.conversation_episode_schema import EPISODE_OBJECTS
from aureus.core.schema_matching import matches_definition

revision = "0038_conversation_episodes"
down_revision = "0037_memory_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create no automatic historical work during an upgrade."""
    for key, statement in EPISODE_OBJECTS.items():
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


def downgrade() -> None:
    """Refuse downgrades through existing event projections and pending inputs."""
    tables = [name for kind, name in reversed(EPISODE_OBJECTS) if kind == "table"]
    if not context.is_offline_mode() and any(
        op.get_bind().exec_driver_sql(f"SELECT 1 FROM {name} LIMIT 1").first() for name in tables
    ):
        raise ValueError("旧版无法保留会话事件与来源记录")
    for name in tables:
        op.drop_table(name)
