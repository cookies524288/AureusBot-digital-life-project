"""崩溃留痕：异常钩子、faulthandler、退出码、摘要内容和自动重启后的急停。"""

import asyncio
import base64
import faulthandler
import json
import sys
import threading
from argparse import Namespace
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from loguru import logger

from aureus.cli import chat_command, windows_launcher
from aureus.common import AureusPaths, ManualClock, configure_logging, shutdown_logging
from aureus.core import crash_report
from aureus.core.crash_report import (
    ABNORMAL_EXIT_CODE,
    CRASH_SUMMARY_FALLBACK_MESSAGE,
    CRASH_SUMMARY_MARKER,
    CrashExitError,
    CrashSummary,
    acknowledge_crash_summary,
    crash_summary_path,
    install_crash_handlers,
    loop_exception_handler,
    read_crash_summary,
    write_crash_summary,
)
from aureus.core.migrations import DatabaseVersionError, MigrationError
from aureus.safety import EmergencyStop

NOW = datetime(2026, 11, 29, 3, 4, 5, tzinfo=UTC)


class SyntheticError(RuntimeError):
    """测试用的异常，消息里带合成的聊天内容和用户 ID。"""


def synthetic_exception() -> SyntheticError:
    """制造带异常链的合成异常。"""
    try:
        try:
            raise LookupError("内层合成聊天 用户ID=987654 密钥=sk-synthetic")
        except LookupError as inner:
            raise SyntheticError("外层合成消息 你好，这是聊天正文") from inner
    except SyntheticError as error:
        return error


@pytest.fixture
def restore_crash_hooks() -> Iterator[None]:
    """还原进程级异常钩子和 faulthandler 状态，避免影响别的测试。"""
    original_sys = sys.excepthook
    original_threading = threading.excepthook
    was_enabled = faulthandler.is_enabled()
    yield
    sys.excepthook = original_sys
    threading.excepthook = original_threading
    faulthandler.disable()
    if crash_report._faulthandler_file is not None:
        crash_report._faulthandler_file.close()
        crash_report._faulthandler_file = None
    if was_enabled:
        faulthandler.enable()


@pytest.fixture
def logged_messages() -> Iterator[list[str]]:
    """接住 loguru 写出的消息和完整异常追踪。"""
    messages: list[str] = []
    sink = logger.add(messages.append, format="{message}\n{exception}")
    yield messages
    logger.remove(sink)


def test_unhandled_exceptions_are_logged(
    tmp_path: Path,
    restore_crash_hooks: None,
    logged_messages: list[str],
) -> None:
    install_crash_handlers(logger, tmp_path)
    error = synthetic_exception()

    sys.excepthook(type(error), error, error.__traceback__)
    thread = threading.Thread(target=lambda: None, name="synthetic-thread")
    threading.excepthook(
        threading.ExceptHookArgs((type(error), error, error.__traceback__, thread))
    )
    loop_exception_handler(
        None,
        {
            "message": "合成任务没有被等待",
            "exception": error,
            "task": SimpleNamespace(get_name=lambda: "aureus-web"),
            "source_traceback": [],
        },
    )

    text = "\n".join(logged_messages)
    assert "主线程未捕获的异常" in text
    assert "线程 synthetic-thread 未捕获的异常" in text
    assert "事件循环未处理异常" in text
    assert "aureus-web" in text
    assert "SyntheticError" in text and "LookupError" in text
    assert "外层合成消息" in text and "内层合成聊天" in text


def test_faulthandler_enabled_to_log_dir(tmp_path: Path, restore_crash_hooks: None) -> None:
    current = tmp_path / "faulthandler.log"
    current.write_text("上一份内容", encoding="utf-8")

    install_crash_handlers(logger, tmp_path)

    assert faulthandler.is_enabled()
    assert current.exists()
    assert (tmp_path / "faulthandler.previous.log").read_text(encoding="utf-8") == "上一份内容"


