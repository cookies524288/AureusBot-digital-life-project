"""合成压测分窗验收（D382）。"""

import asyncio
import json
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from io import StringIO
from os import stat_result
from pathlib import Path
from threading import Event, Thread, current_thread
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from aureus.common import ManualClock, sqlite
from aureus.common.sqlite import WritePhases, WriteTiming
from scripts import bench_metrics
from scripts import bench_web_load as bench

SCALE = bench.Scale(20, 5, 5, 50, 10, 123)


@pytest.mark.asyncio
async def test_cold_thumbnail_waits_for_render_inventory_off_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with bench.open_environment(tmp_path, replace(SCALE, emojis=2)) as environment:
        cache = environment.emojis.thumbnails
        first, second = sorted(environment.emojis.thumbnail_digests())
        original = environment.emojis.read_catalog_media(first)
        source = environment.emojis.read_catalog_media(second)
        assert original and source
        cache.render(first, original)
        cached = cache.cached_path(first)
        assert cached
        targets = [(1, second), (2, first)]
        cold = next(e for e in bench._endpoints(environment, targets) if e.name == "thumbnail_cold")
        inventory_ready = Event()
        attempted = Event()
        contenders: list[Thread] = []
        lock = cache._lock
        inventory = cache._files

        class ObservedLock:
            def __enter__(self) -> None:
                if lock.locked():
                    contenders.append(current_thread())
                    attempted.set()
                lock.acquire()

            def __exit__(self, *_args: object) -> None:
                lock.release()

        def pause_after_inventory() -> dict[str, tuple[Path, int]]:
            files = inventory()
            assert first in files
            inventory_ready.set()
            assert attempted.wait(timeout=5)
            return files

        def cold_response(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/api/webui/emoji/2/thumbnail"
            assert not cached.exists()
            return httpx.Response(202)

        monkeypatch.setattr(cache, "_lock", ObservedLock())
        monkeypatch.setattr(cache, "_files", pause_after_inventory)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(cold_response), base_url=bench.BENCH_ORIGIN
        ) as client:
            with ThreadPoolExecutor(max_workers=1) as pool:
                rendering = pool.submit(cache.render, second, source)
                try:
                    assert await asyncio.to_thread(inventory_ready.wait, 5)
                    assert await cold.request(client, 0) == 202
                finally:
                    # A direct unlink bypasses the lock and invalidates the renderer's inventory.
                    attempted.set()
                assert rendering.result(timeout=5)[1]
        assert len(contenders) == 1 and contenders[0] is not current_thread()
        assert cache.cached(first) is None and cache.cached(second)
        assert environment.emojis.read_catalog_media(first) == original
        assert environment.emojis.read_catalog_media(second) == source


def test_benchmark_environment_closes_thumbnail_workers(tmp_path: Path) -> None:
    started = Event()
    workers: list[Thread] = []
    with bench.open_environment(tmp_path, SCALE) as environment:
        cache = environment.emojis.thumbnails
        digest = next(iter(environment.emojis.thumbnail_digests()))

        def read() -> bytes | None:
            workers.append(current_thread())
            started.set()
            return environment.emojis.read_catalog_media(digest)

        cache.schedule(digest, read)
        assert started.wait(timeout=5)
    with pytest.raises(RuntimeError, match="关闭"):
        cache.schedule(digest, read)
    (worker,) = workers
    worker.join(timeout=5)
    assert not worker.is_alive()


def test_bench_reuses_only_the_initial_scale(tmp_path: Path) -> None:
    with bench.open_environment(tmp_path, SCALE) as environment:
        database = environment.paths.database_file
        bench._inbox_writer(environment.inbox)()
    marker = tmp_path / bench.STATE_FILE_NAME
    stored = marker.read_bytes()
    assert json.loads(stored) == {
        "seeded": True,
        "index_seeded": True,
        "scale": asdict(SCALE),
        "emoji_count": SCALE.emojis,
    }
    original = database.read_bytes()
    for changed in (replace(SCALE, seed=456), replace(SCALE, inbox_messages=51)):
        with (
            pytest.raises(RuntimeError, match="--workdir"),
            bench.open_environment(tmp_path, changed),
        ):
            pytest.fail("不能把旧数据当作新规模的样本")
        assert database.read_bytes() == original
        assert marker.read_bytes() == stored
    with bench.open_environment(tmp_path, SCALE) as reused:
        assert reused.emoji_count == SCALE.emojis
        with closing(sqlite3.connect(database)) as connection:
            count = connection.execute("SELECT count(*) FROM inbox_messages").fetchone()[0]
        assert count == SCALE.inbox_messages + 1
    assert marker.read_bytes() == stored


