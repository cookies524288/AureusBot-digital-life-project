"""Exercise a populated 0031 home across memory admission, consolidation and a real reopen."""

import json
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from pydantic import ValidationError

from aureus.attention.focus_memory import FocusMemory
from aureus.common import (
    AureusPaths,
    BudgetCalendar,
    HeartbeatConfig,
    ManualClock,
    MemoryConfig,
    load_runtime_config,
)
from aureus.common.sqlite import open_connection, write_transaction
from aureus.core.migrations import (
    _alembic_config,
    current_version,
    prepare_database,
    target_version,
)
from aureus.core.portability import export_data, import_data
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_QZONE_ACTION, EVENT_QZONE_FEED_READ
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_consolidation import MemoryConsolidator
from aureus.heartbeat.memory_summary_source import PlatformSummarySource
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.recall import memory_entry
from aureus.heartbeat.tool_result_store import MemoryToolText
from aureus.memory import MemoryIndex
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from aureus.timeline.focus_memory import TOOL_PROJECTION, FocusMemoryStore
from tests.heartbeat.test_memory_journey import Rover
from tests.heartbeat.test_recall_flow import MemoryEnv

_START = datetime(2026, 12, 17, 8, tzinfo=UTC)
_VERSION = "0031_feedback_responses"
_GROUP = ConversationKey("qq", "1000", "group", "4000")
_NEXT_GROUP = ConversationKey("qq", "1000", "group", "5000")
_SCOPE = (_GROUP.language_scope_key(), VisibilityScope.GROUP)


@dataclass(frozen=True)
class _Settings:
    short: bool = True
    episodes: bool = True
    index: bool = True
    recall: bool = True
    heuristic: bool = False

    @property
    def lived(self) -> bool:
        return self.episodes and self.index


@dataclass(frozen=True)
class _Sources:
    archive: int
    post: int
    like: int
    reply: int