def test_error_shutdown_exits_abnormal_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    restore_crash_hooks: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary_line = CRASH_SUMMARY_MARKER + base64.b64encode(b'{"time":"2026-11-29"}').decode()
    monkeypatch.setattr(windows_launcher, "_launcher_home", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["aureus", "--tray"])

    def crash(*args: object, **kwargs: object) -> bool:
        raise CrashExitError(summary_line)

    monkeypatch.setattr(windows_launcher, "_launch", crash)

    assert windows_launcher.main() == ABNORMAL_EXIT_CODE
    output = capsys.readouterr().out
    assert CRASH_SUMMARY_MARKER in output
    fixed = base64.b64decode(output.split("AUREUS_WEB_ERROR=", 1)[1].splitlines()[0]).decode(
        "utf-8"
    )
    assert fixed == CRASH_SUMMARY_FALLBACK_MESSAGE


def test_requested_quit_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restore_crash_hooks: None
) -> None:
    monkeypatch.setattr(windows_launcher, "_launcher_home", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["aureus", "--tray"])
    monkeypatch.setattr(windows_launcher, "_launch", lambda *args, **kwargs: False)

    assert windows_launcher.main() == 0


def test_restart_request_exits_restart_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restore_crash_hooks: None
) -> None:
    monkeypatch.setattr(windows_launcher, "_launcher_home", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["aureus", "--tray"])
    monkeypatch.setattr(windows_launcher, "_launch", lambda *args, **kwargs: True)

    assert windows_launcher.main() == windows_launcher.RESTART_EXIT_CODE


def test_unexpected_launch_error_writes_summary_and_returns_abnormal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path)
    paths.ensure_directories()
    error = synthetic_exception()

    @contextmanager
    def fake_core(*args: object, **kwargs: object) -> Iterator[object]:
        yield SimpleNamespace(heartbeat=SimpleNamespace(request_stop=lambda: None))

    @contextmanager
    def fake_web(*args: object, **kwargs: object) -> Iterator[object]:
        yield object()

    class FakeTerminal:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def open(self) -> None:
            return None

        async def close(self) -> None:
            return None

    def fail_run(coroutine: object) -> None:
        coroutine.close()  # type: ignore[attr-defined]
        raise error

    monkeypatch.setattr(windows_launcher, "_open_running_web", lambda *a, **k: False)
    monkeypatch.setattr(windows_launcher, "open_core", fake_core)
    monkeypatch.setattr(windows_launcher, "open_web", fake_web)
    monkeypatch.setattr(windows_launcher, "WindowsTerminal", FakeTerminal)
    monkeypatch.setattr(windows_launcher.asyncio, "run", fail_run)

    with pytest.raises(CrashExitError) as raised:
        windows_launcher._launch(paths, fake=True, tray=True, opening_browser=False, owner_pid=None)

    summary = read_crash_summary(crash_summary_path(paths.log_dir))
    assert summary is not None
    assert summary.exception_type == "SyntheticError"
    assert summary.task_name == "aureus-launcher"
    assert summary.location.startswith("test_crash_handlers.py:")
    assert raised.value.summary_line is not None
    assert raised.value.summary_line.startswith(CRASH_SUMMARY_MARKER)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (DatabaseVersionError("数据库版本 'newer' 比软件新"), "数据库版本不兼容"),
        (MigrationError("迁移失败，已从迁移前备份恢复：合成错误"), "数据库迁移失败"),
    ],
)
def test_migration_startup_error_uses_reasoned_launcher_dialog(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: DatabaseVersionError | MigrationError,
    message: str,
) -> None:
    received: list[tuple[object, ...]] = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(windows_launcher, "_launcher_home", lambda: tmp_path)
    monkeypatch.setattr(sys, "argv", ["aureus"])

    def fail_launch(*args: object, **kwargs: object) -> bool:
        raise error

    monkeypatch.setattr(windows_launcher, "_launch", fail_launch)
    monkeypatch.setattr(
        windows_launcher.ctypes,
        "windll",
        SimpleNamespace(user32=SimpleNamespace(MessageBoxW=lambda *args: received.append(args))),
        raising=False,
    )

    assert windows_launcher.main() == 1
    message_box_text = received[0][1]
    assert isinstance(message_box_text, str)
    assert message in message_box_text
    assert str(error) in message_box_text
    assert "启动已停止" in message_box_text


