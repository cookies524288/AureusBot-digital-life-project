"""D176：验证会话级启发式召回预取批次与取消语义。"""

import asyncio
from datetime import UTC, datetime

import pytest

from aureus.common import ManualClock
from aureus.heartbeat.heuristic_recall import (
    HeuristicRecallPayload,
    HeuristicRecallPrefetch,
    HeuristicRecallResult,
    PrefetchKey,
)
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope


def _record(record_id: int, content: str) -> TimelineRecord:
    return TimelineRecord(
        id=record_id,
        timestamp=datetime(2026, 11, 28, tzinfo=UTC),
        actor_type=ActorType.USER,
        actor_id="synthetic",
        event_type="message",
        content=content,
        visibility=VisibilityScope.USER_ONLY,
    )


def _conversation(recipient_id: str) -> ConversationKey:
    return ConversationKey("qq", "bot", "private", recipient_id)


def _prefetch_key(recipient_id: str) -> PrefetchKey:
    return _conversation(recipient_id), VisibilityScope.USER_ONLY


@pytest.mark.asyncio
async def test_prefetch_retains_both_origins_for_equal_record_ids() -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    prefetch = HeuristicRecallPrefetch(clock)
    key = _prefetch_key("friend")
    local = _record(1, "还记得旧约定吗？")
    incoming = local.model_copy(update={"metadata": {"source_kind": "inbox"}})
    loaded = []

    async def loader(words, records):
        loaded.append(records)
        return HeuristicRecallPayload()

    prefetch.start(key, [local], loader)
    prefetch.start(key, [incoming, local, incoming], loader)
    assert await prefetch.take(key, (1, 1)) is not None
    assert loaded == [(incoming, local)]


@pytest.mark.asyncio
async def test_start_runs_before_debounce_and_reuses_identical_message_batch() -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    prefetch = HeuristicRecallPrefetch(clock)
    started = asyncio.Event()
    release = asyncio.Event()
    calls: list[tuple[tuple[str, ...], tuple[int, ...]]] = []

    async def loader(words, messages):
        calls.append((words, tuple(message.id for message in messages)))
        started.set()
        await release.wait()
        return HeuristicRecallPayload()

    batch = [_record(2, "还记得木卫二吗？"), _record(1, "昨天说过木卫二")]
    conversation = _prefetch_key("friend")
    prefetch.start(conversation, batch, loader)
    prefetch.start(conversation, list(reversed(batch)), loader)
    await started.wait()

    assert calls == [(("木卫二",), (1, 2))]
    assert prefetch.take_ready(conversation, (1, 2)) is None
    release.set()
    result = await asyncio.wait_for(_wait_ready(prefetch, conversation), timeout=1)
    assert result is not None
    assert result.message_ids == (1, 2)
    assert result.words == ("木卫二",)
    assert result.created_at == clock.now()


async def _wait_ready(
    prefetch: HeuristicRecallPrefetch, conversation: PrefetchKey
) -> HeuristicRecallResult | None:
    while (result := prefetch.take_ready(conversation, (1, 2))) is None:
        await asyncio.sleep(0)
    return result


@pytest.mark.asyncio
async def test_new_batch_replaces_stale_result_and_old_ids_cannot_take_it() -> None:
    prefetch = HeuristicRecallPrefetch(ManualClock(datetime(2026, 11, 28, tzinfo=UTC)))
    old_cancelled = asyncio.Event()
    latest_started = asyncio.Event()

    async def loader(words, messages):
        if messages[-1].id == 1:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                old_cancelled.set()
                raise
        latest_started.set()
        return HeuristicRecallPayload()

    conversation = _prefetch_key("friend")
    prefetch.start(conversation, [_record(1, "还记得木卫二吗？")], loader)
    await asyncio.sleep(0)
    prefetch.start(
        conversation,
        [_record(1, "还记得木卫二吗？"), _record(2, "之前说过木卫二吗？")],
        loader,
    )
    await asyncio.wait_for(old_cancelled.wait(), timeout=1)
    await asyncio.wait_for(latest_started.wait(), timeout=1)
    assert prefetch.take_ready(conversation, (1,)) is None
    result = await _wait_ready_ids(prefetch, conversation, (1, 2))
    assert result is not None
    assert result.message_ids == (1, 2)


