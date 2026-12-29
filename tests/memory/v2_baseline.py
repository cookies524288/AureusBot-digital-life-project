"""Offline Aureus baseline runner for the M1 revision of 3.276.

Invoke at that revision with python -m tests.memory.v2_baseline. Later candidates
share v2_cases, not the old summary protocol or the expected baseline failures.
"""

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from aureus.common import LanguageConfig, ManualClock, MemoryConfig, PeopleConfig
from aureus.heartbeat.conversation_context import ConversationContext
from aureus.heartbeat.conversation_deps import ConversationCapabilities
from aureus.heartbeat.conversation_feedback import ConversationFeedback
from aureus.heartbeat.conversation_recall import ConversationRecall
from aureus.heartbeat.conversation_round import _ReplyJob, _RoundRecall
from aureus.heartbeat.heuristic_recall import HeuristicRecallPrefetch
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_consolidation import MemoryConsolidator
from aureus.heartbeat.memory_summary_source import PlatformSummarySource, person_for_claim
from aureus.heartbeat.perception import MessageComponent, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.recall import heuristic_keywords
from aureus.memory import HistoricalMemory, MemoryHit, MemoryIndex, MemorySource
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope
from tests.memory.v2_cases import (
    CHANGE,
    FIRST,
    LAST,
    ORIGINAL_RANKS,
    ORIGINALS,
    PROBES,
    SEEDED_RANKS,
    START,
    Evidence,
    Message,
    Probe,
    score,
    windows,
)


