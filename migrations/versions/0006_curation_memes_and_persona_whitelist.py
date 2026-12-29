"""本地梗百科、策展报告和黑话复核记录（D296）。"""

from alembic import op

revision = "0006_curation_memes"
down_revision = "0005_people_social_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """新增原件和 FTS5 派生索引；熟人白名单使用配置。"""
    op.execute("""
        CREATE TABLE meme_wiki_entries (
            id INTEGER PRIMARY KEY,
            normalized_name TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            aliases TEXT NOT NULL DEFAULT '',
            meaning TEXT NOT NULL,
            origin TEXT NOT NULL DEFAULT ''
        )
    """)
    op.execute("""
        CREATE VIRTUAL TABLE meme_wiki_fts USING fts5(
            normalized_name, aliases, meaning,
            content='meme_wiki_entries', content_rowid='id', tokenize='trigram'
        )
    """)
    op.execute("""
        CREATE TRIGGER meme_wiki_fts_insert AFTER INSERT ON meme_wiki_entries BEGIN
            INSERT INTO meme_wiki_fts(rowid, normalized_name, aliases, meaning)
            VALUES (new.id, new.normalized_name, new.aliases, new.meaning);
        END
    """)
    op.execute("""
        CREATE TRIGGER meme_wiki_fts_update AFTER UPDATE ON meme_wiki_entries BEGIN
            INSERT INTO meme_wiki_fts(meme_wiki_fts, rowid, normalized_name, aliases, meaning)
            VALUES ('delete', old.id, old.normalized_name, old.aliases, old.meaning);
            INSERT INTO meme_wiki_fts(rowid, normalized_name, aliases, meaning)
            VALUES (new.id, new.normalized_name, new.aliases, new.meaning);
        END
    """)
    op.execute("""
        CREATE TRIGGER meme_wiki_fts_delete AFTER DELETE ON meme_wiki_entries BEGIN
            INSERT INTO meme_wiki_fts(meme_wiki_fts, rowid, normalized_name, aliases, meaning)
            VALUES ('delete', old.id, old.normalized_name, old.aliases, old.meaning);
        END
    """)
    op.execute("""
        CREATE TABLE curation_runs (
            run_id TEXT PRIMARY KEY NOT NULL,
            mode TEXT NOT NULL CHECK (mode IN ('report', 'apply')),
            kind TEXT NOT NULL CHECK (kind IN ('expression', 'jargon', 'emoji')),
            scanned INTEGER NOT NULL,
            merged INTEGER NOT NULL,
            disabled INTEGER NOT NULL,
            enriched INTEGER NOT NULL,
            reverified INTEGER NOT NULL,
            items TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        )
    """)
    op.execute("""
        CREATE INDEX ix_curation_runs_kind_time ON curation_runs(kind, recorded_at DESC)
    """)
    op.execute("""
        CREATE TABLE jargon_verification_state (
            entry_key TEXT PRIMARY KEY NOT NULL,
            verified_at TEXT NOT NULL,
            evidence_count INTEGER NOT NULL,
            passed INTEGER NOT NULL CHECK (passed IN (0, 1))
        )
    """)


def downgrade() -> None:
    """移除本次新增状态，保留 0005 及以前的数据。"""
    op.execute("DROP TABLE jargon_verification_state")
    op.execute("DROP TABLE curation_runs")
    op.execute("DROP TRIGGER meme_wiki_fts_delete")
    op.execute("DROP TRIGGER meme_wiki_fts_update")
    op.execute("DROP TRIGGER meme_wiki_fts_insert")
    op.execute("DROP TABLE meme_wiki_fts")
    op.execute("DROP TABLE meme_wiki_entries")