async def _wait_ready_ids(
    prefetch: HeuristicRecallPrefetch,
    conversation: PrefetchKey,
    message_ids: tuple[int, ...],
) -> HeuristicRecallResult | None:
    while (result := prefetch.take_ready(conversation, message_ids)) is None:
        await asyncio.sleep(0)
    return result


@pytest.mark.asyncio
async def test_conversations_are_isolated_and_cache_has_a_fixed_bound() -> None:
    prefetch = HeuristicRecallPrefetch(
        ManualClock(datetime(2026, 11, 28, tzinfo=UTC)), max_conversations=2
    )
    started: dict[str, asyncio.Event] = {}

    async def loader(words, messages):
        started[messages[-1].actor_id].set()
        return HeuristicRecallPayload()

    for recipient in ("first", "second", "third"):
        started[recipient] = asyncio.Event()
        prefetch.start(
            _prefetch_key(recipient),
            [_record(1, "还记得木卫二吗？").model_copy(update={"actor_id": recipient})],
            loader,
        )
    await asyncio.gather(started["second"].wait(), started["third"].wait())

    assert prefetch.take_ready(_prefetch_key("first"), (1,)) is None
    assert (await _wait_ready_ids(prefetch, _prefetch_key("second"), (1,))) is not None
    assert (await _wait_ready_ids(prefetch, _prefetch_key("third"), (1,))) is not None


@pytest.mark.asyncio
async def test_no_cue_and_failed_loader_do_not_fabricate_results(caplog) -> None:
    prefetch = HeuristicRecallPrefetch(ManualClock(datetime(2026, 11, 28, tzinfo=UTC)))
    calls = 0

    async def loader(words, messages):
        nonlocal calls
        calls += 1
        raise OSError("合成检索失败")

    conversation = _prefetch_key("friend")
    prefetch.start(conversation, [_record(1, "你好。")], loader)
    await asyncio.sleep(0)
    assert calls == 0
    assert prefetch.take_ready(conversation, (1,)) is None

    prefetch.start(conversation, [_record(2, "还记得木卫二吗？")], loader)
    while calls == 0:
        await asyncio.sleep(0)
    await asyncio.sleep(0)
    result = prefetch.take_ready(conversation, (2,))
    assert result is None or (not result.memories and not result.profiles)
    assert "原因类型：OSError" in caplog.text


@pytest.mark.asyncio
async def test_cancel_all_invalidates_in_flight_results() -> None:
    prefetch = HeuristicRecallPrefetch(ManualClock(datetime(2026, 11, 28, tzinfo=UTC)))
    cancelled = asyncio.Event()

    async def loader(words, messages):
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return HeuristicRecallPayload()

    conversation = _prefetch_key("friend")
    prefetch.start(conversation, [_record(1, "还记得木卫二吗？")], loader)
    await asyncio.sleep(0)
    prefetch.cancel_all()
    await asyncio.wait_for(cancelled.wait(), timeout=1)
    assert prefetch.take_ready(conversation, (1,)) is None


@pytest.mark.asyncio
async def test_failure_is_consumed_once_without_retry() -> None:
    prefetch = HeuristicRecallPrefetch(ManualClock(datetime(2026, 11, 28, tzinfo=UTC)))
    calls = 0

    async def loader(words, messages):
        nonlocal calls
        calls += 1
        raise OSError("合成故障")

    conversation = _prefetch_key("once")
    prefetch.start(conversation, [_record(1, "还记得木卫二吗？")], loader)
    while calls == 0:
        await asyncio.sleep(0)
    while not prefetch._pending[conversation].task.done():
        await asyncio.sleep(0)
    result = prefetch.take_ready(conversation, (1,))
    assert result is None
    assert calls == 1
