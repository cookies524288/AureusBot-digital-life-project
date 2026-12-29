"""Track recent QQ originals actually heard by the heartbeat (D421)."""

from alembic import context, op

from aureus.common.inbox_message_schema import HEARD_OBJECTS
from aureus.core.schema_matching import matches_definition

revision = "0026_inbox_heard"
down_revision = "0025_qq_sender_nickname"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Accept the standalone store's definitions without deriving intake from read cursors."""
    for key, statement in HEARD_OBJECTS.items():
        if not context.is_offline_mode():
            existing = (
                op.get_bind()
                .exec_driver_sql("SELECT sql FROM sqlite_master WHERE type=? AND name=?", key)
                .scalar_one_or_none()
            )
            if existing is not None:
                if not matches_definition(key, existing, (statement,)):
                    raise ValueError(f"Unexpected {key[0]} definition: {key[1]}")
                continue
        op.execute(statement)


def downgrade() -> None:
    """Remove only the bounded review references, preserving all inbox originals."""
    for kind, name in reversed(HEARD_OBJECTS):
        op.execute(f"DROP {kind.upper()} {name}")
