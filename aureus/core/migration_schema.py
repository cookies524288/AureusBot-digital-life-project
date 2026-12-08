"""3.143 canonical database schema captured from synthetic configurations."""

# SQL text is preserved from synthetic schema inventory.
# ruff: noqa: E501
import re
from typing import Any

from aureus.core.open_loops_schema import (
    CURIOSITY_FINDINGS_TABLE,
    CURIOSITY_FINDINGS_TRIGGER,
    OPEN_LOOP_OBJECTS,
)

SCHEMA_VERSION = 1

# None marks SQLite FTS5 shadow tables. Creating their virtual parent creates them.
CANONICAL_OBJECTS: dict[tuple[str, str], str | None] = {
    (
        "index",
        "affinity_by_person",
    ): "CREATE INDEX affinity_by_person ON affinity_changes(person_id, timestamp)",
    ("index", "emoji_sources_digest"): "CREATE INDEX emoji_sources_digest ON emoji_sources(digest)",
    (
        "index",
        "idx_agenda_person",
    ): "CREATE INDEX idx_agenda_person ON agenda_items(person_id, status)",
    (
        "index",
        "idx_body_samples_timestamp",
    ): "CREATE INDEX idx_body_samples_timestamp ON body_samples(timestamp)",
    (
        "index",
        "idx_feedback_category",
    ): "CREATE INDEX idx_feedback_category ON feedback_records(category, id)",
    (
        "index",
        "idx_feedback_category_outcome_at",
    ): "CREATE INDEX idx_feedback_category_outcome_at ON feedback_records(category, outcome, outcome_at)",
    (
        "index",
        "idx_feedback_source",
    ): "CREATE INDEX idx_feedback_source ON feedback_records(category, source_id)",
    (
        "index",
        "idx_identity_versions_layer",
    ): "CREATE INDEX idx_identity_versions_layer ON identity_versions(layer, id)",
    ("index", "idx_ledger_timestamp"): "CREATE INDEX idx_ledger_timestamp ON ledger(timestamp)",
    (
        "index",
        "idx_timeline_event_type",
    ): "CREATE INDEX idx_timeline_event_type ON timeline(event_type)",
    (
        "index",
        "idx_timeline_message_inbox_id",
    ): "CREATE INDEX idx_timeline_message_inbox_id\n            ON timeline(json_extract(metadata, '$.inbox_message_id'))\n            WHERE event_type = 'message'",
    (
        "index",
        "idx_timeline_timestamp",
    ): "CREATE INDEX idx_timeline_timestamp ON timeline(timestamp)",
    (
        "index",
        "inbox_messages_by_conversation",
    ): "CREATE INDEX inbox_messages_by_conversation\nON inbox_messages (conversation_id, id)",
    (
        "index",
        "inbox_messages_conversation_visibility",
    ): "CREATE INDEX inbox_messages_conversation_visibility\nON inbox_messages (conversation_id, id, direction, visibility)",
    (
        "index",
        "inbox_messages_mentioned",
    ): "CREATE INDEX inbox_messages_mentioned\nON inbox_messages (conversation_id, id) WHERE direction = 'incoming' AND mentioned = 1",
    (
        "index",
        "language_expression_quality_scope",
    ): "CREATE INDEX language_expression_quality_scope\n    ON language_expression_quality (scope, id)",
    (
        "index",
        "language_expression_reviews_entry",
    ): "CREATE INDEX language_expression_reviews_entry\n    ON language_expression_reviews (entry_key, id)",
    (
        "index",
        "language_import_candidates",
    ): "CREATE INDEX language_import_candidates\nON language_import_rows(table_name, status)",
    (
        "index",
        "language_jargon_reviews_entry",
    ): "CREATE INDEX language_jargon_reviews_entry ON language_jargon_reviews (entry_key, id)",
    ("index", "language_manual_kind"): "CREATE INDEX language_manual_kind ON language_manual(kind)",
    (
        "index",
        "language_package_kind",
    ): "CREATE INDEX language_package_kind ON language_package_rows(kind)",
    (
        "index",
        "memory_bundle_members_entry",
    ): "CREATE INDEX memory_bundle_members_entry\n            ON memory_bundle_members (entry_id, installation_id)",
    (
        "index",
        "memory_candidates_recency",
    ): "CREATE INDEX memory_candidates_recency\n        ON memory_candidates(last_seen DESC, fingerprint)",
    (
        "index",
        "memory_history_person_time",
    ): "CREATE INDEX memory_history_person_time\n            ON memory_history(person_key, recorded_at)",
    (
        "index",
        "memory_lifecycle_plan_source",
    ): "CREATE INDEX memory_lifecycle_plan_source\n            ON memory_lifecycle_plans (source_key, created_at DESC)",
    (
        "index",
        "memory_summary_delta_scope",
    ): "CREATE INDEX memory_summary_delta_scope\n            ON memory_summary_deltas (route, visibility, id)",
    (
        "index",
        "memory_summary_fact_delta",
    ): "CREATE INDEX memory_summary_fact_delta\n            ON memory_summary_facts (delta_id, id)",
    ("index", "one_user"): "CREATE UNIQUE INDEX one_user ON people(kind) WHERE kind = 'user'",
    (
        "index",
        "people_bundles_profile",
    ): "CREATE INDEX people_bundles_profile ON people_bundle_profiles(profile_id)",
    (
        "index",
        "people_history_other",
    ): "CREATE INDEX people_history_other ON people_history(other_person_id)",
    (
        "index",
        "people_history_subject",
    ): "CREATE INDEX people_history_subject ON people_history(person_id)",
    (
        "index",
        "people_profile_plan_source",
    ): "CREATE INDEX people_profile_plan_source\n        ON people_profile_plans(instance, person_key)",
    (
        "trigger",
        "affinity_changes_no_delete",
    ): "CREATE TRIGGER affinity_changes_no_delete\n                BEFORE DELETE ON affinity_changes\n                BEGIN SELECT RAISE(ABORT, '好感变化只能追加，不能修改或删除'); END",
    (
        "trigger",
        "affinity_changes_no_update",
    ): "CREATE TRIGGER affinity_changes_no_update\n                BEFORE UPDATE ON affinity_changes\n                BEGIN SELECT RAISE(ABORT, '好感变化只能追加，不能修改或删除'); END",
    (
        "trigger",
        "emoji_registration_update",
    ): "CREATE TRIGGER emoji_registration_update\nAFTER UPDATE OF description, tags, is_registered, is_banned ON emoji_assets\nWHEN (OLD.description, OLD.tags, OLD.is_registered, OLD.is_banned) IS NOT\n     (NEW.description, NEW.tags, NEW.is_registered, NEW.is_banned)\nBEGIN\n    INSERT INTO emoji_registration_versions VALUES (NEW.digest, 1)\n    ON CONFLICT(digest) DO UPDATE SET version = version + 1;\nEND",
    (
        "trigger",
        "inbox_image_notes_changed",
    ): "CREATE TRIGGER inbox_image_notes_changed AFTER UPDATE OF attachments ON inbox_messages\nWHEN OLD.attachments <> NEW.attachments\nBEGIN\n    UPDATE inbox_messages SET image_notes = (\n        SELECT json_group_object(note.key, json(note.value)) FROM json_each(OLD.image_notes) note\n        WHERE json_extract(OLD.attachments, '$[' || note.key || ']')\n            IS json_extract(NEW.attachments, '$[' || note.key || ']')\n    ) WHERE id = NEW.id;\nEND",
    (
        "trigger",
        "inbox_message_advance_sequence",
    ): "CREATE TRIGGER inbox_message_advance_sequence AFTER INSERT ON inbox_messages\nBEGIN\n    UPDATE inbox_message_sequence SET high_water = MAX(high_water, new.id) WHERE id = 1;\nEND",
    (
        "trigger",
        "memory_edits_insert",
    ): "CREATE TRIGGER memory_edits_insert AFTER INSERT ON memory_edits BEGIN\n                INSERT INTO memory_edits_fts(rowid, edited_content)\n                    VALUES (new.id, new.edited_content);\n            END",
    (
        "trigger",
        "memory_edits_update",
    ): "CREATE TRIGGER memory_edits_update\n            AFTER UPDATE OF edited_content ON memory_edits BEGIN\n                INSERT INTO memory_edits_fts(memory_edits_fts, rowid, edited_content)\n                    VALUES ('delete', old.id, old.edited_content);\n                INSERT INTO memory_edits_fts(rowid, edited_content)\n                    VALUES (new.id, new.edited_content);\n            END",
    (
        "trigger",
        "memory_extracted_insert",
    ): "CREATE TRIGGER memory_extracted_insert AFTER INSERT ON memory_candidates\n            WHEN new.kind IN ('fact', 'preference') BEGIN\n                INSERT INTO memory_extracted_fts(rowid, content) VALUES (new.rowid, new.content);\n            END",
    (
        "trigger",
        "memory_history_insert",
    ): "CREATE TRIGGER memory_history_insert AFTER INSERT ON memory_history\n            WHEN NOT (json_extract(new.source_key, '$[2]') IN ('mai_messages', 'messages')) BEGIN\n                INSERT INTO memory_history_fts(rowid, content) VALUES (new.id, new.content);\n            END",
    (
        "trigger",
        "memory_history_update",
    ): "CREATE TRIGGER memory_history_update AFTER UPDATE ON memory_history BEGIN\n                INSERT INTO memory_history_fts(memory_history_fts, rowid, content)\n                    SELECT 'delete', old.id, old.content\n                    WHERE NOT (json_extract(old.source_key, '$[2]') IN ('mai_messages', 'messages'));\n                INSERT INTO memory_history_fts(rowid, content)\n                    SELECT new.id, new.content WHERE NOT (json_extract(new.source_key, '$[2]') IN ('mai_messages', 'messages'));\n            END",
    (
        "trigger",
        "no_delete_agenda_items",
    ): "CREATE TRIGGER no_delete_agenda_items\n            BEFORE DELETE ON agenda_items\n            BEGIN\n                SELECT RAISE(ABORT, 'Agenda items cannot be deleted');\n            END",
    (
        "trigger",
        "no_delete_feedback_records",
    ): "CREATE TRIGGER no_delete_feedback_records\n            BEFORE DELETE ON feedback_records\n            BEGIN\n                SELECT RAISE(ABORT, 'Feedback records are immutable: DELETE is not allowed');\n            END",
    (
        "trigger",
        "no_delete_findings",
    ): "CREATE TRIGGER no_delete_findings BEFORE DELETE ON findings\n                BEGIN SELECT RAISE(ABORT, 'Findings cannot be deleted'); END",
    (
        "trigger",
        "no_delete_identity_versions",
    ): "CREATE TRIGGER no_delete_identity_versions\n                BEFORE DELETE ON identity_versions\n                BEGIN\n                    SELECT RAISE(ABORT, 'Identity versions are immutable: DELETE is not allowed');\n                END",
    (
        "trigger",
        "no_delete_interests",
    ): "CREATE TRIGGER no_delete_interests BEFORE DELETE ON interests\n                BEGIN SELECT RAISE(ABORT, 'Interests cannot be deleted'); END",
    (
        "trigger",
        "no_delete_ledger",
    ): "CREATE TRIGGER no_delete_ledger\n            BEFORE DELETE ON ledger\n            BEGIN\n                SELECT RAISE(ABORT, 'Ledger records are immutable: DELETE is not allowed');\n            END",
    (
        "trigger",
        "no_delete_timeline",
    ): "CREATE TRIGGER no_delete_timeline\n            BEFORE DELETE ON timeline\n            BEGIN\n                SELECT RAISE(ABORT, 'Timeline records are immutable: DELETE is not allowed');\n            END",
    (
        "trigger",
        "no_replace_feedback_records",
    ): "CREATE TRIGGER no_replace_feedback_records\n            BEFORE INSERT ON feedback_records\n            WHEN EXISTS (SELECT 1 FROM feedback_records WHERE id = NEW.id)\n            BEGIN\n                SELECT RAISE(ABORT, 'Feedback records are immutable: REPLACE is not allowed');\n            END",
    (
        "trigger",
        "no_replace_findings",
    ): "CREATE TRIGGER no_replace_findings BEFORE INSERT ON findings\n                WHEN EXISTS(SELECT 1 FROM findings WHERE id = NEW.id)\n                BEGIN SELECT RAISE(ABORT, 'Findings cannot be replaced'); END",
    (
        "trigger",
        "no_replace_identity_versions",
    ): "CREATE TRIGGER no_replace_identity_versions\n            BEFORE INSERT ON identity_versions\n            WHEN EXISTS (SELECT 1 FROM identity_versions WHERE id = NEW.id)\n            BEGIN\n                SELECT RAISE(ABORT, 'Identity versions are immutable: REPLACE is not allowed');\n            END",
    (
        "trigger",
        "no_replace_interests",
    ): "CREATE TRIGGER no_replace_interests BEFORE INSERT ON interests\n                WHEN EXISTS(SELECT 1 FROM interests WHERE id = NEW.id)\n                BEGIN SELECT RAISE(ABORT, 'Interests cannot be replaced'); END",
    (
        "trigger",
        "no_replace_ledger",
    ): "CREATE TRIGGER no_replace_ledger\n            BEFORE INSERT ON ledger\n            WHEN EXISTS (SELECT 1 FROM ledger WHERE id = NEW.id)\n            BEGIN\n                SELECT RAISE(ABORT, 'Ledger records are immutable: REPLACE is not allowed');\n            END",
    (
        "trigger",
        "no_replace_timeline",
    ): "CREATE TRIGGER no_replace_timeline\n            BEFORE INSERT ON timeline\n            WHEN EXISTS (SELECT 1 FROM timeline WHERE id = NEW.id)\n            BEGIN\n                SELECT RAISE(ABORT, 'Timeline records are immutable: REPLACE is not allowed');\n            END",
    (
        "trigger",
        "no_rewrite_agenda_items",
    ): "CREATE TRIGGER no_rewrite_agenda_items\n            BEFORE UPDATE ON agenda_items\n            WHEN OLD.id IS NOT NEW.id\n              OR OLD.person_id IS NOT NEW.person_id\n              OR OLD.content IS NOT NEW.content\n              OR OLD.created_at IS NOT NEW.created_at\n              OR OLD.due_at IS NOT NEW.due_at\n              OR OLD.source_record_id IS NOT NEW.source_record_id\n              OR OLD.feedback_id IS NOT NEW.feedback_id\n              OR (OLD.status != 'open' AND OLD.status IS NOT NEW.status)\n              OR (OLD.status != 'open' AND OLD.closed_at IS NOT NEW.closed_at)\n              OR (OLD.status != 'open' AND OLD.reason IS NOT NEW.reason)\n              OR (OLD.due_noticed = 1 AND NEW.due_noticed = 0)\n            BEGIN\n                SELECT RAISE(ABORT, 'Agenda items are immutable; status can change once');\n            END",
    (
        "trigger",
        "no_rewrite_feedback_records",
    ): "CREATE TRIGGER no_rewrite_feedback_records\n            BEFORE UPDATE ON feedback_records\n            WHEN OLD.category IS NOT NEW.category\n              OR OLD.expected IS NOT NEW.expected\n              OR OLD.expected_at IS NOT NEW.expected_at\n              OR OLD.source_id IS NOT NEW.source_id\n              OR OLD.id IS NOT NEW.id\n              OR OLD.outcome != 'unknown'\n              OR NEW.outcome = 'unknown'\n            BEGIN\n                SELECT RAISE(ABORT, 'Feedback expectations are immutable; outcome can be set once');\n            END",
    (
        "trigger",
        "no_rewrite_findings",
    ): "CREATE TRIGGER no_rewrite_findings BEFORE UPDATE ON findings\n                WHEN OLD.shared_at IS NOT NULL OR NEW.shared_at IS NULL\n                  OR OLD.id IS NOT NEW.id OR OLD.interest_id IS NOT NEW.interest_id\n                  OR OLD.text IS NOT NEW.text OR OLD.page_title IS NOT NEW.page_title\n                  OR OLD.page_url IS NOT NEW.page_url OR OLD.created_at IS NOT NEW.created_at\n                BEGIN SELECT RAISE(ABORT, 'Findings are immutable'); END",
    (
        "trigger",
        "no_rewrite_interests",
    ): "CREATE TRIGGER no_rewrite_interests BEFORE UPDATE ON interests\n                WHEN OLD.status != 'active' OR NEW.status != 'removed'\n                  OR OLD.id IS NOT NEW.id OR OLD.text IS NOT NEW.text\n                  OR OLD.origin IS NOT NEW.origin OR OLD.created_at IS NOT NEW.created_at\n                  OR OLD.source_record_id IS NOT NEW.source_record_id\n                BEGIN SELECT RAISE(ABORT, 'Interests are immutable'); END",
    (
        "trigger",
        "no_update_identity_versions",
    ): "CREATE TRIGGER no_update_identity_versions\n                BEFORE UPDATE ON identity_versions\n                BEGIN\n                    SELECT RAISE(ABORT, 'Identity versions are immutable: UPDATE is not allowed');\n                END",
    (
        "trigger",
        "no_update_ledger",
    ): "CREATE TRIGGER no_update_ledger\n            BEFORE UPDATE ON ledger\n            BEGIN\n                SELECT RAISE(ABORT, 'Ledger records are immutable: UPDATE is not allowed');\n            END",
    (
        "trigger",
        "no_update_timeline",
    ): "CREATE TRIGGER no_update_timeline\n            BEFORE UPDATE ON timeline\n            BEGIN\n                SELECT RAISE(ABORT, 'Timeline records are immutable: UPDATE is not allowed');\n            END",
    (
        "view",
        "language_reusable_packages",
    ): "CREATE VIEW language_reusable_packages AS\n    SELECT package.digest FROM language_package_rows AS package\n    LEFT JOIN language_edits AS edit ON edit.entry_key = 'package:' || package.digest\n    WHERE CASE package.kind\n      WHEN 'expression' THEN coalesce(\n        (SELECT status = 'approved' FROM language_expression_reviews AS review\n         WHERE review.entry_key = 'package:' || package.digest ORDER BY id DESC LIMIT 1),\n        CASE WHEN json_valid(package.original) THEN\n          json_type(package.original, '$.checked') = 'true' END\n      )\n      WHEN 'jargon' THEN length(trim(coalesce(edit.detail, package.detail))) > 0 AND coalesce(\n        (SELECT status = 'confirmed' FROM language_jargon_reviews AS review\n         WHERE review.entry_key = 'package:' || package.digest ORDER BY id DESC LIMIT 1),\n        CASE WHEN json_valid(package.original) THEN\n          json_type(package.original, '$.is_jargon') = 'true'\n          AND json_extract(package.original, '$.aureus_jargon_status') IS NOT 'candidate'\n        END\n      )\n    END",
    (
        "view",
        "memory_history_indexable",
    ): "CREATE VIEW memory_history_indexable AS\n                SELECT id, content FROM memory_history WHERE NOT (json_extract(source_key, '$[2]') IN ('mai_messages', 'messages'))",
    (
        "view",
        "people_memory_events",
    ): "CREATE VIEW people_memory_events AS\n        SELECT json_array(history.instance, 'memory', history.kind, json(source_key)) AS source,\n               CASE WHEN history.kind != 'person_profile_snapshots' THEN 'profile_override_set'\n                    WHEN json_extract(record, '$.profile_version') = 1 THEN 'profile_created'\n                    WHEN json_extract(record, '$.profile_version') > 1 THEN 'profile_updated'\n                    ELSE 'profile_snapshot' END AS event_type,\n               CASE WHEN json_type(record, '$.occurred_at') IN ('integer', 'real')\n                    THEN json_extract(record, '$.occurred_at') END AS happened,\n               coalesce(nullif(person.name, ''), json_extract(record, '$.subject_key'), '人物')\n                 || CASE WHEN history.kind != 'person_profile_snapshots' THEN ' · 手工维护画像'\n                         ELSE ' · 画像版本 '\n                              || coalesce(json_extract(record, '$.profile_version'), '未记录')\n                    END AS summary,\n               '[]' AS conversations\n        FROM people_history history LEFT JOIN people person ON person.id = history.person_id\n        WHERE history.kind IN ('person_profile_snapshots', 'person_profile_overrides',\n                       'person_profile_alias_overrides') AND json_valid(source_key)\n        UNION ALL\n        SELECT NULL, 'person_merged', happened, summary, '[]' FROM people_account_merges",
    (
        "table",
        "accounts",
    ): "CREATE TABLE accounts (\n                platform TEXT NOT NULL,\n                account_id TEXT NOT NULL,\n                person_id INTEGER NOT NULL REFERENCES people(id),\n                PRIMARY KEY (platform, account_id)\n            )",
    (
        "table",
        "affinity_changes",
    ): "CREATE TABLE affinity_changes (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                timestamp TEXT NOT NULL,\n                person_id INTEGER NOT NULL,\n                delta REAL NOT NULL,\n                value REAL NOT NULL CHECK (value > 0 AND value < 100),\n                reason TEXT NOT NULL\n                    CHECK (reason IN ('praise', 'offense', 'rejection', 'interaction')),\n                source_record_id INTEGER\n            )",
    (
        "table",
        "agenda_items",
    ): "CREATE TABLE agenda_items (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                person_id INTEGER NOT NULL,\n                content TEXT NOT NULL CHECK (length(content) > 0),\n                created_at TEXT NOT NULL,\n                due_at TEXT,\n                status TEXT NOT NULL CHECK (status IN ('open', 'done', 'dropped', 'expired', 'cancelled')),\n                closed_at TEXT,\n                reason TEXT NOT NULL DEFAULT '',\n                source_record_id INTEGER,\n                feedback_id INTEGER,\n                due_noticed INTEGER NOT NULL DEFAULT 0 CHECK (due_noticed IN (0, 1))\n            )",
    (
        "table",
        "body_samples",
    ): "CREATE TABLE body_samples (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                timestamp TEXT NOT NULL,\n                energy_tier TEXT NOT NULL,\n                energy_fraction REAL CHECK (energy_fraction BETWEEN 0 AND 1),\n                used_today INTEGER CHECK (used_today >= 0),\n                daily_quota INTEGER CHECK (daily_quota >= 0),\n                fatigue_level REAL CHECK (fatigue_level BETWEEN 0 AND 1),\n                stress_level REAL CHECK (stress_level BETWEEN 0 AND 1),\n                backlog INTEGER CHECK (backlog >= 0),\n                night INTEGER CHECK (night IN (0, 1)),\n                focus TEXT NOT NULL,\n                inbox_count INTEGER NOT NULL CHECK (inbox_count >= 0)\n            )",
    (
        "table",
        "emoji_assets",
    ): "CREATE TABLE emoji_assets (\n    digest TEXT PRIMARY KEY,\n    description TEXT NOT NULL,\n    tags TEXT NOT NULL,\n    is_registered INTEGER NOT NULL,\n    is_banned INTEGER NOT NULL,\n    collection_count INTEGER NOT NULL,\n    use_count INTEGER NOT NULL,\n    first_collected_at REAL,\n    last_used_at REAL,\n    emotion_tags TEXT NOT NULL DEFAULT '[]',\n    content_tags TEXT NOT NULL DEFAULT '[]'\n, media_type TEXT)",
    (
        "table",
        "emoji_registration_versions",
    ): "CREATE TABLE emoji_registration_versions (\n    digest TEXT PRIMARY KEY REFERENCES emoji_assets(digest), version INTEGER NOT NULL\n)",
    ("table", "emoji_removed"): "CREATE TABLE emoji_removed (entry_key TEXT PRIMARY KEY)",
    (
        "table",
        "emoji_reviews",
    ): "CREATE TABLE emoji_reviews (\n    digest TEXT PRIMARY KEY REFERENCES emoji_assets(digest),\n    verdict TEXT NOT NULL CHECK (verdict IN ('approved', 'rejected'))\n)",
    (
        "table",
        "emoji_sources",
    ): "CREATE TABLE emoji_sources (\n    source_key TEXT PRIMARY KEY,\n    digest TEXT REFERENCES emoji_assets(digest),\n    original TEXT NOT NULL\n)",
    (
        "table",
        "emoji_vector_retries",
    ): "CREATE TABLE emoji_vector_retries (\n    digest TEXT NOT NULL,\n    kind TEXT NOT NULL,\n    axis TEXT NOT NULL,\n    space TEXT NOT NULL,\n    attempts INTEGER NOT NULL CHECK (attempts > 0),\n    retry_after TEXT NOT NULL,\n    reason TEXT NOT NULL,\n    PRIMARY KEY (digest, kind, axis, space)\n)",
    (
        "table",
        "emoji_vectors",
    ): "CREATE TABLE emoji_vectors (\n    digest TEXT NOT NULL REFERENCES emoji_assets(digest),\n    kind TEXT NOT NULL CHECK (kind IN ('tag', 'image')),\n    axis TEXT NOT NULL DEFAULT '' CHECK (axis IN ('', 'emotion', 'content')),\n    space TEXT NOT NULL,\n    vector TEXT NOT NULL,\n    model TEXT NOT NULL DEFAULT '',\n    updated_at REAL NOT NULL,\n    PRIMARY KEY (digest, kind, axis, space)\n)",
    (
        "table",
        "expression_runtime_generations",
    ): "CREATE TABLE expression_runtime_generations (\n                    space TEXT PRIMARY KEY, generation INTEGER NOT NULL\n                )",
    (
        "table",
        "expression_runtime_vectors",
    ): "CREATE TABLE expression_runtime_vectors (\n                    space TEXT NOT NULL, entry_key TEXT NOT NULL, fingerprint TEXT NOT NULL,\n                    vector TEXT NOT NULL, dimension INTEGER NOT NULL, cluster INTEGER NOT NULL,\n                    PRIMARY KEY (space, entry_key)\n                )",
    (
        "table",
        "feedback_records",
    ): "CREATE TABLE feedback_records (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                category TEXT NOT NULL,\n                expected REAL CHECK (expected BETWEEN 0 AND 1),\n                outcome TEXT NOT NULL CHECK (outcome IN ('unknown', 'success', 'failure')),\n                expected_at TEXT NOT NULL,\n                outcome_at TEXT,\n                source_id INTEGER\n            )",
    (
        "table",
        "findings",
    ): "CREATE TABLE findings (\n                    id INTEGER PRIMARY KEY AUTOINCREMENT, interest_id INTEGER NOT NULL,\n                    text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND 200),\n                    page_title TEXT NOT NULL CHECK(length(page_title) <= 200),\n                    page_url TEXT NOT NULL, created_at TEXT NOT NULL,\n                    shared_at TEXT, shared_record_id INTEGER,\n                    CHECK((shared_at IS NULL) = (shared_record_id IS NULL))\n                )",
    (
        "table",
        "historical_person_keys",
    ): "CREATE TABLE historical_person_keys (\n            instance TEXT NOT NULL,\n            person_key TEXT NOT NULL,\n            person_id INTEGER NOT NULL REFERENCES people(id),\n            PRIMARY KEY (instance, person_key)\n        )",
    (
        "table",
        "identity_versions",
    ): "CREATE TABLE identity_versions (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                layer TEXT NOT NULL CHECK (layer IN ('facts', 'immutable', 'mutable', 'behavior_style', 'expression_style')),\n                content TEXT NOT NULL,\n                source TEXT NOT NULL CHECK (source IN ('initial', 'user_file', 'self')),\n                created_at TEXT NOT NULL\n            )",
    (
        "table",
        "inbox_conversations",
    ): "CREATE TABLE inbox_conversations (\n    id INTEGER PRIMARY KEY, platform TEXT NOT NULL, account_id TEXT NOT NULL,\n    kind TEXT NOT NULL, recipient_id TEXT NOT NULL, temporary_group_id TEXT NOT NULL,\n    name TEXT NOT NULL, first_read_id INTEGER, last_read_id INTEGER,\n    UNIQUE (platform, account_id, kind, recipient_id, temporary_group_id)\n)",
    (
        "table",
        "inbox_history_cleanup_audit",
    ): "CREATE TABLE inbox_history_cleanup_audit (\n    proposal_id TEXT PRIMARY KEY, scope TEXT NOT NULL, visibility TEXT NOT NULL,\n    cutoff TEXT NOT NULL, read_water INTEGER NOT NULL, inbox_water INTEGER NOT NULL,\n    timeline_water INTEGER NOT NULL, originals INTEGER NOT NULL, timeline_only INTEGER NOT NULL,\n    image_vectors INTEGER NOT NULL, confirmed_at TEXT NOT NULL\n)",
    (
        "table",
        "inbox_history_exclusions",
    ): "CREATE TABLE inbox_history_exclusions (\n    scope TEXT NOT NULL, source TEXT NOT NULL, source_key TEXT NOT NULL,\n    PRIMARY KEY (scope, source, source_key)\n)",
    (
        "table",
        "inbox_image_retries",
    ): "CREATE TABLE inbox_image_retries (\n    message_id INTEGER NOT NULL REFERENCES inbox_messages(id),\n    attachment TEXT NOT NULL,\n    attempts INTEGER NOT NULL,\n    retry_after TEXT NOT NULL,\n    reason TEXT NOT NULL,\n    PRIMARY KEY (message_id, attachment)\n)",
    (
        "table",
        "inbox_image_vectors",
    ): "CREATE TABLE inbox_image_vectors (\n    id INTEGER PRIMARY KEY,\n    message_id INTEGER NOT NULL REFERENCES inbox_messages(id),\n    attachment TEXT NOT NULL,\n    space TEXT NOT NULL,\n    vector TEXT NOT NULL,\n    UNIQUE (message_id, attachment)\n)",
    (
        "table",
        "inbox_message_sequence",
    ): "CREATE TABLE inbox_message_sequence (\n    id INTEGER PRIMARY KEY CHECK (id = 1), high_water INTEGER NOT NULL\n)",
    (
        "table",
        "inbox_messages",
    ): "CREATE TABLE inbox_messages (\n    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),\n    message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,\n    content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,\n    mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,\n    source_message_id TEXT, timestamp TEXT NOT NULL, received_at TEXT,\n    attachments TEXT NOT NULL DEFAULT '[]',\n    components TEXT NOT NULL DEFAULT '[]',\n    direction TEXT NOT NULL DEFAULT 'incoming', image_notes TEXT NOT NULL DEFAULT '{}',\n    UNIQUE (conversation_id, message_id)\n)",
    (
        "table",
        "interests",
    ): "CREATE TABLE interests (\n                    id INTEGER PRIMARY KEY AUTOINCREMENT,\n                    text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND 30),\n                    origin TEXT NOT NULL CHECK(origin IN ('seed', 'self')),\n                    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'removed')),\n                    created_at TEXT NOT NULL, ended_at TEXT, end_reason TEXT,\n                    replaced_by INTEGER, source_record_id INTEGER,\n                    CHECK(end_reason IS NULL OR end_reason IN\n                        ('user_removed', 'self_removed', 'replaced'))\n                )",
    (
        "table",
        "language_edits",
    ): "CREATE TABLE language_edits (\n    entry_key TEXT PRIMARY KEY,\n    text TEXT,\n    detail TEXT,\n    example TEXT,\n    is_enabled INTEGER\n)",
    (
        "table",
        "language_entries",
    ): "CREATE TABLE language_entries (\n    id INTEGER PRIMARY KEY,\n    kind TEXT NOT NULL,\n    text TEXT NOT NULL,\n    detail TEXT NOT NULL,\n    example TEXT NOT NULL,\n    text_key TEXT NOT NULL,\n    detail_key TEXT NOT NULL,\n    UNIQUE(kind, text_key, detail_key)\n)",
    (
        "table",
        "language_evidence",
    ): "CREATE TABLE language_evidence (\n    entry_id INTEGER NOT NULL REFERENCES language_entries(id),\n    source_key TEXT NOT NULL REFERENCES language_observations(source_key),\n    PRIMARY KEY(entry_id, source_key)\n)",
    (
        "table",
        "language_expression_quality",
    ): "CREATE TABLE language_expression_quality (\n    id INTEGER PRIMARY KEY,\n    scope TEXT NOT NULL,\n    source_key TEXT NOT NULL REFERENCES language_observations(source_key),\n    record_id INTEGER NOT NULL,\n    text TEXT NOT NULL,\n    detail TEXT NOT NULL,\n    status TEXT NOT NULL,\n    reason TEXT NOT NULL,\n    recorded_at TEXT NOT NULL,\n    UNIQUE (scope, source_key, text, detail)\n)",
    (
        "table",
        "language_expression_quality_actions",
    ): "CREATE TABLE language_expression_quality_actions (\n    id INTEGER PRIMARY KEY,\n    quality_id INTEGER NOT NULL REFERENCES language_expression_quality(id),\n    term_id INTEGER NOT NULL REFERENCES language_expression_quality_terms(term_id),\n    action TEXT NOT NULL,\n    recorded_at TEXT NOT NULL,\n    UNIQUE (quality_id, action)\n)",
    (
        "table",
        "language_expression_quality_terms",
    ): "CREATE TABLE language_expression_quality_terms (\n    term_id INTEGER PRIMARY KEY REFERENCES language_online_terms(id),\n    is_scoped INTEGER NOT NULL DEFAULT 0\n)",
    (
        "table",
        "language_expression_reviews",
    ): "CREATE TABLE language_expression_reviews (\n    id INTEGER PRIMARY KEY,\n    entry_key TEXT NOT NULL,\n    status TEXT NOT NULL,\n    reason TEXT NOT NULL,\n    recorded_at TEXT NOT NULL\n)",
    (
        "table",
        "language_extractions",
    ): "CREATE TABLE language_extractions (\n    kind TEXT NOT NULL,\n    source_key TEXT NOT NULL REFERENCES language_observations(source_key),\n    PRIMARY KEY(kind, source_key)\n)",
    (
        "table",
        "language_frequency_terms",
    ): "CREATE TABLE language_frequency_terms (\n    source_scope TEXT NOT NULL,\n    term_key TEXT NOT NULL,\n    term TEXT NOT NULL,\n    occurrence_count INTEGER NOT NULL,\n    message_count INTEGER NOT NULL,\n    PRIMARY KEY(source_scope, term_key)\n)",
    (
        "table",
        "language_import_observations",
    ): "CREATE TABLE language_import_observations (\n    instance TEXT NOT NULL,\n    table_name TEXT NOT NULL,\n    source_key TEXT NOT NULL,\n    observation_key TEXT NOT NULL REFERENCES language_observations(source_key),\n    FOREIGN KEY(instance, table_name, source_key)\n        REFERENCES language_import_rows(instance, table_name, source_key),\n    PRIMARY KEY (instance, table_name, source_key, observation_key)\n) WITHOUT ROWID",
    (
        "table",
        "language_import_rows",
    ): "CREATE TABLE language_import_rows (\n    instance TEXT NOT NULL REFERENCES language_imports(instance),\n    table_name TEXT NOT NULL,\n    source_key TEXT NOT NULL,\n    raw_values TEXT NOT NULL,\n    status TEXT NOT NULL,\n    reason TEXT NOT NULL,\n    text TEXT NOT NULL,\n    detail TEXT NOT NULL,\n    example TEXT NOT NULL,\n    count INTEGER NOT NULL,\n    rank INTEGER NOT NULL,\n    evidence TEXT NOT NULL,\n    PRIMARY KEY (instance, table_name, source_key)\n) WITHOUT ROWID",
    (
        "table",
        "language_imports",
    ): "CREATE TABLE language_imports (\n    instance TEXT PRIMARY KEY,\n    manifest TEXT NOT NULL\n)",
    (
        "table",
        "language_jargon_decisions",
    ): "CREATE TABLE language_jargon_decisions (\n    term_id INTEGER NOT NULL REFERENCES language_online_terms(id),\n    evidence_count INTEGER NOT NULL,\n    outcome TEXT NOT NULL,\n    meaning TEXT NOT NULL,\n    PRIMARY KEY(term_id, evidence_count)\n)",
    (
        "table",
        "language_jargon_reviews",
    ): "CREATE TABLE language_jargon_reviews (\n    id INTEGER PRIMARY KEY,\n    entry_key TEXT NOT NULL,\n    status TEXT NOT NULL,\n    recorded_at TEXT NOT NULL\n)",
    (
        "table",
        "language_manual",
    ): "CREATE TABLE language_manual (\n    id INTEGER PRIMARY KEY,\n    kind TEXT NOT NULL,\n    text TEXT NOT NULL,\n    detail TEXT NOT NULL,\n    example TEXT NOT NULL\n)",
    (
        "table",
        "language_observations",
    ): "CREATE TABLE language_observations (\n    source_key TEXT PRIMARY KEY,\n    record_id INTEGER NOT NULL,\n    speaker TEXT NOT NULL\n)",
    (
        "table",
        "language_online_evidence",
    ): "CREATE TABLE language_online_evidence (\n    term_id INTEGER NOT NULL REFERENCES language_online_terms(id),\n    source_key TEXT NOT NULL REFERENCES language_observations(source_key),\n    fragment TEXT NOT NULL,\n    PRIMARY KEY(term_id, source_key)\n)",
    (
        "table",
        "language_online_terms",
    ): "CREATE TABLE language_online_terms (\n    id INTEGER PRIMARY KEY,\n    kind TEXT NOT NULL,\n    scope TEXT NOT NULL,\n    text_key TEXT NOT NULL,\n    detail TEXT NOT NULL,\n    text TEXT NOT NULL,\n    UNIQUE(kind, scope, text_key, detail)\n)",
    (
        "table",
        "language_package_rows",
    ): "CREATE TABLE language_package_rows (\n    digest TEXT PRIMARY KEY,\n    kind TEXT NOT NULL,\n    text TEXT NOT NULL,\n    detail TEXT NOT NULL,\n    example TEXT NOT NULL,\n    count INTEGER NOT NULL,\n    source_chat_name TEXT NOT NULL,\n    original TEXT NOT NULL\n)",
    (
        "table",
        "language_package_scopes",
    ): "CREATE TABLE language_package_scopes (\n    digest TEXT NOT NULL REFERENCES language_package_rows(digest),\n    conversation_key TEXT NOT NULL,\n    PRIMARY KEY(digest, conversation_key)\n)",
    ("table", "language_removed"): "CREATE TABLE language_removed (entry_key TEXT PRIMARY KEY)",
    (
        "table",
        "language_usage",
    ): "CREATE TABLE language_usage (\n    entry_key TEXT PRIMARY KEY,\n    first_used_at TEXT NOT NULL,\n    last_used_at TEXT NOT NULL,\n    use_count INTEGER NOT NULL CHECK (use_count >= 0),\n    restored_at TEXT\n)",
    (
        "table",
        "learning_workbench_ids",
    ): "CREATE TABLE learning_workbench_ids (\n    id INTEGER PRIMARY KEY,\n    kind TEXT NOT NULL,\n    entry_key TEXT NOT NULL,\n    UNIQUE (kind, entry_key)\n)",
    (
        "table",
        "learning_workbench_metadata",
    ): "CREATE TABLE learning_workbench_metadata (\n    kind TEXT NOT NULL,\n    entry_key TEXT NOT NULL,\n    origin_scope TEXT,\n    created_at REAL NOT NULL,\n    PRIMARY KEY (kind, entry_key)\n)",
    (
        "table",
        "ledger",
    ): "CREATE TABLE ledger (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                timestamp TEXT NOT NULL,\n                organ_id TEXT NOT NULL,\n                model TEXT NOT NULL,\n                provider TEXT NOT NULL,\n                prompt_tokens INTEGER NOT NULL CHECK (prompt_tokens >= 0),\n                completion_tokens INTEGER NOT NULL CHECK (completion_tokens >= 0),\n                cached_tokens INTEGER NOT NULL CHECK (cached_tokens >= 0),\n                estimated INTEGER NOT NULL CHECK (estimated IN (0, 1)),\n                succeeded INTEGER NOT NULL CHECK (succeeded IN (0, 1)),\n                failure_reason TEXT,\n                cost REAL\n            )",
    (
        "table",
        "local_profile_aliases",
    ): "CREATE TABLE local_profile_aliases (\n            instance TEXT NOT NULL,\n            person_key TEXT NOT NULL,\n            aliases_json TEXT NOT NULL,\n            PRIMARY KEY (instance, person_key),\n            FOREIGN KEY (instance, person_key) REFERENCES historical_person_keys\n        )",
    (
        "table",
        "local_profile_content",
    ): "CREATE TABLE local_profile_content (\n        instance TEXT NOT NULL,\n        person_key TEXT NOT NULL,\n        summary TEXT,\n        evidence TEXT,\n        anchor INTEGER,\n        PRIMARY KEY(instance, person_key),\n        FOREIGN KEY (instance, person_key) REFERENCES historical_person_keys\n    )",
    (
        "table",
        "memory_bundle_image_owners",
    ): "CREATE TABLE memory_bundle_image_owners (\n        installation_id TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY (installation_id, digest)\n    ) WITHOUT ROWID",
    (
        "table",
        "memory_bundle_images",
    ): "CREATE TABLE memory_bundle_images (\n        digest TEXT PRIMARY KEY, mime TEXT NOT NULL, content BLOB NOT NULL\n    )",
    (
        "table",
        "memory_bundle_members",
    ): "CREATE TABLE memory_bundle_members (\n                installation_id TEXT NOT NULL, entry_id INTEGER NOT NULL,\n                PRIMARY KEY (installation_id, entry_id)\n            ) WITHOUT ROWID",
    (
        "table",
        "memory_bundle_originals",
    ): "CREATE TABLE memory_bundle_originals (\n                installation_id TEXT PRIMARY KEY, archive BLOB NOT NULL\n            )",
    (
        "table",
        "memory_bundle_origins",
    ): "CREATE TABLE memory_bundle_origins (\n        instance TEXT PRIMARY KEY, origin TEXT NOT NULL\n    )",
    (
        "table",
        "memory_bundle_owned",
    ): "CREATE TABLE memory_bundle_owned (entry_id INTEGER PRIMARY KEY)",
    (
        "table",
        "memory_bundle_sources",
    ): "CREATE TABLE memory_bundle_sources (\n            instance TEXT NOT NULL, source_key TEXT NOT NULL, signature TEXT NOT NULL,\n            PRIMARY KEY (instance, source_key)\n        ) WITHOUT ROWID",
    (
        "table",
        "memory_bundles",
    ): "CREATE TABLE memory_bundles (\n                installation_id TEXT PRIMARY KEY, package_id TEXT NOT NULL, version TEXT NOT NULL,\n                name TEXT NOT NULL, content_level TEXT NOT NULL, digest TEXT NOT NULL,\n                installed_at TEXT NOT NULL, changed_at TEXT NOT NULL, installed INTEGER NOT NULL,\n                manifest TEXT NOT NULL, knowledge TEXT NOT NULL, state TEXT\n            )",
    (
        "table",
        "memory_candidate_evidence",
    ): "CREATE TABLE memory_candidate_evidence (\n            fingerprint TEXT NOT NULL, reference TEXT NOT NULL,\n            PRIMARY KEY(fingerprint, reference)\n        )",
    (
        "table",
        "memory_candidates",
    ): "CREATE TABLE memory_candidates (\n            fingerprint TEXT PRIMARY KEY,\n            kind TEXT NOT NULL, content TEXT NOT NULL, last_seen REAL NOT NULL\n        )",
    (
        "table",
        "memory_consolidation_state",
    ): "CREATE TABLE memory_consolidation_state (\n            id INTEGER PRIMARY KEY CHECK (id = 1),\n            history_cursor INTEGER NOT NULL, timeline_cursor INTEGER NOT NULL\n        )",
    (
        "table",
        "memory_edits",
    ): "CREATE TABLE memory_edits (\n                id INTEGER PRIMARY KEY,\n                kind TEXT NOT NULL,\n                entry_id INTEGER NOT NULL,\n                edited_content TEXT,\n                is_enabled INTEGER NOT NULL DEFAULT 1,\n                is_removed INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0, is_bundle_removed INTEGER NOT NULL DEFAULT 0,\n                UNIQUE(kind, entry_id)\n            )",
    (
        "table",
        "memory_edits_fts",
    ): "CREATE VIRTUAL TABLE memory_edits_fts USING fts5(\n                    edited_content, content = 'memory_edits', content_rowid = 'id',\n                    tokenize = 'trigram'\n                )",
    (
        "table",
        "memory_extracted_fts",
    ): "CREATE VIRTUAL TABLE memory_extracted_fts USING fts5(content, tokenize='trigram')",
    (
        "table",
        "memory_graph_access_state",
    ): "CREATE TABLE memory_graph_access_state (\n                id INTEGER PRIMARY KEY CHECK (id = 1), generation INTEGER NOT NULL\n            )",
    (
        "table",
        "memory_graph_batch_members",
    ): "CREATE TABLE memory_graph_batch_members (\n                batch_id TEXT NOT NULL, source_key TEXT NOT NULL, category TEXT NOT NULL,\n                signature TEXT NOT NULL, PRIMARY KEY (batch_id, source_key)\n            ) WITHOUT ROWID",
    (
        "table",
        "memory_graph_batches",
    ): "CREATE TABLE memory_graph_batches (\n                instance TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, batch_id TEXT UNIQUE NOT NULL,\n                entities INTEGER NOT NULL DEFAULT 0, relations INTEGER NOT NULL DEFAULT 0,\n                evidence INTEGER NOT NULL DEFAULT 0\n            )",
    (
        "table",
        "memory_history",
    ): "CREATE TABLE memory_history (\n                id INTEGER PRIMARY KEY,\n                source_key TEXT NOT NULL UNIQUE,\n                content TEXT NOT NULL,\n                actor_label TEXT NOT NULL,\n                person_key TEXT,\n                recorded_at REAL,\n                time_precision TEXT,\n                status TEXT NOT NULL,\n                valid_from REAL,\n                valid_to REAL,\n                evidence TEXT NOT NULL,\n                received_at REAL\n            )",
    (
        "table",
        "memory_history_fts",
    ): "CREATE VIRTUAL TABLE memory_history_fts USING fts5(\n                    content, content = 'memory_history_indexable',\n                    content_rowid = 'id', tokenize = 'trigram'\n                )",
    (
        "table",
        "memory_history_snapshots",
    ): "CREATE TABLE memory_history_snapshots (\n                instance TEXT PRIMARY KEY, fingerprint TEXT NOT NULL\n            )",
    (
        "table",
        "memory_imported_events",
    ): "CREATE TABLE memory_imported_events (\n                source TEXT NOT NULL,\n                event_type TEXT NOT NULL,\n                happened REAL,\n                summary TEXT NOT NULL,\n                conversations TEXT NOT NULL,\n                PRIMARY KEY (source, event_type)\n            )",
    (
        "table",
        "memory_index",
    ): "CREATE VIRTUAL TABLE memory_index USING fts5(\n        content, actor_label UNINDEXED, record_id UNINDEXED,\n        recorded_at UNINDEXED, visibility UNINDEXED, person_key UNINDEXED,\n        tokenize = 'trigram'\n    )",
    (
        "table",
        "memory_index_state",
    ): "CREATE TABLE memory_index_state (\n                    id INTEGER PRIMARY KEY CHECK (id = 1), indexed_through INTEGER NOT NULL,\n                    stable_rowid INTEGER NOT NULL DEFAULT 1\n                )",
    (
        "table",
        "memory_lifecycle_plans",
    ): "CREATE TABLE memory_lifecycle_plans (\n            id TEXT PRIMARY KEY, source_key TEXT NOT NULL, action TEXT NOT NULL,\n            created_at TEXT NOT NULL, expected TEXT NOT NULL, previous TEXT NOT NULL,\n            proposed TEXT NOT NULL, applied_at TEXT, applied_version TEXT, undone_at TEXT\n        )",
    (
        "table",
        "memory_lifecycle_relations",
    ): "CREATE TABLE memory_lifecycle_relations (\n            source_key TEXT PRIMARY KEY, is_frozen INTEGER NOT NULL, is_protected INTEGER NOT NULL\n        )",
    (
        "table",
        "memory_removal_operations",
    ): "CREATE TABLE memory_removal_operations (\n            id INTEGER PRIMARY KEY,\n            removed INTEGER NOT NULL CHECK (removed IN (0, 1)),\n            occurred_at REAL NOT NULL,\n            record_ids TEXT NOT NULL\n        )",
    (
        "table",
        "memory_summary_cursors",
    ): "CREATE TABLE memory_summary_cursors (\n            route TEXT NOT NULL, visibility TEXT NOT NULL, sequence INTEGER NOT NULL,\n            PRIMARY KEY (route, visibility)\n        )",
    (
        "table",
        "memory_summary_deltas",
    ): "CREATE TABLE memory_summary_deltas (\n            id INTEGER PRIMARY KEY, route TEXT NOT NULL, visibility TEXT NOT NULL,\n            summary TEXT NOT NULL, entities TEXT NOT NULL, relations TEXT NOT NULL,\n            recorded_at TEXT NOT NULL\n        )",
    (
        "table",
        "memory_summary_facts",
    ): "CREATE TABLE memory_summary_facts (\n            id INTEGER PRIMARY KEY, delta_id INTEGER NOT NULL, local_id TEXT NOT NULL,\n            text TEXT NOT NULL, predicate TEXT NOT NULL, value TEXT NOT NULL,\n            sender_id TEXT NOT NULL, evidence TEXT NOT NULL, superseded_by INTEGER\n        )",
    (
        "table",
        "people",
    ): "CREATE TABLE people (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                kind TEXT NOT NULL CHECK (kind IN ('user', 'contact')),\n                name TEXT NOT NULL DEFAULT '',\n                first_seen TEXT NOT NULL\n            )",
    (
        "table",
        "people_account_merges",
    ): "CREATE TABLE people_account_merges (\n            id INTEGER PRIMARY KEY,\n            happened REAL NOT NULL,\n            summary TEXT NOT NULL\n        )",
    (
        "table",
        "people_bundle_profiles",
    ): "CREATE TABLE people_bundle_profiles (\n            installation_id TEXT NOT NULL, profile_id INTEGER NOT NULL, installed INTEGER NOT NULL,\n            PRIMARY KEY (installation_id, profile_id)\n        ) WITHOUT ROWID",
    (
        "table",
        "people_history",
    ): "CREATE TABLE people_history (\n            id INTEGER PRIMARY KEY,\n            instance TEXT NOT NULL,\n            kind TEXT NOT NULL,\n            source_key TEXT NOT NULL,\n            record TEXT NOT NULL,\n            person_id INTEGER REFERENCES people(id),\n            other_person_id INTEGER REFERENCES people(id),\n            pending_reason TEXT, bundle_disabled INTEGER NOT NULL DEFAULT 0,\n            UNIQUE (instance, kind, source_key)\n        )",
    (
        "table",
        "people_profile_plans",
    ): "CREATE TABLE people_profile_plans (\n        id TEXT PRIMARY KEY, instance TEXT NOT NULL, kind TEXT NOT NULL, source_key TEXT NOT NULL,\n        person_key TEXT NOT NULL, created_at TEXT NOT NULL, expected TEXT NOT NULL,\n        previous TEXT NOT NULL, proposed TEXT NOT NULL, applied_version TEXT,\n        applied_at TEXT, undone_at TEXT\n    )",
    (
        "table",
        "person_account_links",
    ): "CREATE TABLE person_account_links (\n                target_person_id INTEGER NOT NULL REFERENCES people(id),\n                platform TEXT NOT NULL,\n                account_id TEXT NOT NULL,\n                linked_at TEXT NOT NULL,\n                linked_by TEXT NOT NULL CHECK (linked_by = 'maintainer'),\n                reason TEXT NOT NULL DEFAULT '',\n                PRIMARY KEY (target_person_id, platform, account_id),\n                FOREIGN KEY (platform, account_id) REFERENCES accounts(platform, account_id)\n            )",
    (
        "table",
        "robot_marks",
    ): "CREATE TABLE robot_marks (person_id INTEGER PRIMARY KEY REFERENCES people(id), marked_at TEXT NOT NULL, marked_by TEXT NOT NULL CHECK(marked_by IN ('planner','maintainer')), verified INTEGER NOT NULL CHECK(verified IN (0,1)), reason TEXT NOT NULL)",
    (
        "table",
        "timeline",
    ): "CREATE TABLE timeline (\n                id INTEGER PRIMARY KEY AUTOINCREMENT,\n                timestamp TEXT NOT NULL,\n                actor_type TEXT NOT NULL,\n                actor_id TEXT NOT NULL DEFAULT '',\n                event_type TEXT NOT NULL,\n                content TEXT NOT NULL DEFAULT '',\n                visibility TEXT NOT NULL,\n                metadata TEXT NOT NULL DEFAULT '{}'\n            )",
    (
        "table",
        "web_sessions",
    ): "CREATE TABLE web_sessions (\n                    id INTEGER PRIMARY KEY AUTOINCREMENT,\n                    token_hash TEXT NOT NULL UNIQUE,\n                    created_at TEXT NOT NULL,\n                    last_active_at TEXT NOT NULL\n                )",
    (
        "table",
        "memory_graph_sources",
    ): "CREATE TABLE memory_graph_sources (\n                    source_key TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL,\n                    name TEXT NOT NULL, subject TEXT NOT NULL, predicate TEXT NOT NULL,\n                    object TEXT NOT NULL, subject_source TEXT, object_source TEXT,\n                    confidence REAL, evidence TEXT NOT NULL\n                )",
    (
        "table",
        "expression_cluster_snapshots",
    ): "CREATE TABLE expression_cluster_snapshots (\n    snapshot_id TEXT PRIMARY KEY NOT NULL,\n    embedding_space TEXT UNIQUE NOT NULL,\n    format_version INTEGER NOT NULL,\n    cluster_count INTEGER NOT NULL\n)",
    (
        "table",
        "expression_cluster_members",
    ): "CREATE TABLE expression_cluster_members (\n    snapshot_id TEXT NOT NULL\n        REFERENCES expression_cluster_snapshots(snapshot_id) ON DELETE CASCADE,\n    cluster_id INTEGER NOT NULL,\n    member_order INTEGER NOT NULL,\n    entry_key TEXT NOT NULL,\n    fingerprint TEXT NOT NULL,\n    PRIMARY KEY (snapshot_id, cluster_id, member_order)\n)",
    (
        "table",
        "web_expression_cluster_grants",
    ): "CREATE TABLE web_expression_cluster_grants (\n                    entry_key TEXT PRIMARY KEY NOT NULL,\n                    fingerprint TEXT NOT NULL\n                )",
    (
        "table",
        "chat_pending",
    ): "CREATE TABLE chat_pending (\n    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, source TEXT NOT NULL,\n    message TEXT NOT NULL, actor TEXT NOT NULL, target TEXT NOT NULL, note TEXT NOT NULL,\n    due REAL NOT NULL, UNIQUE(kind, source, message)\n)",
    (
        "index",
        "chat_pending_due",
    ): "CREATE INDEX chat_pending_due ON chat_pending(due) WHERE kind <> 'nudge'",
    (
        "index",
        "chat_pending_target",
    ): "CREATE INDEX chat_pending_target ON chat_pending(target, kind)",
    ("table", "memory_edits_fts_config"): None,
    ("table", "memory_edits_fts_data"): None,
    ("table", "memory_edits_fts_docsize"): None,
    ("table", "memory_edits_fts_idx"): None,
    ("table", "memory_extracted_fts_config"): None,
    ("table", "memory_extracted_fts_content"): None,
    ("table", "memory_extracted_fts_data"): None,
    ("table", "memory_extracted_fts_docsize"): None,
    ("table", "memory_extracted_fts_idx"): None,
    ("table", "memory_history_fts_config"): None,
    ("table", "memory_history_fts_data"): None,
    ("table", "memory_history_fts_docsize"): None,
    ("table", "memory_history_fts_idx"): None,
    ("table", "memory_index_config"): None,
    ("table", "memory_index_content"): None,
    ("table", "memory_index_data"): None,
    ("table", "memory_index_docsize"): None,
    ("table", "memory_index_idx"): None,
}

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