def test_expression_snapshot_is_complete_before_benchmark_and_preserved(tmp_path: Path) -> None:
    """初始快照可直接检索，复用时不重建，也不修补残缺快照。"""
    with bench.open_environment(tmp_path, SCALE) as env:
        index = env.index
        entries = env.vector_entries
        assert len(index.indexed(bench.INDEX_SPACE, entries)) == SCALE.vectors
        env.publish_vectors()
        latest = index.indexed(bench.INDEX_SPACE, entries)
    with bench.open_environment(tmp_path, SCALE) as reused:
        assert reused.index.indexed(bench.INDEX_SPACE, reused.vector_entries) == latest
    partial = latest[:-1]
    index.rebuild(
        bench.INDEX_SPACE, [row.entry for row in partial], [row.vector for row in partial]
    )
    with pytest.raises(RuntimeError, match="--workdir"), bench.open_environment(tmp_path, SCALE):
        pytest.fail("缺失活动向量的压测库不应被复用")
    assert index.missing(bench.INDEX_SPACE, entries) == [latest[-1].entry]


@pytest.mark.parametrize(
    "override",
    [
        {"seeded": False},
        {"seeded": 1},
        {"index_seeded": False},
        {"index_seeded": 1},
        {"emoji_count": 1},
        {"emoji_count": 4},
        {"emoji_count": 5.0},
        {"emoji_count": "5"},
        {"scale": None},
        {"scale": {"seed": 123}},
        {"scale": {**asdict(SCALE), "vectors": 10.0}},
        {"scale": {**asdict(SCALE), "seed": "123"}},
    ],
)
def test_invalid_bench_state_rejected_before_opening_database(
    tmp_path: Path, override: dict[str, object]
) -> None:
    state = {
        "seeded": True,
        "index_seeded": True,
        "scale": asdict(SCALE),
        "emoji_count": SCALE.emojis,
        **override,
    }
    _assert_state_rejected(tmp_path, json.dumps(state))


@pytest.mark.parametrize("marker", ["{", "[]", '{"seeded": true, "emoji_count": 5}'])
def test_damaged_or_legacy_bench_state_rejected(tmp_path: Path, marker: str) -> None:
    _assert_state_rejected(tmp_path, marker)


def test_legacy_marker_only_supports_inbox_benchmark(tmp_path: Path) -> None:
    marker = json.dumps({"seeded": True, "scale": asdict(SCALE), "emoji_count": SCALE.emojis})
    _assert_state_rejected(tmp_path, marker)
    assert bench._read_bench_state(tmp_path / bench.STATE_FILE_NAME, SCALE) == SCALE.emojis


def _assert_state_rejected(workdir: Path, marker: str) -> None:
    database = bench.AureusPaths(workdir).database_file
    database.parent.mkdir(parents=True, exist_ok=True)
    database.write_bytes(b"not a SQLite file")
    state_file = workdir / bench.STATE_FILE_NAME
    state_file.write_text(marker, encoding="utf-8")
    with pytest.raises(RuntimeError, match="--workdir"), bench.open_environment(workdir, SCALE):
        pytest.fail("错误的初始化记录不应被复用")
    assert state_file.read_text(encoding="utf-8") == marker
    assert database.read_bytes() == b"not a SQLite file"


@pytest.mark.asyncio
@pytest.mark.parametrize("target_count", [1, 3])
async def test_approval_worker_rotates_targets_and_changes_verdict(
    tmp_path: Path, target_count: int
) -> None:
    with bench.open_environment(tmp_path, SCALE) as environment:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=environment.app),
            base_url=bench.BENCH_ORIGIN,
            headers={"Origin": bench.BENCH_ORIGIN},
        ) as client:
            login = await client.post("/api/login", json={"password": bench.BENCH_PASSWORD})
            assert login.status_code == 200
            targets = (await bench.resolve_emoji_targets(client, SCALE.emojis))[:target_count]
            endpoints = bench._endpoints(environment, targets)
            approval = next(endpoint for endpoint in endpoints if endpoint.name == "emoji_review")
            assert approval.concurrency == 1
            assert approval.pause_seconds == bench.APPROVAL_PAUSE_SECONDS
            with closing(sqlite3.connect(environment.paths.database_file)) as database:
                query = "SELECT digest, verdict FROM emoji_reviews"
                expected = dict(database.execute(query))
                for verdict in ("approved", "rejected", "approved"):
                    for _, digest in targets:
                        assert expected.get(digest) != verdict
                        assert await approval.request(client, 0) == 200
                        expected[digest] = verdict
                        assert dict(database.execute(query)) == expected


