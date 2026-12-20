"""心跳后台自动建索引：假器官、手动时钟，不联网（D125）。"""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, IndexingConfig, LanguageConfig, ManualClock
from aureus.common.sqlite import open_connection
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.core.model_runtime import EmbeddingSpaces, ModelRuntime
from aureus.heartbeat import (
    Heartbeat,
    MediaReference,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
    background_tasks,
)
from aureus.heartbeat.background_tasks import IndexSupervisor
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.identity import Identity
from aureus.memory import (
    EmojiStore,
    ExpressionVectorIndex,
    LanguageContent,
    LanguageKind,
    LanguageStore,
)
from aureus.memory.language import LanguagePackageRow
from aureus.organs import (
    LOCAL_EXPRESSION_EMBEDDING,
    KeyResolver,
    OrganBus,
    OrganCallError,
    OrganRequest,
    OrganResponse,
)
from aureus.safety import (
    BudgetExceededError,
    EmergencyStop,
    EnergyDepletedError,
    LedgerUnavailableError,
    PermissionChecker,
    PermissionDeniedError,
)
from aureus.timeline import TimelineDatabase
from tests.heartbeat.test_emoji_selection import synthetic_emoji

START = datetime(2026, 11, 25, tzinfo=UTC)
SPACE = "synthetic-expression-space"
TEXT_SPACE = "synthetic-text-space"
IMAGE_SPACE = "synthetic-image-space"
PNG = b"\x89PNG\r\n\x1a\n"


def make_identity() -> Identity:
    return Identity.model_validate(
        {
            "facts": {"name": "小绿", "birthday": "2008-01-01"},
            "user": {"name": "阿明"},
            "persona": {"immutable": "温和。"},
        }
    )


def image_message(group: str, name: str, *files: str) -> Perception:
    """一条只带图片附件的合成入站消息。"""
    return Perception(
        "qq",
        "bot",
        "图片",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", group, name),
        attachments=tuple(MediaReference("image", file_id) for file_id in files),
    )


def retry_rows(path: Path) -> list[tuple[int, str, int, str, str]]:
    """读取图片回填的退避记录，按附件地址排序。"""
    with closing(open_connection(path)) as connection:
        return [
            (
                row["message_id"],
                row["attachment"],
                row["attempts"],
                row["retry_after"],
                row["reason"],
            )
            for row in connection.execute("SELECT * FROM inbox_image_retries ORDER BY attachment")
        ]


class FakeEmbeddings:
    """按器官返回合成向量；可以拒绝、也可以在某一批之前停下等测试放行。"""

    def __init__(self) -> None:
        self.requests: list[OrganRequest] = []
        self.reject: Exception | None = None
        self.expression_space = SPACE
        self.text_space = TEXT_SPACE
        self.image_space = IMAGE_SPACE
        self.gate_at: int | None = None
        self.gate = asyncio.Event()
        self.reached = asyncio.Event()

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        if self.gate_at is not None and len(self.requests) >= self.gate_at:
            self.reached.set()
            await self.gate.wait()
        if self.reject is not None:
            raise self.reject
        inputs = request.embedding_inputs
        if request.organ_id == LOCAL_EXPRESSION_EMBEDDING:
            space = request.embedding_space or self.expression_space
            return OrganResponse(
                request.organ_id,
                "",
                metadata={"embedding_space": space},
                embeddings=tuple((1.0, float(index)) for index in range(len(inputs))),
            )
        if request.organ_id == "text_embedding":
            return OrganResponse(
                request.organ_id,
                "",
                metadata={"embedding_space": self.text_space},
                embeddings=tuple((1.0, 0.0) for _ in inputs),
            )
        if request.organ_id == "image_embedding":
            return OrganResponse(
                request.organ_id,
                "",
                metadata={"embedding_space": self.image_space},
                embeddings=((1.0, 0.0),) * len(inputs),
            )
        raise AssertionError(f"没有为器官 {request.organ_id} 准备合成向量")