def _legacy(paths: AureusPaths, settings: _Settings, monkeypatch: pytest.MonkeyPatch) -> int:
    paths.ensure_directories()
    paths.runtime_config_file.write_text(
        "[heartbeat]\nworking_memory_enabled = false\nfocus_working_memory_enabled = false\n"
        "message_debounce_mode = 'off'\n"
        "working_memory_capacity = 5\nworking_memory_retain = 2\nfocus_activity_retain = 5\n"
        f"remember_action_outcomes = {json.dumps(settings.short)}\n"
        f"[memory]\nenabled = {json.dumps(settings.index)}\n"
        f"record_lived_episodes = {json.dumps(settings.episodes)}\n"
        f"recall_enabled = {json.dumps(settings.recall)}\n"
        f"heuristic_recall_enabled = {json.dumps(settings.heuristic)}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    command.upgrade(_alembic_config(), _VERSION)
    clock = ManualClock(_START)
    timeline = TimelineDatabase(paths.database_file, clock)
    timeline.open()
    index = MemoryIndex(paths.database_file, timeline, clock)
    index.open()
    try:
        store = FocusMemoryStore(paths.database_file)
        store.open()
        original = timeline.append("message", "旧交流", ActorType.USER)
        store.add_items(
            [(original.id, "旧选择")], source="rule", scope_label="web", now=clock.now()
        )
        summary = timeline.append(
            "working_memory_summary",
            "旧摘要",
            ActorType.ME,
            metadata={"source": "focus", "activity_projection": TOOL_PROJECTION},
        )
        store.archive_items([original.id], summary.id)
        store.add_activity(TOOL_PROJECTION, "旧工具", scope_label=None, now=clock.now())
        with write_transaction(paths.database_file, operation="test.legacy") as connection:
            connection.execute(
                "INSERT INTO working_memory_activity_log(timestamp, kind, summary) "
                "VALUES (?, 'tool', ?)",
                (clock.now().isoformat(), "旧版私有参数"),
            )
        removed = timeline.append("diary_written", "已移除的假日记", ActorType.ME)
        index.index_more(100, lambda row: memory_entry(row, people=None, findings=None))
        assert index.set_resources_removed([("live", removed.id)], True)
    finally:
        index.close()
        timeline.close()
    migration = prepare_database(paths, clock)
    assert migration.from_version == _VERSION and migration.to_version == target_version()
    assert not migration.fresh
    return summary.id


async def _extract(zone: Rover | MemoryEnv, inbox: InboxStore, index: MemoryIndex) -> None:
    source = PlatformSummarySource(inbox, index, clock=zone.clock)
    source.allows = lambda key: key == _GROUP
    index.summary_evidence = source.check_evidence
    config = MemoryConfig(
        consolidation_enabled=True, consolidation_extract_enabled=True, consolidation_batch=5
    )
    runner = MemoryConsolidator(index, config, zone.clock, zone.timeline)
    runner.source, runner.has_organ = source, True
    assert source.next_window(5) is None
    zone.clock.advance(timedelta(hours=1))
    window = source.next_window(5)
    assert window is not None and window.quiet_tail
    assert [row.message_id for row in window.messages] == ["first", "correction"]
    text = "Lin：小车改到周日测试。"

    async def summarize(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "memory_consolidation"
        assert "小车周六测试" in request.prompt and "小车改到周日测试" in request.prompt
        assert "点赞" not in request.prompt and "旧版私有参数" not in request.prompt
        fact = {
            "fact_id": "f1",
            "text": text,
            "predicate": "小车测试日",
            "value": "周日",
            "source": {
                "message_id": "correction",
                "sender_id": "2000",
                "excerpt": "小车改到周日测试",
            },
            "image_evidence": [],
            "replaces": None,
        }
        answer = {"summary": text, "entities": ["Lin", "周日"], "relations": [], "facts": [fact]}
        return OrganResponse(request.organ_id, json.dumps(answer, ensure_ascii=False))

    result = await runner.run(summarize, ModelPreference.PREFERRED)
    assert result.completed and result.facts_written == 1, result
    assert not index.search(["周六"], (), 8, summary_scope=_SCOPE)
    [hit] = index.search(["周日"], (), 8, summary_scope=_SCOPE)
    assert "Lin" in hit.text and "周日" in hit.text and "周六" not in hit.text


async def _record(paths: AureusPaths, settings: _Settings, archive: int) -> _Sources:
    config = load_runtime_config(paths)
    zone = Rover(paths.database_file)
    inbox = InboxStore(zone.database, zone.clock)
    zone.memory = FocusMemory(
        zone.focus,
        zone.timeline,
        inbox,
        capacity=5,
        retain=2,
        remember_action_outcomes=config.heartbeat.remember_action_outcomes,
        record_lived_episodes=config.memory.enabled and config.memory.record_lived_episodes,
    )
    zone.platform.focus_memory = zone.memory
    index = MemoryIndex(zone.database, zone.timeline, zone.clock)
    index.open()
    try:
        assert zone.focus.archived_keys(archive) == [("timeline", 1)]
        assert [row["summary"] for row in zone.focus.activities()] == ["旧工具"]
        await zone.visit()
        first, second = await zone.conversation(inbox)
        inbox.mark_read([first, second])
        post, comment = zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))
        like, reply = [
            row
            for row in zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_ACTION))
            if row.metadata["action"] != "browse"
        ]
        assert [record.metadata["author"] for record in (post, comment)] == ["Lin", "Rui"]
        assert [row.metadata.get("lived_episode") for row in (post, comment, like, reply)] == [
            None,
            None,
            1 if settings.lived else None,
            None,
        ]
        keys = [(row["source_kind"], row["record_id"]) for row in zone.focus.items()]
        assert len(keys) == (5 if settings.short else 3)
        assert ("inbox", first) in keys and ("inbox", second) not in keys
        snapshot = await zone.memory.snapshot()
        assert [len(group.members) for group in snapshot.groups] == (
            [2, 1, 1, 1] if settings.short else [2, 1]
        )
        assert snapshot.protected_count == (2 if settings.short else 3)
        assert "小车改到周日测试" not in str(snapshot.rows)
        calls: list[OrganRequest] = []

        async def roll(request: OrganRequest) -> OrganResponse:
            calls.append(request)
            assert "旧版私有参数" not in request.prompt and "小车改到周日测试" not in request.prompt
            return OrganResponse("utils", "小车互动" if len(calls) == 1 else "今日晴")

        for count in (1 if settings.short else 3, 3):
            await zone.neutral(count)
            await zone.memory.compact(5, 2, zone.clock.now(), roll, ModelPreference.PREFERRED)
        assert len(calls) == 2 and "小车已经装好" in calls[0].prompt
        assert ("平台未确认" in calls[0].prompt) == settings.short
        assert "小车互动" in calls[1].prompt
        assert [len(zone.focus.archived_keys(row["id"])) for row in zone.focus.summaries()] == [
            1,
            4,
            3,
        ]
        for _ in range(config.heartbeat.focus_activity_retain):
            zone.focus.add_activity(
                "navigation", "回到大厅", scope_label=None, now=zone.clock.now()
            )
        assert "小车" not in str(await zone.memory.context(activity_limit=5))
        if settings.index:
            await _extract(zone, inbox, index)
        return _Sources(archive, post.id, like.id, reply.id)
    finally:
        index.close()
        zone.close()