def test_window_report_persists_independent_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timers: list[asyncio.TimerHandle] = []
    stop = bench.WindowReport.stop

    def observe_stop(windows: bench.WindowReport) -> None:
        assert windows._timer is not None
        timers.append(windows._timer)
        stop(windows)

    monkeypatch.setattr(bench.WindowReport, "stop", observe_stop)
    report = tmp_path / "report.jsonl"
    workdir = tmp_path / "bench"
    args = [
        "--workdir",
        str(workdir),
        "--duration",
        "6",
        "--window-seconds",
        "3",
        "--jsonl-report",
        str(report),
        "--expressions",
        "20",
        "--jargons",
        "5",
        "--emojis",
        "5",
        "--inbox",
        "50",
        "--vectors",
        "10",
    ]
    assert bench.main(args) == 0
    [timer] = timers
    assert timer.cancelled()
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert [row["window"] for row in rows] == [1, 2]
    assert rows[-1]["active_tasks"] == 1
    for row in rows:
        assert row["wiring"] == "standalone" and row["reader_pool_size"] == 0
        assert row["revision"] == rows[0]["revision"] and row["completed"]
        assert row["writes"]["inbox.add"]["priority_counts"]["direct"] > 0
        assert row["enabled_writers"] == list(bench_metrics.BACKGROUND_WRITERS)
        assert row["ok"] and row["expected_windows"] == 2
        assert row["active_tasks"] and row["database_bytes"] and row["python_heap_bytes"]
        if sys.platform == "win32":
            assert type(row["resident_bytes"]) is int and row["resident_bytes"] > 0
        else:
            assert row["resident_bytes"] is None
        assert row["writes"] and row["totals"]["non_2xx"] == 0
        assert all(item["count"] and item["p99_ms"] >= 0 for item in row["endpoints"].values())
        assert row["peak_requests"].keys() == row["endpoints"].keys()
        for name, peak in row["peak_requests"].items():
            assert 0 <= peak["start_ms"] <= peak["end_ms"]
            assert peak["end_ms"] - peak["start_ms"] == pytest.approx(
                row["endpoints"][name]["max_ms"]
            )
        delay = row["loop_delay"]
        assert delay["count"] > 0 and delay["due_ms"] > 0
        assert delay["max_ms"] == pytest.approx(max(0, delay["observed_ms"] - delay["due_ms"]))
    with closing(sqlite3.connect(bench.AureusPaths(workdir).database_file)) as database:
        keys = database.execute(
            "SELECT message_id FROM inbox_messages WHERE message_id LIKE 'bench-background-%'"
        ).fetchall()
        assert len(keys) > 1
        numbers = sorted(int(key.rsplit("-", 1)[1]) for (key,) in keys)
        assert numbers == list(range(1, len(keys) + 1))
    with pytest.raises(FileExistsError):
        bench.main(args)