class Harness:
    """一个只装了需要部分的真心跳；不接通道，只驱动后台构建。"""

    def __init__(
        self,
        tmp_path: Path,
        *,
        expressions: int = 0,
        language: bool = False,
        emoji: int = 0,
        inbox: bool = False,
        indexing: IndexingConfig | None = None,
        config: HeartbeatConfig | None = None,
        wake: bool = True,
    ) -> None:
        self.clock = ManualClock(START)
        self.database = tmp_path / "aureus.db"
        self.timeline = TimelineDatabase(self.database, self.clock)
        self.timeline.open()
        self.call = FakeEmbeddings()
        self.language: LanguageStore | None = None
        self.expression_index: ExpressionVectorIndex | None = None
        if expressions or language:
            self.language = LanguageStore(self.database)
            self.language.open()
            for number in range(expressions):
                self.language.add_entry(
                    LanguageKind.EXPRESSION,
                    LanguageContent(f"说法{number:02}", f"场景{number:02}"),
                )
            self.expression_index = ExpressionVectorIndex(self.database)
        self.emoji_store: EmojiStore | None = None
        if emoji:
            self.emoji_store = EmojiStore(self.database, tmp_path / "media", self.clock)
            self.emoji_store.open()
            for number in range(emoji):
                self.emoji_store.collect(
                    synthetic_emoji(f"#{number:06x}"), description=f"表情{number:02}", register=True
                )
        self.inbox = InboxStore(self.database, self.clock) if inbox else None
        self.stop = EmergencyStop(tmp_path / "halt.json", self.clock)
        self.heartbeat = Heartbeat(
            clock=self.clock,
            timeline=self.timeline,
            organs=self.call,
            identity=make_identity(),
            config=config
            or HeartbeatConfig(qq_emoji_maintenance_enabled=False, split_reply_enabled=False),
            indexing=indexing or IndexingConfig(batch_size=2, interval_seconds=0),
            permissions=PermissionChecker(self.stop),
            emergency_stop=self.stop,
            timezone=UTC,
            language=self.language,
            language_config=LanguageConfig(),
            expression_index=self.expression_index,
            emoji_store=self.emoji_store,
            inbox_store=self.inbox,
        )
        if wake:
            self.heartbeat.wake_up()

    def coverage(self, space: str = SPACE) -> tuple[int, int]:
        assert self.language is not None and self.expression_index is not None
        return self.expression_index.coverage(self.language, space, frozenset())

    async def beat_and_wait(self) -> None:
        await self.heartbeat.beat()
        task = self.heartbeat._index_lifecycle.current
        if task is not None:
            await task


def _runtime(tmp_path: Path) -> ModelRuntime:
    runtime = ModelRuntime(
        OrganBus(), KeyResolver(tmp_path / "absent.env", environ={}), fake_organs=False
    )
    runtime.embedding_spaces = EmbeddingSpaces(
        expression=SPACE, text=((1, TEXT_SPACE),), image=((1, IMAGE_SPACE),)
    )
    return runtime


@pytest.mark.asyncio
async def test_auto_builder_starts_when_embedding_available(tmp_path: Path) -> None:
    """文本嵌入路线可用时自动按批建到完成，进度从部分变为完整（验收 1、6）。"""
    harness = Harness(tmp_path, expressions=5)
    harness.call.gate_at = 2
    harness.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    await harness.heartbeat.beat()
    task = harness.heartbeat._index_lifecycle.current
    assert task is not None
    await asyncio.wait_for(harness.call.reached.wait(), timeout=5)
    progress = EmbeddingProgress(
        _runtime(tmp_path),
        expression_enabled=True,
        language=harness.language,
        expression_index=harness.expression_index,
    )
    partial = await progress.read("text_embedding")
    assert partial is not None
    assert (
        partial[0].kind,
        partial[0].state,
        partial[0].established,
        partial[0].eligible,
    ) == ("expression", "missing", 0, 5)
    with closing(open_connection(harness.database)) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM expression_runtime_versions "
                "WHERE space = ? AND state = 'staging'",
                (SPACE,),
            ).fetchone()[0]
            == 1
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM expression_runtime_versions "
                "WHERE space = ? AND state = 'published'",
                (SPACE,),
            ).fetchone()[0]
            == 0
        )
    harness.call.gate.set()
    await task
    complete = await progress.read("text_embedding")
    assert complete is not None
    assert (complete[0].state, complete[0].established, complete[0].eligible) == (
        "complete",
        5,
        5,
    )
    with closing(open_connection(harness.database)) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM expression_runtime_versions "
                "WHERE space = ? AND state = 'published'",
                (SPACE,),
            ).fetchone()[0]
            == 1
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM expression_runtime_versions "
                "WHERE space = ? AND state = 'staging'",
                (SPACE,),
            ).fetchone()[0]
            == 0
        )
    assert [len(request.embedding_inputs) for request in harness.call.requests] == [2, 2, 1]


