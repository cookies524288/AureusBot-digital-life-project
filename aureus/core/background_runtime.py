"""装配后台读模型及刷新任务。"""

from contextlib import ExitStack
from pathlib import Path

from aureus.background import (
    PRIORITY_BACKGROUND,
    READ_MODEL_JOB_KIND,
    BackgroundScheduler,
    EmojiStatsReadModel,
    JobQueue,
    LanguageStatsReadModel,
    OverviewReadModel,
    ReadModelRegistry,
)
from aureus.common import BackgroundConfig, Clock
from aureus.common.sqlite import ReadOnlyConnectionPool
from aureus.timeline import TimelineDatabase

_SECONDS_PER_MINUTE = 60


def start_background(
    database_file: Path,
    clock: Clock,
    config: BackgroundConfig,
    timeline: TimelineDatabase,
    stack: ExitStack,
    *,
    language_enabled: bool,
) -> tuple[BackgroundScheduler, ReadModelRegistry]:
    """独立读池先注册清理，退出时先停止使用它的调度器。"""
    background_pool = ReadOnlyConnectionPool(database_file, max_connections=3)
    background_pool.open()
    stack.callback(background_pool.close)
    background_jobs = JobQueue(database_file, clock)
    registry = ReadModelRegistry(
        database_file,
        clock,
        background_jobs,
        read_pool=background_pool,
    )
    registry.register(EmojiStatsReadModel())
    if language_enabled:
        registry.register(LanguageStatsReadModel())
    registry.register(OverviewReadModel())
    scheduler = BackgroundScheduler(
        background_jobs,
        clock,
        refresh_interval_seconds=(config.interval_minutes * _SECONDS_PER_MINUTE),
    )
    scheduler.register_handler(READ_MODEL_JOB_KIND, registry.handle_job)
    timeline.add_append_listener(lambda _record: registry.mark_dirty("overview"))
    scheduler.start(
        initial=lambda: registry.request_all(priority=PRIORITY_BACKGROUND),
        periodic=lambda: registry.request_all(priority=PRIORITY_BACKGROUND),
        after_job=registry.flush_dirty,
    )
    stack.callback(scheduler.stop)
    return scheduler, registry