@pytest.mark.asyncio
async def test_window_diagnostics_keep_first_peak_and_reset_on_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stream = StringIO()
    report = bench.WindowReport(stream, 1, SCALE, 3)
    stats = bench.RequestStats()
    writes = bench.WriteStats()
    loop = Mock(spec=asyncio.AbstractEventLoop)
    clock = Mock()
    monkeypatch.setattr(bench, "time", clock)

    def fire(lateness: float) -> None:
        interval, callback, due = loop.call_later.call_args.args
        assert interval == 0.1
        observed = due + lateness
        clock.perf_counter.return_value = observed
        callback(due)
        assert loop.call_later.call_args.args[-1] == observed + interval

    with bench.open_environment(tmp_path, SCALE) as environment:
        endpoint = bench._endpoints(environment, [(1, "fake")])[0]

        def finish(start: float, end: float) -> None:
            stats.add(endpoint.name, (end - start) * 1000, 200)
            report.record_request(endpoint.name, start, end)

        with monkeypatch.context() as patch:
            patch.setattr(bench, "asyncio", SimpleNamespace(get_running_loop=lambda: loop))
            report.start(100.0)
            fire(0.25)
            fire(0.25)
            fire(0.0)
        finish(100, 100.125)
        finish(100.125, 100.5)
        finish(100.5, 100.875)
        report.write(environment, [endpoint], stats, writes, 1, True)
        finish(100.875, 101.125)
        finish(101.25, 101.375)
        report.write(environment, [endpoint], stats, writes, 1, True)
        with monkeypatch.context() as patch:
            patch.setattr(bench, "asyncio", SimpleNamespace(get_running_loop=lambda: loop))
            fire(-0.001)
        finish(102, 102)
        report.write(environment, [endpoint], stats, writes, 1, True)
        report.stop()

    first, second, third = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert first["peak_requests"] == {endpoint.name: {"start_ms": 125, "end_ms": 500}}
    assert first["loop_delay"] == pytest.approx(
        {"count": 3, "max_ms": 250, "due_ms": 100, "observed_ms": 350}
    )
    assert second["peak_requests"] == {endpoint.name: {"start_ms": 875, "end_ms": 1125}}
    assert second["loop_delay"] == {
        "count": 0,
        "max_ms": None,
        "due_ms": None,
        "observed_ms": None,
    }
    assert third["peak_requests"] == {endpoint.name: {"start_ms": 2000, "end_ms": 2000}}
    assert third["loop_delay"]["count"] == 1 and third["loop_delay"]["max_ms"] == 0


@pytest.mark.asyncio
async def test_window_cancels_loop_probe_when_request_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = bench.WindowReport(StringIO(), 1, SCALE, 1)
    timers: list[asyncio.TimerHandle] = []

    async def broken(_client: httpx.AsyncClient, _worker: int) -> int:
        assert report._timer is not None
        timers.append(report._timer)
        raise RuntimeError("合成请求失败")

    monkeypatch.setattr(bench, "_endpoints", lambda *_: [bench.Endpoint("broken", 1, broken)])
    with (
        bench.open_environment(tmp_path, SCALE) as environment,
        pytest.raises(ExceptionGroup) as error,
    ):
        await bench.run_bench(environment, 1, no_writers=True, windows=report)
    assert error.group_contains(RuntimeError, match="合成请求失败")
    [timer] = timers
    assert timer.cancelled() and report._timer is None


@pytest.mark.asyncio
async def test_window_keeps_only_peak_hold_sample_for_each_operation(tmp_path: Path) -> None:
    with bench.open_environment(tmp_path, SCALE) as environment:
        endpoint = bench._endpoints(environment, [(1, "fake")])[0]
        stats = bench.RequestStats()
        writes = bench.WriteStats()
        stream = StringIO()
        report = bench.WindowReport(stream, 1, SCALE, 2)
        database = tmp_path / "private-database.db"
        writes.record(WriteTiming("add", database, 9, 1, "error", writer_cpu_seconds=1))
        writes.record(
            WriteTiming(
                "add",
                database,
                2,
                15,
                "committed",
                phases=WritePhases(1, 2, 3, 4, 5),
                writer_cpu_seconds=0.5,
            )
        )
        writes.record(WriteTiming("add", database, 3, 4, "committed", 8, queued=True))
        writes.record(WriteTiming("other", database, 5, 0, "gate_timeout", 7, queued=True))
        stats.add(endpoint.name, 10, 200)
        report.write(environment, [endpoint], stats, writes, 1, False)
        assert not writes.max_held_sample
        writes.record(
            WriteTiming("add", database, 0, 3, "committed", 0, WritePhases(5, 4, 2, 1, 6), True)
        )
        stats.add(endpoint.name, 10, 200)
        report.write(environment, [endpoint], stats, writes, 1, False)
    assert database.name not in stream.getvalue()
    first, second = [json.loads(line)["writes"] for line in stream.getvalue().splitlines()]
    assert first["add"] == {
        "count": 3,
        "failed_count": 1,
        "max_wait_ms": 9000,
        "max_queue_wait_ms": 8000,
        "max_held_ms": 15000,
        "max_held_sample": {
            "result": "committed",
            "writer_cpu_ms": 500,
            "queued": False,
            "timing_scope": "gate_acquired_to_release",
            "gate_wait_ms": 2000,
            "queue_wait_ms": 0,
            "interval_ms": None,
            "time_overlap_only_not_causality": None,
            "phases_ms": {
                "connection": 1000,
                "begin": 2000,
                "body": 3000,
                "transaction_exit": 4000,
                "close": 5000,
            },
        },
    }
    timeout = first["other"]["max_held_sample"]
    assert first["other"]["failed_count"] == 1 and first["other"]["max_queue_wait_ms"] == 7000
    assert timeout["writer_cpu_ms"] is None
    assert timeout["queued"] and timeout["result"] == "gate_timeout"
    assert timeout["queue_wait_ms"] == 7000 and timeout["gate_wait_ms"] == 5000
    assert timeout["phases_ms"] is None
    assert list(second) == ["add"]
    assert second["add"]["count"] == 1 and second["add"]["max_held_ms"] == 3000
    assert second["add"]["failed_count"] == second["add"]["max_queue_wait_ms"] == 0
    peak = second["add"]["max_held_sample"]
    assert peak["queued"] and peak["timing_scope"] == "begin_to_transaction_exit"
    assert peak["queue_wait_ms"] == peak["gate_wait_ms"] == 0
    assert peak["result"] == "committed" and peak["phases_ms"]["transaction_exit"] == 1000