@pytest.mark.asyncio
async def test_auto_builder_indexes_global_corpus_after_source_route_changes(
    tmp_path: Path,
) -> None:
    """群路由关闭不影响全局语料补建；候选与覆盖未重新按群计算。"""
    harness = Harness(tmp_path, language=True, inbox=True)
    assert harness.language is not None and harness.inbox is not None
    scope = ConversationKey("qq", "bot", "group", "group-1").language_scope_key()

    def add_package(text: str) -> None:
        assert harness.language is not None
        package = LanguagePackageRow(
            LanguageContent(text, "测试"), 1, "来源", json.dumps({"style": text, "checked": True})
        )
        harness.language.save_package(LanguageKind.EXPRESSION, [package])
        harness.language.package_scope(
            LanguageKind.EXPRESSION, f"package:{package.digest}", [scope], confirm=True
        )

    add_package("限范围表达一")
    harness.inbox.add(
        Perception(
            "qq",
            "member",
            "你好",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "group-1", "m1"),
        )
    )
    harness.heartbeat.set_inbox_route_filter(lambda key: key.recipient_id == "group-1")
    harness.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    await harness.beat_and_wait()
    assert harness.expression_index is not None
    assert harness.expression_index.coverage(harness.language, SPACE, frozenset({scope})) == (1, 1)

    add_package("限范围表达二")
    harness.heartbeat.set_inbox_route_filter(lambda _key: False)
    before = len(harness.call.requests)
    await harness.beat_and_wait()
    assert len(harness.call.requests) == before + 1
    assert harness.expression_index.coverage(harness.language, SPACE, frozenset({scope})) == (2, 2)


@pytest.mark.asyncio
async def test_emoji_cache_prebuild_reaches_complete(tmp_path: Path) -> None:
    """文本嵌入可用时按批预建表情描述缓存，直到覆盖全部可发送表情（验收 1、6）。"""
    harness = Harness(tmp_path, emoji=3)
    harness.call.gate_at = 2
    harness.heartbeat.update_available_organs(
        frozenset({"text_embedding"}), text_spaces=((1, TEXT_SPACE),)
    )
    await harness.heartbeat.beat()
    task = harness.heartbeat._index_lifecycle.current
    assert task is not None
    await asyncio.wait_for(harness.call.reached.wait(), timeout=5)
    selector = harness.heartbeat.emoji_selector
    assert selector is not None
    assert harness.emoji_store
    progress = EmbeddingProgress(
        _runtime(tmp_path), emoji_selector=selector, emoji_store=harness.emoji_store
    )
    partial = await progress.read("text_embedding")
    assert partial is not None
    [emoji] = [item for item in partial if item.kind == "emoji_content"]
    assert (emoji.state, emoji.established, emoji.eligible) == ("partial", 2, 3)
    harness.call.gate.set()
    await task
    assert harness.emoji_store.vector_coverage("tag", "content", TEXT_SPACE) == (3, 3)
    assert [len(request.embedding_inputs) for request in harness.call.requests] == [2, 1]


@pytest.mark.asyncio
async def test_auto_builder_rebuilds_after_embedding_space_change(tmp_path: Path) -> None:
    """模型换了空间后丢弃旧空间结果，从新空间重建（行为细则 5）。"""
    harness = Harness(tmp_path, expressions=3, emoji=2)
    harness.heartbeat.update_available_organs(
        frozenset({"text_embedding"}),
        expression_space=SPACE,
        text_spaces=((1, TEXT_SPACE),),
    )
    await harness.beat_and_wait()
    assert harness.coverage() == (3, 3)
    selector = harness.heartbeat.emoji_selector
    assert selector is not None
    assert harness.emoji_store
    assert harness.emoji_store.vector_coverage("tag", "content", TEXT_SPACE) == (2, 2)

    harness.call.expression_space = "new-expression-space"
    harness.call.text_space = "new-text-space"
    harness.heartbeat.update_available_organs(
        frozenset({"text_embedding"}),
        expression_space="new-expression-space",
        text_spaces=((1, "new-text-space"),),
    )
    await harness.beat_and_wait()
    assert harness.coverage("new-expression-space") == (3, 3)
    assert harness.emoji_store.vector_coverage("tag", "content", "new-text-space") == (2, 2)
    assert harness.emoji_store.vector_coverage("tag", "content", TEXT_SPACE) == (0, 2)


