"""T9. Reviewed image-only selection through real storage, fake clocks and transports."""

import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from sqlite3 import Connection

import httpx
import pytest

from aureus.common import ManualClock
from aureus.common.config import VisionConfig
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.core.model_runtime import ModelRuntime
from aureus.heartbeat.heartbeat_indexing import start_image_work
from aureus.heartbeat.image_history import ImageHistory
from aureus.heartbeat.image_history_media import HistoryMedia
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.image_memory_work import ImageMemoryWork
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxMessage
from aureus.heartbeat.perception import MessageComponent
from aureus.memory import image_history as history
from aureus.memory.history_jobs import HistoryRequest
from aureus.memory.image_acquisition import revoke_acquisition
from aureus.memory.image_history import (
    ImageHistoryJob,
    ImageHistoryPreview,
    ImageHistoryRequest,
    ImageLimits,
    ImageTier,
)
from aureus.memory.image_maintenance import ImageSelection
from aureus.memory.summary_work import StaleWorkError
from aureus.organs import KeyResolver, ModelsConfig, OrganBus, OrganRequest, OrganResponse
from aureus.organs.embedding_organ import EmbeddingOrgan
from aureus.safety import BudgetExceededError
from tests.channels.test_qq_behavior_replay import open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP
from tests.heartbeat.image_memory_cases import ASKED, OBSERVED, pixels
from tests.heartbeat.test_image_compensation import _CAPTION, _NAME, _TEXT, _gateway
from tests.heartbeat.test_image_memory_source import _GROUP, _PHOTO, _PRIVATE, message, save
from tests.heartbeat.test_image_memory_work import _A, _B, visible_text
from tests.heartbeat.test_image_vector_space import Rig as ImageRig
from tests.heartbeat.test_memory_summary import _PREFERENCE, Rig, _proposal
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.test_image_maintenance import _change, _maintenance
from tests.organs.test_llm_adapter import image_embedding_route
from tests.organs.test_vision_messages import _result
from tests.safety.test_gateway import Harness
from tests.safety.test_gateway import harness as harness

pytestmark = pytest.mark.asyncio


def _allow(scope: tuple[str, str]) -> bool:
    return True


def _request(tier: ImageTier = 1, limits: ImageLimits | None = None) -> ImageHistoryRequest:
    return ImageHistoryRequest(HistoryRequest("all"), tier, ("image",), limits or ImageLimits())


async def _start(service: ImageHistory, review: ImageHistoryPreview) -> ImageHistoryJob:
    return await service.start_image_history(
        review.reference,
        review.eligible,
        _allow,
        tier=review.tier,
        limits=review.limits,
        intent="start_image_history",
    )


async def _drain(service: ImageHistory) -> ImageHistoryJob:
    for _ in range(100):
        if not service.due():
            break
        await service.run_slice()
    assert not service.due()
    return service.image_history_jobs(_allow)[0]


class Archive(ImageRig):
    """Bring up the image feature after a historical Inbox already exists."""

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.worker.source.files = self.archive._files
        self.store.on_image_message = None
        self.store.on_image_note = None
        self.archive.on_archive = None
        self.calls: list[str] = []
        self.generation = "1"
        self.service = ImageHistory(
            self.worker,
            HistoryMedia(
                self.worker.source,
                VisionConfig(),
                self.index,
                self.call,
                lambda _: True,
                lambda: self.generation,
            ),
        )

    async def call(self, request: OrganRequest) -> OrganResponse:
        assert request.admit_dispatch
        await request.admit_dispatch()
        self.calls.append(request.organ_id)
        if request.organ_id == "vlm":
            assert request.media_bytes
            return OrganResponse("vlm", "未确认的描述")
        return await self.embed(request)

    def put(
        self,
        key: str,
        *,
        data: str | None = None,
        private: bool = False,
        note: InboxImageNote | None = None,
    ) -> InboxMessage:
        source = message(_PHOTO, route=replace(_PRIVATE if private else _GROUP, message_id=key))
        row = save(self.store, source)
        self.archive.save(row, _PHOTO, pixels(data or key), "image/png")
        if note:
            assert self.store.save_image_note(row.id, row.perception, 0, note)
        return row