@pytest.mark.asyncio
async def test_window_reports_real_write_interval_overlap_without_inventing_intervals(
    tmp_path: Path,
) -> None:
    stream = StringIO()
    report = bench.WindowReport(stream, 1, SCALE, 1)
    stats = bench.RequestStats()
    writes = bench.WriteStats()
    database = tmp_path / "private-database.db"
    with bench.open_environment(tmp_path, SCALE) as environment:
        endpoint = bench._endpoints(environment, [(1, "fake")])[0]
        stats.add(endpoint.name, 1, 200)
        report.start(100.0)
        report.record_request(endpoint.name, 100.010, 100.030)
        report._delay.due_ms = 15
        report._delay.observed_ms = 25
        writes.record(
            WriteTiming(
                "add",
                database,
                0,
                0.020,
                "committed",
                monotonic_started=100.020,
                monotonic_ended=100.040,
            )
        )
        writes.record(WriteTiming("synthetic", database, 0, 1, "committed"))
        report.write(environment, [endpoint], stats, writes, 1, True)
        report.stop()

    payload = json.loads(stream.getvalue())
    correlated = payload["writes"]["add"]["max_held_sample"]
    assert correlated["interval_ms"] == pytest.approx([20, 40])
    assert correlated["time_overlap_only_not_causality"] == {
        endpoint.name: {"interval_ms": pytest.approx([10, 30]), "overlap_ms": pytest.approx(10)},
        "loop_delay": {"interval_ms": [15, 25], "overlap_ms": pytest.approx(5)},
    }
    uncorrelated = payload["writes"]["synthetic"]["max_held_sample"]
    assert uncorrelated["interval_ms"] is None
    assert uncorrelated["time_overlap_only_not_causality"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, 500])
async def test_window_rejects_missing_or_failed_sample(tmp_path: Path, failure: int | None) -> None:
    with bench.open_environment(tmp_path, SCALE) as environment:
        endpoint = bench._endpoints(environment, [(1, "fake")])[0]
        stats = bench.RequestStats()
        writes = bench.WriteStats()
        stream = StringIO()
        report = bench.WindowReport(stream, 1, SCALE, 2)
        stats.add(endpoint.name, 10, 200)
        report.write(environment, [endpoint], stats, writes, 1, True)
        assert not stats.durations
        if failure:
            stats.add(endpoint.name, 11, failure)
        with pytest.raises(RuntimeError, match="第 2 窗"):
            report.write(environment, [endpoint], stats, writes, 1, True)
        assert not json.loads(stream.getvalue().splitlines()[-1])["ok"]


