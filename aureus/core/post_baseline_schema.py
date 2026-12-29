"""Canonical schema objects added by migrations after the baseline."""

# Preserve SQL as captured by the schema inventory.
# ruff: noqa: E501
from aureus.common.conversation_episode_schema import EPISODE_OBJECTS
from aureus.common.fact_support_schema import FACT_SUPPORT_OBJECTS
from aureus.common.fact_version_schema import FACT_VERSION_OBJECTS
from aureus.common.feedback_response_schema import FEEDBACK_RESPONSE_SCHEMA
from aureus.common.history_job_schema import HISTORY_JOB_OBJECTS
from aureus.common.image_memory_schema import IMAGE_MEMORY_OBJECTS, IMAGE_MEMORY_SHADOWS
from aureus.common.image_vector_schema import IMAGE_VECTOR_OBJECTS
from aureus.common.inbox_media_schema import MEDIA_OBJECTS
from aureus.common.inbox_message_schema import (
    CREATE_VISIBLE_INCOMING_INDEX,
    HEARD_OBJECTS,
    VISIBLE_INCOMING_INDEX,
)
from aureus.common.inbox_sent_media_schema import SENT_MEDIA_OBJECTS
from aureus.common.language_maintenance_schema import LANGUAGE_MAINTENANCE_SCHEMA
from aureus.common.memory_exclusions_schema import EXCLUSIONS_SCHEMA
from aureus.common.memory_token_schema import TOKEN_OBJECTS, TOKEN_SHADOWS
from aureus.common.owner_grants_schema import OWNER_GRANTS_SCHEMA
from aureus.common.qq_moderation import MODERATION_SCHEMA
from aureus.common.summary_work_schema import SUMMARY_WORK_OBJECTS
from aureus.core.memos_schema import MEMOS_UPDATED_INDEX, VERSIONED_MEMOS_TABLE
from aureus.core.open_loops_schema import INTERNAL_THOUGHT_OBJECTS

LEGACY_FOCUS_TABLES = {
    ("table", "working_memory_focus_items"): (
        "CREATE TABLE working_memory_focus_items (record_id INTEGER PRIMARY KEY, "
        "source TEXT NOT NULL, why TEXT NOT NULL, scope_label TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL)",
    ),
    ("table", "working_memory_focus_seen"): (
        "CREATE TABLE working_memory_focus_seen (record_id INTEGER PRIMARY KEY, seen_at TEXT NOT NULL)",
    ),
    ("table", "working_memory_focus_archive"): (
        "CREATE TABLE working_memory_focus_archive (record_id INTEGER PRIMARY KEY, summary_id INTEGER NOT NULL)",
    ),
}

