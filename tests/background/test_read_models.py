"""读模型快照、失效、合并、失败保留旧快照和取消。"""

import sqlite3
from contextlib import closing
from threading import Event, Thread

import pytest
from loguru import logger

from aureus.background import (
    EmojiStatsReadModel,
    JobQueue,
    LanguageStatsReadModel,
    OverviewReadModel,
    ReadModelBuildResult,
    ReadModelRegistry,
)
from aureus.background.models.common import table_revision
from aureus.background.read_models import ReadModelCancelledError
from aureus.common import AureusPaths, ManualClock
from aureus.common.sqlite import (
    add_write_timing_observer,
    open_connection,
    remove_write_timing_observer,
)
from aureus.memory import EmojiStore, LanguageStore
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope


class SampleModel:
    name = "sample"
    version = 1

    def __init__(self) -> None:
        self.fail = False
        self.entered = Event()
        self.release = Event()
        self.slow = False
        self.builds = 0

    def source_revision(self, conn: sqlite3.Connection) -> str:
        return table_revision(conn, "sample_items")

    def build(self, conn: sqlite3.Connection, now: float) -> object:
        del now
        self.builds += 1
        if self.slow:
            self.entered.set()
            assert self.release.wait(2)
        if self.fail:
            raise ValueError("合成构建失败")
        row = conn.execute("SELECT count(*) FROM sample_items").fetchone()
        assert row is not None
        return {"count": int(row[0])}


def _sample_table(paths: AureusPaths) -> None:
    with closing(sqlite3.connect(paths.database_file)) as connection, connection:
        connection.execute("CREATE TABLE sample_items (id INTEGER PRIMARY KEY, value TEXT)")


def _insert_sample(paths: AureusPaths, value: str) -> None:
    with closing(sqlite3.connect(paths.database_file)) as connection, connection:
        connection.execute("INSERT INTO sample_items(value) VALUES (?)", (value,))


def _registry(paths: AureusPaths, clock: ManualClock) -> tuple[ReadModelRegistry, JobQueue]:
    jobs = JobQueue(paths.database_file, clock)
    registry = ReadModelRegistry(paths.database_file, clock, jobs)
    return registry, jobs


def test_read_model_snapshot_and_missing(paths: AureusPaths, clock: ManualClock) -> None:
    _sample_table(paths)
    registry, _jobs = _registry(paths, clock)
    registry.register(SampleModel())
    assert registry.get_snapshot("sample") is None

    result = registry.build("sample")
    assert result.built
    snapshot = registry.get_snapshot("sample")
    assert snapshot is not None
    assert snapshot.data == {"count": 0}
    assert snapshot.stale is False
    assert snapshot.version == 1
    assert snapshot.built_at <= clock.now()
    assert snapshot.source_revision is not None


def test_write_invalidates_read_model_and_no_change_skips(
    paths: AureusPaths, clock: ManualClock
) -> None:
    _sample_table(paths)
    registry, jobs = _registry(paths, clock)
    registry.register(SampleModel())
    registry.build("sample")

    _insert_sample(paths, "one")
    registry.mark_dirty("sample")
    stale = registry.get_snapshot("sample")
    assert stale is not None and stale.data == {"count": 0} and stale.stale
    registry.flush_dirty()
    assert jobs.counts()["queued"] == 1
    registry.build("sample")
    fresh = registry.get_snapshot("sample")
    assert fresh is not None and fresh.data == {"count": 1} and not fresh.stale
    jobs.cancel(1)

    registry.mark_dirty("sample")
    registry.flush_dirty()
    result = registry.build("sample")
    assert result.skipped and result.reason == "权威数据未变化"
    unchanged = registry.get_snapshot("sample")
    assert unchanged is not None and unchanged.stale is False


def test_read_model_coalescing_and_dirty_during_build(
    paths: AureusPaths, clock: ManualClock
) -> None:
    _sample_table(paths)
    registry, jobs = _registry(paths, clock)
    model = SampleModel()
    registry.register(model)
    registry.build("sample")

    _insert_sample(paths, "before-build")
    model.slow = True
    result: list[ReadModelBuildResult] = []

    def build() -> None:
        result.append(registry.build("sample"))

    worker = Thread(target=build)
    worker.start()
    assert model.entered.wait(2)
    _insert_sample(paths, "during-build")
    registry.mark_dirty("sample")
    registry.mark_dirty("sample")
    registry.flush_dirty()
    assert jobs.counts()["queued"] == 1
    model.release.set()
    worker.join(2)
    assert result and result[0].built is False
    assert registry.pending_dirty() == frozenset({"sample"})

    model.slow = False
    registry.flush_dirty()
    registry.build("sample")
    snapshot = registry.get_snapshot("sample")
    assert snapshot is not None and snapshot.data == {"count": 2} and not snapshot.stale


def test_same_read_model_never_builds_concurrently(paths: AureusPaths, clock: ManualClock) -> None:
    _sample_table(paths)
    registry, _jobs = _registry(paths, clock)
    model = SampleModel()
    registry.register(model)
    model.slow = True
    first: list[ReadModelBuildResult] = []

    worker = Thread(target=lambda: first.append(registry.build("sample")))
    worker.start()
    assert model.entered.wait(2)
    second = registry.build("sample")
    assert second.skipped and second.reason == "正在构建"
    model.release.set()
    worker.join(2)
    assert first and first[0].built is True