@pytest.mark.asyncio
async def test_window_samples_live_sqlite_sidecars_and_their_removal(tmp_path: Path) -> None:
    environment = Mock(spec=bench.BenchEnvironment)
    environment.paths = bench.AureusPaths(tmp_path)
    environment.wiring = "standalone"
    environment.preparation_seconds = 0
    environment.reader_pool = None
    environment.revision = None
    environment.sessions = Mock()
    environment.sessions.activity_report.return_value = {}
    database = environment.paths.database_file
    database.parent.mkdir(parents=True)
    wal = database.with_name(database.name + "-wal")
    shm = database.with_name(database.name + "-shm")
    endpoint = Mock(spec=bench.Endpoint)
    endpoint.name = "feed"
    stream = StringIO()
    report = bench.WindowReport(stream, 1, SCALE, 2)

    def sample() -> None:
        stats = bench.RequestStats()
        stats.add(endpoint.name, 10, 200)
        report.write(environment, [endpoint], stats, bench.WriteStats(), 1, True)

    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        connection.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY)")
        connection.commit()
        main_size = database.stat().st_size
        wal_size, shm_size = wal.stat().st_size, shm.stat().st_size
        assert wal_size > 0 and shm_size > 0
        sample()
        # Copying pages back to the main file would change the workload under test.
        assert database.stat().st_size == main_size
    assert not wal.exists() and not shm.exists()
    sample()
    first, last = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert first["database_bytes"] == main_size
    assert first["wal_bytes"] == wal_size and first["shm_bytes"] == shm_size
    assert last["database_bytes"] == database.stat().st_size
    assert last["wal_bytes"] == last["shm_bytes"] == 0


def test_sidecar_permission_error_is_not_reported_as_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "example.db"
    stat = Path.stat

    def deny_wal(path: Path, *, follow_symlinks: bool = True) -> stat_result:
        if path.name == "example.db-wal":
            raise PermissionError("synthetic denial")
        return stat(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", deny_wal)
    with pytest.raises(PermissionError, match="synthetic denial"):
        bench._sidecar_size(database, "-wal")


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [0, 1])
async def test_inbox_page_borrows_only_for_legacy_lookahead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: int
) -> None:
    clock = ManualClock(datetime(2026, 12, 25, tzinfo=UTC))
    monkeypatch.setattr(bench, "SystemClock", lambda: clock)
    scale = replace(
        SCALE, inbox_messages=bench.INBOX_CONVERSATION_COUNT * bench.MESSAGE_PAGE_LIMIT + extra
    )
    with bench.open_environment(tmp_path, scale, wiring="runtime") as env:
        pool = env.reader_pool
        assert pool is not None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=env.app),
            base_url=bench.BENCH_ORIGIN,
            headers={"Origin": bench.BENCH_ORIGIN},
        ) as client:
            login = await client.post("/api/login", json={"password": bench.BENCH_PASSWORD})
            assert login.status_code == 200
            pool.take_count()
            key = env.first_conversation
            response = await client.get(
                "/api/inbox/messages",
                params={
                    "platform": key.platform,
                    "account_id": key.account_id,
                    "kind": key.kind,
                    "recipient_id": key.recipient_id,
                    "page": 1,
                    "limit": bench.MESSAGE_PAGE_LIMIT,
                },
            )
            assert response.status_code == 200
            page = response.json()
            assert len(page["messages"]) == bench.MESSAGE_PAGE_LIMIT
            assert (page["next_before_id"] is not None) == bool(extra)
            assert pool.take_count() == (0 if extra else 1)
            with sqlite.read_only_connection(env.paths.database_file) as reader:
                assert reader.execute("PRAGMA query_only").fetchone()[0] == 1
            assert pool.take_count() == 1


def test_expression_batches_commit_across_reopens_and_wraparound(tmp_path: Path) -> None:
    """同一合成库重开、跨轮和不足一批的尾部都要实际发布。"""

    def snapshot(environment: bench.BenchEnvironment) -> dict[str, tuple[float, ...]]:
        rows = environment.index.indexed(bench.INDEX_SPACE, environment.vector_entries)
        return {row.entry.entry_key: tuple(row.vector) for row in rows}

    batch = bench.INDEX_BATCH_SIZE
    scale = replace(SCALE, expressions=batch + 1, vectors=batch + 1)
    for sizes in ((batch, 1), (batch, 1, batch), (1,)):
        with bench.open_environment(tmp_path, scale) as env:
            writes = bench.WriteStats(database=env.paths.database_file)
            previous = snapshot(env)
            for expected in sizes:
                sqlite.add_write_timing_observer(writes.record)
                try:
                    env.publish_vectors()
                finally:
                    sqlite.remove_write_timing_observer(writes.record)
                report = writes.report(reset=True)
                stages = report["memory.expression_index_stage"]["committed_count"]
                assert isinstance(stages, int) and stages >= 1
                assert report["memory.expression_index_commit"]["committed_count"] == 1
                assert "memory.expression_index_cancel" not in report
                current = snapshot(env)
                assert current.keys() == previous.keys()
                assert sum(previous[key] != value for key, value in current.items()) == expected
                previous = current


