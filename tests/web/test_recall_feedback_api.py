"""D260：用可控请求并发和临时数据库验证召回评价排序。"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from aureus.common import AureusPaths, ManualClock, MemoryConfig
from aureus.core.migrations import prepare_database
from aureus.heartbeat.events import EVENT_RECALL_FEEDBACK, EVENT_RECALL_REPLY_DELIVERED
from aureus.memory import MemoryHit, MemoryIndex, MemorySource
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.web import recall_feedback_api


@dataclass
class Rig:
    timeline: TimelineDatabase
    client: httpx.AsyncClient
    reply: TimelineRecord
    keys: tuple[str, str]

    async def patch(
        self, key: str, rating: str | None, *, reply_id: int | None = None
    ) -> httpx.Response:
        return await self.client.patch(
            f"/api/timeline/{reply_id or self.reply.id}/recall-feedback",
            json={"evidence_key": key, "rating": rating},
        )

    def ratings(self) -> list[str | None]:
        return [
            record.metadata["rating"]
            for record in self.timeline.query(TimelineQuery(event_type=EVENT_RECALL_FEEDBACK))
        ]


def delivered_reply(timeline: TimelineDatabase) -> TimelineRecord:
    reply = timeline.append(
        "message",
        "合成回复",
        ActorType.ME,
        visibility=VisibilityScope.GROUP,
        metadata={"recall_feedback_refs": ["timeline:42", "timeline:43"]},
    )
    timeline.append(
        EVENT_RECALL_REPLY_DELIVERED,
        "合成回执",
        ActorType.SYSTEM,
        visibility=reply.visibility,
        metadata={"reply_id": reply.id, "segment": 1},
    )
    return reply


@pytest_asyncio.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    timeline = TimelineDatabase(
        tmp_path / "aureus.db", ManualClock(datetime(2026, 12, 1, tzinfo=UTC))
    )
    timeline.open()

    async def operator() -> str:
        return "owner"

    app = FastAPI()
    recall_feedback_api.register_recall_feedback_routes(
        app, timeline, operator, lambda _request: True, enabled=True
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            yield Rig(
                timeline,
                client,
                delivered_reply(timeline),
                (sha256(b"timeline:42").hexdigest(), sha256(b"timeline:43").hexdigest()),
            )
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("second_rating", ["useful", None])
async def test_same_key_reads_only_after_previous_commit(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, second_rating: str | None
) -> None:
    writing, release, second_eligible = asyncio.Event(), asyncio.Event(), asyncio.Event()
    append = rig.timeline.async_append
    get = rig.timeline.get
    read_rating = recall_feedback_api._rating
    reads: list[str | None] = []
    eligible_count = 0

    async def held_append(*args: Any, **kwargs: Any) -> TimelineRecord:
        writing.set()
        await release.wait()
        return await append(*args, **kwargs)

    def observe_get(record_id: int) -> TimelineRecord | None:
        nonlocal eligible_count
        eligible_count += 1
        if eligible_count == 2:
            second_eligible.set()
        return get(record_id)

    def observe_rating(timeline: TimelineDatabase, reply: TimelineRecord, key: str) -> Any:
        rating = read_rating(timeline, reply, key)
        reads.append(rating)
        return rating

    monkeypatch.setattr(rig.timeline, "async_append", held_append)
    monkeypatch.setattr(rig.timeline, "get", observe_get)
    monkeypatch.setattr(recall_feedback_api, "_rating", observe_rating)
    async with asyncio.TaskGroup() as tasks:
        first = tasks.create_task(rig.patch(rig.keys[0], "useful"))
        try:
            await asyncio.wait_for(writing.wait(), timeout=2)
            second = tasks.create_task(rig.patch(rig.keys[0], second_rating))
            await asyncio.wait_for(second_eligible.wait(), timeout=2)
            assert reads == [None] and not second.done()
            response = await rig.client.get(f"/api/timeline/{rig.reply.id}/recall-feedback")
            assert response.status_code == 200 and response.json()[0]["rating"] is None
        finally:
            release.set()
    assert first.result().json() == {"rating": "useful"}
    assert second.result().json() == {"rating": second_rating}
    assert rig.ratings() == (["useful"] if second_rating == "useful" else ["useful", None])


@pytest.mark.asyncio
@pytest.mark.parametrize("different_reply", [False, True])
async def test_different_keys_can_enter_append_concurrently(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, different_reply: bool
) -> None:
    writing, release = asyncio.Event(), asyncio.Event()
    append = rig.timeline.async_append
    entered: list[tuple[int, str]] = []
    other_reply = delivered_reply(rig.timeline) if different_reply else rig.reply
    other_key = rig.keys[0] if different_reply else rig.keys[1]

    async def held_append(*args: Any, **kwargs: Any) -> TimelineRecord:
        metadata = kwargs["metadata"]
        entered.append((metadata["reply_id"], metadata["evidence_key"]))
        if len(entered) == 2:
            writing.set()
        await release.wait()
        return await append(*args, **kwargs)

    monkeypatch.setattr(rig.timeline, "async_append", held_append)
    async with asyncio.TaskGroup() as tasks:
        first = tasks.create_task(rig.patch(rig.keys[0], "useful"))
        second = tasks.create_task(rig.patch(other_key, "not_useful", reply_id=other_reply.id))
        try:
            await asyncio.wait_for(writing.wait(), timeout=2)
            assert len(set(entered)) == 2
            assert not first.done() and not second.done()
        finally:
            release.set()
    assert first.result().status_code == second.result().status_code == 200
    assert set(rig.ratings()) == {"not_useful", "useful"}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["exception", "cancel-started", "cancel-waiting"])
async def test_failed_or_cancelled_request_releases_key_lock(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    writing, release, second_eligible = asyncio.Event(), asyncio.Event(), asyncio.Event()
    append = rig.timeline.async_append
    get = rig.timeline.get
    appended = 0
    eligible_count = 0

    async def held_append(*args: Any, **kwargs: Any) -> TimelineRecord:
        nonlocal appended
        appended += 1
        if appended == 1:
            writing.set()
            await release.wait()
            if failure == "exception":
                raise RuntimeError("合成追加失败")
        return await append(*args, **kwargs)

    def observe_get(record_id: int) -> TimelineRecord | None:
        nonlocal eligible_count
        eligible_count += 1
        if eligible_count == 2:
            second_eligible.set()
        return get(record_id)

    monkeypatch.setattr(rig.timeline, "async_append", held_append)
    monkeypatch.setattr(rig.timeline, "get", observe_get)
    first = asyncio.create_task(rig.patch(rig.keys[0], "useful"))
    second: asyncio.Task[httpx.Response] | None = None
    try:
        await asyncio.wait_for(writing.wait(), timeout=2)
        second = asyncio.create_task(rig.patch(rig.keys[0], "useful"))
        await asyncio.wait_for(second_eligible.wait(), timeout=2)
        if failure == "cancel-started":
            first.cancel()
            first.cancel()
            assert not first.done() and not second.done()
        elif failure == "cancel-waiting":
            second.cancel()
            with pytest.raises(asyncio.CancelledError):
                await second
        release.set()
        if failure == "exception":
            with pytest.raises(RuntimeError, match="合成追加失败"):
                await first
        elif failure == "cancel-started":
            with pytest.raises(asyncio.CancelledError):
                await first
        else:
            assert (await first).status_code == 200
        if failure != "cancel-waiting":
            assert (await asyncio.wait_for(second, timeout=2)).status_code == 200
        assert rig.ratings() == ["useful"]
        assert (
            await asyncio.wait_for(rig.patch(rig.keys[0], "not_useful"), timeout=2)
        ).status_code == 200
        assert rig.ratings() == ["useful", "not_useful"]
    finally:
        release.set()
        await asyncio.gather(
            first, *([second] if second is not None else []), return_exceptions=True
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("timeline_hit", [True, False], ids=["timeline", "structured"])
@pytest.mark.parametrize("enabled", [True, False])
async def test_recall_feedback_adjusts_ranking_within_bounds(
    tmp_path: Path, timeline_hit: bool, enabled: bool
) -> None:
    clock = ManualClock(datetime(2026, 12, 4, tzinfo=UTC))
    paths = AureusPaths(tmp_path)
    prepare_database(paths, clock)
    timeline = TimelineDatabase(paths.database_file, clock)
    timeline.open()
    config = MemoryConfig(consolidation_enabled=False, recall_feedback_enabled=enabled)
    index = MemoryIndex(paths.database_file, timeline, clock, config=config)
    index.open()
    if timeline_hit:
        entries = [timeline.append("diary_written", name, ActorType.ME) for name in ("甲", "乙")]
        hits = [MemoryHit(row.id, row.timestamp, "", row.content) for row in entries]
    else:
        hits = [
            MemoryHit(
                None, clock.now(), "", name, MemorySource("aureus", "memory", "summary_facts", (n,))
            )
            for n, name in enumerate(("甲", "乙"), 1)
        ]
    first, second = (hit.recall_key for hit in hits)
    assert first and second
    reference = second if timeline_hit else f"source:{second}"
    key = sha256(reference.encode()).hexdigest()
    await index.reinforce_recall([first, second])
    reinforced_at = clock.now().timestamp()
    clock.advance(timedelta(minutes=15))
    assert index.fuse_recall(hits, (), (), 2) == hits

    def check_stored(rating: str | None) -> None:
        with index.read_connection() as conn:
            stored = conn.execute(
                "SELECT item_kind,reinforce_count,last_reinforced_at,useful_votes,"
                "not_useful_votes FROM memory_reinforcement WHERE item_key=?",
                (second,),
            ).fetchone()
        assert tuple(stored) == (
            "timeline" if timeline_hit else "fact",
            1,
            reinforced_at,
            int(rating == "useful"),
            int(rating == "not_useful"),
        )

    async def operator() -> str:
        return "owner"

    app = FastAPI()
    recall_feedback_api.register_recall_feedback_routes(
        app,
        timeline,
        operator,
        lambda _request: True,
        enabled=enabled,
        memory=index,
    )
    try:
        reply = timeline.append(
            "message",
            "合成回复",
            ActorType.ME,
            visibility=VisibilityScope.GROUP,
            metadata={"recall_feedback_refs": [reference, reference]},
        )
        timeline.append(
            EVENT_RECALL_REPLY_DELIVERED,
            "合成回执",
            ActorType.SYSTEM,
            visibility=reply.visibility,
            metadata={"reply_id": reply.id, "segment": 1},
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            rig = Rig(timeline, client, reply, (key, ""))
            assert (await rig.patch(sha256(b"foreign").hexdigest(), "useful")).status_code == 404
            check_stored(None)
            if not enabled:
                assert (await rig.patch(key, "useful")).status_code == 404
                assert not rig.ratings()
                check_stored(None)
                assert index.fuse_recall(hits, (), (), 2) == hits
                return
            for rating, expected, weight in (
                ("useful", hits[::-1], 1.1),
                ("not_useful", hits, 0.9),
                (None, hits, 1.0),
            ):
                for _ in range(2):
                    assert (await rig.patch(key, rating)).json() == {"rating": rating}
                response = await client.get(f"/api/timeline/{reply.id}/recall-feedback")
                [row] = response.json()
                assert row["key"] == key and row["rating"] == rating
                index.close()
                index.open()
                weights = index._recall_weights({first: hits[0], second: hits[1]})
                assert weights[second] / weights[first] == pytest.approx(weight)
                assert index.fuse_recall(hits, (), (), 2) == expected
                check_stored(rating)
            assert rig.ratings() == ["useful", "not_useful", None]
    finally:
        index.close()
        timeline.close()
