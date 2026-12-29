"""会话规则、注意事项和修改审计（D298）。"""

from alembic import op

revision = "0007_session_prompts_notes"
down_revision = "0006_curation_memes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """增加会话设置与可回退的注意事项。"""
    op.execute("""CREATE TABLE session_settings (
    scope_key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    manual_prompt TEXT NOT NULL DEFAULT '',
    notes_locked INTEGER NOT NULL DEFAULT 0,
    last_bot_note_at TEXT,
    updated_at TEXT NOT NULL
)""")
    op.execute("""CREATE TABLE session_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_key TEXT NOT NULL REFERENCES session_settings(scope_key),
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    evidence_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)""")
    op.execute("""CREATE TABLE session_note_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_key TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    note_id INTEGER,
    before_content TEXT,
    after_content TEXT,
    reason TEXT NOT NULL,
    evidence_ref TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
)""")
    op.execute("""CREATE INDEX ix_session_notes_scope ON session_notes(scope_key, id)""")
    op.execute("""CREATE INDEX ix_session_note_audit_scope ON session_note_audit(scope_key, id)""")


def downgrade() -> None:
    """只移除 D298 新增表，保留原始会话记录。"""
    op.execute("DROP TABLE session_note_audit")
    op.execute("DROP TABLE session_notes")
    op.execute("DROP TABLE session_settings")