@pytest.mark.asyncio
async def test_runtime_wiring_reports_actual_writers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(datetime(2026, 12, 25, tzinfo=UTC))
    monkeypatch.setattr(bench, "SystemClock", lambda: clock)
    with bench.open_environment(tmp_path, SCALE, wiring="runtime") as env:
        database = env.paths.database_file
        queue, pool = env.write_queue, env.reader_pool
        assert queue is not None and pool is not None
        assert env.timeline._writer is None
        with sqlite.read_only_connection(database) as first:
            assert first.execute("PRAGMA query_only").fetchone()[0] == 1
        with sqlite.read_only_connection(database) as second:
            assert first is second
        assert pool.take_count() >= 2
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=env.app),
            base_url=bench.BENCH_ORIGIN,
            headers={"Origin": bench.BENCH_ORIGIN},
        ) as client:
            login = await client.post("/api/login", json={"password": bench.BENCH_PASSWORD})
            assert login.status_code == 200
            targets = await bench.resolve_emoji_targets(client, SCALE.emojis)
            approval = next(e for e in bench._endpoints(env, targets) if e.name == "emoji_review")
            writes = bench.WriteStats(database=database, origin=time.perf_counter())
            sqlite.add_write_timing_observer(writes.record)
            try:
                for action in (
                    bench._inbox_writer(env.inbox),
                    bench._language_writer(env.language),
                    env.publish_vectors,
                    bench._timeline_writer(env.timeline),
                ):
                    await asyncio.to_thread(action)
                clock.advance(timedelta(seconds=31))
                assert await approval.request(client, 0) == 200
                env.sessions.request_finished(time.perf_counter())
                assert await asyncio.to_thread(env.inbox.visible_conversation_keys)
                assert await asyncio.to_thread(env.sessions.flush_pending)
            finally:
                sqlite.remove_write_timing_observer(writes.record)
        evidence = json.loads(json.dumps(writes.report()))
        assert "session.create" not in evidence
        assert set(bench_metrics.BACKGROUND_WRITERS) <= evidence.keys()
        activity = env.sessions.activity_report()
        assert activity["persisted"] == activity["responses"] == activity["triggered"] == 1
        assert activity["peak_pending"] == 1 and activity["pending"] == 0
        assert (
            activity["max_response_ms"] is not None and activity["max_persistence_ms"] is not None
        )
        observed_threads = set()
        for operation, priority in {
            "inbox.add": 1,
            "timeline.write": 1,
            "memory.emoji.review_catalog": 0,
            "memory.language.observe_samples": 2,
            "session.touch": 2,
        }.items():
            item = evidence[operation]
            assert item["path_counts"] == {"queued": 1}
            assert item["priority_counts"] == {str(priority): 1}
            assert item["scope_counts"] == {"begin_to_transaction_exit": 1}
            observed_threads.add(item["max_held_sample"]["writer_thread_id"])
            assert item["distributions"]["setup"]["count"] == 1
            assert item["distributions"]["queue_wait"]["count"] == 1
        assert len(observed_threads) == 1 and None not in observed_threads
        assert evidence["memory.expression_index_commit"]["path_counts"] == {"direct": 1}
        assert evidence["timeline.write"]["connection_counts"] == {"reuse": 1}
        assert queue.pending_snapshot() == (0, None)
    assert not queue._worker.is_alive()
    with pytest.raises(sqlite3.ProgrammingError):
        first.execute("SELECT 1")
    assert pool.take_count() > 0
    with sqlite.read_only_connection(database) as outside:
        assert outside.execute("SELECT 1").fetchone()[0] == 1
    assert pool.take_count() == 0


def test_invalid_wiring_rejected_before_setup(tmp_path: Path) -> None:
    with (
        pytest.raises(ValueError, match="--wiring"),
        bench.open_environment(
            tmp_path,
            SCALE,
            wiring="invalid",  # type: ignore[arg-type]
        ),
    ):
        pytest.fail("Unexpected environment")
    assert not list(tmp_path.iterdir())