def test_requested_quit_survives_a_shutdown_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path)
    paths.ensure_directories()
    error = synthetic_exception()

    @contextmanager
    def fake_core(*args: object, **kwargs: object) -> Iterator[object]:
        yield SimpleNamespace(heartbeat=SimpleNamespace(request_stop=lambda: None))

    @contextmanager
    def fake_web(*args: object, **kwargs: object) -> Iterator[object]:
        kwargs["request_shutdown"]()  # type: ignore[operator]
        yield object()

    class FakeTerminal:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def open(self) -> None:
            return None

        async def close(self) -> None:
            return None

    def fail_run(coroutine: object) -> None:
        coroutine.close()  # type: ignore[attr-defined]
        raise error

    monkeypatch.setattr(windows_launcher, "_open_running_web", lambda *a, **k: False)
    monkeypatch.setattr(windows_launcher, "open_core", fake_core)
    monkeypatch.setattr(windows_launcher, "open_web", fake_web)
    monkeypatch.setattr(windows_launcher, "WindowsTerminal", FakeTerminal)
    monkeypatch.setattr(windows_launcher.asyncio, "run", fail_run)

    assert (
        windows_launcher._launch(paths, fake=True, tray=True, opening_browser=False, owner_pid=None)
        is False
    )
    # 维护者已经要求退出：收尾出错也只记日志，不写崩溃摘要、不让启动器自动重启。
    assert read_crash_summary(crash_summary_path(paths.log_dir)) is None


def _restore_default_log_sink() -> None:
    """这些测试会关闭 loguru 的日志配置；恢复一个默认出口，避免影响后续测试。"""
    logger.remove()
    logger.add(sys.stderr)


def test_launcher_crash_chain_reaches_log_file_after_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path)
    paths.ensure_directories()
    error = synthetic_exception()

    @contextmanager
    def fake_core(*args: object, **kwargs: object) -> Iterator[object]:
        configure_logging(paths.log_dir, "DEBUG", to_console=False)
        try:
            yield SimpleNamespace(heartbeat=SimpleNamespace(request_stop=lambda: None))
        finally:
            shutdown_logging()

    @contextmanager
    def fake_web(*args: object, **kwargs: object) -> Iterator[object]:
        yield object()

    class FakeTerminal:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def open(self) -> None:
            return None

        async def close(self) -> None:
            return None

    def fail_run(coroutine: object) -> None:
        coroutine.close()  # type: ignore[attr-defined]
        raise error

    monkeypatch.setattr(windows_launcher, "_open_running_web", lambda *a, **k: False)
    monkeypatch.setattr(windows_launcher, "open_core", fake_core)
    monkeypatch.setattr(windows_launcher, "open_web", fake_web)
    monkeypatch.setattr(windows_launcher, "WindowsTerminal", FakeTerminal)
    monkeypatch.setattr(windows_launcher.asyncio, "run", fail_run)

    try:
        with pytest.raises(CrashExitError):
            windows_launcher._launch(
                paths, fake=True, tray=True, opening_browser=False, owner_pid=None
            )
    finally:
        _restore_default_log_sink()

    log = (paths.log_dir / "aureus.log").read_text(encoding="utf-8")
    assert "程序因未处理的异常退出" in log
    assert "SyntheticError" in log and "LookupError" in log
    assert "外层合成消息" in log and "内层合成聊天" in log


