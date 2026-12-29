"""后台调度器的非阻塞、取消、关停恢复和租约恢复。"""

import asyncio
import sqlite3
from contextlib import closing
from datetime import timedelta
from threading import Event, Thread
from time import monotonic, sleep

import pytest
from loguru import logger

from aureus.background import BackgroundScheduler, JobQueue, JobState, ReadModelRegistry
from aureus.background.models.common import table_revision
from aureus.background.scheduler import CancellationToken
from aureus.common import AureusPaths, ManualClock


def _job_queue(paths: AureusPaths, clock: ManualClock) -> JobQueue:
    return JobQueue(paths.database_file, clock, retry_backoff_seconds=0.01)


@pytest.mark.parametrize("workers", [1, 2])
def test_claim_failure_is_visible_before_stop(
    paths: AureusPaths, clock: ManualClock, workers: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = _job_queue(paths, clock)
    failure = sqlite3.OperationalError("synthetic claim failure")
    release = Event()

    def broken_claim(*_args):
        assert release.wait(2)
        raise failure

    monkeypatch.setattr(jobs, "claim", broken_claim)
    scheduler = BackgroundScheduler(jobs, clock, worker_count=workers, poll_seconds=0.01)
    scheduler.start()
    try:
        release.set()
        deadline = monotonic() + 2
        while scheduler.started and monotonic() < deadline:
            sleep(0.01)
        assert scheduler.error is failure
        assert not scheduler.started
    finally:
        assert scheduler.stop(2)


def test_late_worker_does_not_remove_new_cancellation_token(
    paths: AureusPaths, clock: ManualClock
) -> None:
    jobs = _job_queue(paths, clock)
    job_id = jobs.enqueue("slow", priority=0, payload={})
    started, release, reclaimed, finished, cancelled = (Event() for _ in range(5))

    def handler(job, token: CancellationToken) -> None:
        if job.attempts == 1:
            started.set()
            assert release.wait(4)
            return
        reclaimed.set()
        deadline = monotonic() + 3
        while not token.is_cancelled() and monotonic() < deadline:
            sleep(0.01)
        if token.is_cancelled():
            cancelled.set()

    scheduler = BackgroundScheduler(jobs, clock, worker_count=2, poll_seconds=0.01, lease_seconds=1)
    scheduler.register_handler("slow", handler)
    # The next job cannot run until the first worker releases its token.
    scheduler.register_handler("barrier", lambda _job, _token: finished.set())
    scheduler.start()
    try:
        assert started.wait(2)
        clock.advance(timedelta(seconds=2))
        jobs.recover(clock.now().timestamp())
        clock.advance(timedelta(seconds=1))
        assert reclaimed.wait(2)
        jobs.enqueue("barrier", priority=0, payload={})
        release.set()
        assert finished.wait(2)
        current = jobs.get(job_id)
        assert current is not None and current.state is JobState.RUNNING and current.attempts == 2
        scheduler.cancel(job_id)
        assert cancelled.wait(2)
        assert scheduler.wait_idle()
        assert jobs.counts()["cancelled"] == 1
    finally:
        release.set()
        assert scheduler.stop(4)


class DirtyModel:
    name = "dirty"
    version = 1

    def source_revision(self, conn: sqlite3.Connection) -> str:
        return table_revision(conn, "dirty_items")

    def build(self, conn: sqlite3.Connection, now: float) -> object:
        del now
        row = conn.execute("SELECT count(*) FROM dirty_items").fetchone()
        assert row is not None
        return {"count": int(row[0])}


@pytest.mark.asyncio
async def test_scheduler_does_not_block_event_loop_and_shutdown_keeps_queued(
    paths: AureusPaths, clock: ManualClock
) -> None:
    jobs = _job_queue(paths, clock)
    first = jobs.enqueue("slow", priority=0, payload={})
    second = jobs.enqueue("after", priority=0, payload={})
    started = Event()
    release = Event()

    def handler(job, _token: CancellationToken) -> None:
        assert job.id == first
        started.set()
        assert release.wait(2)

    scheduler = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    scheduler.register_handler("slow", handler)
    scheduler.register_handler("after", handler)
    scheduler.start()
    assert started.wait(2)

    started_at = monotonic()
    for _ in range(5):
        await asyncio.sleep(0.01)
    assert monotonic() - started_at < 0.5

    stopped: list[bool] = []
    stopper = Thread(target=lambda: stopped.append(scheduler.stop(2)))
    stopper.start()
    sleep(0.05)
    release.set()
    stopper.join(2)
    assert stopped == [True]
    first_done = jobs.get(first)
    second_waiting = jobs.get(second)
    assert first_done is not None and first_done.state is JobState.SUCCEEDED
    assert second_waiting is not None and second_waiting.state is JobState.QUEUED

    resumed = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    resumed.register_handler("after", lambda _job, _token: None)
    resumed.start()
    assert resumed.wait_idle(2)
    second_done = jobs.get(second)
    assert second_done is not None and second_done.state is JobState.SUCCEEDED
    assert resumed.stop(2)


def test_scheduler_cancel_running_is_cooperative(paths: AureusPaths, clock: ManualClock) -> None:
    jobs = _job_queue(paths, clock)
    job_id = jobs.enqueue("cancel", priority=0, payload={})
    started = Event()

    def handler(_job, token: CancellationToken) -> None:
        started.set()
        while not token.is_cancelled():
            sleep(0.01)
        token.raise_if_cancelled()

    scheduler = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    scheduler.register_handler("cancel", handler)
    scheduler.start()
    assert started.wait(2)
    scheduler.cancel(job_id)
    assert scheduler.wait_idle(2)
    cancelled = jobs.get(job_id)
    assert cancelled is not None and cancelled.state is JobState.CANCELLED
    assert scheduler.stop(2)


def test_scheduler_cancel_between_claim_and_dispatch(
    paths: AureusPaths, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = _job_queue(paths, clock)
    job_id = jobs.enqueue("cancel", priority=0, payload={})
    claimed, dispatch, invoked = Event(), Event(), Event()
    scheduler = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    scheduler.register_handler("cancel", lambda _job, _token: invoked.set())
    run_job = scheduler._run_job

    async def hold_dispatch(*args):
        claimed.set()
        assert await asyncio.to_thread(dispatch.wait, 2)
        await run_job(*args)

    monkeypatch.setattr(scheduler, "_run_job", hold_dispatch)
    scheduler.start()
    try:
        assert claimed.wait(2)
        scheduler.cancel(job_id)
    finally:
        dispatch.set()
        assert scheduler.stop(2)
    assert not invoked.is_set()
    cancelled = jobs.get(job_id)
    assert cancelled is not None and cancelled.state is JobState.CANCELLED


@pytest.mark.parametrize("callback_name", ["periodic", "after_job"])
def test_scheduler_stop_waits_for_already_started_callback(
    paths: AureusPaths, clock: ManualClock, callback_name: str
) -> None:
    started, release, done = Event(), Event(), Event()

    def callback() -> None:
        started.set()
        if release.wait(4):
            done.set()

    scheduler = BackgroundScheduler(
        _job_queue(paths, clock),
        clock,
        worker_count=1,
        poll_seconds=0.01,
        refresh_interval_seconds=0.01,
    )
    scheduler.start(**{callback_name: callback})
    try:
        assert started.wait(2)
        assert not scheduler.stop(0.2)
        assert not done.is_set()
    finally:
        release.set()
        assert scheduler.stop(2)
    assert done.is_set()


def test_scheduler_recovers_expired_lease(paths: AureusPaths, clock: ManualClock) -> None:
    jobs = _job_queue(paths, clock)
    job_id = jobs.enqueue("recover", priority=0, payload={})
    claimed = jobs.claim("crashed-worker", clock.now().timestamp(), 1)
    assert claimed is not None and claimed.id == job_id
    clock.advance(timedelta(seconds=2))

    scheduler = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    scheduler.register_handler("recover", lambda _job, _token: None)
    scheduler.start()
    clock.advance(timedelta(seconds=1))
    assert scheduler.wait_idle(2)
    recovered = jobs.get(job_id)
    assert recovered is not None
    assert recovered.state is JobState.SUCCEEDED and recovered.attempts == 2
    assert scheduler.stop(2)


def test_scheduler_flushes_dirty_read_models_while_idle(
    paths: AureusPaths, clock: ManualClock
) -> None:
    with closing(sqlite3.connect(paths.database_file)) as connection, connection:
        connection.execute("CREATE TABLE dirty_items (id INTEGER PRIMARY KEY, value TEXT)")
    jobs = _job_queue(paths, clock)
    registry = ReadModelRegistry(paths.database_file, clock, jobs)
    registry.register(DirtyModel())
    registry.build("dirty")
    scheduler = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    scheduler.register_handler("read_model.build", registry.handle_job)
    scheduler.start(after_job=registry.flush_dirty)
    try:
        with closing(sqlite3.connect(paths.database_file)) as connection, connection:
            connection.execute("INSERT INTO dirty_items(value) VALUES ('new')")
        registry.mark_dirty("dirty")
        deadline = monotonic() + 2
        while monotonic() < deadline:
            snapshot = registry.get_snapshot("dirty")
            if snapshot is not None and snapshot.data == {"count": 1} and not snapshot.stale:
                break
            sleep(0.02)
        else:
            pytest.fail("失效的读模型没有被调度器刷新")
    finally:
        assert scheduler.stop(2)


def test_scheduler_runs_periodic_callback_at_configured_interval(
    paths: AureusPaths, clock: ManualClock
) -> None:
    jobs = _job_queue(paths, clock)
    calls: list[float] = []
    scheduler = BackgroundScheduler(
        jobs,
        clock,
        worker_count=1,
        poll_seconds=0.01,
        refresh_interval_seconds=0.02,
    )
    scheduler.start(periodic=lambda: calls.append(monotonic()))
    try:
        deadline = monotonic() + 2
        while len(calls) < 2 and monotonic() < deadline:
            sleep(0.01)
        assert len(calls) >= 2
        assert calls[1] - calls[0] >= 0.01
    finally:
        assert scheduler.stop(2)


def test_scheduler_logs_do_not_include_job_payload(paths: AureusPaths, clock: ManualClock) -> None:
    jobs = _job_queue(paths, clock)
    jobs.enqueue("logged", priority=0, payload={"chat": "合成私有正文"})
    messages: list[str] = []
    sink = logger.add(messages.append, format="{message}", level="INFO")
    scheduler = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    scheduler.register_handler("logged", lambda _job, _token: None)
    try:
        scheduler.start()
        assert scheduler.wait_idle(2)
        assert scheduler.stop(2)
    finally:
        logger.remove(sink)
    task_logs = [message for message in messages if "后台任务" in message]
    assert task_logs
    assert any(
        "后台任务开始 role=worker" in message and "kind=logged" in message for message in task_logs
    )
    assert any(
        "后台任务完成 role=worker" in message
        and "kind=logged" in message
        and "elapsed_ms=" in message
        for message in task_logs
    )
    assert all("合成私有正文" not in message for message in task_logs)


def test_scheduler_failure_log_has_type_and_elapsed_without_payload(
    paths: AureusPaths, clock: ManualClock
) -> None:
    jobs = _job_queue(paths, clock)
    jobs.enqueue("fails", priority=0, payload={"chat": "合成私有正文"})
    messages: list[str] = []
    sink = logger.add(messages.append, format="{message}", level="INFO")

    def fail(_job, _token: CancellationToken) -> None:
        raise ValueError("合成失败")

    scheduler = BackgroundScheduler(jobs, clock, worker_count=1, poll_seconds=0.01)
    scheduler.register_handler("fails", fail)
    try:
        scheduler.start()
        assert scheduler.wait_idle(2)
        assert scheduler.stop(2)
    finally:
        logger.remove(sink)
    failure_logs = [
        message
        for message in messages
        if "后台任务失败 role=worker" in message and "kind=fails" in message
    ]
    assert failure_logs
    assert "elapsed_ms=" in failure_logs[0]
    assert "error_type=ValueError" in failure_logs[0]
    assert all("合成私有正文" not in message for message in messages)