def test_failed_runtime_setup_closes_workers_and_readers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workers: list[Thread] = []
    registered: list[bench.ReaderPool] = []

    def broken(*args: object) -> None:
        timeline, sessions = args[2:4]
        assert isinstance(timeline, bench.TimelineDatabase)
        assert isinstance(sessions, bench.SessionStore)
        queue = timeline._write_queue
        assert queue is not None and sessions._flush_thread is not None
        workers.extend((queue._worker, sessions._flush_thread))
        raise RuntimeError("fixture failed")

    def track(path: Path, pool: bench.ReaderPool) -> None:
        registered.append(pool)
        sqlite.register_read_pool(path, pool)

    monkeypatch.setattr(bench, "_build_app", broken)
    monkeypatch.setattr(bench, "register_read_pool", track)
    with (
        pytest.raises(RuntimeError, match="fixture failed"),
        bench.open_environment(tmp_path, SCALE, wiring="runtime"),
    ):
        pytest.fail("Failed construction must not yield")
    assert len(workers) == 2 and not any(worker.is_alive() for worker in workers)
    (pool,) = registered
    assert not pool._opened and pool._connection_count == 0
    assert not any(pool in pools for pools in sqlite._shared_read_pools.values())


def test_distributions_keep_distinct_peaks_and_exact_counts(tmp_path: Path) -> None:
    database = tmp_path / "never-export-this.db"
    writes = bench.WriteStats(database=database, origin=10.0)
    first = WriteTiming(
        "op",
        database,
        0,
        0.250,
        "committed",
        queued=True,
        sample_id=1,
        gate_held_seconds=0.255,
        caller_seconds=0.4,
        caller_result="committed",
        priority=1,
        setup_seconds=0,
        connection_mode="reuse",
        monotonic_submitted=10.75,
        monotonic_completed=11.15,
    )
    writes.record(replace(first, database=tmp_path / "unrelated.db"))
    assert not writes.report(reset=True)
    writes.record(first)
    writes.record(replace(first, sample_id=2, gate_held_seconds=0.301))
    writes.record(replace(first, sample_id=3, caller_seconds=0.8, caller_result="callback_error"))
    writes.record(replace(first, sample_id=4, caller_seconds=0.8))
    snapshot = json.loads(json.dumps(writes.report(reset=True)))
    assert not writes.report() and database.name not in str(snapshot)
    item = snapshot["op"]
    assert item["count"] == item["committed_count"] == 4 and item["failed_count"] == 1
    assert item["max_held_sample"]["sample_id"] == 1
    assert item["max_held_sample"]["caller_interval_ms"] == pytest.approx([750, 1150])
    metrics = item["distributions"]
    assert metrics["gate_held"]["max_sample"]["sample_id"] == 2
    assert metrics["caller"]["max_sample"]["sample_id"] == 3
    assert metrics["caller"]["p50_ms"] == 600 and metrics["caller"]["over_limit_count"] == 4
    assert metrics["held"]["over_limit_count"] == 0
    for number in range(1, bench_metrics.SAMPLE_CAPACITY + 9):
        writes.record(replace(first, sample_id=number, caller_seconds=number / 1000))
    latencies = json.loads(json.dumps(writes.report()))["op"]["distributions"]["caller"]
    assert latencies["retained_count"] == bench_metrics.SAMPLE_CAPACITY
    assert (
        latencies["count"]
        == latencies["max_sample"]["sample_id"]
        == bench_metrics.SAMPLE_CAPACITY + 8
    )
    assert latencies["over_limit_count"] == latencies["count"] - 250


@pytest.mark.asyncio
async def test_serial_deadline_stops_admission_but_retains_late_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 10.0

    async def delayed(_client: httpx.AsyncClient, _worker: int) -> int:
        nonlocal now
        now += bench.SERIAL_DEADLINE_SECONDS + 1
        return 200

    with bench.open_environment(tmp_path, SCALE, wiring="runtime") as env:
        monkeypatch.setattr(bench, "time", SimpleNamespace(perf_counter=lambda: now))
        monkeypatch.setattr(
            bench, "_endpoints", lambda *_: [bench.Endpoint("expression_list_24", 1, delayed)]
        )
        observers = list(sqlite._write_timing_observers)
        stats = await bench.run_serial_list(env, 5)
        assert not stats.completed and stats.duration_seconds == bench.SERIAL_DEADLINE_SECONDS + 1
        assert len(stats.durations["expression_list_24"]) == 1
        assert list(sqlite._write_timing_observers) == observers
        assert stats.diagnostics["pending_count"] == 0