@pytest.mark.asyncio
async def test_image_backfill_indexes_existing_unindexed_images(tmp_path: Path) -> None:
    """图片嵌入可用时回填已收到但未建索引的图片，只处理当前获准会话（验收 2、6）。"""
    harness = Harness(tmp_path, inbox=True)
    assert harness.inbox is not None
    harness.call.gate_at = 2

    def message(group: str, name: str, *files: str) -> Perception:
        return Perception(
            "qq",
            "bot",
            "图片",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", group, name),
            attachments=tuple(MediaReference("image", file_id) for file_id in files),
        )

    harness.inbox.add(message("group-1", "m1", "file-1", "file-2"))
    harness.inbox.add(message("group-2", "m2", "file-3"))
    images = InboxImageIndex(harness.database, harness.call.call, lambda: True)

    async def read(perception: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return attachment.file_id.encode(), "image/png"

    harness.heartbeat.set_inbox_route_filter(lambda key: key.recipient_id == "group-1")
    harness.heartbeat.set_inbox_attachment_reader(read)
    harness.heartbeat.set_inbox_image_indexer(images)
    await harness.heartbeat.beat()
    task = harness.heartbeat._index_lifecycle.current
    assert task is not None
    await asyncio.wait_for(harness.call.reached.wait(), timeout=5)
    progress = EmbeddingProgress(
        _runtime(tmp_path),
        images=images,
        allows_conversation=lambda key: key.recipient_id == "group-1",
    )
    partial = await progress.read("image_embedding")
    assert partial is not None
    assert (partial[0].state, partial[0].established, partial[0].eligible) == (
        "partial",
        1,
        2,
    )
    harness.call.gate.set()
    await task
    complete = await progress.read("image_embedding")
    assert complete is not None
    assert (complete[0].state, complete[0].established, complete[0].eligible) == (
        "complete",
        2,
        2,
    )

    with closing(open_connection(harness.database)) as connection:
        rows = connection.execute(
            "SELECT attachment FROM inbox_image_vectors ORDER BY attachment"
        ).fetchall()
    assert [row[0] for row in rows] == ["file-1", "file-2"]
    assert [request.organ_id for request in harness.call.requests] == [
        "image_embedding",
        "image_embedding",
    ]


@pytest.mark.asyncio
async def test_image_backfill_marks_unreadable_and_backs_off(tmp_path: Path) -> None:
    """读不到的附件写入退避记录，退避期内不再读取；到期重试并延长（D151）。"""
    harness = Harness(tmp_path, inbox=True)
    assert harness.inbox is not None
    store = harness.inbox
    message = store.add(image_message("group-1", "m1", "file-1"))
    assert message is not None
    clock = ManualClock(START)
    images = InboxImageIndex(harness.database, harness.call.call, lambda: True, clock=clock)
    reads: list[str] = []

    async def read(perception: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        reads.append(attachment.file_id)
        return None

    async def backfill() -> None:
        await images.backfill_batch(store, read, lambda _key: True, 5)

    await backfill()
    assert reads == ["file-1"]
    assert retry_rows(harness.database) == [
        (
            message.id,
            "file-1",
            1,
            (START + timedelta(minutes=30)).isoformat(timespec="microseconds"),
            "读取附件失败",
        )
    ]

    await backfill()
    assert reads == ["file-1"]

    clock.advance(timedelta(minutes=30))
    await backfill()
    assert reads == ["file-1", "file-1"]
    assert retry_rows(harness.database)[0][2:] == (
        2,
        (START + timedelta(minutes=90)).isoformat(timespec="microseconds"),
        "读取附件失败",
    )

    clock.advance(timedelta(minutes=59))
    await backfill()
    assert len(reads) == 2
    clock.advance(timedelta(minutes=1))
    await backfill()
    assert len(reads) == 3
    assert retry_rows(harness.database)[0][2:] == (
        3,
        (START + timedelta(minutes=210)).isoformat(timespec="microseconds"),
        "读取附件失败",
    )


def test_image_backfill_backoff_caps_at_one_day(tmp_path: Path) -> None:
    """同一附件连续失败时，退避从 30 分钟翻倍并在 24 小时封顶（D151）。"""
    harness = Harness(tmp_path, inbox=True)
    assert harness.inbox is not None
    message = harness.inbox.add(image_message("group-1", "m1", "file-1"))
    assert message is not None
    images = InboxImageIndex(harness.database, harness.call.call, lambda: True)

    for _ in range(8):
        images._mark_retry(message.id, "file-1", "读取附件失败", START)

    [row] = retry_rows(harness.database)
    assert row[2] == 8
    assert row[3] == (START + timedelta(hours=24)).isoformat(timespec="microseconds")


@pytest.mark.asyncio
async def test_image_backfill_removes_retry_after_success(tmp_path: Path) -> None:
    """退避到期后重新读到并写入成功时，退避记录被删除（D151）。"""
    harness = Harness(tmp_path, inbox=True)
    assert harness.inbox is not None
    store = harness.inbox
    assert store.add(image_message("group-1", "m1", "file-1")) is not None
    clock = ManualClock(START)
    images = InboxImageIndex(harness.database, harness.call.call, lambda: True, clock=clock)
    available = False

    async def read(perception: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        if not available:
            return None
        return attachment.file_id.encode(), "image/png"

    await images.backfill_batch(store, read, lambda _key: True, 5)
    assert [row[1] for row in retry_rows(harness.database)] == ["file-1"]

    available = True
    clock.advance(timedelta(minutes=30))
    more, written = await images.backfill_batch(store, read, lambda _key: True, 5)

    assert (more, written) == (True, True)
    assert retry_rows(harness.database) == []
    with closing(open_connection(harness.database)) as connection:
        stored = connection.execute("SELECT attachment FROM inbox_image_vectors").fetchall()
    assert [row[0] for row in stored] == ["file-1"]


@pytest.mark.asyncio
async def test_image_backfill_reaches_readable_after_unreadable(tmp_path: Path) -> None:
    """前面的附件读不到也不挡住后面的可读图片，同一批继续写入（D151）。"""
    harness = Harness(tmp_path, inbox=True)
    assert harness.inbox is not None
    harness.inbox.add(image_message("group-1", "m1", "file-1", "file-2"))
    images = InboxImageIndex(harness.database, harness.call.call, lambda: True)

    async def read(perception: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        if attachment.file_id == "file-1":
            return None
        return attachment.file_id.encode(), "image/png"

    more, written = await images.backfill_batch(harness.inbox, read, lambda _key: True, 1)

    assert (more, written) == (True, True)
    with closing(open_connection(harness.database)) as connection:
        stored = connection.execute("SELECT attachment FROM inbox_image_vectors").fetchall()
    assert [row[0] for row in stored] == ["file-2"]
    assert [row[1] for row in retry_rows(harness.database)] == ["file-1"]


@pytest.mark.asyncio
async def test_image_backfill_no_progress_returns_no_more(tmp_path: Path) -> None:
    """全部读不到时本批不写任何向量，返回没有更多可做，构建器不再空转（D151）。"""
    harness = Harness(tmp_path, inbox=True)
    assert harness.inbox is not None
    for name, file_id in (("m1", "file-1"), ("m2", "file-2"), ("m3", "file-3")):
        assert harness.inbox.add(image_message("group-1", name, file_id)) is not None
    images = InboxImageIndex(harness.database, harness.call.call, lambda: True)
    reads: list[str] = []

    async def read(perception: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        reads.append(attachment.file_id)
        return None

    more, written = await images.backfill_batch(harness.inbox, read, lambda _key: True, 2)

    assert (more, written) == (False, False)
    assert reads == ["file-1", "file-2", "file-3"]
    assert harness.call.requests == []
    assert [row[1] for row in retry_rows(harness.database)] == ["file-1", "file-2", "file-3"]


@pytest.mark.asyncio
async def test_image_backfill_stops_after_circuit_skip(tmp_path: Path) -> None:
    """模型熔断时本批立即停下，返回（没有更多，是否已写入），不抛到心跳（D150、D151）。"""
    harness = Harness(tmp_path, inbox=True)
    assert harness.inbox is not None
    harness.call.reject = OrganCallError(
        "image_embedding", ["模型熔断冷却中"], skipped_by_circuit=True
    )
    harness.inbox.add(image_message("group-1", "m1", "file-1", "file-2", "file-3"))
    images = InboxImageIndex(harness.database, harness.call.call, lambda: True)

    async def read(perception: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return attachment.file_id.encode(), "image/png"

    more, written = await images.backfill_batch(harness.inbox, read, lambda _key: True, 5)

    assert (more, written) == (False, False)
    assert [request.organ_id for request in harness.call.requests] == ["image_embedding"]
    with closing(open_connection(harness.database)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM inbox_image_vectors").fetchone()[0] == 0

    partial = Harness(tmp_path / "partial", inbox=True)
    assert partial.inbox is not None
    partial.inbox.add(image_message("group-1", "m1", "file-1", "file-2"))
    succeed_once = partial.call.call

    async def call(request: OrganRequest) -> OrganResponse:
        if partial.call.requests:
            raise OrganCallError("image_embedding", ["模型熔断冷却中"], skipped_by_circuit=True)
        return await succeed_once(request)

    images = InboxImageIndex(partial.database, call, lambda: True)
    more, written = await images.backfill_batch(partial.inbox, read, lambda _key: True, 5)

    assert (more, written) == (False, True)
    with closing(open_connection(partial.database)) as connection:
        stored = connection.execute("SELECT attachment FROM inbox_image_vectors").fetchall()
    assert [row[0] for row in stored] == ["file-1"]


@pytest.mark.asyncio
async def test_external_stop_cancels_active_indexing_until_resumed(tmp_path: Path) -> None:
    harness = Harness(tmp_path, expressions=4)
    harness.call.gate_at = 2
    harness.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    await harness.heartbeat.beat()
    task = harness.heartbeat._index_lifecycle.current
    assert task is not None
    await asyncio.wait_for(harness.call.reached.wait(), timeout=5)
    assert harness.stop.engage("外部急停")
    await harness.heartbeat.beat()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, timeout=3)
    assert not harness.stop.engage("重复急停")
    await harness.heartbeat.beat()
    assert harness.coverage() == (0, 4)
    assert len(harness.call.requests) == 2
    harness.call.gate.set()
    assert harness.stop.release()
    await harness.beat_and_wait()
    assert harness.coverage() == (4, 4)


@pytest.mark.asyncio
async def test_auto_builder_stops_on_halt_and_model_removal(tmp_path: Path) -> None:
    """急停和模型移除立即停下，未提交批次清理，不暴露半成品（D284）。"""
    halted = Harness(tmp_path / "halted", expressions=4)
    halted.call.gate_at = 2
    halted.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    await halted.heartbeat.beat()
    task = halted.heartbeat._index_lifecycle.current
    assert task is not None
    await asyncio.wait_for(halted.call.reached.wait(), timeout=5)
    assert halted.coverage() == (0, 4)
    halted.heartbeat.halt("测试急停")
    with pytest.raises(asyncio.CancelledError):
        await task
    assert halted.coverage() == (0, 4)
    with closing(open_connection(halted.database)) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM expression_runtime_versions WHERE state = 'staging'"
            ).fetchone()[0]
            == 0
        )
    await halted.heartbeat.beat()
    assert halted.heartbeat._index_lifecycle.current is None
    assert len(halted.call.requests) == 2

    removed = Harness(tmp_path / "removed", expressions=4)
    removed.call.gate_at = 2
    removed.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    await removed.heartbeat.beat()
    task = removed.heartbeat._index_lifecycle.current
    assert task is not None
    await asyncio.wait_for(removed.call.reached.wait(), timeout=5)
    removed.heartbeat.update_available_organs(frozenset(), expression_space=None)
    with pytest.raises(asyncio.CancelledError):
        await task
    assert removed.coverage() == (0, 4)
    with closing(open_connection(removed.database)) as connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM expression_runtime_versions WHERE state = 'staging'"
            ).fetchone()[0]
            == 0
        )
    await removed.heartbeat.beat()
    assert removed.heartbeat._index_lifecycle.current is None
    assert len(removed.call.requests) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rejection",
    [
        BudgetExceededError(LOCAL_EXPRESSION_EMBEDDING, "本月额度用完"),
        EnergyDepletedError(LOCAL_EXPRESSION_EMBEDDING, "今天可选额度用完"),
    ],
)
async def test_auto_builder_respects_budget_and_energy(
    tmp_path: Path, rejection: Exception
) -> None:
    """网关拒绝时暂停；条件恢复后从原处继续（验收 4）。"""
    harness = Harness(tmp_path, expressions=3)
    harness.call.reject = rejection
    harness.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    await harness.beat_and_wait()
    assert harness.coverage() == (0, 3)
    harness.call.reject = None
    await harness.beat_and_wait()
    assert harness.coverage() == (0, 3)
    harness.clock.advance(timedelta(seconds=300))
    await harness.beat_and_wait()
    assert harness.coverage() == (3, 3)


@pytest.mark.asyncio
async def test_auto_build_disabled_falls_back_to_on_demand(tmp_path: Path) -> None:
    """关掉总开关后不启动后台任务，回复后的按需补建照常工作（验收 5）。"""
    harness = Harness(
        tmp_path,
        expressions=3,
        indexing=IndexingConfig(auto_build_enabled=False, batch_size=2, interval_seconds=0),
    )
    harness.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    await harness.heartbeat.beat()
    assert harness.heartbeat._index_lifecycle.current is None
    assert harness.call.requests == []

    recall = harness.heartbeat.expression_recall
    assert recall is not None
    recall.backfill(None)
    task = recall._backfill
    assert task is not None
    await task
    assert harness.coverage() == (3, 3)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "attempts"),
    [
        (OrganCallError(LOCAL_EXPRESSION_EMBEDDING, ["模型失败"]), 4),
        (LedgerUnavailableError(LOCAL_EXPRESSION_EMBEDDING, "账本不可写"), 1),
        (PermissionDeniedError(LOCAL_EXPRESSION_EMBEDDING, "权限拒绝"), 1),
    ],
)
async def test_failed_auto_builder_wakes_the_main_loop_and_stops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, attempts: int
) -> None:
    harness = Harness(tmp_path, expressions=1, wake=False)
    harness.heartbeat.update_available_organs(frozenset(), expression_space=SPACE)
    harness.call.reject = error
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)
        await asyncio.sleep(0)

    async def next_beat() -> float:
        return 3600.0

    monkeypatch.setattr(background_tasks, "sleep", sleep)
    monkeypatch.setattr(harness.heartbeat, "seconds_until_next_beat", next_beat)
    with closing(harness.timeline), pytest.raises(type(error)) as failure:
        async with asyncio.timeout(5):
            await harness.heartbeat.run()
    assert failure.value is error
    assert len(harness.call.requests) == attempts
    assert delays == ([1, 5, 30] if attempts == 4 else [])
    assert harness.heartbeat._index_lifecycle.current is None


