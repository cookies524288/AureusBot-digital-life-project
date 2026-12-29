"""核验说话人的画像和混合群聊中的个人事实归属。"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from itertools import zip_longest

from aureus.common import MemoryConfig
from aureus.heartbeat import conversation_identity
from aureus.heartbeat.chat_history import record_route
from aureus.heartbeat.conversation_identity import _person_id_of, _self_recall
from aureus.heartbeat.conversation_round import _PREFETCH_PROFILE_LIMIT
from aureus.heartbeat.heuristic_recall import PersonProfileSummary, PrefetchKey
from aureus.heartbeat.inbox_projection import reply_handle
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import TrustLevel
from aureus.heartbeat.recall import heuristic_keywords
from aureus.heartbeat.recall_topics import topic_keywords
from aureus.memory import MemoryHit, MemoryIndex
from aureus.people import PeopleDirectory, Person, PersonRecallGroup
from aureus.timeline import ActorType, TimelineRecord

logger = logging.getLogger(__name__)


def profile_summaries(
    records: Sequence[TimelineRecord],
    key: PrefetchKey,
    people: PeopleDirectory,
    config: MemoryConfig,
    lookup: Callable[[ConversationKey, str], tuple[Person, PersonRecallGroup] | None],
) -> tuple[PersonProfileSummary, ...]:
    """按账号与原始发言核对画像，同一人的多个账号只保留一份。"""
    summaries: list[PersonProfileSummary] = []
    seen: set[int] = set()
    route = key[0]
    if route.platform == "qq" and route.kind == "group" and len(records) > 1:
        accounts = set(people.user_accounts())
        records = sorted(records, key=lambda item: (route.platform, item.actor_id) not in accounts)
    for record in records:
        person_id = _person_id_of(record)
        proactive = conversation_identity._is_proactive_entry(record)
        account_id = conversation_identity._profile_account_of(record)
        if (
            (not proactive and record.actor_type not in (ActorType.PERSON, ActorType.USER))
            or not account_id
            or record.visibility is not key[1]
            or person_id is None
            or person_id in seen
            or record.metadata.get("channel") != key[0].platform
        ):
            continue
        try:
            result = lookup(key[0], account_id)
        except Exception as error:
            logger.warning("启发式画像读取失败，原因类型：%s", type(error).__name__)
            continue
        if result is None:
            continue
        matches = (
            conversation_identity._profile_proactive_target(record, route, result[0])
            if proactive
            else conversation_identity._profile_speaker(record, route, result[0])
        )
        if not matches:
            continue
        person, group = result
        name = " ".join(person.name.split()).replace("【", "［").replace("】", "］")[:48]
        summary = PersonProfileSummary(
            person_id,
            account_id,
            name or "联系人",
            group.platforms,
            group.common.get("relationship_state", ""),
            config.heuristic_profile_chars,
        )
        if not summary.text:
            continue
        summaries.append(summary)
        seen.update(group.person_ids)
        if len(summaries) >= min(_PREFETCH_PROFILE_LIMIT, config.heuristic_profile_max_results):
            break
    return tuple(summaries)


def mixed_questions(
    records: Sequence[TimelineRecord], key: PrefetchKey, *, ordinary: bool = False
) -> tuple[TimelineRecord, ...]:
    """Do not infer personal questions from a shared impression or the final speaker."""
    route, scope = key
    if route.platform != "qq" or route.kind != "group" or len(records) < 2:
        return ()
    if len({(r.actor_id, _person_id_of(r), r.metadata.get("trust")) for r in records}) < 2:
        return ()
    return tuple(
        r
        for r in records
        if _self_recall(r.content)
        and (ordinary or heuristic_keywords((r,)))
        and record_route(r) == route
        and r.visibility is scope
    )


def shared_terms(
    records: Sequence[TimelineRecord], key: PrefetchKey, *, ordinary: bool = False
) -> tuple[str, ...]:
    """Keep the last independent shared cue even when the last question is personal."""
    for record in reversed(records):
        if (
            not _self_recall(record.content)
            and record_route(record) == key[0]
            and record.visibility is key[1]
            and (words := heuristic_keywords((record,)) or (ordinary and topic_keywords((record,))))
        ):
            return words
    return ()


def personal_terms(words: tuple[str, ...]) -> tuple[str, ...]:
    """Normalize preference questions consistently across personal searches."""
    return tuple("喜欢" if "喜欢什么" in term else term for term in words)


def candidate_facts(
    questions: Sequence[TimelineRecord],
    people: PeopleDirectory,
    memory: MemoryIndex,
    exclude_ids: tuple[int, ...],
    pool_size: int,
    summary_scope: tuple[str, str] | None,
) -> list[list[MemoryHit]]:
    """One local query per verified speaker, bounded by the existing candidate pool."""
    accounts = tuple(dict.fromkeys(record.actor_id for record in questions))
    bindings = people.account_bindings("qq", accounts)
    grouped: dict[tuple[int, str], list[TimelineRecord]] = {}
    for record in questions:
        person_id = _person_id_of(record)
        binding = bindings.get(record.actor_id)
        if (
            person_id is not None
            and binding
            and binding[0] == person_id
            and (
                (
                    record.actor_type is ActorType.PERSON
                    and record.metadata.get("trust") == TrustLevel.VERIFIED_CONTACT
                )
                or (
                    binding[1]
                    and record.actor_type is ActorType.USER
                    and record.metadata.get("trust") == TrustLevel.VERIFIED_USER
                )
            )
            and not record.metadata.get("qq_social_notice")
        ):
            grouped.setdefault((person_id, record.actor_id), []).append(record)

    pools = []
    for (person_id, account), records in list(grouped.items())[:pool_size]:
        keys = people.memory_person_keys(person_id)
        terms = dict.fromkeys(
            word
            for record in records
            for word in personal_terms(heuristic_keywords((record,)) or topic_keywords((record,)))
        )
        if not terms:
            continue
        hits = memory.search(
            tuple(terms),
            exclude_ids,
            pool_size,
            person_key=keys,
            fact_only=True,
            include_user_extractions=False,
            summary_scope=summary_scope,
            apply_retention=False,
        )
        handles = tuple(reply_handle(record) for record in records)
        pools.append(
            [
                replace(hit, first_person=(person_id, keys), candidate_speaker=(account, handles))
                for hit in hits
            ]
        )
    return pools


def merge_candidates(pools: list[list[MemoryHit]], shared: list[MemoryHit]) -> list[MemoryHit]:
    """Interleave equally ranked candidates before the one D402 fusion and retention pass."""
    return [hit for row in zip_longest(*pools, shared) for hit in row if hit is not None]


def current_personal_hits(
    people: PeopleDirectory | None, hits: Sequence[MemoryHit]
) -> list[MemoryHit]:
    """Account reassignment can invalidate a speaker even if their old person keys remain."""
    accounts = tuple(
        dict.fromkeys(hit.candidate_speaker[0] for hit in hits if hit.candidate_speaker)
    )
    bindings = people.account_bindings("qq", accounts) if people else {}
    current = {
        owner
        for owner in {hit.first_person for hit in hits if hit.first_person}
        if people and set(owner[1]).issubset(people.memory_person_keys(owner[0]))
    }
    return [
        hit
        for hit in hits
        if not hit.first_person
        or (
            hit.first_person in current
            and (
                not hit.candidate_speaker
                or (
                    (bound := bindings.get(hit.candidate_speaker[0]))
                    and bound[0] == hit.first_person[0]
                )
            )
        )
    ]
