"""历史人物资料的表和只读事件投影。"""

import sqlite3

from aureus.people import profile_maintenance


def init_schema(conn: sqlite3.Connection) -> None:
    """建立人际子系统拥有的历史资料和人物来源键表。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS historical_person_keys (
            instance TEXT NOT NULL,
            person_key TEXT NOT NULL,
            person_id INTEGER NOT NULL REFERENCES people(id),
            PRIMARY KEY (instance, person_key)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS people_history (
            id INTEGER PRIMARY KEY,
            instance TEXT NOT NULL,
            kind TEXT NOT NULL,
            source_key TEXT NOT NULL,
            record TEXT NOT NULL,
            person_id INTEGER REFERENCES people(id),
            other_person_id INTEGER REFERENCES people(id),
            pending_reason TEXT,
            UNIQUE (instance, kind, source_key)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS people_history_subject ON people_history(person_id)")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(people_history)")}
    if "bundle_disabled" not in columns:
        conn.execute(
            "ALTER TABLE people_history ADD COLUMN bundle_disabled INTEGER NOT NULL DEFAULT 0"
        )
    conn.execute("""
        CREATE TABLE IF NOT EXISTS people_bundle_profiles (
            installation_id TEXT NOT NULL, profile_id INTEGER NOT NULL, installed INTEGER NOT NULL,
            PRIMARY KEY (installation_id, profile_id)
        ) WITHOUT ROWID
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS people_bundles_profile ON people_bundle_profiles(profile_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS people_history_other ON people_history(other_person_id)"
    )
    conn.execute("""
        INSERT OR IGNORE INTO historical_person_keys(instance, person_key, person_id)
        SELECT instance, json_extract(record, '$.subject_key'), person_id FROM people_history
        WHERE instance LIKE 'amembundle:%' AND person_id IS NOT NULL AND pending_reason IS NULL
          AND json_extract(record, '$.subject_key') <> ''
    """)
    profile_maintenance.init_schema(conn)


def open_flow(conn: sqlite3.Connection) -> None:
    """公开历史画像与本地资料合并事件的只读投影。"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS people_account_merges (
            id INTEGER PRIMARY KEY,
            happened REAL NOT NULL,
            summary TEXT NOT NULL
        )
        """)
    conn.execute("""
        CREATE VIEW IF NOT EXISTS people_memory_events AS
        SELECT json_array(history.instance, 'memory', history.kind, json(source_key)) AS source,
               CASE WHEN history.kind != 'person_profile_snapshots' THEN 'profile_override_set'
                    WHEN json_extract(record, '$.profile_version') = 1 THEN 'profile_created'
                    WHEN json_extract(record, '$.profile_version') > 1 THEN 'profile_updated'
                    ELSE 'profile_snapshot' END AS event_type,
               CASE WHEN json_type(record, '$.occurred_at') IN ('integer', 'real')
                    THEN json_extract(record, '$.occurred_at') END AS happened,
               coalesce(nullif(person.name, ''), json_extract(record, '$.subject_key'), '人物')
                 || CASE WHEN history.kind != 'person_profile_snapshots' THEN ' · 手工维护画像'
                         ELSE ' · 画像版本 '
                              || coalesce(json_extract(record, '$.profile_version'), '未记录')
                    END AS summary,
               '[]' AS conversations
        FROM people_history history LEFT JOIN people person ON person.id = history.person_id
        WHERE history.kind IN ('person_profile_snapshots', 'person_profile_overrides',
                       'person_profile_alias_overrides') AND json_valid(source_key)
        UNION ALL
        SELECT NULL, 'person_merged', happened, summary, '[]' FROM people_account_merges
        """)
