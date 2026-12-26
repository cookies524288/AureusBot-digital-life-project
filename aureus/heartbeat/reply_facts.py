"""Restrict issued automatic facts to the selected original and topic (D517)."""

from collections.abc import Sequence
from dataclasses import replace

from aureus.heartbeat.conversation_identity import _profile_speaker, _self_recall
from aureus.heartbeat.conversation_round import _Recall, _ReplyJob, _RoundRecall
from aureus.heartbeat.inbox_projection import reply_handle
from aureus.heartbeat.recall import heuristic_keywords
from aureus.heartbeat.recall_topics import authored_record, topic_keywords
from aureus.heartbeat.speaker_recall import personal_terms
from aureus.memory import MemoryHit
from aureus.people import PeopleDirectory
from aureus.timeline import TimelineRecord

_FACT_LIMIT = 2


def _original(job: _ReplyJob) -> TimelineRecord:
    record = job.messages[-1]
    if target := job.reply_targets.get(reply_handle(record)):
        return authored_record(target.record, target.perception)
    if job.media_sources and len(job.media_sources) == len(job.messages):
        return authored_record(record, job.media_sources[-1])
    return record


def _relevant(
    facts: Sequence[MemoryHit],
    original: TimelineRecord,
    job: _ReplyJob,
    people: PeopleDirectory | None,
    words: tuple[str, ...],
) -> list[MemoryHit]:
    """Recheck the selected account and maintain source bindings until adoption."""
    personal = _self_recall(original.content)
    keys = ()
    route = job.history_route
    channel = route.platform if route else original.metadata.get("channel")
    if job.person_id is not None and people is not None and channel:
        current = people.find(channel, original.actor_id)
        if current and current.id == job.person_id and _profile_speaker(original, route, current):
            keys = people.memory_person_keys(current.id)
    selected = []
    for hit in facts:
        if not any(word.casefold() in hit.text.casefold() for word in words):
            continue
        if hit.candidate_speaker and (
            hit.candidate_speaker[0] != original.actor_id
            or reply_handle(original) not in hit.candidate_speaker[1]
        ):
            continue
        if hit.first_person and hit.first_person[0] != job.person_id:
            continue
        if hit.is_shared_fact and not personal:
            selected.append(hit)
        elif hit.owner_key in keys and job.person_id is not None:
            selected.append(replace(hit, first_person=(job.person_id, keys)))
    return selected


def applicable(
    job: _ReplyJob, recall: _RoundRecall, people: PeopleDirectory | None, limit: int
) -> _Recall | None:
    """Run in a worker only after Planner dispatch. Never issue another search."""
    if not job.messages or not recall.planner_facts:
        return recall.automatic
    original = _original(job)
    terms = personal_terms(heuristic_keywords((original,))) or topic_keywords((original,))
    if not terms:
        return recall.automatic
    selected = _relevant(recall.planner_facts, original, job, people, terms)
    if not selected:
        return recall.automatic
    memories = recall.automatic[1] if recall.automatic else ()
    return terms, (*selected[:_FACT_LIMIT], *memories)[:limit]
