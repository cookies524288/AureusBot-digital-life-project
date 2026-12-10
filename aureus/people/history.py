"""人际 people：从迁移暂存发布的人物资料与关系依据（路线图 3.3）。"""

import json
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, JsonValue

from aureus.people import profile_aliases, profile_maintenance, profile_refresh
from aureus.people.profile_aliases import ProfileAliases
from aureus.people.profile_maintenance import ProfileChangedError, ProfileEdit, ProfileSource
from aureus.people.profile_refresh import RefreshVisible

_EDITABLE_PROFILE = """
    history.pending_reason IS NULL AND NOT history.bundle_disabled AND EXISTS (
        SELECT 1 FROM historical_person_keys keys
        JOIN accounts ON accounts.person_id = keys.person_id
        WHERE keys.instance = history.instance AND keys.person_id = history.person_id
            AND keys.person_key = json_extract(history.record, '$.subject_key')
    )
"""


class PeopleError(Exception):
    """人物档案出了问题。消息是中文。"""


class HistoricalKind(StrEnum):
    """由人际子系统发布的来源表。"""

    PROFILE = "person_info"
    STATE = "person_state"
    RELATION = "relation_edge"
    EVENT = "events"
    THREAD_ITEM = "thread_item"
    PROFILE_SNAPSHOT = "person_profile_snapshots"
    PROFILE_OVERRIDE = "person_profile_overrides"
    ALIAS_OVERRIDE = "person_profile_alias_overrides"
    LOCAL_ALIAS_OVERRIDE = "local_profile_aliases"
    LOCAL_PROFILE_OVERRIDE = "local_profile_content"

    @property
    def is_profile(self) -> bool:
        """来源表是否提供人物资料。"""
        return self in (HistoricalKind.PROFILE, HistoricalKind.STATE)


class HistoricalRecord(BaseModel):
    """发布接口的人际记录。来源键为调用方传入的稳定标识。"""

    model_config = ConfigDict(frozen=True)

    instance: str
    kind: HistoricalKind
    source_key: str
    # 人物键由发布方明确对应到同一实例的 person_info 人物键。
    subject_key: str | None = None
    other_key: str | None = None
    account: tuple[str, str] | None = None
    name: str | None = None
    nickname: str | None = None
    group_cardname: JsonValue = None
    name_reason: str | None = None
    impression: str | None = None
    memory_points: JsonValue = None
    known_since: JsonValue = None
    relationship_state: JsonValue = None
    relation_type: str | None = None
    event_type: str | None = None
    weight: int | float | None = None
    evidence: JsonValue = None
    occurred_at: JsonValue = None
    summary: str | None = None
    due_at: JsonValue = None
    hardness: JsonValue = None
    profile_version: int | None = None
    aliases: list[str] | None = None
    expires_at: JsonValue = None
    original: dict[str, JsonValue] | None = None
    bundle_origin: str | None = None


@dataclass(frozen=True)
class HistoricalEntry:
    """保留方向、原值和解析状态的人际资料。"""

    id: int
    record: HistoricalRecord
    person_id: int | None
    other_person_id: int | None
    pending_reason: str | None


@dataclass(frozen=True)
class HistoricalPublication:
    """一条发布结果，只提供来源表、状态和原因供对账。"""

    kind: HistoricalKind
    status: str
    reason: str | None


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


def _entry(row: sqlite3.Row) -> HistoricalEntry:
    return HistoricalEntry(
        row["id"],
        HistoricalRecord.model_validate_json(row["record"]),
        row["person_id"],
        row["other_person_id"],
        row["pending_reason"],
    )


def get_record(
    conn: sqlite3.Connection, instance: str, kind: HistoricalKind, source_key: str
) -> HistoricalEntry | None:
    """按完整来源定位已发布或待解析的原始资料。"""
    row = conn.execute(
        "SELECT * FROM people_history WHERE instance = ? AND kind = ? AND source_key = ?",
        (instance, kind, source_key),
    ).fetchone()
    return _entry(row) if row is not None else None


def for_person(conn: sqlite3.Connection, person_id: int) -> list[HistoricalEntry]:
    """查与人物相关的完整资料，包括所有可关联的画像版本。"""
    rows = conn.execute(
        """
        SELECT * FROM people_history WHERE (person_id = ? OR other_person_id = ?)
        ORDER BY kind NOT IN ('person_info', 'person_state'), id DESC
        """,
        (person_id, person_id),
    )
    return [_entry(row) for row in rows]


