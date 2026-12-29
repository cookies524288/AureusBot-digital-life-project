"""Shared definitions for migration 0041 and standalone Memory (D524–D528).

Adapted from A_Memorix 2.0.0, core/storage/metadata_schema.py (AGPL-3.0)
and MaiBot 1.4.8, services/image_writeback_journal.py (GPL-3.0).
Keep the original archive and vector owners. A digest groups authorized
encounters, never file permissions. See THIRD_PARTY.md.
"""

from sqlite3 import Connection

from aureus.common.memory_token_schema import TOKEN_SHADOWS
from aureus.common.sqlite_script import normalize_sql

_DIGEST = "length(digest)=64 AND digest NOT GLOB '*[^a-f0-9]*'"

IMAGE_SUPPORT_INDEXES = {
    ("index", "ix_image_support_source"): """CREATE INDEX ix_image_support_source
        ON memory_fact_supports(route, visibility, json_extract(locations,'$[0][0]'))""",
    ("index", "ix_image_support_context"): """CREATE INDEX ix_image_support_context
        ON memory_fact_supports(route, visibility, json_extract(locations,'$[1][0]'))""",
}

IMAGE_MEMORY_OBJECTS = {
    **IMAGE_SUPPORT_INDEXES,
    ("table", "memory_image_cutover"): """CREATE TABLE memory_image_cutover (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        sequence INTEGER NOT NULL CHECK(sequence>=0)
    ) STRICT""",
    ("table", "memory_image_grants"): """CREATE TABLE memory_image_grants (
        owner_key TEXT PRIMARY KEY, revision INTEGER NOT NULL CHECK(revision>=0),
        policy TEXT NOT NULL DEFAULT ''
    ) STRICT""",
    ("table", "memory_image_forward_sources"): """CREATE TABLE memory_image_forward_sources (
        row_id INTEGER PRIMARY KEY CHECK(row_id>0),
        owner_key TEXT NOT NULL CHECK(length(owner_key)>0),
        binding_revision TEXT NOT NULL CHECK(length(binding_revision)>0),
        grant_revision TEXT NOT NULL CHECK(length(grant_revision)>0)
    ) STRICT""",
    ("index", "ix_image_forward_owner"): """CREATE INDEX ix_image_forward_owner
        ON memory_image_forward_sources(owner_key)""",
    ("table", "memory_image_occurrences"): f"""CREATE TABLE memory_image_occurrences (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        location_key TEXT NOT NULL CHECK(json_valid(location_key)),
        family TEXT NOT NULL CHECK(family IN ('inbox','maibot','package')),
        owner_key TEXT NOT NULL CHECK(length(owner_key) BETWEEN 1 AND 2048),
        row_id TEXT NOT NULL CHECK(length(row_id) BETWEEN 1 AND 2048),
        position_kind TEXT NOT NULL, path TEXT NOT NULL CHECK(length(path) BETWEEN 1 AND 512),
        source_revision TEXT NOT NULL CHECK(length(source_revision) BETWEEN 1 AND 512),
        binding_revision TEXT NOT NULL DEFAULT '' CHECK(length(binding_revision)<=512),
        origin TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('image','sticker')),
        attachment_id TEXT NOT NULL CHECK(length(attachment_id) BETWEEN 1 AND 2048),
        visibility TEXT NOT NULL CHECK(length(visibility) BETWEEN 1 AND 128),
        message_id TEXT NOT NULL, speaker_id TEXT, reported_speaker TEXT,
        observed_at REAL, digest TEXT CHECK({_DIGEST}), grant_revision TEXT NOT NULL,
        recorded_at REAL NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('pending','active','disabled','invalid','superseded')),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
        UNIQUE(location_key,source_revision,binding_revision),
        CHECK(state!='active' OR digest IS NOT NULL),
        CHECK(state!='pending' OR digest IS NULL),
        CHECK((family='inbox' AND (
            (origin IN ('received','forward') AND position_kind='attachment')
            OR (origin='sent' AND position_kind='segment' AND digest IS NOT NULL)))
            OR (family!='inbox' AND origin='imported' AND position_kind IN ('component','import')))
    ) STRICT""",
    ("index", "ix_image_location"): """CREATE UNIQUE INDEX ix_image_location
        ON memory_image_occurrences(location_key)
        WHERE state IN ('pending','active','disabled')""",
    ("index", "ix_image_digest"): """CREATE INDEX ix_image_digest
        ON memory_image_occurrences(digest,state,observed_at DESC,id DESC)""",
    ("index", "ix_image_owner"): """CREATE INDEX ix_image_owner
        ON memory_image_occurrences(family,owner_key,row_id,position_kind,path)""",
    ("index", "ix_image_recent"): """CREATE INDEX ix_image_recent
        ON memory_image_occurrences(state,observed_at DESC,id DESC)""",
    ("table", "memory_image_observations"): """CREATE TABLE memory_image_observations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        occurrence_id INTEGER NOT NULL REFERENCES memory_image_occurrences(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK(kind IN ('model_description','user_statement','correction',
            'manual','self_action','catalogue','imported')),
        confirmation TEXT NOT NULL CHECK(length(confirmation) BETWEEN 1 AND 64),
        owner_ref TEXT NOT NULL CHECK(length(owner_ref) BETWEEN 1 AND 4096),
        owner_revision TEXT NOT NULL CHECK(length(owner_revision) BETWEEN 1 AND 512),
        content_digest TEXT NOT NULL CHECK(length(content_digest)=64
            AND content_digest NOT GLOB '*[^a-f0-9]*'),
        text TEXT CHECK(text IS NULL OR
            (length(trim(text))>0 AND kind NOT IN ('user_statement','catalogue'))),
        evidence TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(evidence)),
        observed_at REAL, recorded_at REAL NOT NULL,
        state TEXT NOT NULL DEFAULT 'active'
            CHECK(state IN ('active','disabled','invalid','superseded')),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
        superseded_by INTEGER CHECK(superseded_by!=id),
        UNIQUE(occurrence_id,kind,owner_ref,owner_revision,content_digest),
        UNIQUE(occurrence_id,id),
        FOREIGN KEY(occurrence_id,superseded_by)
            REFERENCES memory_image_observations(occurrence_id,id)
    ) STRICT""",
    ("index", "ix_image_observation"): """CREATE INDEX ix_image_observation
        ON memory_image_observations(occurrence_id,state,superseded_by,observed_at DESC,id DESC)""",
    ("index", "ix_image_replacement"): """CREATE INDEX ix_image_replacement
        ON memory_image_observations(superseded_by) WHERE superseded_by IS NOT NULL""",
    ("table", "memory_image_fts"): """CREATE VIRTUAL TABLE memory_image_fts USING fts5(
        terms, content='', contentless_delete=1, tokenize='ascii'
    )""",
    ("table", "memory_image_links"): """CREATE TABLE memory_image_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        occurrence_id INTEGER NOT NULL REFERENCES memory_image_occurrences(id) ON DELETE CASCADE,
        observation_id INTEGER,
        target_type TEXT NOT NULL CHECK(length(target_type) BETWEEN 1 AND 64),
        target_id TEXT NOT NULL CHECK(length(target_id) BETWEEN 1 AND 4096),
        support_key TEXT NOT NULL CHECK(length(support_key) BETWEEN 1 AND 4096),
        relation TEXT NOT NULL CHECK(length(relation) BETWEEN 1 AND 128),
        evidence_revision TEXT NOT NULL CHECK(length(evidence_revision) BETWEEN 1 AND 512),
        state TEXT NOT NULL DEFAULT 'active'
            CHECK(state IN ('active','disabled','invalid','unlinked')),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
        FOREIGN KEY(occurrence_id,observation_id)
            REFERENCES memory_image_observations(occurrence_id,id)
    ) STRICT""",
    ("index", "ix_image_edge"): """CREATE UNIQUE INDEX ix_image_edge
        ON memory_image_links(occurrence_id,coalesce(observation_id,0),target_type,target_id,
            support_key,relation)""",
    ("index", "ix_image_link_target"): """CREATE INDEX ix_image_link_target
        ON memory_image_links(target_type,target_id,state,occurrence_id)""",
    ("index", "ix_image_link_support"): """CREATE INDEX ix_image_link_support
        ON memory_image_links(support_key,state)""",
    ("table", "memory_image_pending_links"): """CREATE TABLE memory_image_pending_links (
        location_key TEXT NOT NULL CHECK(json_valid(location_key)),
        source_revision TEXT NOT NULL CHECK(length(source_revision) BETWEEN 1 AND 512),
        target_type TEXT NOT NULL, target_id TEXT NOT NULL, support_key TEXT NOT NULL,
        relation TEXT NOT NULL, evidence_revision TEXT NOT NULL,
        PRIMARY KEY(location_key,source_revision,target_type,target_id,support_key,relation)
    ) STRICT""",
    ("index", "ix_image_pending_target"): """CREATE INDEX ix_image_pending_target
        ON memory_image_pending_links(target_type,target_id,support_key)""",
    ("table", "memory_image_exclusions"): """CREATE TABLE memory_image_exclusions (
        generation_key TEXT PRIMARY KEY CHECK(length(generation_key)=64
            AND generation_key NOT GLOB '*[^a-f0-9]*')
    ) STRICT""",
    ("table", "memory_image_history_jobs"): """CREATE TABLE memory_image_history_jobs (
        job_key TEXT PRIMARY KEY, reference TEXT NOT NULL UNIQUE,
        tier INTEGER NOT NULL CHECK(tier BETWEEN 1 AND 3),
        selection TEXT NOT NULL CHECK(json_valid(selection)),
        limits TEXT NOT NULL CHECK(json_valid(limits)),
        attempts TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(attempts)),
        state TEXT NOT NULL CHECK(state IN
            ('preparing','running','paused','cancelled','completed')),
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
        created_at REAL NOT NULL, updated_at REAL NOT NULL
    ) STRICT""",
    ("index", "ix_image_history_state"): """CREATE INDEX ix_image_history_state
        ON memory_image_history_jobs(state,created_at)""",
    ("table", "memory_image_work"): f"""CREATE TABLE memory_image_work (
        id INTEGER PRIMARY KEY AUTOINCREMENT, work_key TEXT NOT NULL UNIQUE,
        purpose TEXT NOT NULL CHECK(length(purpose) BETWEEN 1 AND 64),
        location_key TEXT NOT NULL CHECK(json_valid(location_key)),
        source_revision TEXT NOT NULL CHECK(length(source_revision) BETWEEN 1 AND 512),
        binding_revision TEXT NOT NULL DEFAULT '' CHECK(length(binding_revision)<=512),
        witness TEXT NOT NULL CHECK(json_valid(witness)),
        occurrence_id INTEGER REFERENCES memory_image_occurrences(id),
        expected_revision INTEGER CHECK(expected_revision>0),
        digest TEXT CHECK({_DIGEST}), generation TEXT NOT NULL,
        stage TEXT NOT NULL CHECK(length(stage) BETWEEN 1 AND 64),
        state TEXT NOT NULL DEFAULT 'pending'
            CHECK(state IN ('pending','leased','done','deferred','stale','failed')),
        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
        attempt_limit INTEGER CHECK(attempt_limit>=0),
        due_at REAL NOT NULL, lease_token TEXT, lease_until REAL,
        reason TEXT NOT NULL DEFAULT ''
            CHECK(length(reason)<=128 AND reason NOT GLOB '*[^a-z0-9_]*'),
        job_key TEXT REFERENCES memory_image_history_jobs(job_key), window_key TEXT, batch_key TEXT,
        revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
        created_at REAL NOT NULL, updated_at REAL NOT NULL,
        CHECK((state='leased')=(lease_token IS NOT NULL)),
        CHECK((state='leased')=(lease_until IS NOT NULL))
    ) STRICT""",
    ("index", "ix_image_work_due"): """CREATE INDEX ix_image_work_due
        ON memory_image_work(state,due_at,id)""",
    ("index", "ix_image_work_stage"): """CREATE INDEX ix_image_work_stage
        ON memory_image_work(stage,job_key,state,due_at,id) WHERE attempt_limit IS NOT 0""",
    ("index", "ix_image_work_window"): """CREATE INDEX ix_image_work_window
        ON memory_image_work(window_key,state,due_at,id) WHERE window_key IS NOT NULL""",
    ("index", "ix_image_work_expiry"): """CREATE INDEX ix_image_work_expiry
        ON memory_image_work(lease_until) WHERE state='leased'""",
    ("index", "ix_image_work_location"): """CREATE INDEX ix_image_work_location
        ON memory_image_work(location_key,source_revision,stage)""",
    ("index", "ix_image_work_occurrence"): """CREATE INDEX ix_image_work_occurrence
        ON memory_image_work(occurrence_id) WHERE occurrence_id IS NOT NULL""",
    ("index", "ix_image_work_history"): """CREATE INDEX ix_image_work_history
        ON memory_image_work(job_key,state,id)""",
    ("index", "ix_image_work_batch"): """CREATE INDEX ix_image_work_batch
        ON memory_image_work(batch_key,state) WHERE batch_key IS NOT NULL""",
    ("table", "memory_image_history_positions"): """CREATE TABLE memory_image_history_positions (
        job_key TEXT NOT NULL REFERENCES memory_image_history_jobs(job_key) ON DELETE CASCADE,
        position INTEGER NOT NULL CHECK(position>=0),
        location_key TEXT NOT NULL CHECK(json_valid(location_key)),
        witness TEXT NOT NULL CHECK(json_valid(witness)),
        stage TEXT NOT NULL CHECK(length(stage) BETWEEN 1 AND 64),
        state TEXT NOT NULL DEFAULT 'pending'
            CHECK(state IN ('pending','leased','done','deferred','stale','failed',
                'excluded','cancelled')),
        reason TEXT NOT NULL DEFAULT ''
            CHECK(length(reason)<=128 AND reason NOT GLOB '*[^a-z0-9_]*'),
        work_key TEXT REFERENCES memory_image_work(work_key) ON DELETE SET NULL,
        PRIMARY KEY(job_key,position), UNIQUE(job_key,location_key)
    ) STRICT""",
    ("index", "ix_image_history_queue"): """CREATE INDEX ix_image_history_queue
        ON memory_image_history_positions(job_key,state,position)""",
    ("index", "ix_image_history_work"): """CREATE INDEX ix_image_history_work
        ON memory_image_history_positions(work_key) WHERE work_key IS NOT NULL""",
    ("index", "ix_image_history_location"): """CREATE INDEX ix_image_history_location
        ON memory_image_history_positions(location_key,job_key)""",
}

