"""Create the 3.143 baseline and validate supported database shapes."""

from typing import Any

from aureus.common.image_memory_schema import IMAGE_MEMORY_SHADOWS
from aureus.common.memory_token_schema import TOKEN_SHADOWS
from aureus.core import post_baseline_schema
from aureus.core.baseline_schema import CANONICAL_OBJECTS as CANONICAL_OBJECTS
from aureus.core.memos_schema import MEMOS_TABLE
from aureus.core.open_loops_schema import (
    CURIOSITY_FINDINGS_TABLE,
    CURIOSITY_FINDINGS_TRIGGER,
    OPEN_LOOP_OBJECTS,
    THOUGHT_TODO_OBJECTS,
)
from aureus.core.schema_matching import matches_definition
from aureus.core.schema_matching import normalize_sql as _normalize_sql

POST_BASELINE_OBJECTS = post_baseline_schema.POST_BASELINE_OBJECTS
SCHEMA_VERSION = 1

# D105（f5b64d1c）：保留旧库中的向量表，只在校验时识别，不为新库创建。
# D282（124f3b23）：旧物化语料表在 ff980297 改为语言可复用包视图；旧表和行原样保留，
# 不读取、不迁移，新库不创建。
_RETIRED_TABLE_DEFINITIONS = {
    ("table", "memory_bundle_vectors"): """CREATE TABLE memory_bundle_vectors (
        installation_id TEXT NOT NULL, space TEXT NOT NULL, fingerprint TEXT NOT NULL,
        source_key TEXT NOT NULL, vector BLOB NOT NULL,
        PRIMARY KEY (installation_id, space, source_key)
    ) WITHOUT ROWID""",
    ("table", "language_package_corpus"): """CREATE TABLE language_package_corpus (
        digest TEXT PRIMARY KEY NOT NULL REFERENCES language_package_rows(digest)
    )""",
}