def browse_profiles(
    conn: sqlite3.Connection, query: str, offset: int, limit: int
) -> tuple[list[HistoricalEntry], int]:
    """分页查找人物画像和维护覆盖及其筛选总数，包含待解析的来源。"""
    conn.execute("BEGIN")
    filtered = """FROM people_history history
           LEFT JOIN people person ON person.id = history.person_id
           WHERE history.kind IN ('person_profile_snapshots', 'person_profile_overrides',
                                  'person_profile_alias_overrides')
             AND NOT history.bundle_disabled
             AND (? = '' OR instr(lower(history.record), lower(?)) > 0
                         OR instr(lower(person.name), lower(?)) > 0)"""
    params = (query, query, query)
    total = conn.execute(f"SELECT count(*) {filtered}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT history.* {filtered} ORDER BY history.id DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    return [_entry(row) for row in rows], total


def browse_profile_resources(
    conn: sqlite3.Connection,
    query: str,
    offset: int,
    limit: int,
    *,
    include_versions: bool = False,
    refresh_visible: RefreshVisible | None = None,
) -> tuple[list[dict[str, object]], int]:
    """浏览人物档案；默认每个人物和平台只展示最新画像版本。"""
    conn.execute("BEGIN")
    catalog = f"""
        WITH automatic AS (
            SELECT value->>0 AS person_id, value->>1 AS id, value->2 AS record
            FROM json_each(:automatic)
        ), entries AS (
            SELECT 'person' AS entry_type, person.id, person.name,
                   person.id AS person_id, NULL AS other_person_id, NULL AS pending_reason,
                   person.first_seen, NULL AS record,
                   unixepoch(person.first_seen, 'subsec') AS happened,
                   0 AS can_edit_aliases, NULL AS row_number FROM people person
            UNION ALL
            SELECT 'profile', history.id, person.name, history.person_id, history.other_person_id,
                   history.pending_reason, NULL, history.record,
                   CASE WHEN json_type(history.record, '$.occurred_at') IN ('real', 'integer')
                        THEN json_extract(history.record, '$.occurred_at') END,
                   ({_EDITABLE_PROFILE}),
                   row_number() OVER (
                     PARTITION BY history.person_id,
                       CASE
                         WHEN history.person_id IS NULL THEN 'unknown:' || history.id
                         ELSE coalesce(
                           json_extract(history.record, '$.account[0]'),
                           json_extract(history.record, '$.original.platform'),
                           (SELECT CASE WHEN count(DISTINCT owner.platform) = 1
                                        THEN max(owner.platform) END
                              FROM accounts owner WHERE owner.person_id = history.person_id),
                           'unknown:' || history.id
                         )
                       END
                     ORDER BY
                       CASE history.kind
                         WHEN 'person_profile_overrides' THEN 2
                         WHEN 'person_profile_snapshots' THEN 1
                         ELSE 0
                       END DESC,
                       coalesce(json_extract(history.record, '$.profile_version'), -1) DESC,
                       coalesce(json_extract(history.record, '$.occurred_at'), -1) DESC,
                       history.id DESC
                   ) AS row_number
            FROM people_history history LEFT JOIN people person ON person.id = history.person_id
            WHERE history.kind IN ('person_profile_snapshots', 'person_profile_overrides',
                                   'person_profile_alias_overrides')
                AND NOT history.bundle_disabled
            UNION ALL
            SELECT 'profile', a.id, person.name, a.person_id, NULL, NULL, NULL, a.record,
                   json_extract(a.record, '$.occurred_at'), 0, 1
            FROM automatic a JOIN people person ON a.person_id = person.id
        ), matching AS (
            SELECT * FROM entries
            WHERE :query = '' OR instr(lower(name), lower(:query)) > 0
                OR instr(lower(record), lower(:query)) > 0 OR CAST(person_id AS TEXT) = :query
        ), visible AS (
            SELECT * FROM matching
            WHERE :include_versions = 1 OR entry_type = 'person' OR person_id IS NULL
                OR (row_number = 1 AND (id < 0 OR NOT EXISTS (
                    SELECT 1 FROM automatic a WHERE a.person_id=matching.person_id)))
        )
    """
    automatic = []
    if refresh_visible is not None and profile_refresh.available(conn):
        person_ids = [
            row[0]
            for row in conn.execute("SELECT DISTINCT person_id FROM people_profile_refresh_events")
        ]
        for pid, item in profile_refresh.active_summaries(
            conn, person_ids, visible=refresh_visible
        ).items():
            if any(
                candidate.manual_summary
                for candidate in _profile_candidates(
                    conn, pid, 0, use_local_aliases=False, use_local_content=True
                )
            ):
                continue
            record = HistoricalRecord(
                instance="aureus",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key=str(item.version_id),
                summary=item.summary,
                occurred_at=datetime.fromisoformat(item.recorded_at).timestamp(),
                profile_version=item.version_id,
            )
            automatic.append((pid, -item.version_id, record.model_dump(mode="json")))
    params = {
        "query": query,
        "include_versions": int(include_versions),
        "automatic": json.dumps(automatic, ensure_ascii=False),
        "limit": limit,
        "offset": offset,
    }
    total = conn.execute(catalog + "SELECT count(*) FROM visible", params).fetchone()[0]
    rows = conn.execute(
        catalog + "SELECT * FROM visible ORDER BY happened DESC NULLS LAST, entry_type, id DESC"
        " LIMIT :limit OFFSET :offset",
        params,
    )
    items = [
        {
            "entry_type": "person",
            "person_id": row["person_id"],
            "name": row["name"],
            "first_seen": row["first_seen"],
        }
        if row["entry_type"] == "person"
        else {
            "entry_type": "profile",
            "name": row["name"],
            "can_edit_aliases": bool(row["can_edit_aliases"]),
            **asdict(_entry(row)),
        }
        for row in rows
    ]
    return items, total


def latest_profile_summaries(
    conn: sqlite3.Connection,
    person_ids: Sequence[int],
    now: float,
    *,
    groups: Mapping[int, Sequence[int]] | None = None,
    refresh_visible: RefreshVisible | None = None,
) -> dict[int, str]:
    """每人一条最新可用的已发布画像摘要；没有时不在结果里（3.131 概览口径）。

    与详情页的 ``platform_profiles`` 刻意不同：概览每个关联组只取修订时间最新的一条，
    不按平台合并正文和别名；详情页仍按平台展示全部（D192）。被选中的那条如果带有
    本机正文覆盖（``local_profile_content.anchor`` 指向它），用 ``COALESCE`` 取覆盖后的
    摘要；覆盖的 ``person_key`` 与来源记录的 ``subject_key`` 对应，不是 ``source_key``。
    ``groups`` 给出组根到组成员的映射时按组选，返回的键是组根；不给时每人自成一组。

    Args:
        conn: 调用方的只读快照连接。
        person_ids: 人物编号；``groups`` 为 None 时每个人自成一组。
        now: 调用方传入的当前时间戳。
        groups: 关联组；键是返回时使用的组编号。
        refresh_visible: 自动画像生成来源当前仍可用时返回真。

    Returns:
        组编号到摘要的映射；没有可用摘要的组不在结果里。
    """
    if groups is None:
        groups = {int(person_id): (int(person_id),) for person_id in person_ids}
    members = sorted(
        {(int(member), int(root)) for root, group in groups.items() for member in group}
    )
    if not members:
        return {}
    pairs = ", ".join("(?, ?)" for _ in members)
    summary = "json_extract(history.record, '$.summary')"
    version = "json_extract(history.record, '$.profile_version')"
    occurred = "json_extract(history.record, '$.occurred_at')"
    rows = conn.execute(
        f"""
        WITH members(person_id, root_id) AS (VALUES {pairs}),
             sources AS (
                 SELECT history.*, row_number() OVER (
                     PARTITION BY history.instance, json_extract(history.record, '$.subject_key'),
                                  history.kind
                     ORDER BY {version} DESC, {occurred} DESC, history.id DESC) AS source_rank
                 FROM people_history history JOIN members ON members.person_id = history.person_id
                 WHERE history.kind IN ('person_profile_snapshots', 'person_profile_overrides')
                   AND {_EDITABLE_PROFILE}
             ), candidates AS (
                 SELECT members.root_id AS root_id,
                        COALESCE(local.summary, {summary}) AS summary,
                        (local.summary IS NOT NULL OR
                         history.kind='person_profile_overrides') AS manual,
                        ROW_NUMBER() OVER (
                            PARTITION BY members.root_id
                            ORDER BY (local.summary IS NOT NULL OR
                                     history.kind='person_profile_overrides') DESC,
                                CASE WHEN json_type(history.record, '$.profile_version')
                                          IN ('integer', 'real')
                                     THEN {version} END DESC,
                                CASE WHEN json_type(history.record, '$.occurred_at')
                                          IN ('integer', 'real')
                                     THEN {occurred} END DESC,
                                history.id DESC
                        ) AS revision
                 FROM sources history
                 JOIN members ON members.person_id = history.person_id
                 LEFT JOIN local_profile_content local
                        ON local.instance = history.instance
                       AND local.person_key = json_extract(history.record, '$.subject_key')
                       AND local.anchor = history.id
                 WHERE history.kind IN ('person_profile_snapshots',
                                        'person_profile_overrides')
                     AND history.source_rank = 1
                     AND COALESCE(local.summary, {summary}) IS NOT NULL
                     AND COALESCE(local.summary, {summary}) <> ''
             )
        SELECT root_id, summary, manual FROM candidates WHERE revision = 1
        """,
        tuple(value for pair in members for value in pair),
    ).fetchall()
    result = {row["root_id"]: row["summary"] for row in rows}
    manual = {row["root_id"] for row in rows if row["manual"]}
    automatic = profile_refresh.active_summaries(
        conn, person_ids, groups=groups, visible=refresh_visible
    )
    result.update({root: item.summary for root, item in automatic.items() if root not in manual})
    return result


def _latest_profiles(
    conn: sqlite3.Connection, person_id: int
) -> dict[tuple[str, str | None], dict[HistoricalKind, HistoricalEntry]]:
    rows = conn.execute(
        """
        WITH revisions AS (
            SELECT id, row_number() OVER (
                PARTITION BY instance, json_extract(record, '$.subject_key'), kind
                ORDER BY json_extract(record, '$.profile_version') DESC, id DESC
            ) AS revision
            FROM people_history
            WHERE person_id = ? AND pending_reason IS NULL AND NOT bundle_disabled
                AND kind IN ('person_profile_snapshots', 'person_profile_overrides',
                             'person_profile_alias_overrides')
        )
        SELECT people_history.* FROM revisions JOIN people_history USING (id)
        WHERE revision = 1 ORDER BY id DESC
        """,
        (person_id,),
    )
    return _profile_source_groups(map(_entry, rows))


def _profile_source_groups(
    entries: Iterable[HistoricalEntry],
) -> dict[tuple[str, str | None], dict[HistoricalKind, HistoricalEntry]]:
    profiles: dict[tuple[str, str | None], dict[HistoricalKind, HistoricalEntry]] = {}
    for entry in entries:
        record = entry.record
        profiles.setdefault((record.instance, record.subject_key), {}).setdefault(
            record.kind, entry
        )
    return profiles


def _profile_revision(entry: HistoricalEntry) -> tuple[int | float, int | float, int]:
    record = entry.record
    occurred = record.occurred_at
    return (
        record.profile_version if record.profile_version is not None else float("-inf"),
        occurred
        if isinstance(occurred, (int, float)) and not isinstance(occurred, bool)
        else float("-inf"),
        entry.id,
    )


def _latest_effective_sources(
    conn: sqlite3.Connection, person_id: int, now: float
) -> dict[tuple[str, str | None], dict[HistoricalKind, HistoricalEntry]]:
    rows = conn.execute(
        f"""SELECT history.* FROM people_history history
            WHERE history.person_id = ? AND {_EDITABLE_PROFILE}
            AND history.kind IN ('person_profile_snapshots', 'person_profile_overrides',
                                 'person_profile_alias_overrides')""",
        (person_id,),
    )
    return _profile_source_groups(sorted(map(_entry, rows), key=_profile_revision, reverse=True))


@dataclass(frozen=True)
class ProfileTarget:
    """当前可信来源组及其生效值。"""

    key: tuple[str, str]
    version: str
    edit: ProfileEdit
    summary: str | None
    aliases: list[str]
    evidence: list[JsonValue]
    anchor: int | None


def _base_profile(
    group: dict[HistoricalKind, HistoricalEntry],
    now: float,
) -> tuple[HistoricalEntry | None, HistoricalEntry | None, list[str]]:
    snapshot = group.get(HistoricalKind.PROFILE_SNAPSHOT)
    manual = group.get(HistoricalKind.PROFILE_OVERRIDE)
    primary = manual if manual is not None and manual.record.summary else snapshot
    explicit_alias = group.get(HistoricalKind.ALIAS_OVERRIDE)
    aliases = explicit_alias.record.aliases if explicit_alias is not None else None
    original_aliases = snapshot.record.aliases or [] if snapshot is not None else []
    return primary, snapshot, aliases if aliases is not None else original_aliases


@dataclass(frozen=True)
class PersonPlatformProfile:
    """某平台的生效画像；原件编号仍用于定位原始资料。"""

    platform: str | None
    summary: str | None
    aliases: tuple[str, ...]
    entry_id: int
    owner_person_id: int
    profile_version: int | None
    occurred_at: int | float | None
    impression: str = ""
    memory_points: str = ""


@dataclass(frozen=True)
class PersonRecallGroup:
    """供上下文格式化使用的只读关联组资料。"""

    person_ids: tuple[int, ...]
    common: dict[str, str]
    platforms: tuple[PersonPlatformProfile, ...]
    others: tuple[HistoricalEntry, ...]


@dataclass(frozen=True)
class _ProfileCandidate:
    view: PersonPlatformProfile
    revision: HistoricalEntry
    manual_summary: bool
    manual_aliases: bool


def profile_platform(entry: HistoricalEntry, owner_platform: str | None) -> str | None:
    """依次用记录账号、迁移原值和所属人物唯一账号平台（D192）。"""
    account = entry.record.account
    if account is not None and account[0].strip():
        return account[0].strip()
    platform = (entry.record.original or {}).get("platform")
    return platform.strip() if isinstance(platform, str) and platform.strip() else owner_platform


def _unique_platform(conn: sqlite3.Connection, person_id: int) -> str | None:
    platforms = conn.execute(
        "SELECT DISTINCT platform FROM accounts WHERE person_id = ? LIMIT 2", (person_id,)
    ).fetchall()
    return str(platforms[0][0]) if len(platforms) == 1 else None


def _profile_candidates(
    conn: sqlite3.Connection,
    person_id: int,
    now: float,
    *,
    use_local_aliases: bool,
    use_local_content: bool,
) -> Iterable[_ProfileCandidate]:
    owner_platform = _unique_platform(conn, person_id)
    local_aliases = profile_aliases.for_person(conn, person_id) if use_local_aliases else {}
    original_groups = _latest_profiles(conn, person_id) if use_local_content else {}
    for source, group in _latest_effective_sources(conn, person_id, now).items():
        primary, snapshot, aliases = _base_profile(group, now)
        alias_entry = group.get(HistoricalKind.ALIAS_OVERRIDE)
        manual_aliases = alias_entry is not None and alias_entry.record.aliases is not None
        anchor = primary or alias_entry
        if anchor is None:
            continue
        summary = primary.record.summary if primary is not None else None
        manual_summary = (
            primary is not None and primary.record.kind is HistoricalKind.PROFILE_OVERRIDE
        )
        instance, subject = source
        if subject is not None:
            local = local_aliases.get((instance, subject))
            if local is not None:
                aliases, manual_aliases = local, True
            if primary is not None and use_local_content:
                original, _, _ = _base_profile(original_groups[source], now)
                if original is not None and original.id == primary.id:
                    local_summary, _, local_anchor = profile_maintenance.content(
                        conn, (instance, subject)
                    )
                    if local_anchor == primary.id and local_summary is not None:
                        summary, manual_summary = local_summary, True
        revision = snapshot or anchor
        occurred = revision.record.occurred_at
        yield _ProfileCandidate(
            PersonPlatformProfile(
                profile_platform(revision, owner_platform),
                summary,
                tuple(aliases),
                anchor.id,
                person_id,
                revision.record.profile_version,
                occurred
                if isinstance(occurred, (int, float)) and not isinstance(occurred, bool)
                else None,
            ),
            revision,
            manual_summary,
            manual_aliases,
        )


def platform_profiles(
    conn: sqlite3.Connection,
    person_ids: Sequence[int],
    now: float,
    *,
    use_local_aliases: bool,
    use_local_content: bool,
    refresh_visible: RefreshVisible | None = None,
) -> tuple[PersonPlatformProfile, ...]:
    """只读已授权来源的分平台画像，不返回证据或改写原件。"""
    groups: dict[str, list[_ProfileCandidate]] = {}
    result: list[_ProfileCandidate] = []
    for person_id in person_ids:
        for candidate in _profile_candidates(
            conn,
            person_id,
            now,
            use_local_aliases=use_local_aliases,
            use_local_content=use_local_content,
        ):
            platform = candidate.view.platform
            if platform is None:
                result.append(candidate)
            else:
                groups.setdefault(platform, []).append(candidate)
    for candidates in groups.values():
        body = max(
            candidates,
            key=lambda item: (
                item.view.summary is not None,
                item.manual_summary,
                _profile_revision(item.revision),
            ),
        )
        names = max(
            candidates, key=lambda item: (item.manual_aliases, _profile_revision(item.revision))
        )
        result.append(replace(body, view=replace(body.view, aliases=names.view.aliases)))
    result.sort(key=lambda item: _profile_revision(item.revision), reverse=True)
    active = profile_refresh.active_summaries(conn, person_ids, visible=refresh_visible)
    views = []
    for item in result:
        view = item.view
        refresh = active.pop(view.owner_person_id, None)
        if refresh is not None and not item.manual_summary:
            view = replace(view, summary=refresh.summary)
        if view.summary or view.aliases:
            views.append(view)
    for pid, refresh in active.items():
        platform = _unique_platform(conn, pid)
        if platform and any(
            item.view.platform == platform and item.manual_summary for item in result
        ):
            continue
        views.append(
            PersonPlatformProfile(
                platform,
                refresh.summary,
                (),
                -refresh.version_id,
                pid,
                refresh.version_id,
                datetime.fromisoformat(refresh.recorded_at).timestamp(),
            )
        )
    return tuple(views)


def _profile_text(value: JsonValue) -> str:
    if value is None:
        return ""
    return (
        value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    )


def _join_profile_values(values: Iterable[str]) -> str:
    return "／".join(dict.fromkeys(value.strip() for value in values if value.strip()))


def _linked_profile_info(
    conn: sqlite3.Connection, person_id: int, person_ids: tuple[int, ...]
) -> list[tuple[str | None, HistoricalEntry]]:
    placeholders = ",".join("?" for _ in person_ids)
    rows = conn.execute(
        f"""SELECT history.* FROM people_history history
            WHERE history.person_id IN ({placeholders}) AND {_EDITABLE_PROFILE}
                AND history.kind IN ('person_info', 'person_state')""",
        person_ids,
    )
    owner_platforms = {owner: _unique_platform(conn, owner) for owner in person_ids}
    latest: dict[tuple[int, str, HistoricalKind], HistoricalEntry] = {}
    unknown: list[tuple[str | None, HistoricalEntry]] = []
    for entry in map(_entry, rows):
        owner = entry.person_id
        if owner is None:
            continue
        platform = profile_platform(entry, owner_platforms[owner])
        if platform is None:
            unknown.append((None, entry))
            continue
        key = (owner, platform, entry.record.kind)
        previous = latest.get(key)
        if previous is None or _profile_revision(entry) > _profile_revision(previous):
            latest[key] = entry
    return sorted(
        [*unknown, *((platform, entry) for (_, platform, _), entry in latest.items())],
        key=lambda item: (item[1].person_id == person_id, _profile_revision(item[1])),
        reverse=True,
    )


def _recall_profiles(
    profiles: tuple[PersonPlatformProfile, ...],
    info: Sequence[tuple[str | None, HistoricalEntry]],
) -> tuple[PersonPlatformProfile, ...]:
    known = {profile.platform: profile for profile in profiles if profile.platform is not None}
    unknown = [profile for profile in profiles if profile.platform is None]
    details: dict[str, list[PersonPlatformProfile]] = {}
    for platform, entry in info:
        impression, points = (
            entry.record.impression or "",
            _profile_text(entry.record.memory_points),
        )
        if not (impression or points) or entry.person_id is None:
            continue
        material = PersonPlatformProfile(
            platform,
            None,
            (),
            entry.id,
            entry.person_id,
            entry.record.profile_version,
            None,
            impression,
            points,
        )
        if platform is None:
            unknown.append(material)
        else:
            details.setdefault(platform, []).append(material)
    for platform, entries in details.items():
        original = known.get(platform, entries[0])
        known[platform] = replace(
            original,
            impression=_join_profile_values(item.impression for item in entries),
            memory_points=_join_profile_values(item.memory_points for item in entries),
        )
    return (*known.values(), *unknown)


def recall_group(
    conn: sqlite3.Connection,
    person_id: int,
    person_ids: tuple[int, ...],
    limit: int,
    now: float,
    *,
    current_platform: str | None,
    use_local_aliases: bool,
    use_local_content: bool,
    refresh_visible: RefreshVisible | None = None,
) -> PersonRecallGroup:
    """收集已关联人物的生效画像和已解析人际记录。"""
    if limit == 0:
        return PersonRecallGroup(person_ids, {}, (), ())
    profiles = platform_profiles(
        conn,
        person_ids,
        now,
        use_local_aliases=use_local_aliases,
        use_local_content=use_local_content,
        refresh_visible=refresh_visible,
    )
    info = _linked_profile_info(conn, person_id, person_ids)
    common = {
        field: _join_profile_values(
            _profile_text(getattr(entry.record, field)) for _, entry in info
        )
        for field in ("name", "nickname", "known_since", "relationship_state")
    }
    ordered = sorted(profiles, key=lambda item: item.owner_person_id != person_id)
    common["aliases"] = _join_profile_values(
        alias for profile in ordered for alias in profile.aliases
    )
    material = sorted(
        _recall_profiles(profiles, info),
        key=lambda profile: current_platform is None or profile.platform != current_platform,
    )
    remaining = max(0, limit - len(material)) if limit > 0 else -1
    placeholders = ",".join("?" for _ in person_ids)
    others = conn.execute(
        f"""WITH candidates AS (
                SELECT id, row_number() OVER (
                    PARTITION BY kind, source_key
                    ORDER BY (person_id = ? OR other_person_id = ?) DESC, id DESC
                ) AS duplicate
                FROM people_history
                WHERE (person_id IN ({placeholders}) OR other_person_id IN ({placeholders}))
                    AND pending_reason IS NULL AND NOT bundle_disabled
                    AND kind IN ('relation_edge', 'events', 'thread_item')
            )
            SELECT people_history.* FROM candidates JOIN people_history USING (id)
            WHERE duplicate = 1 ORDER BY id DESC LIMIT ?""",
        (person_id, person_id, *person_ids, *person_ids, remaining),
    )
    return PersonRecallGroup(person_ids, common, tuple(material), tuple(map(_entry, others)))


def _evidence_choices(evidence: JsonValue) -> list[JsonValue]:
    return evidence if isinstance(evidence, list) else ([] if evidence is None else [evidence])


def _profile_target(
    conn: sqlite3.Connection,
    source: ProfileSource,
    now: datetime,
) -> ProfileTarget | None:
    row = conn.execute(
        f"""SELECT history.person_id, json_extract(record, '$.subject_key') AS person_key
            FROM people_history history WHERE instance=? AND kind=? AND source_key=?
            AND {_EDITABLE_PROFILE} AND kind IN ('person_profile_snapshots',
                'person_profile_overrides', 'person_profile_alias_overrides')""",
        (source.instance, source.kind, source.source_key),
    ).fetchone()
    if row is None:
        return None
    person_id = row["person_id"]
    key = source.instance, row["person_key"]
    group = _latest_profiles(conn, person_id)[key]
    primary, _, original_aliases = _base_profile(group, now.timestamp())
    original = primary.record if primary is not None else None
    evidence = original.evidence if original is not None else None
    choices = _evidence_choices(evidence)
    summary, positions, anchor = profile_maintenance.content(conn, key)
    current_anchor = primary.id if primary is not None else None
    aliases = profile_aliases.for_person(conn, person_id).get(key)
    edit = ProfileEdit(summary=summary, aliases=aliases, evidence=positions, anchor=anchor)
    # 版本只取来源组与生效覆盖，不含计划行；撤销较新的计划后能还原较早计划的版本（3.15 自检）。
    version = sha256(
        json.dumps(
            [person_id, [item.id for item in group.values()], current_anchor, edit.model_dump()],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return ProfileTarget(
        key,
        version,
        edit,
        original.summary if original else None,
        original_aliases,
        choices,
        current_anchor,
    )


def _profile_view(target: ProfileTarget, edit: ProfileEdit) -> dict[str, object]:
    anchored = edit.anchor == target.anchor
    return {
        "summary": edit.summary if anchored and edit.summary is not None else target.summary,
        "aliases": edit.aliases if edit.aliases is not None else target.aliases,
        "evidence": (
            list(range(len(target.evidence)))
            if edit.evidence is None
            else edit.evidence
            if anchored
            else []
        ),
    }


def visible_profile_sections(
    conn: sqlite3.Connection,
    person_id: int,
    now: datetime,
    refresh_visible: RefreshVisible | None = None,
) -> list[str]:
    """只返回已绑定来源组当前生效的摘要，复用画像维护的归属、版本和启停检查。"""
    return visible_profile_sections_many(conn, (person_id,), now, refresh_visible)[person_id]


def visible_profile_sections_many(
    conn: sqlite3.Connection,
    person_ids: Sequence[int],
    now: datetime,
    refresh_visible: RefreshVisible | None = None,
) -> dict[int, list[str]]:
    """在同一只读事务内读取整批人物的当前生效摘要（D359）。"""
    if not person_ids:
        return {}
    conn.execute("BEGIN")
    return {
        person_id: _visible_profile_sections(conn, person_id, now, refresh_visible)
        for person_id in person_ids
    }


def _visible_profile_sections(
    conn: sqlite3.Connection,
    person_id: int,
    now: datetime,
    refresh_visible: RefreshVisible | None,
) -> list[str]:
    result: list[str] = []
    manual: list[str] = []
    for group in _latest_profiles(conn, person_id).values():
        record = next(iter(group.values())).record
        source = ProfileSource(record.instance, record.kind, record.source_key)
        target = _profile_target(conn, source, now)
        if target:
            summary = _profile_view(target, target.edit)["summary"]
            if isinstance(summary, str) and summary:
                result.append(summary)
                primary, _, _ = _base_profile(group, now.timestamp())
                if primary and (
                    primary.record.kind is HistoricalKind.PROFILE_OVERRIDE
                    or (target.edit.anchor == primary.id and target.edit.summary is not None)
                ):
                    manual.append(summary)
    refresh = profile_refresh.active_profile(conn, person_id, visible=refresh_visible)
    return (manual or [refresh.summary]) if refresh else result


def profile_details(
    conn: sqlite3.Connection,
    source: ProfileSource,
    now: datetime,
    active: Callable[[], bool],
) -> dict[str, object] | None:
    """回读实际生效画像与仍可撤销的已执行操作。"""
    with conn:
        conn.execute("BEGIN")
        target = _profile_target(conn, source, now)
        if target is None or not active():
            return None
        latest = profile_maintenance.latest_applied(conn, target.key)
        rows = conn.execute(
            """SELECT id, applied_at, undone_at, applied_version FROM people_profile_plans
               WHERE instance=? AND person_key=? AND applied_at IS NOT NULL
               ORDER BY applied_at DESC, rowid DESC LIMIT 20""",
            target.key,
        )
        return {
            "choices": target.evidence,
            "effective": _profile_view(target, target.edit),
            # 挂接失效时不回传旧正文与证据，避免前端原样回传后挂到新画像版本（3.15 自检）。
            "edit": (
                target.edit
                if target.edit.anchor == target.anchor
                else target.edit.model_copy(update={"summary": None, "evidence": None})
            ).model_dump(exclude={"anchor"}),
            "history": [
                dict(
                    id=row["id"],
                    applied_at=row["applied_at"],
                    undone_at=row["undone_at"],
                    can_undo=row["id"] == latest and row["applied_version"] == target.version,
                )
                for row in rows
            ],
        }


def preview_profile(
    conn: sqlite3.Connection,
    source: ProfileSource,
    edit: ProfileEdit,
    now: datetime,
    active: Callable[[], bool],
) -> dict[str, object] | None:
    """只为当前有效来源生成计划，位置不得跨同名人物或版本。"""
    with conn:
        target = _profile_target(conn, source, now)
        if target is None or not active():
            return None
        if edit.evidence is not None and (
            len(set(edit.evidence)) != len(edit.evidence)
            or any(not 0 <= point < len(target.evidence) for point in edit.evidence)
        ):
            raise ValueError("只能选择本组当前已有的证据位置。")
        summary = edit.summary.strip() if edit.summary is not None else None
        if summary == "":
            raise ValueError("画像正文不能只包含空白。")
        if (summary is not None or edit.evidence is not None) and target.anchor is None:
            raise ProfileChangedError("原画像已失效，不能检修正文或证据。")
        aliases = (
            profile_aliases.normalize_aliases(edit.aliases) if edit.aliases is not None else None
        )
        proposed = ProfileEdit(
            summary=summary,
            aliases=aliases,
            evidence=edit.evidence,
            anchor=target.anchor if summary is not None or edit.evidence is not None else None,
        )
        if proposed == target.edit:
            raise ProfileChangedError("没有需要保存的画像变化。")
        plan_id = uuid4().hex
        conn.execute(
            "DELETE FROM people_profile_plans WHERE applied_at IS NULL AND created_at < ?",
            (profile_maintenance.expired_before(now).isoformat(),),
        )
        conn.execute(
            """INSERT INTO people_profile_plans
               (id, instance, kind, source_key, person_key, created_at, expected, previous,
                proposed)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                plan_id,
                source.instance,
                source.kind,
                source.source_key,
                target.key[1],
                now.isoformat(),
                target.version,
                target.edit.model_dump_json(),
                proposed.model_dump_json(),
            ),
        )
        return {
            "plan_id": plan_id,
            "version": target.version,
            "choices": target.evidence,
            "before": _profile_view(target, target.edit),
            "after": _profile_view(target, proposed),
        }


def change_profile(
    conn: sqlite3.Connection,
    identifier: str,
    now: datetime,
    active: Callable[[], bool],
    *,
    undo: bool,
) -> bool:
    """应用或撤销在同一写事务中复核账号关联、来源和版本。"""
    with conn:
        row = conn.execute(
            "SELECT * FROM people_profile_plans WHERE id=?", (identifier,)
        ).fetchone()
        if row is None or not active():
            return False
        source = ProfileSource(row["instance"], row["kind"], row["source_key"])
        target = _profile_target(conn, source, now)
        if target is None:
            return False
        latest = profile_maintenance.latest_applied(conn, target.key) if undo else None
        expected = profile_maintenance.expected_version(row, now, undo=undo, latest=latest)
        if expected != target.version:
            raise ProfileChangedError("原件或版本已变化，请重新预览。")
        edit = ProfileEdit.model_validate_json(row["previous" if undo else "proposed"])
        profile_maintenance.write_content(conn, target.key, edit)
        profile_aliases.write(conn, target.key, edit.aliases)
        stamp = "undone_at" if undo else "applied_at"
        conn.execute(
            f"UPDATE people_profile_plans SET {stamp}=? WHERE id=?", (now.isoformat(), identifier)
        )
        current = _profile_target(conn, source, now)
        if current is None or not active():
            raise ProfileChangedError("当前权限已变化，未保存更改。")
        if not undo:
            conn.execute(
                "UPDATE people_profile_plans SET applied_version=? WHERE id=?",
                (current.version, identifier),
            )
        profile_maintenance.invalidate_plans(conn, target.key)
        return True


def bundle_profile_candidates(
    connection: sqlite3.Connection, origins: dict[str, str], now: datetime
) -> list[tuple[str, dict[str, object]]]:
    """提供明确绑定人物的当前迁入快照，保留闭包校验所需的引用。"""
    rows = connection.execute(
        f"""SELECT DISTINCT history.person_id FROM people_history history
            WHERE history.instance IN (SELECT value FROM json_each(?))
                AND history.kind = 'person_profile_snapshots' AND {_EDITABLE_PROFILE}
            ORDER BY history.person_id""",
        (json.dumps(list(origins)),),
    ).fetchall()
    candidates: list[tuple[str, dict[str, object]]] = []
    for (person_id,) in rows:
        for (instance, subject), group in _latest_profiles(connection, person_id).items():
            snapshot = group.get(HistoricalKind.PROFILE_SNAPSHOT)
            if (
                instance not in origins
                or not subject
                or snapshot is None
                or HistoricalKind.PROFILE_OVERRIDE in group
            ):
                continue
            record = snapshot.record
            if not origins[instance] or record.bundle_origin != origins[instance]:
                continue
            summary, positions, anchor = profile_maintenance.content(
                connection, (instance, subject)
            )
            if anchor == snapshot.id and (summary is not None or positions is not None):
                continue
            original = record.original or {}
            if not record.summary or type(record.profile_version) is not int:
                continue
            candidates.append(
                (
                    instance,
                    {
                        "snapshot_id": record.source_key,
                        "person_id": subject,
                        "profile_text": record.summary,
                        "profile_version": record.profile_version,
                        "updated_at": record.occurred_at,
                        "expires_at": record.expires_at,
                        "evidence_ids_json": original.get("evidence_ids_json"),
                        "fact_claim_ids_json": original.get("fact_claim_ids_json"),
                    },
                )
            )
    return candidates


def profile_alias_details(
    conn: sqlite3.Connection,
    profile_id: int,
    now: float,
    *,
    write: bool = False,
    aliases: list[str] | None = None,
) -> ProfileAliases | None:
    """定位已有画像来源，按需写入本机别名，并返回当前生效集合。"""
    target = conn.execute(
        f"""SELECT instance, person_id, json_extract(record, '$.subject_key') AS person_key
            FROM people_history history WHERE id = ? AND {_EDITABLE_PROFILE}
            AND kind IN ('person_profile_snapshots', 'person_profile_overrides',
                         'person_profile_alias_overrides')""",
        (profile_id,),
    ).fetchone()
    if target is None:
        return None
    person_id = int(target["person_id"])
    source = (str(target["instance"]), str(target["person_key"]))
    if write:
        profile_aliases.write(conn, source, aliases)
        profile_maintenance.invalidate_plans(conn, source, legacy=True)
    group = _latest_profiles(conn, person_id)[source]
    manual = group.get(HistoricalKind.ALIAS_OVERRIDE)
    snapshot = group.get(HistoricalKind.PROFILE_SNAPSHOT)
    if manual is not None and manual.record.aliases is not None:
        original = manual.record.aliases
    elif snapshot is not None:
        original = snapshot.record.aliases or []
    else:
        original = []
    return ProfileAliases(original, profile_aliases.for_person(conn, person_id).get(source))


def _profiles_for_recall(
    conn: sqlite3.Connection,
    person_id: int,
    now: float,
    *,
    use_local_aliases: bool,
    use_local_content: bool,
) -> list[HistoricalEntry]:
    local = profile_aliases.for_person(conn, person_id) if use_local_aliases else {}

    selected: list[HistoricalEntry] = []
    for source, group in _latest_profiles(conn, person_id).items():
        manual = group.get(HistoricalKind.PROFILE_OVERRIDE)
        manual_alias = group.get(HistoricalKind.ALIAS_OVERRIDE)
        has_manual_text = manual is not None and bool(manual.record.summary)
        has_manual_alias = manual_alias is not None and manual_alias.record.aliases is not None
        primary, snapshot, _ = _base_profile(group, now)
        instance, subject_key = source
        summary, positions, anchor_id = (
            profile_maintenance.content(conn, (instance, subject_key))
            if use_local_content and subject_key is not None
            else (None, None, None)
        )
        anchor = primary or next(iter(group.values()))
        # 挂接失效时正文与证据位置一并作废，不留空覆盖占召回名额（3.15 自检）。
        if primary is None or primary.id != anchor_id:
            summary = positions = None
        if primary is not None and (summary is not None or positions is not None):
            choices = _evidence_choices(primary.record.evidence)
            selected.append(
                replace(
                    primary,
                    record=HistoricalRecord(
                        instance=instance,
                        kind=HistoricalKind.LOCAL_PROFILE_OVERRIDE,
                        source_key=subject_key or "",
                        subject_key=subject_key,
                        summary=summary if summary is not None else primary.record.summary,
                        evidence=(
                            [choices[point] for point in positions]
                            if positions is not None
                            else primary.record.evidence
                        ),
                    ),
                )
            )
        elif manual is not None and has_manual_text:
            selected.append(manual)
        aliases = local.get((instance, subject_key)) if subject_key is not None else None
        if aliases is not None:
            selected.append(
                replace(
                    anchor,
                    record=HistoricalRecord(
                        instance=instance,
                        kind=HistoricalKind.LOCAL_ALIAS_OVERRIDE,
                        source_key=subject_key or "",
                        subject_key=subject_key,
                        aliases=aliases,
                    ),
                )
            )
        elif manual_alias is not None and manual_alias.record.aliases:
            selected.append(manual_alias)
        if snapshot is None:
            continue
        record = snapshot.record
        summary = (
            None
            if has_manual_text or summary is not None or positions is not None
            else record.summary
        )
        aliases = None if has_manual_alias or aliases is not None else record.aliases
        if summary or aliases:
            selected.append(
                replace(
                    snapshot,
                    record=record.model_copy(
                        update={
                            "summary": summary,
                            "aliases": aliases,
                        }
                    ),
                )
            )
    return selected


def for_recall(
    conn: sqlite3.Connection,
    person_id: int,
    limit: int,
    now: float,
    *,
    use_local_aliases: bool,
    use_local_content: bool,
) -> list[HistoricalEntry]:
    """选有效画像和普通人际资料，避免旧画像占用召回预算。"""
    profiles = _profiles_for_recall(
        conn,
        person_id,
        now,
        use_local_aliases=use_local_aliases,
        use_local_content=use_local_content,
    )
    if 0 <= limit <= len(profiles):
        return profiles[:limit]
    rows = conn.execute(
        """
        SELECT * FROM people_history WHERE (person_id = ? OR other_person_id = ?)
            AND pending_reason IS NULL
            AND kind NOT IN ('person_profile_snapshots', 'person_profile_overrides',
                             'person_profile_alias_overrides')
        ORDER BY kind NOT IN ('person_info', 'person_state'), id DESC LIMIT ?
        """,
        (person_id, person_id, limit - len(profiles)),
    )
    return profiles + [_entry(row) for row in rows]


def _person_id(conn: sqlite3.Connection, instance: str, key: str | None) -> int | None:
    row = conn.execute(
        "SELECT person_id FROM historical_person_keys WHERE instance = ? AND person_key = ?",
        (instance, key),
    ).fetchone()
    return row["person_id"] if row is not None else None


def _bind_account(
    conn: sqlite3.Connection,
    record: HistoricalRecord,
    meet: Callable[[str, str, str | None], int],
) -> int | None:
    if not record.kind.is_profile or record.account is None or not all(record.account):
        return None
    person_id = meet(*record.account, (record.name or "").strip() or None)
    if record.subject_key:
        existing = _person_id(conn, record.instance, record.subject_key)
        if existing is not None and existing != person_id:
            raise PeopleError("迁移人物键对应多个不同的人物档案")
        conn.execute(
            "INSERT INTO historical_person_keys VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
            (record.instance, record.subject_key, person_id),
        )
    return person_id


def _resolve(
    conn: sqlite3.Connection, record: HistoricalRecord, account_owner: int | None
) -> tuple[int | None, int | None, str | None]:
    subject = account_owner or _person_id(conn, record.instance, record.subject_key)
    if record.kind.is_profile:
        return subject, None, "missing_account" if subject is None else None
    other = _person_id(conn, record.instance, record.other_key)
    if record.kind is HistoricalKind.RELATION and (subject is None or other is None):
        return None, None, "unresolved_relation_endpoint"
    if (record.subject_key and subject is None) or (record.other_key and other is None):
        return subject, other, "unresolved_person_reference"
    if subject is None and other is None:
        return None, None, "missing_person_reference"
    return subject, other, None


def _publish_record(
    conn: sqlite3.Connection, record: HistoricalRecord, account_owner: int | None
) -> HistoricalPublication:
    existing = get_record(conn, record.instance, record.kind, record.source_key)
    if existing is not None and existing.record != record:
        raise PeopleError("同一人物资料来源键的内容已变更")
    if existing is not None and existing.pending_reason is None:
        return HistoricalPublication(record.kind, "existing", None)

    subject, other, reason = _resolve(conn, record, account_owner)
    if existing is None:
        conn.execute(
            """
            INSERT INTO people_history
                (instance, kind, source_key, record, person_id, other_person_id, pending_reason)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record.instance,
                record.kind,
                record.source_key,
                record.model_dump_json(),
                subject,
                other,
                reason,
            ),
        )
    elif (subject, other, reason) != (
        existing.person_id,
        existing.other_person_id,
        existing.pending_reason,
    ):
        conn.execute(
            "UPDATE people_history SET person_id = ?, other_person_id = ?, pending_reason = ? "
            "WHERE id = ?",
            (subject, other, reason, existing.id),
        )
    return HistoricalPublication(record.kind, "pending" if reason else "written", reason)


def publish(
    conn: sqlite3.Connection,
    records: Sequence[HistoricalRecord],
    meet: Callable[[str, str, str | None], int],
) -> list[HistoricalPublication]:
    """原子发布一个批次。先绑定明确账号，再解析引用，结果顺序与输入一致。"""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        return publish_in_transaction(conn, records, meet)


def publish_in_transaction(
    conn: sqlite3.Connection,
    records: Sequence[HistoricalRecord],
    meet: Callable[[str, str, str | None], int],
) -> list[HistoricalPublication]:
    """在调用方持有的门闩事务中发布人物历史，不开启嵌套事务。"""
    owners = [_bind_account(conn, record, meet) for record in records]
    return [
        _publish_record(conn, record, owner) for record, owner in zip(records, owners, strict=True)
    ]
