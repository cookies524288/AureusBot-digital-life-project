"""Process-local sampling for the R153 synthetic replay only."""

import ctypes
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from types import FrameType

from scripts import bench_web_load as bench

INTERVAL = 0.020

if sys.platform == "win32":
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel.GetProcessIoCounters.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_ulonglong)]
    _kernel.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel.OpenThread.restype = wintypes.HANDLE
    _kernel.GetThreadTimes.argtypes = [wintypes.HANDLE, *([ctypes.POINTER(ctypes.c_ulonglong)] * 4)]
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def _io() -> tuple[int, int] | None:
    if sys.platform != "win32":
        return None
    counters = (ctypes.c_ulonglong * 6)()
    if not _kernel.GetProcessIoCounters(_kernel.GetCurrentProcess(), counters):
        return None
    return counters[3], counters[4]


def _thread_cpu_ms(identifier: int) -> float | None:
    if sys.platform != "win32":
        return None
    # THREAD_QUERY_LIMITED_INFORMATION only, for threads enumerated in this process.
    handle = _kernel.OpenThread(0x0800, False, identifier)
    if not handle:
        return None
    try:
        values = [ctypes.c_ulonglong() for _ in range(4)]
        if not _kernel.GetThreadTimes(handle, *(ctypes.byref(value) for value in values)):
            return None
        return (values[2].value + values[3].value) / 10_000
    finally:
        _kernel.CloseHandle(handle)


def _location(frame: FrameType | None) -> str | None:
    """Read only code names. Ignore packages outside the application and idle workers."""
    while frame is not None:
        filename = frame.f_code.co_filename.replace("\\", "/")
        if filename.endswith("/threading.py") and frame.f_code.co_name == "wait":
            return None
        if "/aureus/" in filename:
            name = filename.rsplit("/aureus/", 1)[1].removesuffix(".py").replace("/", ".")
            return f"{name}.{frame.f_code.co_qualname}"
        frame = frame.f_back
    return None


@dataclass
class Sampler:
    """Align observations on the same monotonic origin as WriteTiming."""

    environment: bench.BenchEnvironment
    origin: float
    intervals: list[dict[str, object]] = field(default_factory=list)
    stacks: Counter[str] = field(default_factory=Counter)
    _previous_cpu: dict[int, float] = field(default_factory=dict)
    _previous_io: tuple[int, int] | None = None
    _previous_wall: float | None = None
    _previous_process: float | None = None

    def run(self, stop: threading.Event) -> None:
        """Bound the allocation and sample count, including a stalled drain."""
        while len(self.intervals) < 501:
            self.observe()
            if stop.wait(INTERVAL) or time.monotonic() >= self.origin + 10:
                break

    def observe(self) -> None:
        """CPU deltas show execution between samples. Ready times and I/O causes stay unknown."""
        environment = self.environment
        now = time.monotonic()
        cpu = time.process_time()
        io = _io()
        previous_io = self._previous_io
        frames = sys._current_frames()
        threads = []
        try:
            for thread in threading.enumerate():
                tid = thread.native_id
                if tid is None or thread.ident is None or thread is threading.current_thread():
                    continue
                earlier = self._previous_cpu.get(tid)
                current = _thread_cpu_ms(tid)
                location = _location(frames.get(thread.ident))
                if location is not None:
                    self.stacks[location] += 1
                if current is not None:
                    self._previous_cpu[tid] = current
                delta = None if current is None or earlier is None else current - earlier
                if location is not None or delta:
                    threads.append([tid, delta, location])
        finally:
            frames.clear()
        pool, queue = environment.reader_pool, environment.write_queue
        assert pool is not None and queue is not None
        with pool._condition:
            leased = pool._in_use
        pending, age = queue.pending_snapshot()
        self.intervals.append(
            {
                "start_ms": None
                if self._previous_wall is None
                else (self._previous_wall - self.origin) * 1000,
                "end_ms": (now - self.origin) * 1000,
                "process_cpu_ms": None
                if self._previous_process is None
                else (cpu - self._previous_process) * 1000,
                "io_read_write_bytes": None
                if io is None or previous_io is None
                else [io[0] - previous_io[0], io[1] - previous_io[1]],
                "threads": threads,
                "pool_leases": leased,
                "pending": pending,
                "pending_max_age_ms": None if age is None else age * 1000,
                "wal_bytes": bench._sidecar_size(environment.paths.database_file, "-wal"),
                "resident_bytes": bench._resident_bytes(),
                "observed_ms": (time.monotonic() - self.origin) * 1000,
            }
        )
        self._previous_wall, self._previous_process, self._previous_io = now, cpu, io

    def report(self) -> dict[str, object]:
        """Keep unavailable measurements separate from observed zeroes."""
        return {
            "thread_columns": ["native_id", "cpu_delta_ms", "nearest_application_frame"],
            "frames": self.stacks.most_common(),
            "intervals": self.intervals,
            "ready_time": None,
            "file_specific_io": None,
            "checkpoint_progress": None,
            "notes": (
                "CPU is quantized. Stack samples include blocked threads. CPU deltas apply "
                "to the preceding interval, not necessarily to its final frame. Process I/O "
                "includes all handles. Leases do not establish active snapshots. WAL length "
                "does not measure checkpoint work."
            ),
        }
