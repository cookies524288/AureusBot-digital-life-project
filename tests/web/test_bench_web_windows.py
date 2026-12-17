"""合成压测分窗验收（D382）。"""

import asyncio
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from io import StringIO
from os import stat_result
from pathlib import Path
from threading import Event, Thread, current_thread
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from aureus.common.sqlite import WritePhases, WriteTiming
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


@pytest.mark.parametrize(
    "override",
    [
        {"seeded": False},
        {"seeded": 1},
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
    state = {"seeded": True, "scale": asdict(SCALE), "emoji_count": SCALE.emojis, **override}
    _assert_state_rejected(tmp_path, json.dumps(state))


@pytest.mark.parametrize("marker", ["{", "[]", '{"seeded": true, "emoji_count": 5}'])
def test_damaged_or_legacy_bench_state_rejected(tmp_path: Path, marker: str) -> None:
    _assert_state_rejected(tmp_path, marker)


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
