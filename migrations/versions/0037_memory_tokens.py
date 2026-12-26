"""Create a disposable positional index without tokenizing legacy text at startup (D517)."""

from alembic import context, op

from aureus.common.memory_token_schema import TOKEN_OBJECTS
from aureus.core.schema_matching import matches_definition

revision = "0037_memory_tokens"
down_revision = "0036_fact_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Memory can also be opened as a standalone store."""
    for key, statement in TOKEN_OBJECTS.items():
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
    """The original memory, edits and long-term trigram indexes remain available."""
    for kind, name in reversed(TOKEN_OBJECTS):
        if kind == "table":
            op.drop_table(name)