@pytest.mark.parametrize("tier", [1, 2, 3])
async def test_scoped_history_is_resumable(tmp_path: Path, tier: ImageTier) -> None:
    archive = Archive(tmp_path)
    service = archive.service
    row = archive.put("first", data="same", note=_A)
    archive.put("copy", data="same")
    archive.put("other")
    archive.put("private", private=True)
    scope = row.conversation.language_scope_key(), row.perception.visibility
    request = ImageHistoryRequest(
        HistoryRequest(
            "selected", scope=scope, since=OBSERVED, before=OBSERVED + timedelta(seconds=1)
        ),
        tier,
        ("image",),
        ImageLimits(vector=2 if tier >= 2 else 0, recognition=2 if tier == 3 else 0),
    )
    preview = service.preview_image_history(request, _allow)
    assert (preview.eligible, preview.duplicate, preview.assets) == (3, 1, 2)
    assert preview.requests.vector == (2 if tier >= 2 else 0)
    assert not archive.calls and not service.work_page(_allow).total
    assert not service.image_history_jobs(_allow)
    assert not visible_text(archive.store)
    archive.put("after-review")
    job = await _start(service, preview)
    assert job.state == "running" and job.outstanding == 3
    service.recover_interrupted(archive.store, archive.clock)
    restored = ImageHistory(archive.worker, service.media)
    [paused] = restored.image_history_jobs(_allow)
    assert paused.state == "paused" and not restored.due()
    with pytest.raises(StaleWorkError):
        await restored.control_image_history(job.key, "resume", job.revision, _allow)
    await restored.control_image_history(job.key, "resume", paused.revision, _allow)
    result = await _drain(restored)
    assert result.state == "completed" and result.processed == 3
    assert result.attempts == request.limits
    assert len(archive.inputs) == request.limits.vector
    assert archive.calls.count("vlm") == request.limits.recognition
    assert _A.value in visible_text(archive.store)
    with archive.store.read_connection() as conn:
        assert [
            r[0] for r in conn.execute("SELECT row_id FROM memory_image_occurrences ORDER BY id")
        ] == ["1", "2", "3"]
        assert conn.execute("SELECT count(*) FROM inbox_image_vector_meta").fetchone()[0] == (
            3 if tier >= 2 else 0
        )
    page = restored.work_page(_allow, purpose="history", offset=1, limit=1)
    assert len(page.items) == 1 and page.stages["local"] == 3
    assert not restored.work_page(lambda _: False).total
    assert not restored.image_history_jobs(lambda _: False)