def _reinforcement(paths: AureusPaths) -> dict[str, int]:
    with closing(open_connection(paths.database_file)) as connection:
        return dict(
            connection.execute("SELECT item_key, reinforce_count FROM memory_reinforcement")
        )


def _stored(paths: AureusPaths) -> tuple[object, ...]:
    store = FocusMemoryStore(paths.database_file)
    summaries = store.summaries()
    return (
        current_version(paths),
        load_runtime_config(paths),
        store.items(),
        summaries,
        [store.archived_keys(row["id"]) for row in summaries],
        store.activities(30),
        _reinforcement(paths),
    )


async def _ask(
    env: MemoryEnv, heart: Heartbeat, inbox: InboxStore, settings: _Settings
) -> list[str]:
    requests: list[OrganRequest] = []
    enabled = settings.index and settings.recall
    queries = (
        ToolCall(
            "query_memory", "yesterday", {"kind": "lived", "local_date": "2026-12-17", "limit": 1}
        ),
        ToolCall("query_memory", "reply", {"kind": "lived", "keywords": ["回复"]}),
        ToolCall("query_memory", "date", {"keywords": ["测试"]}),
    )

    async def plan(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        assert any(tool.name == "query_memory" for tool in request.tools) == enabled
        calls = queries if enabled and not request.tool_history else (ToolCall("stop", "end", {}),)
        return OrganResponse(request.organ_id, "", tool_calls=calls)

    env.organs.call = plan
    heart.attach_channel("qq", env.sent.append)
    # A different authorized group leaves the previous day's statements outside the viewport.
    message = inbox.add(
        Perception(
            "qq",
            "2000",
            "昨天我给谁点了赞？那条回复发出去了吗？现在约的是哪天？",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("1000", "group", "5000", "incoming"),
            mentioned=True,
        )
    )
    assert message
    heart.on_inbox_message(message)
    await heart.beat()
    await heart.wait_for_thought()
    await heart.beat()
    assert len(requests) == (2 if enabled else 1)
    assert "小车" not in requests[0].prompt
    if not enabled:
        return []
    [step] = requests[1].tool_history
    like, reply, date = [result.content for result in step.results]
    assert like.count("小车已经装好") == int(settings.lived)
    assert "定向回复" not in like and "试试新轮胎" not in like
    assert ("Lin" in like) == settings.lived
    assert "命中：0 条\n没有找到相关的记忆。" in reply
    assert "Lin" in date and "周日" in date and "周六" not in date
    assert "来源 summary_facts/" in date
    return [
        span.key
        for result in step.results
        if isinstance(result.content, MemoryToolText)
        for span in result.content.spans
    ]


async def _reopen(paths: AureusPaths, settings: _Settings, sources: _Sources) -> None:
    runtime = load_runtime_config(paths)
    env = MemoryEnv(paths.data_dir)
    env.calendar = BudgetCalendar(UTC)
    env.clock.advance(_START + timedelta(days=1, hours=1) - env.clock.now())
    inbox = InboxStore(env.database, env.clock)
    try:
        heart = env.build(runtime.memory, runtime.heartbeat, inbox_store=inbox)
        heart.set_inbox_route_filter(lambda key: key in (_GROUP, _NEXT_GROUP))
        assert FocusMemoryStore(env.database).archived_keys(sources.archive) == [("timeline", 1)]
        focus = heart._focus_memory
        assert focus.remember_action_outcomes == settings.short
        assert focus.record_lived_episodes == settings.lived
        snapshot = await focus.snapshot(activity_limit=5)
        assert snapshot.rolling_text == "今日晴" and len(snapshot.groups) == 2
        assert "小车" not in str(snapshot.rows) and "点赞" not in str(snapshot.activities)
        assert not env.index.search(["已移除的假日记"], (), 8)
        expected: dict[str, int] = {}
        if settings.index:
            env.index_more()
            [fact] = env.index.search(["周日"], (), 8, summary_scope=_SCOPE)
            assert "Lin" in fact.text and "周日" in fact.text
            assert fact.recall_key and fact.is_summary_fact
            if settings.recall:
                expected[fact.recall_key] = 1
            assert not env.index.search(["周六"], (), 8, summary_scope=_SCOPE)
        hits = env.index.search(["小车"], (), 8, kind="lived")
        assert len(hits) == int(settings.lived)
        if hits:
            [hit] = hits
            assert hit.record_id == sources.like and "Lin" in hit.text and "点赞" in hit.text
            assert {entry.reference for entry in hit.evidence} == {
                f"timeline:{sources.like}",
                f"timeline:{sources.post}",
            }
        assert not env.index.search(["回复"], (), 8, kind="lived")
        assert not _reinforcement(paths)
        shown = await _ask(env, heart, inbox, settings)
        if settings.lived and settings.recall:
            expected[f"timeline:{sources.like}"] = 1
        assert sorted(shown) == sorted(expected)
        reinforced = _reinforcement(paths)
        assert f"timeline:{sources.reply}" not in reinforced
        assert reinforced == expected and not env.sent
    finally:
        for rig in env.rigs:
            await rig.shut_down()
        for store in (env.index, env.findings, env.people, env.timeline):
            store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        _Settings(),
        _Settings(short=False),
        _Settings(episodes=False),
        _Settings(short=False, episodes=False),
        _Settings(index=False),
        _Settings(recall=False),
        _Settings(heuristic=True),
    ],
)
async def test_rover_journey_and_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: _Settings
) -> None:
    paths = AureusPaths(tmp_path / "source")
    archive_id = _legacy(paths, settings, monkeypatch)
    sources = await _record(paths, settings, archive_id)
    clock = ManualClock(_START + timedelta(days=1))
    archive = tmp_path / "journey.zip"
    before = _stored(paths)
    export_data(paths, archive, clock)
    restored = AureusPaths(tmp_path / "restored")
    import_data(restored, archive, clock)
    assert _stored(restored) == before
    await _reopen(restored, settings, sources)
    assert _stored(paths) == before


@pytest.mark.parametrize("invalid", [1, "true", None])
def test_producer_controls_are_strict_and_default_on(invalid: object) -> None:
    assert HeartbeatConfig().remember_action_outcomes
    assert MemoryConfig().record_lived_episodes
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({"remember_action_outcomes": invalid})
    with pytest.raises(ValidationError):
        MemoryConfig.model_validate({"record_lived_episodes": invalid})