def test_chat_crash_chain_reaches_log_file_after_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path)
    paths.ensure_directories()
    error = synthetic_exception()
    args = Namespace(fake=True, qq_test_group=None)

    @contextmanager
    def fake_core(*args: object, **kwargs: object) -> Iterator[object]:
        configure_logging(paths.log_dir, "DEBUG", to_console=False)
        try:
            yield SimpleNamespace(heartbeat=SimpleNamespace(request_stop=lambda: None))
        finally:
            shutdown_logging()

    @contextmanager
    def fake_web(*args: object, **kwargs: object) -> Iterator[object]:
        yield object()

    async def fail_chat(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(chat_command, "install_crash_handlers", lambda *a, **k: None)
    monkeypatch.setattr(chat_command, "open_core", fake_core)
    monkeypatch.setattr(chat_command, "open_web", fake_web)
    monkeypatch.setattr(chat_command, "_chat", fail_chat)

    try:
        code = chat_command.run_chat_command(
            args, paths, read_line=lambda: "", write_line=lambda line: None
        )
    finally:
        _restore_default_log_sink()

    assert code == ABNORMAL_EXIT_CODE
    log = (paths.log_dir / "aureus.log").read_text(encoding="utf-8")
    assert "程序因未处理的异常退出" in log
    assert "SyntheticError" in log and "LookupError" in log
    assert "外层合成消息" in log and "内层合成聊天" in log


def test_web_task_exception_is_marked_for_crash_report() -> None:
    error = synthetic_exception()

    class FakeHeartbeat:
        def __init__(self) -> None:
            self.stop_requested = False

        def request_stop(self) -> None:
            self.stop_requested = True

        async def run(self, *, finalize: bool) -> None:
            while not self.stop_requested:
                await asyncio.sleep(0)

        async def finalize_shutdown(self) -> None:
            return None

    class FakeWeb:
        error: BaseException | None = None

        def bind_core_loop(self, _loop: asyncio.AbstractEventLoop) -> None:
            return None

        def set_crash_handler(self, _handler: object) -> None:
            return None

        def start(self, *, on_started: object, owner_pid: int | None) -> None:
            # 真实 WebServer 在网页线程里记下任务名后再抛出。
            crash_report.mark_crash_task(error, "aureus-web")
            raise error

        def stop(self) -> bool:
            return True

    class FakeTerminal:
        async def close(self) -> None:
            return None

    core = SimpleNamespace(
        settings=SimpleNamespace(
            runtime=SimpleNamespace(web=SimpleNamespace(port=0, loop_stall_log_seconds=0))
        ),
        heartbeat=FakeHeartbeat(),
        qq=None,
    )

    async def scenario() -> None:
        with pytest.raises(SyntheticError) as raised:
            await windows_launcher._run_web(
                core,  # type: ignore[arg-type]
                FakeWeb(),  # type: ignore[arg-type]
                FakeTerminal(),  # type: ignore[arg-type]
                lambda: None,
                lambda: None,
                tray=False,
                opening_browser=False,
                owner_pid=None,
            )
        assert crash_report.crash_task_name(raised.value) == "aureus-web"

    asyncio.run(scenario())


def test_crash_summary_contents_and_privacy(tmp_path: Path) -> None:
    path = tmp_path / "last-crash.json"
    log_file = tmp_path / "aureus.log"
    error = synthetic_exception()
    clock = ManualClock(NOW)

    write_crash_summary(
        path,
        clock=clock,
        exception=error,
        task_name="aureus-web",
        log_file=log_file,
    )

    text = path.read_text(encoding="utf-8")
    payload = json.loads(text)
    assert set(payload) == {"time", "exception_type", "location", "task_name", "log_file"}
    assert payload["time"] == NOW.isoformat()
    assert payload["exception_type"] == "SyntheticError"
    assert payload["location"].startswith("test_crash_handlers.py:")
    assert payload["task_name"] == "aureus-web"
    assert payload["log_file"] == str(log_file)
    # 异常正文、聊天内容和用户 ID 只进日志，不进摘要（D205）。
    for private in ("外层合成消息", "聊天正文", "内层合成聊天", "987654", "sk-synthetic"):
        assert private not in text

    assert read_crash_summary(path) == CrashSummary(
        time=NOW.isoformat(),
        exception_type="SyntheticError",
        location=payload["location"],
        task_name="aureus-web",
        log_file=str(log_file),
    )

    acknowledge_crash_summary(path)
    assert not path.exists()
    assert (tmp_path / "last-crash.acknowledged.json").exists()
    assert read_crash_summary(path) is None


def test_restart_preserves_halt(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    stop = EmergencyStop(paths.halt_file, ManualClock(NOW))
    assert stop.engage("合成急停") is True

    # 自动重启只是重新打开同一个数据根，不清理急停标记（D205 第 6 条）。
    reopened = EmergencyStop(AureusPaths(tmp_path).halt_file, ManualClock(NOW))
    assert reopened.status().halted is True
    assert reopened.status().reason == "合成急停"