# Reuse V2's contentless FTS format without changing its coverage generation or BM25 scores.
IMAGE_MEMORY_SHADOWS = {
    (kind, name.replace("memory_token_fts", "memory_image_fts")): sql.replace(
        "memory_token_fts", "memory_image_fts"
    )
    for (kind, name), sql in TOKEN_SHADOWS.items()
}


def cutover_sql(tables: set[str]) -> str:
    """Retain the Inbox sequence even if cleanup removed every historical message."""
    latest = (
        "coalesce((SELECT max(id) FROM inbox_messages),0)" if "inbox_messages" in tables else "0"
    )
    watermark = (
        "coalesce((SELECT max(high_water) FROM inbox_message_sequence),0)"
        if "inbox_message_sequence" in tables
        else "0"
    )
    return (
        f"INSERT INTO memory_image_cutover VALUES(1,max({latest},{watermark})) "
        "ON CONFLICT(singleton) DO NOTHING"
    )


def open_image_memory(conn: Connection) -> None:
    """Validate any prior standalone definitions in the caller's opening transaction."""
    tables = {
        name
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('inbox_messages','inbox_message_sequence','memory_fact_supports')"
        )
    }
    for (kind, name), sql in IMAGE_MEMORY_OBJECTS.items():
        if (kind, name) in IMAGE_SUPPORT_INDEXES and "memory_fact_supports" not in tables:
            continue
        row = conn.execute(
            "SELECT type,sql FROM sqlite_master WHERE name=? COLLATE NOCASE", (name,)
        ).fetchone()
        if row is None:
            conn.execute(sql)
        elif row[0] != kind or normalize_sql(row[1]) != normalize_sql(sql):
            raise ValueError(f"Unexpected {kind} definition for {name}")
    conn.execute(cutover_sql(tables))