@pytest.mark.asyncio
async def test_supervised_image_backfill_keeps_attachment_backoff_and_saved_vectors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with closing((harness := Harness(tmp_path, inbox=True)).timeline):
        store = harness.inbox
        assert store is not None
        assert store.add(image_message("group-1", "m1", "missing", "ok", "retried")) is not None
        requests: list[tuple[str | bytes, ...]] = []
        delays: list[float] = []

        async def call(request: OrganRequest) -> OrganResponse:
            requests.append(request.embedding_inputs)
            if len(requests) == 2:
                raise OrganCallError("image_embedding", ["合成的暂时错误"])
            return await harness.call.call(request)

        async def read(
            _perception: Perception, attachment: MediaReference
        ) -> tuple[bytes, str] | None:
            if attachment.file_id == "missing":
                return None
            return attachment.file_id.encode(), "image/png"

        async def sleep(delay: float) -> None:
            delays.append(delay)

        images = InboxImageIndex(harness.database, call, lambda: True, clock=harness.clock)
        monkeypatch.setattr(background_tasks, "sleep", sleep)
        assert await IndexSupervisor().run_batch(
            "images", lambda: images.backfill_batch(store, read, lambda _key: True, 5)
        ) == (True, True)

        assert requests == [(b"ok",), (b"retried",), (b"retried",)]
        assert delays == [1]
        assert [(row[1], row[2]) for row in retry_rows(harness.database)] == [("missing", 1)]
        with closing(open_connection(harness.database)) as connection:
            stored = connection.execute("SELECT attachment FROM inbox_image_vectors ORDER BY id")
            assert [row[0] for row in stored] == ["ok", "retried"]