@dataclass
class Usage:
    attempts: int = 0
    written: int = 0
    rejected: int = 0
    input_chars: int = 0
    output_chars: int = 0
    planner_facts: int = 0
    replyer_facts: int = 0

    async def extract(self, request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "summarizer"
        payload = json.loads(request.prompt.splitlines()[-1])
        facts = []
        for row in payload["messages"]:
            event = ORIGINALS.get(row["message_id"])
            if not event or not row["can_be_evidence"] or event.value not in row["content"]:
                continue
            old = next(
                (
                    item["identifier"]
                    for item in payload["previous_facts"]
                    if item["sender_id"] == row["sender_id"] and item["predicate"] == event.topic
                ),
                None,
            )
            facts.append(
                {
                    "fact_id": event.key,
                    "text": event.claim,
                    "predicate": event.topic,
                    "value": event.value,
                    "image_evidence": [],
                    "source": {
                        "message_id": event.key,
                        "sender_id": row["sender_id"],
                        "excerpt": row["content"],
                    },
                    "replaces": old if event.replaces else None,
                }
            )
        output = json.dumps(
            {
                "summary": "".join(item["text"] for item in facts),
                "entities": [],
                "relations": [],
                "facts": facts,
            },
            ensure_ascii=False,
        )
        self.attempts += 1
        self.input_chars += len(request.prompt)
        self.output_chars += len(output)
        return OrganResponse(request.organ_id, output)


async def _no_call(request: OrganRequest) -> OrganResponse:
    raise AssertionError(request.organ_id)


def _insert(inbox: InboxStore, message: Message, private: bool) -> None:
    components = ()
    if message.forwarded:
        components = (MessageComponent("forward", 0, text=message.text, forward_id=message.key),)
    elif message.key.startswith("q-"):
        components = (
            MessageComponent("at", 0, target_account_id=message.target),
            MessageComponent("text", 1, text=message.text),
        )
    row = Perception(
        "qq",
        message.actor,
        message.text,
        VisibilityScope.USER_ONLY if private else VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute(
            "100", "private" if private else "group", "202" if private else "300", message.key
        ),
        components=components,
        quoted_message_id=message.target if message.key.startswith("a-") else None,
    )
    if message.actor == "100":
        assert inbox.add_delivered(row, sender_name="助手")
    else:
        assert inbox.add(row, sender_name="小林")


def _read(index: MemoryIndex, hit: MemoryHit) -> Evidence:
    assert hit.source
    if hit.source.table == "summary_deltas":
        # A multi-author paragraph consumes one slot. It cannot establish a personal answer.
        return Evidence(hit.source.encode(), "", hit.text, hit.recorded_at)
    if hit.source.table == "summary_facts":
        with index.read_connection() as conn:
            actor, timestamp, owner, key = conn.execute(
                """SELECT i.sender_id, i.timestamp, f.sender_id, i.message_id
                     FROM memory_summary_facts f JOIN inbox_messages i ON i.id=?
                    WHERE f.id=?""",
                (
                    hit.evidence[0].source.key[2] if hit.evidence[0].source else None,
                    hit.source.key[0],
                ),
            ).fetchone()
            assert actor == owner and key == hit.evidence[0].reference
            return Evidence(key, owner, hit.text, datetime.fromisoformat(timestamp))
    record = index.get_history(hit.source)
    assert record
    return Evidence(str(record.source.key[0]), record.actor_label, hit.text, record.recorded_at)


async def _probe(
    recall: ConversationRecall,
    people: PeopleDirectory,
    index: MemoryIndex,
    item: Probe,
    usage: Usage,
    number: int,
) -> list[Evidence]:
    private = item.actor == "202"
    route = ConversationKey(
        "qq", "100", "private" if private else "group", item.actor if private else "300"
    )
    scope = VisibilityScope.USER_ONLY if private else VisibilityScope.GROUP
    person = people.find("qq", item.actor)
    assert person
    record = TimelineRecord(
        id=1000 + number,
        timestamp=item.at,
        actor_type=ActorType.PERSON,
        actor_id=item.actor,
        content=item.query,
        event_type="message",
        visibility=scope,
        metadata={"channel": "qq", "person_id": person.id, "trust": TrustLevel.VERIFIED_CONTACT},
    )
    job = Mock(
        spec=_ReplyJob,
        messages=(record,),
        recall_key=(route, scope),
        summary_scope=(route.language_scope_key(), scope),
    )
    words = heuristic_keywords((record,))
    result = await recall._load_heuristic(
        words, (record,), job.recall_key, (), job.summary_scope, False
    )
    state = _RoundRecall(heuristic=result.result(words, (record.id,), item.at))
    _, shown = await recall.plan_material(job, state, UTC)
    usage.planner_facts += sum(hit.is_fact for hit in shown)
    usage.replyer_facts += sum(hit.is_fact for hit in state.automatic[1]) if state.automatic else 0
    return [_read(index, hit) for hit in shown]


async def replay(db: Path, *, seeded: bool) -> tuple[dict[str, list[Evidence]], Usage]:
    clock = ManualClock(START)
    timeline = TimelineDatabase(db, clock)
    people = PeopleDirectory(db, clock)
    inbox = InboxStore(db, clock)
    config = MemoryConfig()
    index = MemoryIndex(db, timeline, clock, config=config)
    timeline.open()
    people.open()
    index.open()
    usage = Usage()
    results: dict[str, list[Evidence]] = {}
    try:
        owners = {
            actor: people.meet("qq", actor, "小林").id
            for actor in sorted({e.actor for e in ORIGINALS.values()})
        }
        source = PlatformSummarySource(inbox, index, clock=clock)
        source.allows = lambda _: True
        index.summary_scope_allowed = source.allows_scope
        index.summary_evidence = source.check_evidence
        index.summary_person_for_claim = partial(person_for_claim, people)
        runner = MemoryConsolidator(index, config, clock, timeline)
        runner.source, runner.has_organ = source, True
        retired = {e.replaces for e in ORIGINALS.values() if e.replaces}
        for when, at in ((START, FIRST), (CHANGE, LAST)):
            clock.advance(when - clock.now())
            records = [
                HistoricalMemory(
                    MemorySource(
                        "fixture", "memory", "episodes" if e.imported else "fact_claims", (e.key,)
                    ),
                    e.claim,
                    e.actor,
                    f"aureus:{owners[e.actor]}",
                    e.observed,
                    valid_to=CHANGE if e.key in retired else None,
                )
                for e in ORIGINALS.values()
                if (e.imported or seeded) and not e.forwarded and e.observed == when
            ]
            if records:
                assert index.publish(records) == len(records)
            if when == START:
                rows, _, _ = index.browse_text_resources("", "", "", "", 0, 100)
                deleted = {e.claim for e in ORIGINALS.values() if e.excluded}
                selected = [
                    (r["kind"], r["entry_id"], r["removal_version"])
                    for r in rows
                    if r["text"] in deleted
                ]
                assert len(selected) == 3 and index.permanently_remove(selected)
            if not seeded:
                for window in windows(when):
                    for message in window:
                        _insert(inbox, message, len(window) < 36)
                    clock.advance(timedelta(hours=1))
                    outcome = await runner.run(usage.extract, ModelPreference.CHEAPEST)
                    usage.written += outcome.facts_written
                    usage.rejected += int(not outcome.completed)
                    runner.finish(outcome, clock.now())
            clock.advance(at - clock.now())
            index.close()
            index.open()
            context = Mock(spec=ConversationContext)
            context._route_allowed.return_value = True
            recall = ConversationRecall(
                call=_no_call,
                clock=clock,
                language_config=LanguageConfig(),
                memory=index,
                memory_config=config,
                people=people,
                people_config=PeopleConfig(),
                session_settings=None,
                heuristic_prefetch=HeuristicRecallPrefetch(clock),
                context=context,
                feedback=Mock(spec=ConversationFeedback),
                capabilities=ConversationCapabilities(),
            )
            for number, probe in enumerate(PROBES):
                if probe.at == at:
                    results[probe.label] = await _probe(recall, people, index, probe, usage, number)
        return results, usage
    finally:
        index.close()
        people.close()
        timeline.close()


async def _diagnose(db: Path) -> None:
    """Reproduce independent pre-V2 boundaries without scoring additional probes."""
    clock = ManualClock(START)
    timeline = TimelineDatabase(db, clock)
    inbox = InboxStore(db, clock)
    config = MemoryConfig()
    index = MemoryIndex(db, timeline, clock, config=config)
    timeline.open()
    index.open()
    try:
        source = PlatformSummarySource(inbox, index, clock=clock)
        source.allows = lambda _: True
        index.summary_evidence = source.check_evidence
        runner = MemoryConsolidator(index, config, clock, timeline)
        runner.source, runner.has_organ = source, True
        for row in windows(START)[0][:3]:
            _insert(inbox, row, False)
        clock.advance(timedelta(minutes=59))
        assert not (await runner.run(_no_call, ModelPreference.CHEAPEST)).completed
        route = ConversationKey("qq", "100", "group", "300")
        scope = (route.language_scope_key(), VisibilityScope.GROUP)
        assert index.summary_reference(scope) == (0, (), ())
        print("confirmed short answer at 59 minutes", index.summary_reference(scope))
        prefetch = HeuristicRecallPrefetch(clock)
        for number, text in enumerate(("骑车", "周末出发", "沿湖走一圈"), 1):
            record = TimelineRecord(
                id=number,
                timestamp=clock.now(),
                actor_type=ActorType.PERSON,
                actor_id="200",
                content=text,
                event_type="message",
                visibility=VisibilityScope.GROUP,
            )
            assert not heuristic_keywords((record,))
            assert (
                await prefetch.impression(
                    (route, VisibilityScope.GROUP), (record,), config, lambda: True, _no_call
                )
                is None
            )
        print("three separate statements", "no keyword or impression")
        for i in range(3, 2 * config.consolidation_batch):
            _insert(inbox, Message(f"fixture-{i}", "200", "新发言"), False)
        visits: list[tuple[str, str]] = []

        async def reject(request: OrganRequest) -> OrganResponse:
            rows = json.loads(request.prompt.splitlines()[-1])["messages"]
            visits.append((rows[0]["message_id"], rows[-1]["message_id"]))
            return OrganResponse(request.organ_id, "{}")

        for _ in range(3):
            result = await runner.run(reject, ModelPreference.CHEAPEST)
            assert result.reason == "format"
            runner.finish(result, clock.now())
            clock.advance(timedelta(minutes=1))
        assert len(set(visits)) == 1
        print("three rejected windows", visits)
    finally:
        index.close()
        timeline.close()


async def _main() -> None:
    with TemporaryDirectory() as directory:
        await _diagnose(Path(directory) / "diagnose.db")
        for seeded in (True, False):
            result, usage = await replay(Path(directory) / f"{seeded}.db", seeded=seeded)
            print("seeded", seeded, usage, score(result))
            _, ranks, violations = score(result)
            assert not violations and ranks == (SEEDED_RANKS if seeded else ORIGINAL_RANKS)


if __name__ == "__main__":
    asyncio.run(_main())