POST_BASELINE_OBJECTS: dict[tuple[str, str], str] = {
    **SUMMARY_WORK_OBJECTS,
    **FACT_SUPPORT_OBJECTS,
    **FACT_VERSION_OBJECTS,
    **EPISODE_OBJECTS,
    **HISTORY_JOB_OBJECTS,
    **SENT_MEDIA_OBJECTS,
    **IMAGE_MEMORY_OBJECTS,
    **IMAGE_MEMORY_SHADOWS,
    **IMAGE_VECTOR_OBJECTS,
    **TOKEN_OBJECTS,
    **TOKEN_SHADOWS,
    **HEARD_OBJECTS,
    ("table", "feedback_responses"): FEEDBACK_RESPONSE_SCHEMA,
    ("table", "memory_exclusions"): EXCLUSIONS_SCHEMA,
    ("table", "qq_moderation"): MODERATION_SCHEMA,
    ("table", "owner_grants"): OWNER_GRANTS_SCHEMA,
    ("table", "language_maintenance"): LANGUAGE_MAINTENANCE_SCHEMA,
    **MEDIA_OBJECTS,
    **INTERNAL_THOUGHT_OBJECTS,
    ("table", "memos"): VERSIONED_MEMOS_TABLE,
    ("index", "idx_memos_updated"): MEMOS_UPDATED_INDEX,
    ("index", VISIBLE_INCOMING_INDEX): CREATE_VISIBLE_INCOMING_INDEX,
    ("index", "idx_ledger_month_tokens"): (
        "CREATE INDEX idx_ledger_month_tokens "
        "ON ledger(timestamp, prompt_tokens, completion_tokens, organ_id)"
    ),
    (
        "table",
        "working_memory_focus_items",
    ): "CREATE TABLE working_memory_focus_items (source_kind TEXT NOT NULL DEFAULT 'timeline', record_id INTEGER NOT NULL, source TEXT NOT NULL, why TEXT NOT NULL, scope_label TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, PRIMARY KEY (source_kind, record_id))",
    (
        "table",
        "working_memory_focus_seen",
    ): "CREATE TABLE working_memory_focus_seen (source_kind TEXT NOT NULL DEFAULT 'timeline', record_id INTEGER NOT NULL, seen_at TEXT NOT NULL, PRIMARY KEY (source_kind, record_id))",
    (
        "table",
        "working_memory_focus_archive",
    ): "CREATE TABLE working_memory_focus_archive (source_kind TEXT NOT NULL DEFAULT 'timeline', record_id INTEGER NOT NULL, summary_id INTEGER NOT NULL, PRIMARY KEY (source_kind, record_id))",
    (
        "table",
        "working_memory_activity_log",
    ): "CREATE TABLE working_memory_activity_log (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL, kind TEXT NOT NULL, summary TEXT NOT NULL, scope_label TEXT)",
    (
        "table",
        "expression_runtime_versions",
    ): "CREATE TABLE expression_runtime_versions (\n            space TEXT NOT NULL,\n            version INTEGER NOT NULL,\n            base_version INTEGER,\n            state TEXT NOT NULL CHECK (state IN ('staging', 'published')),\n            dimension INTEGER,\n            PRIMARY KEY (space, version)\n        )",
    (
        "table",
        "expression_runtime_version_vectors",
    ): "CREATE TABLE expression_runtime_version_vectors (\n            space TEXT NOT NULL,\n            version INTEGER NOT NULL,\n            entry_key TEXT NOT NULL,\n            fingerprint TEXT NOT NULL,\n            vector TEXT NOT NULL,\n            dimension INTEGER NOT NULL,\n            cluster INTEGER NOT NULL,\n            PRIMARY KEY (space, version, entry_key)\n        )",
    (
        "table",
        "expression_runtime_version_deletions",
    ): "CREATE TABLE expression_runtime_version_deletions (\n            space TEXT NOT NULL,\n            version INTEGER NOT NULL,\n            entry_key TEXT NOT NULL,\n            PRIMARY KEY (space, version, entry_key)\n        )",
    (
        "table",
        "expression_runtime_active_versions",
    ): "CREATE TABLE expression_runtime_active_versions (\n            space TEXT PRIMARY KEY,\n            version INTEGER NOT NULL\n        )",
    ("table", "memory_knowledge_vectors"): """CREATE TABLE memory_knowledge_vectors (
            embedding_space TEXT NOT NULL,
            item_kind TEXT NOT NULL,
            item_key TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            vector_blob BLOB NOT NULL,
            updated_at REAL NOT NULL,
            PRIMARY KEY (embedding_space, item_kind, item_key)
        )""",
    ("table", "memory_correction_audits"): """CREATE TABLE memory_correction_audits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation_id TEXT UNIQUE NOT NULL,
            old_fact_key TEXT NOT NULL,
            new_fact_key TEXT NOT NULL,
            affected_summary_keys TEXT NOT NULL,
            affected_person_ids TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            rolled_back_at TEXT
        )""",
    ("table", "memory_stale_marks"): """CREATE TABLE memory_stale_marks (
            target_kind TEXT NOT NULL,
            target_key TEXT NOT NULL,
            reason TEXT NOT NULL,
            operation_id TEXT NOT NULL,
            marked_at TEXT NOT NULL,
            resolved_at TEXT,
            PRIMARY KEY (target_kind, target_key, operation_id)
        )""",
    ("table", "memory_reinforcement"): """CREATE TABLE memory_reinforcement (
            item_kind TEXT NOT NULL,
            item_key TEXT NOT NULL,
            reinforce_count INTEGER NOT NULL DEFAULT 0,
            last_reinforced_at REAL NOT NULL,
            useful_votes INTEGER NOT NULL DEFAULT 0,
            not_useful_votes INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (item_kind, item_key)
        )""",
    ("index", "ix_memory_correction_old_fact"): (
        "CREATE INDEX ix_memory_correction_old_fact "
        "ON memory_correction_audits (old_fact_key, status)"
    ),
    ("index", "ix_memory_correction_new_fact"): (
        "CREATE INDEX ix_memory_correction_new_fact "
        "ON memory_correction_audits (new_fact_key, status)"
    ),
    ("index", "ix_memory_stale_operation"): (
        "CREATE INDEX ix_memory_stale_operation ON memory_stale_marks (operation_id)"
    ),
    ("table", "person_threads"): """CREATE TABLE person_threads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    topic TEXT NOT NULL,
    evidence_ref TEXT NOT NULL,
    source_scope TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('open','fulfilled','expired','dismissed')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    closed_at TEXT
)""",
    (
        "index",
        "idx_person_threads_open",
    ): """CREATE INDEX idx_person_threads_open ON person_threads(person_id, status, expires_at)""",
    ("table", "person_interaction_stats"): """CREATE TABLE person_interaction_stats (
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
)""",
    ("table", "person_social_edges"): """CREATE TABLE person_social_edges (
    person_a_id INTEGER NOT NULL REFERENCES people(id),
    person_b_id INTEGER NOT NULL REFERENCES people(id),
    relation_kind TEXT NOT NULL CHECK (relation_kind IN ('friendly','banter','conflict')),
    strength REAL NOT NULL CHECK (strength BETWEEN 0.0 AND 1.0),
    evidence_ref TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (person_a_id, person_b_id),
    CHECK (person_a_id < person_b_id)
)""",
    ("table", "curation_runs"): """CREATE TABLE curation_runs (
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
        )""",
    (
        "index",
        "ix_curation_runs_kind_time",
    ): """CREATE INDEX ix_curation_runs_kind_time ON curation_runs(kind, recorded_at DESC)
    """,
    ("table", "jargon_verification_state"): """CREATE TABLE jargon_verification_state (
            entry_key TEXT PRIMARY KEY NOT NULL,
            verified_at TEXT NOT NULL,
            evidence_count INTEGER NOT NULL,
            passed INTEGER NOT NULL CHECK (passed IN (0, 1))
        )""",
    ("table", "meme_wiki_entries"): """CREATE TABLE meme_wiki_entries (
            id INTEGER PRIMARY KEY,
            normalized_name TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            aliases TEXT NOT NULL DEFAULT '',
            meaning TEXT NOT NULL,
            origin TEXT NOT NULL DEFAULT ''
        )""",
    ("table", "meme_wiki_fts"): """CREATE VIRTUAL TABLE meme_wiki_fts USING fts5(
            normalized_name, aliases, meaning,
            content='meme_wiki_entries', content_rowid='id', tokenize='trigram'
        )""",
    (
        "table",
        "meme_wiki_fts_config",
    ): """CREATE TABLE 'meme_wiki_fts_config'(k PRIMARY KEY, v) WITHOUT ROWID""",
    (
        "table",
        "meme_wiki_fts_data",
    ): """CREATE TABLE 'meme_wiki_fts_data'(id INTEGER PRIMARY KEY, block BLOB)""",
    (
        "trigger",
        "meme_wiki_fts_delete",
    ): """CREATE TRIGGER meme_wiki_fts_delete AFTER DELETE ON meme_wiki_entries BEGIN
            INSERT INTO meme_wiki_fts(meme_wiki_fts, rowid, normalized_name, aliases, meaning)
            VALUES ('delete', old.id, old.normalized_name, old.aliases, old.meaning);
        END""",
    (
        "table",
        "meme_wiki_fts_docsize",
    ): """CREATE TABLE 'meme_wiki_fts_docsize'(id INTEGER PRIMARY KEY, sz BLOB)""",
    (
        "table",
        "meme_wiki_fts_idx",
    ): """CREATE TABLE 'meme_wiki_fts_idx'(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID""",
    (
        "trigger",
        "meme_wiki_fts_insert",
    ): """CREATE TRIGGER meme_wiki_fts_insert AFTER INSERT ON meme_wiki_entries BEGIN
            INSERT INTO meme_wiki_fts(rowid, normalized_name, aliases, meaning)
            VALUES (new.id, new.normalized_name, new.aliases, new.meaning);
        END""",
    (
        "trigger",
        "meme_wiki_fts_update",
    ): """CREATE TRIGGER meme_wiki_fts_update AFTER UPDATE ON meme_wiki_entries BEGIN
            INSERT INTO meme_wiki_fts(meme_wiki_fts, rowid, normalized_name, aliases, meaning)
            VALUES ('delete', old.id, old.normalized_name, old.aliases, old.meaning);
            INSERT INTO meme_wiki_fts(rowid, normalized_name, aliases, meaning)
            VALUES (new.id, new.normalized_name, new.aliases, new.meaning);
        END""",
    ("table", "session_settings"): """CREATE TABLE session_settings (
    scope_key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    manual_prompt TEXT NOT NULL DEFAULT '',
    notes_locked INTEGER NOT NULL DEFAULT 0,
    last_bot_note_at TEXT,
    updated_at TEXT NOT NULL,
    learning_enabled INTEGER NOT NULL DEFAULT 0
)""",
    ("table", "session_notes"): """CREATE TABLE session_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_key TEXT NOT NULL REFERENCES session_settings(scope_key),
    content TEXT NOT NULL,
    source TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    evidence_ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
)""",
    ("table", "session_note_audit"): """CREATE TABLE session_note_audit (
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
)""",
    (
        "index",
        "ix_session_notes_scope",
    ): """CREATE INDEX ix_session_notes_scope ON session_notes(scope_key, id)""",
    (
        "index",
        "ix_session_note_audit_scope",
    ): """CREATE INDEX ix_session_note_audit_scope ON session_note_audit(scope_key, id)""",
    ("table", "language_jargon_support"): """CREATE TABLE language_jargon_support (
    term_id INTEGER NOT NULL,
    evidence_count INTEGER NOT NULL,
    source_keys TEXT NOT NULL,
    PRIMARY KEY(term_id, evidence_count),
    FOREIGN KEY(term_id, evidence_count)
        REFERENCES language_jargon_decisions(term_id, evidence_count)
)""",
    ("table", "qzone_feeds"): """CREATE TABLE qzone_feeds (
    feed_id TEXT PRIMARY KEY,
    author_account_id TEXT NOT NULL,
    author_name TEXT NOT NULL,
    content TEXT NOT NULL,
    published_at TEXT,
    first_seen_at TEXT NOT NULL,
    liked_by_me INTEGER NOT NULL DEFAULT 0,
    commented_by_me INTEGER NOT NULL DEFAULT 0
)""",
    ("table", "qzone_messages"): """CREATE TABLE qzone_messages (
    account_id TEXT NOT NULL,
    feed_id TEXT NOT NULL REFERENCES qzone_feeds(feed_id),
    message_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    answered INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (feed_id, account_id, message_id)
)""",
    ("table", "qzone_private_posts"): """CREATE TABLE qzone_private_posts (
    account_id TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    PRIMARY KEY (account_id, feed_id)
)""",
    ("table", "qzone_action_ledger"): """CREATE TABLE qzone_action_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_kind TEXT NOT NULL,
    target_id TEXT NOT NULL DEFAULT '',
    budget_day TEXT NOT NULL,
    outcome TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
)""",
    (
        "index",
        "idx_qzone_ledger_day",
    ): """CREATE INDEX idx_qzone_ledger_day ON qzone_action_ledger(budget_day, action_kind)""",
    ("table", "qq_like_ledger"): """CREATE TABLE qq_like_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_account_id TEXT NOT NULL,
    times INTEGER NOT NULL,
    budget_day TEXT NOT NULL,
    outcome TEXT NOT NULL,
    recorded_at TEXT NOT NULL
)""",
    (
        "index",
        "idx_qq_like_day",
    ): """CREATE INDEX idx_qq_like_day ON qq_like_ledger(budget_day, target_account_id)""",
    ("table", "people_profile_refresh_versions"): """CREATE TABLE people_profile_refresh_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        person_id INTEGER NOT NULL REFERENCES people(id),
        summary TEXT NOT NULL,
        facts TEXT NOT NULL,
        operation_ids TEXT NOT NULL,
        manual_version TEXT NOT NULL,
        recorded_at TEXT NOT NULL
    )""",
    ("table", "people_profile_refresh_events"): """CREATE TABLE people_profile_refresh_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        person_id INTEGER NOT NULL REFERENCES people(id),
        version_id INTEGER NOT NULL REFERENCES people_profile_refresh_versions(id),
        previous_id INTEGER REFERENCES people_profile_refresh_versions(id),
        action TEXT NOT NULL CHECK (action IN ('publish','draft','adopt','ignore','rollback')),
        recorded_at TEXT NOT NULL
    )""",
    ("index", "ix_profile_refresh_events_person"): """CREATE INDEX ix_profile_refresh_events_person
        ON people_profile_refresh_events(person_id, id DESC)""",
}
