"""D375 联想取材沿用来源证据与当前会话范围。"""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass, replace
from itertools import combinations
from random import Random
from typing import TYPE_CHECKING

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.heartbeat.navigation_enter import WEB_KEY
from aureus.heartbeat.profile_refresh import ProfileRefresh
from aureus.heartbeat.session_notes import normalize_session_scope
from aureus.memory import LanguageKind
from aureus.memory.history import HistoricalMemory, MemorySource
from aureus.memory.language_import import JARGON_TABLE
from aureus.memory.language_matching import JargonStatus, LanguageEntry, normalize

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

POOL_LIMIT = 32
MATERIAL_CHARS = 360


@dataclass(frozen=True)
class Material:
    """保留来源、目标会话与稳定人物编号的一份素材。"""

    key: str
    text: str
    scope: ConversationKey | None
    evidence: frozenset[str] = frozenset()
    person_id: int | None = None
    memory: bool = False
    internal_only: bool = False


def _scope(value: str) -> ConversationKey | None:
    if value == WEB_PRIVATE_SCOPE[0]:
        return WEB_KEY
    try:
        parts = json.loads(normalize_session_scope(value))
    except ValueError:
        return None
    if (
        not isinstance(parts, list)
        or len(parts) != 5
        or not all(isinstance(part, str) for part in parts)
    ):
        return None
    return ConversationKey(parts[0], parts[1], parts[2], parts[3], parts[4] or None)


def memory_material(record: HistoricalMemory) -> Material | None:
    """从同一会话原件恢复事实可使用的范围。"""
    sources = [
        item.source for item in record.evidence if item.source and item.kind == "platform_message"
    ]
    if not record.text.strip():
        return None
    imported = record.source.table in ("paragraphs", "episodes", "fact_claims")
    if not imported and not sources:
        return None
    key = None
    if sources:
        if any(len(source.key) < 3 or not isinstance(source.key[0], str) for source in sources):
            return None
        routes = {_scope(str(source.key[0])) for source in sources}
        if len(routes) != 1 or (key := routes.pop()) is None:
            return None
    person = (record.person_key or "").removeprefix("aureus:")
    return Material(
        record.source.encode(),
        record.text,
        key,
        frozenset(str(source.key[2]) for source in sources)
        | frozenset(
            item.source.encode()
            for item in record.evidence
            if item.source and item.kind != "platform_message"
        ),
        int(person) if person.isdecimal() else None,
        True,
        internal_only=key is None,
    )


def jargon_material(entry: LanguageEntry) -> list[Material]:
    """只接受明确来源、授权范围或维护者录入的公共词义。"""
    if not entry.can_reference_jargon() or entry.jargon_status == JargonStatus.NON_JARGON:
        return []
    origin = entry.restricted_scope or entry.learning_source
    origins = (origin,) if origin else entry.scope_keys
    scopes: list[ConversationKey | None] = [
        key for origin in origins if (key := _scope(origin)) is not None
    ]
    imported = entry.entry_key.startswith((f'["{JARGON_TABLE}",', "package:"))
    manual = entry.entry_key.startswith('["manual",') and not entry.evidence_ids
    if not origins and (imported or manual):
        scopes.append(None)
    evidence = frozenset(str(identifier) for identifier in entry.evidence_ids)
    return [
        Material(
            entry.entry_key,
            f"{entry.text}：{entry.detail}",
            route,
            evidence,
            internal_only=imported and route is None,
        )
        for route in scopes
    ]


def materials(host: Heartbeat, random: Random) -> list[Material]:
    """在工作线程内读取已开启的素材来源。"""
    pool: list[Material] = []
    if host._conversation._can_recall() and (index := host._memory.index) is not None:
        for record in index.association_material(random, POOL_LIMIT):
            item = memory_material(record)
            if item is None:
                continue
            if host._people and record.person_key and record.person_key.startswith("maibot:"):
                person_id = host._people.imported_memory_person_id(
                    record.source.instance, record.person_key
                )
                item = replace(item, person_id=person_id)
            pool.append(item)
    if host._language and host._language_config.recall_enabled:
        jargon = [
            item
            for entry in host._language.entries(LanguageKind.JARGON)
            for item in jargon_material(entry)
        ]
        pool.extend(random.sample(jargon, min(POOL_LIMIT, len(jargon))))
    return [item for item in pool if item.scope is None or host._navigation.allows(item.scope)]


def pair_key(first: Material, second: Material) -> tuple[str, str]:
    """忽略素材顺序识别近期配对。"""
    return (first.key, second.key) if first.key < second.key else (second.key, first.key)


def choose_pair(
    pool: list[Material], recent: Collection[tuple[str, str]], random: Random
) -> tuple[Material, Material] | None:
    """同一原件、同一来源消息与不同受限会话不会配对。"""
    pairs = [
        (first, second)
        for first, second in combinations(pool, 2)
        if first.key != second.key
        and normalize(first.text) != normalize(second.text)
        and first.evidence.isdisjoint(second.evidence)
        and (first.scope is None or second.scope is None or first.scope == second.scope)
        and pair_key(first, second) not in recent
    ]
    if not pairs:
        return None
    terms = {}
    for item in pool:
        text = normalize(item.text[:MATERIAL_CHARS])
        terms[item.key] = {
            text[index : index + 2]
            for index in range(len(text) - 1)
            if text[index : index + 2].isalnum()
        }
    dissimilar = [pair for pair in pairs if terms[pair[0].key].isdisjoint(terms[pair[1].key])]
    return random.choice(dissimilar or pairs)


def pair_current(host: Heartbeat, pair: tuple[Material, Material]) -> bool:
    """采用生成结果前复核两条素材的当前正文、范围与启用状态。"""
    jargon: set[Material] | None = None
    for item in pair:
        if item.memory:
            index = host._memory.index
            if not index or not host._conversation._can_recall():
                return False
            source = MemorySource.decode(item.key)
            if source.table == "summary_facts":
                current = index.summary_resource(
                    source,
                    lambda source_scope, scope=item.scope: _scope(source_scope[0]) == scope,
                )
            else:
                current = index.association_history_record(source)
                refreshed = memory_material(current) if current else None
                if (
                    refreshed is None
                    or refreshed.scope != item.scope
                    or refreshed.evidence != item.evidence
                ):
                    return False
            if not current or not current.is_recallable or current.text != item.text:
                return False
        else:
            if not host._language or not host._language_config.recall_enabled:
                return False
            if jargon is None:
                jargon = {
                    candidate
                    for entry in host._language.entries(LanguageKind.JARGON)
                    for candidate in jargon_material(entry)
                }
            if item not in jargon:
                return False
    return True


def profile_context(
    host: Heartbeat, pair: tuple[Material, Material], scope: ConversationKey | None
) -> str:
    """按已识别的人物编号查询可见画像，同一人只查一次。"""
    people, index = host._people, host._memory.index
    if not people or not index or not host._conversation.recall._can_recall_profiles():
        return ""
    refresh = ProfileRefresh(index, host._clock)
    parts = []
    for person_id in dict.fromkeys(item.person_id for item in pair if item.person_id is not None):
        profile = people.profile_recall.visible_profile_sections(
            person_id,
            refresh_visible=lambda conn, row: refresh.visible(
                conn,
                row,
                lambda source: _scope(source[0]) == scope,
            ),
        )
        parts.append(
            f"人物 {person_id} 的画像：" + ("；".join(profile)[:MATERIAL_CHARS] or "暂无画像")
        )
    return "\n".join(parts)
