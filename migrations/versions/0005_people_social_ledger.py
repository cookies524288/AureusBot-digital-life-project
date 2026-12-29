"""新增关系账本和互动统计（D295）。"""

from alembic import op

revision = "0005_people_social_ledger"
down_revision = "0004_hybrid_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """新增线头、互动统计和群友间关系边。"""
    op.execute("""
        CREATE TABLE person_threads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id INTEGER NOT NULL REFERENCES people(id),
            topic TEXT NOT NULL,
            evidence_ref TEXT NOT NULL,
            source_scope TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK (status IN ('open','fulfilled','expired','dismissed')),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            closed_at TEXT
        )
    """)
    op.execute("""
        CREATE INDEX idx_person_threads_open ON person_threads(person_id, status, expires_at)
    """)
    op.execute("""
        CREATE TABLE person_interaction_stats (
            person_id INTEGER PRIMARY KEY REFERENCES people(id),
            last_inbound_at TEXT,
            last_outbound_at TEXT,
            last_bidirectional_at TEXT,
            unanswered_outbound_streak INTEGER NOT NULL DEFAULT 0,
            recent_reply_rate REAL,
            reply_samples TEXT NOT NULL DEFAULT '[]',
            positive_judge_streak INTEGER NOT NULL DEFAULT 0,
            last_judge_at TEXT,
            updated_at TEXT NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE person_social_edges (
            person_a_id INTEGER NOT NULL REFERENCES people(id),
            person_b_id INTEGER NOT NULL REFERENCES people(id),
            relation_kind TEXT NOT NULL CHECK (relation_kind IN ('friendly','banter','conflict')),
            strength REAL NOT NULL CHECK (strength BETWEEN 0.0 AND 1.0),
            evidence_ref TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (person_a_id, person_b_id),
            CHECK (person_a_id < person_b_id)
        )
    """)


def downgrade() -> None:
    """只移除本次新增的派生关系账本。"""
    op.execute("DROP TABLE person_social_edges")
    op.execute("DROP TABLE person_interaction_stats")
    op.execute("DROP TABLE person_threads")
