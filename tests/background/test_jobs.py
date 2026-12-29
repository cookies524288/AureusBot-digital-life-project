"""后台任务表、优先级、租约、恢复、取消和重试。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import timedelta

import pytest

from aureus.background import (
    PRIORITY_BACKGROUND,
    PRIORITY_FOREGROUND,
    PRIORITY_USER,
    JobQueue,
    JobState,
)
from aureus.common import AureusPaths, ManualClock
from aureus.common.sqlite import add_write_timing_observer, remove_write_timing_observer
from aureus.core.migrations import current_version, target_version


def test_background_schema_migration(paths: AureusPaths, clock: ManualClock) -> None:
    assert current_version(paths) == target_version()
    with closing(sqlite3.connect(paths.database_file)) as connection:
        jobs = {row[1]: row[2] for row in connection.execute("PRAGMA table_info(background_jobs)")}
        assert set(jobs) == {
            "id",
            "kind",
            "priority",
            "payload",
            "unique_key",
            "state",
            "attempts",
            "not_before",
            "lease_owner",
            "lease_until",
            "created_at",
            "started_at",
            "finished_at",
            "last_error",
        }
        models = {row[1]: row[2] for row in connection.execute("PRAGMA table_info(read_models)")}
        assert set(models) == {
            "name",
            "version",
            "payload",
            "built_at",
            "source_revision",
            "status",
            "error",
        }
        unique = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND name='ux_background_jobs_active_unique'"
        ).fetchone()
        assert unique is not None and "WHERE unique_key IS NOT NULL" in unique[0]
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO background_jobs(kind, priority, payload, state, created_at) "
                "VALUES ('bad', 0, '{}', 'unknown', 0)"
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO read_models(name, version, status) VALUES ('bad', 1, 'unknown')"
            )


def test_job_priority_persistence_recovery(paths: AureusPaths, clock: ManualClock) -> None:
    queue = JobQueue(paths.database_file, clock)
    background = queue.enqueue("background", priority=PRIORITY_BACKGROUND, payload={})
    user = queue.enqueue("user", priority=PRIORITY_USER, payload={})
    foreground = queue.enqueue("foreground", priority=PRIORITY_FOREGROUND, payload={})
    now = clock.now().timestamp()

    assert queue.claim("worker", now, 10) == queue.get(user)
    assert queue.claim("worker", now, 10) == queue.get(foreground)
    claimed = queue.claim("worker", now, 10)
    assert claimed is not None and claimed.id == background
    assert queue.claim("worker", now, 10) is None

    reopened = JobQueue(paths.database_file, clock)
    assert reopened.get(background) is not None
    assert reopened.counts() == {
        "queued": 0,
        "running": 3,
        "succeeded": 0,
        "failed": 0,
        "cancelled": 0,
    }

    clock.advance(timedelta(seconds=11))
    assert reopened.recover(clock.now().timestamp()) == 3
    recovered = reopened.get(background)
    assert recovered is not None
    assert recovered.state is JobState.QUEUED and recovered.attempts == 1
    clock.advance(timedelta(seconds=2))
    claimed_again = reopened.claim("worker", clock.now().timestamp(), 10)
    assert claimed_again is not None and claimed_again.attempts == 2


def test_same_priority_fifo_and_unique_key_coalescing(
    paths: AureusPaths, clock: ManualClock
) -> None:
    queue = JobQueue(paths.database_file, clock)
    first = queue.enqueue("same", priority=PRIORITY_BACKGROUND, payload={"n": 1})
    second = queue.enqueue("same", priority=PRIORITY_BACKGROUND, payload={"n": 2})
    merged = queue.enqueue(
        "same",
        priority=PRIORITY_FOREGROUND,
        payload={"n": 3},
        unique_key="one",
    )
    duplicate = queue.enqueue(
        "same",
        priority=PRIORITY_BACKGROUND,
        payload={"n": 4},
        unique_key="one",
    )
    assert merged == duplicate

    now = clock.now().timestamp()
    merged_claimed = queue.claim("worker", now, 10)
    first_claimed = queue.claim("worker", now, 10)
    second_claimed = queue.claim("worker", now, 10)
    assert merged_claimed is not None and merged_claimed.id == merged
    assert merged_claimed.priority == PRIORITY_FOREGROUND
    assert merged_claimed.payload == {"n": 4}
    assert (
        queue.enqueue(
            "same",
            priority=PRIORITY_BACKGROUND,
            payload={"n": 5},
            unique_key="one",
        )
        == merged
    )
    assert first_claimed is not None and first_claimed.id == first
    assert second_claimed is not None and second_claimed.id == second


def test_job_cancel_and_retry(paths: AureusPaths, clock: ManualClock) -> None:
    queue = JobQueue(
        paths.database_file,
        clock,
        max_attempts=2,
        retry_backoff_seconds=2.0,
    )
    queued = queue.enqueue("cancel-me", priority=PRIORITY_USER, payload={})
    queue.cancel(queued)
    cancelled = queue.get(queued)
    assert cancelled is not None and cancelled.state is JobState.CANCELLED
    assert queue.claim("worker", clock.now().timestamp(), 10) is None

    retry = queue.enqueue("retry-me", priority=PRIORITY_USER, payload={})
    claimed = queue.claim("worker", clock.now().timestamp(), 10)
    assert claimed is not None and claimed.id == retry
    assert queue.fail(claimed, error="locked", retry=True)
    retried = queue.get(retry)
    assert retried is not None and retried.state is JobState.QUEUED
    assert queue.claim("worker", clock.now().timestamp(), 10) is None

    clock.advance(timedelta(seconds=3))
    claimed = queue.claim("worker", clock.now().timestamp(), 10)
    assert claimed is not None and claimed.id == retry and claimed.attempts == 2
    assert queue.fail(claimed, error="still locked", retry=True)
    failed = queue.get(retry)
    assert failed is not None and failed.state is JobState.FAILED
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute(
            "SELECT last_error FROM background_jobs WHERE id = ?", (retry,)
        ).fetchone() == ("still locked",)

    running = queue.enqueue("cancel-running", priority=PRIORITY_USER, payload={})
    claimed = queue.claim("worker", clock.now().timestamp(), 10)
    assert claimed is not None and claimed.id == running
    queue.cancel(running)
    cancelled_running = queue.get(running)
    assert cancelled_running is not None and cancelled_running.state is JobState.CANCELLED
    assert not queue.complete(claimed)
    still_cancelled = queue.get(running)
    assert still_cancelled is not None and still_cancelled.state is JobState.CANCELLED


def test_job_lease_can_be_renewed(paths: AureusPaths, clock: ManualClock) -> None:
    queue = JobQueue(paths.database_file, clock)
    job_id = queue.enqueue("renew", priority=PRIORITY_USER, payload={})
    now = clock.now().timestamp()
    claimed = queue.claim("worker", now, 1)
    assert claimed is not None and claimed.id == job_id
    clock.advance(timedelta(seconds=0.5))
    assert queue.renew(claimed, clock.now().timestamp(), 1)
    clock.advance(timedelta(seconds=0.6))
    assert queue.recover(clock.now().timestamp()) == 0
    clock.advance(timedelta(seconds=0.5))
    assert queue.recover(clock.now().timestamp()) == 1


@pytest.mark.parametrize("next_owner", ["one", "two"])
def test_only_current_attempt_can_settle_or_extend(
    paths: AureusPaths, clock: ManualClock, next_owner: str
) -> None:
    queue = JobQueue(paths.database_file, clock)
    job_id = queue.enqueue("lease", priority=PRIORITY_USER, payload={})
    first = queue.claim("one", clock.now().timestamp(), 1)
    assert first is not None
    clock.advance(timedelta(seconds=1))
    assert not queue.renew(first, clock.now().timestamp(), 10)
    assert not queue.complete(first)
    assert queue.recover(clock.now().timestamp()) == 1
    clock.advance(timedelta(seconds=1))
    second = queue.claim(next_owner, clock.now().timestamp(), 10)
    assert second is not None and second.attempts == 2
    for stale in (first, replace(second, lease_owner="foreign")):
        assert not queue.complete(stale)
        assert not queue.fail(stale, error="late", retry=True)
        assert not queue.fail(stale, error="late", retry=False)
        assert not queue.cancel(stale)
        assert not queue.renew(stale, clock.now().timestamp(), 100)
        assert queue.get(job_id) == second
    assert queue.renew(second, clock.now().timestamp(), 20)
    assert queue.complete(second)
    assert queue.counts()["succeeded"] == 1


def test_claim_empty_expired_and_concurrent(paths: AureusPaths, clock: ManualClock) -> None:
    queue = JobQueue(paths.database_file, clock)
    now = clock.now().timestamp()
    timings = []
    observer = timings.append
    add_write_timing_observer(observer)
    try:
        assert queue.claim("idle", now, 10) is None
        assert not timings
    finally:
        remove_write_timing_observer(observer)
    job_id = queue.enqueue("candidate", priority=PRIORITY_BACKGROUND, payload={})
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = list(pool.map(lambda owner: queue.claim(owner, now, 10), ("one", "two")))
    assert [job.id for job in jobs if job is not None] == [job_id]
    assert queue.claim("recover", now + 10, 10) is None
    recovered = queue.claim("retry", now + 11, 10)
    assert recovered is not None and recovered.id == job_id and recovered.attempts == 2