async def test_review_grants_selection_and_legacy_send(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    service = archive.service
    row = archive.put("stale", note=_A)
    sent = replace(
        message(),
        sender_id="100",
        route=replace(_GROUP, message_id="unknown"),
        components=(MessageComponent("image", 0),),
    )
    assert archive.store.add_delivered(sent, sender_name="助手")
    before = service.preview_image_history(_request(), _allow)
    assert before.unresolved == 1 and before.eligible == 1
    with pytest.raises(StaleWorkError):
        await _start(service, replace(before, tier=2))
    with pytest.raises(StaleWorkError):
        await _start(service, replace(before, reference="a" * 32))
    with pytest.raises(StaleWorkError):
        await _start(service, replace(before, eligible=2))
    assert archive.store.save_image_note(row.id, row.perception, 0, _B, expected_note=_A)
    with pytest.raises(StaleWorkError):
        await _start(service, before)
    assert not service.work_page(_allow).items
    preview = service.preview_image_history(_request(), _allow)
    archive.clock.advance(timedelta(minutes=11))
    with pytest.raises(StaleWorkError):
        await _start(service, preview)
    preview = service.preview_image_history(_request(2, ImageLimits(vector=1)), _allow)
    archive.generation = "2"
    with pytest.raises(StaleWorkError):
        await _start(service, preview)
    assert not archive.calls


async def test_provider_fallback_does_not_exceed_review(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    archive.put("one")
    archive.put("two")
    models: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        models.append(json.loads(request.content)["model"])
        return httpx.Response(503, json={"error": {"message": "test"}})

    provider = EmbeddingOrgan(
        "image_embedding",
        [
            image_embedding_route(identifier=key, base_url=f"https://{key}.invalid")
            for key in ("first", "fallback")
        ],
        KeyResolver(tmp_path / "empty-fixture"),
        clock=archive.clock,
        transport=httpx.MockTransport(respond),
    )
    archive.organ = provider
    service = ImageHistory(archive.worker, replace(archive.service.media, call=provider.process))
    preview = service.preview_image_history(_request(2, ImageLimits(vector=1)), _allow)
    await _start(service, preview)
    result = await _drain(service)
    assert models == ["first"]
    assert result.attempts.vector == 1 and result.failed == 2
    assert service.work_page(_allow, state="failed").total == 2
    assert not any(item.retryable for item in service.work_page(_allow).items)


async def test_cancellation_fences_inflight_publication(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    archive.put("first", note=_A)
    archive.put("later")
    started = asyncio.Event()
    finish = asyncio.Event()

    async def block(request: OrganRequest) -> OrganResponse:
        response = await archive.call(request)
        started.set()
        await finish.wait()
        return response

    service = ImageHistory(archive.worker, replace(archive.service.media, call=block))
    job = await _start(
        service, service.preview_image_history(_request(2, ImageLimits(vector=2)), _allow)
    )
    work = asyncio.create_task(service.run_slice())
    await asyncio.wait_for(started.wait(), 5)
    cancelled = await service.control_image_history(job.key, "cancel", job.revision, _allow)
    finish.set()
    await work
    assert cancelled.state == "cancelled" and cancelled.attempts.vector == 1
    assert visible_text(archive.store) == [_A.value]
    with archive.store.read_connection() as conn:
        assert not conn.execute("SELECT 1 FROM inbox_image_vectors").fetchone()
    with pytest.raises(StaleWorkError):
        await service.control_image_history(job.key, "resume", cancelled.revision, _allow)


async def test_reviewed_window_runs_only_under_d516(rig: Rig, harness: Harness) -> None:
    rig.runner.config = rig.runner.config.model_copy(
        update={"image_paid_compensation_enabled": True}
    )
    rig.add("picture", _TEXT, image=True)
    row = rig.inbox.get_messages_by_ids([1])[1]
    files = InboxMediaFiles(rig.path.parent / "images", 4096)
    archive = InboxMediaArchive(
        rig.path, files.directory, rig.clock, max_bytes=4096, total_bytes=8192, retention_days=30
    )
    archive.save(row, row.perception.attachments[0], pixels("photo"), "image/png")
    assert rig.inbox.save_image_note(1, row.perception, 0, InboxImageNote("vlm_direct", _CAPTION))
    source = ImageMemorySource(rig.inbox, lambda _: True, lambda _: True, files=files)
    worker = ImageMemoryWork(source, rig.runner.config, rig.clock, rig.source)
    service = ImageHistory(worker, HistoryMedia(source, VisionConfig(), routes=lambda _: True))
    rig.runner.image_source = source
    rig.runner.image_history = service
    preview = service.preview_image_history(_request(3, ImageLimits(summary=1)), _allow)
    assert preview.requests.summary == 1 and not preview.requests.recognition
    await _start(service, preview)
    cursor = rig.index.summary_reference(rig.scope)[0]
    job = await _drain(service)
    assert job.outstanding == 1 and job.attempts == ImageLimits()
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert _CAPTION in json.loads(request.content)["messages"][-1]["content"]
        return _result(_proposal(_NAME, image="0"))

    gateway = _gateway(harness, respond)
    result = await rig.runner.run(gateway.call, _PREFERENCE)
    assert result.completed and len(calls) == 1
    [job] = service.image_history_jobs(_allow)
    assert job.state == "completed" and job.attempts == ImageLimits(summary=1)
    assert rig.index.summary_reference(rig.scope)[0] == cursor
    with rig.inbox.read_connection() as conn:
        assert conn.execute("SELECT 1 FROM memory_image_links WHERE target_type='fact'").fetchone()


async def test_core_history_is_explicit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(ASKED)) as replay:
        host = replay.core.heartbeat
        service = host.image_history
        settings = host.session_settings
        assert service and settings
        source = message(
            _PHOTO, route=replace(_GROUP, account_id=str(ACCOUNT), recipient_id=str(GROUP))
        )
        scope = ConversationKey.from_perception(source).language_scope_key()
        await settings.set_learning_enabled(scope, False)
        row = save(service.store, source)
        archive = InboxMediaArchive(
            service.store.db_path,
            tmp_path / "images",
            host._clock,
            max_bytes=4096,
            total_bytes=8192,
            retention_days=30,
        )
        archive.save(row, _PHOTO, pixels("core"), "image/png")
        await settings.set_learning_enabled(scope, True)
        assert not service.due() and not service.work_page(_allow).total
        await _start(service, service.preview_image_history(_request(), _allow))
        start_image_work(host)
        task = host._image_lifecycle.current
        assert task
        await task
        assert service.image_history_jobs(_allow)[0].processed == 1
        assert not replay.learning_requests


async def test_many_pages_preserve_failures_and_require_reviewed_retries(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    for i in range(35):
        archive.put(str(i), data="same" if i > 1 else str(i))
    blocked = True

    async def reject_once(request: OrganRequest) -> OrganResponse:
        nonlocal blocked
        if blocked:
            blocked = False
            raise BudgetExceededError(request.organ_id, "test")
        return await archive.call(request)

    service = ImageHistory(archive.worker, replace(archive.service.media, call=reject_once))
    preview = service.preview_image_history(_request(2, ImageLimits(vector=4)), _allow)
    assert preview.eligible == 35 and preview.requests.vector == 3
    await _start(service, preview)
    result = await _drain(service)
    assert result.processed == 34 and result.deferred == 1 and result.attempts.vector == 2
    [item] = service.work_page(_allow, state="deferred").items
    assert item.reason == "budget" and item.retryable and item.attempts == 0
    with pytest.raises(StaleWorkError):
        await service.resume_work(item.key, item.revision, item.remaining + 1, _allow)
    with pytest.raises(KeyError):
        await service.resume_work(item.key, item.revision, item.remaining, lambda _: False)
    await service.resume_work(item.key, item.revision, item.remaining, _allow)
    with pytest.raises(StaleWorkError):
        await service.resume_work(item.key, item.revision, item.remaining, _allow)
    result = await _drain(service)
    assert result.processed == 35 and result.attempts.vector == 3


async def test_missing_bytes_sibling_revocation_and_correction(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    service = archive.service
    row = archive.put("first", note=_A)
    archive.put("second", note=_B)
    with archive.store.write_tx("test.evict") as conn:
        conn.execute("UPDATE inbox_media_assets SET available=0")
    preview = service.preview_image_history(_request(), _allow)
    assert preview.unavailable == 2 and preview.eligible == 2
    await _start(service, preview)
    result = await _drain(service)
    assert result.processed == 2 and visible_text(archive.store) == [_A.value, _B.value]
    assert archive.store.save_image_note(row.id, row.perception, 0, _B, expected_note=_A)
    second = service.preview_image_history(_request(), _allow)
    await _start(service, second)
    with archive.store.write_tx("test.correct") as conn:
        maintenance = _maintenance(conn)
        maintenance.edit_observation(1, "用户核正", maintenance.revision(1), correction=1)
    result = await _drain(service)
    assert result.processed == 1 and result.excluded == 1
    assert visible_text(archive.store) == [_B.value, "用户核正"]
    with archive.store.write_tx("test.remove") as conn:
        _change(_maintenance(conn), ImageSelection("occurrence", (1,)), "remove")
    current = service.preview_image_history(_request(), _allow)
    assert current.eligible == 1 and current.excluded == 1
    await _start(service, current)
    with archive.store.write_tx("test.remove-last") as conn:
        _change(_maintenance(conn), ImageSelection("occurrence", (2,)), "remove")
        assert not conn.execute(
            "SELECT 1 FROM memory_image_history_jobs WHERE state='running'"
        ).fetchone()
    assert not service.image_history_jobs(_allow)


async def test_pause_during_dispatch_and_grant_reversal(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    row = archive.put("old")
    start = asyncio.Event()
    release = asyncio.Event()

    async def slow(request: OrganRequest) -> OrganResponse:
        result = await archive.call(request)
        start.set()
        await release.wait()
        return result

    service = ImageHistory(archive.worker, replace(archive.service.media, call=slow))
    job = await _start(
        service, service.preview_image_history(_request(3, ImageLimits(recognition=2)), _allow)
    )
    work = asyncio.create_task(service.run_slice())
    await asyncio.wait_for(start.wait(), 5)
    paused = await service.control_image_history(job.key, "pause", job.revision, _allow)
    release.set()
    await work
    assert paused.attempts.recognition == 1 and not visible_text(archive.store)
    with archive.store.write_tx("test.revoke") as conn:
        revoke_acquisition(conn, row.conversation.language_scope_key())
    await service.control_image_history(job.key, "resume", paused.revision, _allow)
    result = await _drain(service)
    assert result.excluded == 1 and result.attempts.recognition == 1 and archive.calls == ["vlm"]
    assert not visible_text(archive.store)


async def test_insufficient_route_and_legacy_note_are_reported(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    archive.put("legacy", note=InboxImageNote("vlm", "旧说明"))
    archive.put("another")
    service = ImageHistory(archive.worker, replace(archive.service.media, routes=lambda _: False))
    preview = service.preview_image_history(_request(3, ImageLimits(2, 2, 2)), _allow)
    assert preview.cost == 0 and preview.requests == ImageLimits()
    assert preview.blocked == {"vector_route": 2, "recognition_legacy": 1, "recognition_route": 1}
    await _start(service, preview)
    assert (await _drain(service)).processed == 2 and not visible_text(archive.store)
    assert not archive.calls
    preview = archive.service.preview_image_history(_request(3), _allow)
    assert preview.blocked["vector_limit"] == 2 and preview.blocked["recognition_limit"] == 1


async def test_full_scope_is_rechecked_before_page_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = Archive(tmp_path)
    service = archive.service
    for i in range(33):
        archive.put(str(i), data="shared")
    preview = service.preview_image_history(_request(), _allow)
    real = history.stage

    def revoke_after_first(
        conn: Connection, key: str, offset: int, page: Sequence[history.Position], now: datetime
    ) -> None:
        real(conn, key, offset, page, now)
        if not offset:
            revoke_acquisition(conn, page[0].witness.location.owner_key)

    monkeypatch.setattr(history, "stage", revoke_after_first)
    with pytest.raises(StaleWorkError):
        await _start(service, preview)
    with archive.store.read_connection() as conn:
        for table in (
            "memory_image_work",
            "memory_image_history_jobs",
            "memory_image_history_positions",
        ):
            assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()


@pytest.mark.parametrize(
    "changed", ["vlm", "memory", "summarizer", "force_stream", "send_temperature"]
)
async def test_processor_identity_survives_restart_but_not_route_change(
    tmp_path: Path, changed: str
) -> None:
    archive = Archive(tmp_path)
    archive.put("review")
    names = ["vlm", "memory" if changed == "memory" else "summarizer", "replyer"]

    def restart(update: str = "") -> ImageHistory:
        runtime = ModelRuntime(OrganBus(), KeyResolver(tmp_path / "unused", {}), fake_organs=True)
        config = ModelsConfig.model_validate(
            {
                "providers": [{"name": "local", "protocol": "openai", "max_retry": 0}],
                "models": [
                    {
                        "name": name,
                        "identifier": name + ("-changed" if name == update else ""),
                        "provider": "local",
                        "vision": name == "vlm",
                        "temperature": 0,
                        "force_stream": name == "vlm" and update == "force_stream",
                        "send_temperature": not (name == "vlm" and update == "send_temperature"),
                    }
                    for name in names
                ],
                "organs": {name: {"models": [name]} for name in names},
            }
        )
        prepared = runtime.prepare(config)
        assert not runtime.image_processors[1]
        runtime.apply(prepared)
        media = replace(archive.service.media, interpretation=lambda: runtime.image_processors[1])
        return ImageHistory(archive.worker, media)

    original = restart()
    reviewed = original.preview_image_history(_request(3, ImageLimits(recognition=1)), _allow)
    await _start(original, reviewed)
    original.recover_interrupted(archive.store, archive.clock)
    other = restart(changed)
    [job] = other.image_history_jobs(_allow)
    assert job.state == "paused"
    with pytest.raises(StaleWorkError):
        await other.control_image_history(job.key, "resume", job.revision, _allow)
    assert not archive.calls
    restored = restart("replyer")
    await restored.control_image_history(job.key, "resume", job.revision, _allow)
    assert (await _drain(restored)).processed == 1 and archive.calls == ["vlm"]