def test_snapshot_reads_do_not_run_builder_and_publish_is_short(
    paths: AureusPaths, clock: ManualClock
) -> None:
    _sample_table(paths)
    registry, _jobs = _registry(paths, clock)
    model = SampleModel()
    registry.register(model)
    timings = []

    def observe(timing) -> None:
        timings.append(timing)

    add_write_timing_observer(observe)
    try:
        registry.build("sample")
        for _ in range(20):
            assert registry.get_snapshot("sample") is not None
    finally:
        remove_write_timing_observer(observe)
    assert model.builds == 1
    published = [
        timing for timing in timings if timing.operation == "background.read_model_publish"
    ]
    assert published
    assert max(timing.held_seconds for timing in published) < 0.25


def test_read_model_failure_keeps_old_snapshot(paths: AureusPaths, clock: ManualClock) -> None:
    _sample_table(paths)
    registry, jobs = _registry(paths, clock)
    model = SampleModel()
    registry.register(model)
    registry.build("sample")
    _insert_sample(paths, "one")
    registry.mark_dirty("sample")
    registry.flush_dirty()
    model.fail = True
    with pytest.raises(ValueError, match="合成构建失败"):
        registry.build("sample")
    snapshot = registry.get_snapshot("sample")
    assert snapshot is not None
    assert snapshot.data == {"count": 0}
    assert snapshot.stale and snapshot.status == "failed"
    assert snapshot.error is not None and "ValueError" in snapshot.error
    assert jobs.counts()["queued"] == 1
    jobs.cancel(1)


def test_read_model_logs_name_elapsed_and_error_type_without_payload(
    paths: AureusPaths, clock: ManualClock
) -> None:
    _sample_table(paths)
    registry, _jobs = _registry(paths, clock)
    model = SampleModel()
    registry.register(model)
    messages: list[str] = []
    sink = logger.add(messages.append, format="{message}", level="INFO")
    try:
        registry.build("sample")
        _insert_sample(paths, "one")
        registry.mark_dirty("sample")
        model.fail = True
        with pytest.raises(ValueError, match="合成构建失败"):
            registry.build("sample")
    finally:
        logger.remove(sink)
    success = [message for message in messages if "读模型构建完成 role=worker" in message]
    failure = [message for message in messages if "读模型构建失败 role=worker" in message]
    assert success and "name=sample" in success[0] and "elapsed_ms=" in success[0]
    assert failure and "name=sample" in failure[0]
    assert "elapsed_ms=" in failure[0] and "error_type=ValueError" in failure[0]
    assert all("合成构建失败" not in message for message in messages)


def test_cancelled_build_does_not_publish(paths: AureusPaths, clock: ManualClock) -> None:
    _sample_table(paths)
    registry, jobs = _registry(paths, clock)
    model = SampleModel()
    registry.register(model)
    registry.build("sample")
    _insert_sample(paths, "one")
    registry.mark_dirty("sample")
    registry.flush_dirty()

    model.slow = True
    cancelled = Event()
    result: list[BaseException] = []

    def build() -> None:
        try:
            registry.build("sample", cancelled=cancelled.is_set)
        except BaseException as error:
            result.append(error)

    worker = Thread(target=build)
    worker.start()
    assert model.entered.wait(2)
    cancelled.set()
    model.release.set()
    worker.join(2)
    assert result and isinstance(result[0], ReadModelCancelledError)
    snapshot = registry.get_snapshot("sample")
    assert snapshot is not None and snapshot.data == {"count": 0} and snapshot.stale
    jobs.cancel(1)


def test_first_batch_builders_read_authoritative_tables(
    paths: AureusPaths, clock: ManualClock
) -> None:
    emojis = EmojiStore(paths.database_file, paths.memory_dir, clock)
    emojis.open()
    language = LanguageStore(paths.database_file, clock=clock)
    language.open()
    timeline = TimelineDatabase(paths.database_file, clock)
    timeline.open()
    try:
        with closing(sqlite3.connect(paths.database_file)) as connection, connection:
            connection.execute(
                "INSERT INTO emoji_assets("
                "digest, description, tags, is_registered, is_banned, "
                "collection_count, use_count, media_type"
                ") VALUES (?, '猫', '[]', 1, 0, 1, 0, 'image/png')",
                ("a" * 64,),
            )
            connection.execute(
                "INSERT INTO language_entries(kind, text, detail, example, text_key, detail_key) "
                "VALUES ('expression', '好耶', '开心', '', 't1', 'd1')"
            )
            connection.execute(
                "INSERT INTO language_entries(kind, text, detail, example, text_key, detail_key) "
                "VALUES ('jargon', '月兔', '出发', '', 't2', 'd2')"
            )
        timeline.append(
            "message",
            "合成消息",
            ActorType.USER,
            visibility=VisibilityScope.PRIVATE,
            metadata={"round_id": 7},
        )
        timeline.append(
            "reply_delivered",
            "合成回复",
            ActorType.ME,
            visibility=VisibilityScope.PRIVATE,
            metadata={"round_id": 7},
        )
        with closing(open_connection(paths.database_file, read_only=True)) as connection:
            now = clock.now().timestamp()
            emoji_data = EmojiStatsReadModel().build(connection, now)
            language_data = LanguageStatsReadModel().build(connection, now)
            overview_data = OverviewReadModel().build(connection, now)
        assert isinstance(emoji_data, dict)
        assert isinstance(language_data, dict)
        assert isinstance(overview_data, dict)
        assert emoji_data["total"] == 1
        assert emoji_data["registered"] == 1
        assert emoji_data["formats"] == {"png": 1}
        assert language_data["entries"] == {"expression": 1, "jargon": 1}
        assert overview_data["total_records"] == 2
        assert overview_data["messages"] == 1
        assert overview_data["replies_delivered"] == 1
        assert overview_data["rounds"] == 1
    finally:
        timeline.close()