# Each historical shape below was replayed with SQLite 3.53.1 from the exact
# CREATE/ALTER statements in the cited commit.  The store owns the repair; the
# baseline only accepts the shape so the repair can run.
_LEGACY_TABLE_DEFINITIONS = {
    **{key: (sql, THOUGHT_TODO_OBJECTS[key]) for key, sql in OPEN_LOOP_OBJECTS.items()},
    **post_baseline_schema.LEGACY_FOCUS_TABLES,
    ("table", "memos"): (MEMOS_TABLE,),
    ("table", "findings"): (CURIOSITY_FINDINGS_TABLE,),
    ("trigger", "no_rewrite_findings"): (CURIOSITY_FINDINGS_TRIGGER,),
    ("table", "memory_edits"): tuple(
        f"""CREATE TABLE memory_edits (
            id INTEGER PRIMARY KEY,
            kind TEXT NOT NULL,
            entry_id INTEGER NOT NULL,
            edited_content TEXT,
            is_enabled INTEGER NOT NULL DEFAULT 1,
            {columns}
            UNIQUE(kind, entry_id)
        )"""
        for columns in (
            "",
            "is_removed INTEGER NOT NULL DEFAULT 0,",
            "is_removed INTEGER NOT NULL DEFAULT 0, is_bundle_removed INTEGER NOT NULL DEFAULT 0,",
            "is_removed INTEGER NOT NULL DEFAULT 0, "
            "is_bundle_removed INTEGER NOT NULL DEFAULT 0, "
            "revision INTEGER NOT NULL DEFAULT 0,",
        )
    ),
    # 4d537b41 created the original table; aa7db23c added emotion_tags and
    # content_tags in the same open path.  Both the fresh CREATE and the two
    # ALTERs normalize to the second definition.
    ("table", "emoji_assets"): (
        """CREATE TABLE emoji_assets (
    digest TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    tags TEXT NOT NULL,
    is_registered INTEGER NOT NULL,
    is_banned INTEGER NOT NULL,
    collection_count INTEGER NOT NULL,
    use_count INTEGER NOT NULL,
    first_collected_at REAL,
    last_used_at REAL
)""",
        """CREATE TABLE emoji_assets (
    digest TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    tags TEXT NOT NULL,
    is_registered INTEGER NOT NULL,
    is_banned INTEGER NOT NULL,
    collection_count INTEGER NOT NULL,
    use_count INTEGER NOT NULL,
    first_collected_at REAL,
    last_used_at REAL,
    emotion_tags TEXT NOT NULL DEFAULT '[]',
    content_tags TEXT NOT NULL DEFAULT '[]'
)""",
    ),
    # 97c632db added received_at with ALTER TABLE on the pre-existing table.
    ("table", "memory_history"): (
        """CREATE TABLE memory_history (
                id INTEGER PRIMARY KEY,
                source_key TEXT NOT NULL UNIQUE,
                content TEXT NOT NULL,
                actor_label TEXT NOT NULL,
                person_key TEXT,
                recorded_at REAL,
                time_precision TEXT,
                status TEXT NOT NULL,
                valid_from REAL,
                valid_to REAL,
                evidence TEXT NOT NULL
            )""",
    ),
    # cb167bbd added bundle_disabled with ALTER TABLE.
    ("table", "people_history"): (
        """CREATE TABLE people_history (
            id INTEGER PRIMARY KEY,
            instance TEXT NOT NULL,
            kind TEXT NOT NULL,
            source_key TEXT NOT NULL,
            record TEXT NOT NULL,
            person_id INTEGER REFERENCES people(id),
            other_person_id INTEGER REFERENCES people(id),
            pending_reason TEXT,
            UNIQUE (instance, kind, source_key)
        )""",
    ),
    # fad6a130/D170 changed the FTS5 external-content source from the table to
    # the memory_history_indexable view.  The pre-change triggers have no WHEN
    # filter and the view does not exist yet.
    ("table", "memory_history_fts"): (
        """CREATE VIRTUAL TABLE memory_history_fts USING fts5(
                    content, content = 'memory_history', content_rowid = 'id', tokenize = 'trigram'
                )""",
    ),
    ("trigger", "memory_history_insert"): (
        """CREATE TRIGGER memory_history_insert AFTER INSERT ON memory_history BEGIN
                INSERT INTO memory_history_fts(rowid, content) VALUES (new.id, new.content);
            END""",
    ),
    ("trigger", "memory_history_update"): (
        """CREATE TRIGGER memory_history_update AFTER UPDATE ON memory_history BEGIN
                INSERT INTO memory_history_fts(memory_history_fts, rowid, content)
                    VALUES ('delete', old.id, old.content);
                INSERT INTO memory_history_fts(rowid, content) VALUES (new.id, new.content);
            END""",
    ),
    # 2eece004 created the index without person_key; d8f97983 added person_key
    # but kept the state table without stable_rowid (698da3aa added it).
    ("table", "memory_index"): (
        """CREATE VIRTUAL TABLE memory_index USING fts5(
                    content, actor_label UNINDEXED, record_id UNINDEXED,
                    recorded_at UNINDEXED, visibility UNINDEXED, tokenize = 'trigram'
                )""",
    ),
    ("table", "memory_index_state"): (
        """CREATE TABLE memory_index_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1), indexed_through INTEGER NOT NULL
                )""",
    ),
    # db978918 created the inbox without first_read_id/last_read_id.
    ("table", "inbox_conversations"): (
        """CREATE TABLE inbox_conversations (
    id INTEGER PRIMARY KEY, platform TEXT NOT NULL, account_id TEXT NOT NULL,
    kind TEXT NOT NULL, recipient_id TEXT NOT NULL, temporary_group_id TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE (platform, account_id, kind, recipient_id, temporary_group_id)
)""",
    ),
    # db978918's unread index; 2481b69c drops it together with is_read.
    ("index", "inbox_messages_unread"): (
        "CREATE INDEX inbox_messages_unread ON inbox_messages (conversation_id, is_read, id)",
    ),
    # db978918, 4e9928f1, 2481b69c, b1f5eb58, e521238d and 9fdbd8b7 each
    # changed the inbox table in turn.  The last two definitions cover the
    # ALTER paths from those releases to the current columns.
    ("table", "inbox_messages"): (
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL, is_read INTEGER NOT NULL DEFAULT 0,
    UNIQUE (conversation_id, message_id)
)""",
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL, is_read INTEGER NOT NULL DEFAULT 0,
    attachments TEXT NOT NULL DEFAULT '[]',
    UNIQUE (conversation_id, message_id)
)""",
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]',
    UNIQUE (conversation_id, message_id)
)""",
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]',
    direction TEXT NOT NULL DEFAULT 'incoming',
    UNIQUE (conversation_id, message_id)
)""",
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]',
    components TEXT NOT NULL DEFAULT '[]',
    direction TEXT NOT NULL DEFAULT 'incoming',
    UNIQUE (conversation_id, message_id)
)""",
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL, received_at TEXT,
    attachments TEXT NOT NULL DEFAULT '[]',
    components TEXT NOT NULL DEFAULT '[]',
    direction TEXT NOT NULL DEFAULT 'incoming',
    UNIQUE (conversation_id, message_id)
)""",
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]', components TEXT NOT NULL DEFAULT '[]',
    direction TEXT NOT NULL DEFAULT 'incoming', received_at TEXT,
    image_notes TEXT NOT NULL DEFAULT '{}',
    UNIQUE (conversation_id, message_id)
)""",
        """CREATE TABLE inbox_messages (
    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
    source_message_id TEXT, timestamp TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]', direction TEXT NOT NULL DEFAULT 'incoming',
    components TEXT NOT NULL DEFAULT '[]', received_at TEXT,
    image_notes TEXT NOT NULL DEFAULT '{}',
    UNIQUE (conversation_id, message_id)
)""",
    ),
    ("table", "session_settings"): (
        """CREATE TABLE session_settings (
    scope_key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    manual_prompt TEXT NOT NULL DEFAULT '',
    notes_locked INTEGER NOT NULL DEFAULT 0,
    last_bot_note_at TEXT,
    updated_at TEXT NOT NULL
)""",
    ),
}

# Current definitions take precedence over historical shapes with the same name.
_SUPPORTED_OBJECTS = (
    {key: definitions[0] for key, definitions in _LEGACY_TABLE_DEFINITIONS.items()}
    | CANONICAL_OBJECTS
    | POST_BASELINE_OBJECTS
    | _RETIRED_TABLE_DEFINITIONS
)

OPTIONAL: dict[tuple[str, str], str] = {
    **{
        (kind, name): "feedback.enabled"
        for kind, names in (
            ("table", ("feedback_records",)),
            (
                "index",
                (
                    "idx_feedback_category",
                    "idx_feedback_category_outcome_at",
                    "idx_feedback_source",
                ),
            ),
            (
                "trigger",
                (
                    "no_delete_feedback_records",
                    "no_replace_feedback_records",
                    "no_rewrite_feedback_records",
                ),
            ),
        )
        for name in names
    },
    **{
        (kind, name): "agenda.enabled and not heartbeat.roleplay_mode"
        for kind, names in (
            ("table", ("agenda_items",)),
            ("index", ("idx_agenda_person",)),
            ("trigger", ("no_delete_agenda_items", "no_rewrite_agenda_items")),
        )
        for name in names
    },
    **{
        (kind, name): "people.affinity_enabled and not heartbeat.roleplay_mode"
        for kind, names in (
            ("table", ("affinity_changes",)),
            ("index", ("affinity_by_person",)),
            ("trigger", ("affinity_changes_no_delete", "affinity_changes_no_update")),
        )
        for name in names
    },
    **{
        (kind, name): "not heartbeat.roleplay_mode"
        for kind, names in (
            ("table", ("body_samples",)),
            ("index", ("idx_body_samples_timestamp",)),
        )
        for name in names
    },
    **{
        (kind, name): "language.recall_enabled and not heartbeat.roleplay_mode"
        for name in (
            "expression_runtime_generations",
            "expression_runtime_vectors",
        )
        for kind in ("table",)
    },
    **{
        (kind, name): "memory.enabled"
        for kind, name in CANONICAL_OBJECTS
        if name.startswith("memory_") and not name.startswith("memory_graph_sources")
    },
    **{
        (kind, name): "QQ-enabled chat/inbox construction"
        for kind, name in CANONICAL_OBJECTS
        if name.startswith(("chat_pending", "inbox_"))
    },
    **{
        (kind, name): "web assembly"
        for kind, name in CANONICAL_OBJECTS
        if name in {"web_sessions", "web_expression_cluster_grants"}
    },
    **{
        ("table", name): "first use / explicit store construction"
        for name in (
            "memory_graph_sources",
            "expression_cluster_snapshots",
            "expression_cluster_members",
        )
    },
}
REQUIRED = frozenset(CANONICAL_OBJECTS) - OPTIONAL.keys()
FTS_DEPENDENCIES = {
    "memory_image_fts": frozenset(IMAGE_MEMORY_SHADOWS),
    "memory_token_fts": frozenset(TOKEN_SHADOWS),
    "memory_edits_fts": frozenset(
        ("table", f"memory_edits_fts_{suffix}") for suffix in ("config", "data", "docsize", "idx")
    ),
    "memory_extracted_fts": frozenset(
        ("table", f"memory_extracted_fts_{suffix}")
        for suffix in ("config", "content", "data", "docsize", "idx")
    ),
    "memory_history_fts": frozenset(
        ("table", f"memory_history_fts_{suffix}") for suffix in ("config", "data", "docsize", "idx")
    )
    | {("view", "memory_history_indexable")},
    "memory_index": frozenset(
        ("table", f"memory_index_{suffix}")
        for suffix in ("config", "content", "data", "docsize", "idx")
    ),
}


def create_schema(connection: Any) -> None:
    """Create each canonical object in dependency order."""
    execute = getattr(connection, "exec_driver_sql", None)
    if execute is None:
        execute = connection.execute
    virtual_tables = []
    for (object_type, _name), statement in CANONICAL_OBJECTS.items():
        if statement is None:
            continue
        if object_type == "table" and statement.lstrip().upper().startswith("CREATE VIRTUAL TABLE"):
            virtual_tables.append(statement)
        elif object_type in {"table", "view"}:
            execute(statement)
    for statement in virtual_tables:
        execute(statement)
    for (object_type, _name), statement in CANONICAL_OBJECTS.items():
        if object_type in {"index", "trigger"} and statement is not None:
            execute(statement)


def validate_schema(connection: Any) -> None:
    """Validate required schema and reject unknown objects without DDL."""
    execute = getattr(connection, "exec_driver_sql", None)
    if execute is None:
        execute = connection.execute
    rows = execute("SELECT type, name FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'")
    present = {(row[0], row[1]) for row in rows}
    supported_objects = _SUPPORTED_OBJECTS
    unknown = present - supported_objects.keys()

    actual_sqls: dict[tuple[str, str], str | None] = {}
    for key, expected_sql in supported_objects.items():
        if key not in present or expected_sql is None:
            continue
        result = execute("SELECT sql FROM sqlite_master WHERE type = ? AND name = ?", key)
        actual_sqls[key] = (
            result.scalar_one() if hasattr(result, "scalar_one") else result.fetchone()[0]
        )

    # fad6a130 moved memory_history_fts to the memory_history_indexable view.
    # A database that still has the old external-content table legitimately
    # lacks the view; MemoryStore.open_history rebuilds both on first open.
    history_fts_sql = actual_sqls.get(("table", "memory_history_fts"))
    old_history_fts = history_fts_sql is not None and _normalize_sql(history_fts_sql) in map(
        _normalize_sql, _LEGACY_TABLE_DEFINITIONS.get(("table", "memory_history_fts"), ())
    )

    required = set(REQUIRED)
    for parent, dependencies in FTS_DEPENDENCIES.items():
        if ("table", parent) in present:
            required_dependencies = set(dependencies)
            if parent == "memory_history_fts" and old_history_fts:
                required_dependencies.discard(("view", "memory_history_indexable"))
            required.update(required_dependencies)
    missing = required - present
    if unknown:
        raise ValueError(f"数据库包含未知 schema 对象：{sorted(unknown)}")
    if missing:
        raise ValueError(f"数据库缺少必需 schema 对象：{sorted(missing)}")
    for key, actual_sql in actual_sqls.items():
        expected_sql = supported_objects[key]
        supported_sql = (expected_sql, *_LEGACY_TABLE_DEFINITIONS.get(key, ()))
        if not matches_definition(key, actual_sql, supported_sql):
            raise ValueError(f"数据库 schema 定义与基线不匹配：{key}")