@pytest.mark.asyncio
async def test_image_backfill_propagates_sqlite_write_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with closing((harness := Harness(tmp_path, inbox=True)).timeline):
        store = harness.inbox
        assert store is not None
        assert store.add(image_message("group-1", "m1", "file")) is not None
        images = InboxImageIndex(harness.database, harness.call.call, lambda: True)
        error = sqlite3.OperationalError("合成的向量写入失败")

        def save(*_args: object) -> None:
            raise error

        async def read(_perception: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
            return PNG, "image/png"

        monkeypatch.setattr(images, "_save", save)
        with pytest.raises(sqlite3.OperationalError) as failure:
            await IndexSupervisor().run_batch(
                "images", lambda: images.backfill_batch(store, read, lambda _key: True, 5)
            )
        assert failure.value is error
        assert len(harness.call.requests) == 1
        assert retry_rows(harness.database) == []


@pytest.mark.asyncio
async def test_persistent_axes_ignore_selection_cap_and_discard_replaced_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import asdict, replace
    from threading import Event

    from aureus.memory import EmojiRecord, EmojiTags

    harness = Harness(
        tmp_path,
        emoji=3,
        config=HeartbeatConfig(
            qq_emoji_candidate_limit=1,
            qq_emoji_selection_enabled=True,
            qq_emoji_visual_enabled=True,
        ),
    )
    store = harness.emoji_store
    assert store and harness.heartbeat.emoji_selector
    first, second, third = store.candidates()
    assert first.digest and second.digest and third.digest
    store.upload(
        synthetic_emoji("#ffbb44"), registration_description="waiting", is_registered=False
    )
    assert store.update_catalog(first.digest, tags=("party",))
    assert store.update_catalog(second.digest, tags=("party",))
    assert store.fill_missing_tags(first.digest, EmojiTags(emotion=("joy",), content=("party",)))
    assert store.fill_missing_tags(second.digest, EmojiTags(emotion=("joy",), content=("party",)))
    assert store.write_vector(
        first.digest, "tag", "emotion", TEXT_SPACE, (1.0,), expected_text="joy"
    )
    assert store.write_vector(
        second.digest, "tag", "content", TEXT_SPACE, (1.0,), expected_text="party"
    )
    assert store.write_vector(third.digest, "image", "", IMAGE_SPACE, (1.0,))
    runtime = _runtime(tmp_path)
    runtime.embedding_spaces = EmbeddingSpaces(
        text=((1, TEXT_SPACE), (2, "other")), image=((3, IMAGE_SPACE),)
    )
    progress = EmbeddingProgress(
        runtime, emoji_selector=harness.heartbeat.emoji_selector, emoji_store=store
    )
    learning = await progress.emoji_coverage()
    assert learning and learning["sendable_count"] == 3 and learning["sample_count"] == 1
    text, image = await progress.read("text_embedding"), await progress.read("image_embedding")
    assert text and image
    rows = [
        row for row in text + image if row.kind in {"emoji_emotion", "emoji_content", "emoji_image"}
    ]
    assert [asdict(row) for row in rows] == learning["routes"]
    assert [(row.kind, row.route, row.established, row.eligible) for row in rows] == [
        ("emoji_emotion", 1, 1, 2),
        ("emoji_emotion", 2, 0, 2),
        ("emoji_content", 1, 1, 3),
        ("emoji_content", 2, 0, 3),
        ("emoji_image", 3, 1, 3),
    ]
    assert not harness.call.requests
    reopened = EmojiStore(harness.database, tmp_path / "media", harness.clock)
    reopened.open()
    historical = replace(progress, emoji_selector=None, emoji_store=reopened)
    past = await historical.emoji_coverage()
    assert past and past["routes"] == learning["routes"] and past["sample_count"] is None

    started, release = Event(), Event()
    original = store.candidates

    def paused() -> list[EmojiRecord]:
        started.set()
        assert release.wait(5)
        return original()

    monkeypatch.setattr(store, "candidates", paused)
    for source in ("organ", "learning"):
        started.clear()
        release.clear()
        pending = asyncio.create_task(
            progress.read("text_embedding") if source == "organ" else progress.emoji_coverage()
        )
        try:
            assert await asyncio.to_thread(started.wait, 5)
            runtime.embedding_spaces = EmbeddingSpaces(text=((1, source),))
        finally:
            release.set()
        assert await pending is None
    replacement = await progress.emoji_coverage()
    assert replacement and replacement["text_vectors"] == {
        "emotion": {"established": 0, "eligible": 2},
        "content": {"established": 0, "eligible": 3},
    }
    await harness.heartbeat.shut_down()
    harness.timeline.close()
