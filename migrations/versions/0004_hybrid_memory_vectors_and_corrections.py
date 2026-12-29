"""新增精炼知识向量、纠错审计和强化状态（D294）。"""

from alembic import op

revision = "0004_hybrid_memory"
down_revision = "0003_expression_runtime_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """分开存放派生索引、操作审计、标脏记录和召回强化信息。"""
    op.execute(
        """
        CREATE TABLE memory_knowledge_vectors (
            embedding_space TEXT NOT NULL,
            item_kind TEXT NOT NULL,
            item_key TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            vector_blob BLOB NOT NULL,
            updated_at REAL NOT NULL,
            PRIMARY KEY (embedding_space, item_kind, item_key)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE memory_correction_audits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id TEXT UNIQUE NOT NULL,
            old_fact_key TEXT NOT NULL,
            new_fact_key TEXT NOT NULL,
            affected_summary_keys TEXT NOT NULL,
            affected_person_ids TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            rolled_back_at TEXT
        )
        """
    )
    op.execute(
        """
        CREATE TABLE memory_stale_marks (
            target_kind TEXT NOT NULL,
            target_key TEXT NOT NULL,
            reason TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            marked_at TEXT NOT NULL,
            resolved_at TEXT,
            PRIMARY KEY (target_kind, target_key, operation_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE memory_reinforcement (
            item_kind TEXT NOT NULL,
            item_key TEXT NOT NULL,
            reinforce_count INTEGER NOT NULL DEFAULT 0,
            last_reinforced_at REAL NOT NULL,
            useful_votes INTEGER NOT NULL DEFAULT 0,
            not_useful_votes INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (item_kind, item_key)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_memory_correction_old_fact "
        "ON memory_correction_audits (old_fact_key, status)"
    )
    op.execute(
        "CREATE INDEX ix_memory_correction_new_fact "
        "ON memory_correction_audits (new_fact_key, status)"
    )
    op.execute("CREATE INDEX ix_memory_stale_operation ON memory_stale_marks (operation_id)")


def downgrade() -> None:
    """移除 0004 状态，保留 0003 及以前的原有结构和数据。"""
    op.execute("DROP TABLE memory_stale_marks")
    op.execute("DROP TABLE memory_correction_audits")
    op.execute("DROP TABLE memory_reinforcement")
    op.execute("DROP TABLE memory_knowledge_vectors")