_LEGACY_ONLY_OBJECTS = {
    key: definitions[0]
    for key, definitions in _LEGACY_TABLE_DEFINITIONS.items()
    if key not in CANONICAL_OBJECTS and key not in _RETIRED_TABLE_DEFINITIONS
}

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
POST_BASELINE_OBJECTS: dict[tuple[str, str], str] = {
    **OPEN_LOOP_OBJECTS,
    (
        "table",
        "working_memory_focus_items",
    ): "CREATE TABLE working_memory_focus_items (record_id INTEGER PRIMARY KEY, source TEXT NOT NULL, why TEXT NOT NULL, scope_label TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)",
    (
        "table",
        "working_memory_focus_seen",
    ): "CREATE TABLE working_memory_focus_seen (record_id INTEGER PRIMARY KEY, seen_at TEXT NOT NULL)",
    (
        "table",
        "working_memory_focus_archive",
    ): "CREATE TABLE working_memory_focus_archive (record_id INTEGER PRIMARY KEY, summary_id INTEGER NOT NULL)",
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
REQUIRED = frozenset(CANONICAL_OBJECTS) - OPTIONAL.keys()
FTS_DEPENDENCIES = {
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
    supported_objects = (
        CANONICAL_OBJECTS
        | POST_BASELINE_OBJECTS
        | _RETIRED_TABLE_DEFINITIONS
        | _LEGACY_ONLY_OBJECTS
    )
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
        normalized = _normalize_sql(actual_sql)
        if key == ("table", "inbox_messages"):
            # 导出会移除版本表，重新导入时只剥离 0010 的成对可空字段后核对旧指纹。
            normalized = normalized.replace(
                ",sender_group_title text,sender_group_level text,", ","
            )
        if normalized not in map(_normalize_sql, supported_sql):
            raise ValueError(f"数据库 schema 定义与基线不匹配：{key}")


def _normalize_sql(statement: str | None) -> str:
    parts = re.split(r"('(?:''|[^'])*')", statement or "")
    for offset in range(0, len(parts), 2):
        normalized = re.sub(r"\s+", " ", parts[offset]).casefold()
        parts[offset] = re.sub(r"\s*([(),])\s*", r"\1", normalized)
    return "".join(parts).strip().rstrip("; ")
