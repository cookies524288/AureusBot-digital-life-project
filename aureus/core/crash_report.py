"""崩溃留痕：未捕获异常进日志、崩溃摘要文件，以及退出码约定（D205）。

进程异常退出时，维护者要能看到原因，启动器要能据此决定是否自动重启。异常正文可能含
聊天内容、用户 ID 或密钥，所以只把异常类型和抛出位置写进摘要文件；完整异常链留在
数据根目录的日志里。摘要文件写在日志目录，网页首页和启动器状态页读取它。
"""

from __future__ import annotations

import base64
import faulthandler
import json
import os
import sys
import threading
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, BinaryIO

from loguru import logger

from aureus.common.clock import Clock

if TYPE_CHECKING:
    from loguru import Logger

# 退出码：0 是维护者请求的正常退出，75 是重启，70（sysexits 的软件错误）是错误关停（D205）。
ABNORMAL_EXIT_CODE = 70
RESTART_EXIT_CODE = 75

# 启动器和 C# 之间的固定标记；后面跟 base64 编码的摘要 JSON，不含异常正文。
CRASH_SUMMARY_MARKER = "AUREUS_CRASH_SUMMARY="
# 摘要写不进去时提示维护者的固定文案。
CRASH_SUMMARY_FALLBACK_MESSAGE = "Aureus 异常退出，原因已记录到日志。"

CRASH_SUMMARY_FILE_NAME = "last-crash.json"
ACKNOWLEDGED_CRASH_SUMMARY_FILE_NAME = "last-crash.acknowledged.json"
FAULTHANDLER_FILE_NAME = "faulthandler.log"
FAULTHANDLER_PREVIOUS_FILE_NAME = "faulthandler.previous.log"

# faulthandler 输出到文件，文件必须一直开着；下一次启动时改名保留上一份（D205）。
_faulthandler_file: BinaryIO | None = None


@dataclass(frozen=True)
class CrashSummary:
    """写给维护者的崩溃摘要；字段都不包含异常正文。"""

    time: str
    exception_type: str
    location: str
    task_name: str
    log_file: str

    def as_dict(self) -> dict[str, str]:
        """转成网页接口直接返回的字典。"""
        return asdict(self)


class CrashExitError(Exception):
    """异常退出已经记录完毕，启动入口只需按约定返回异常码。"""

    def __init__(self, summary_line: str | None) -> None:
        super().__init__("程序因未处理的异常退出")
        self.summary_line = summary_line


def crash_summary_path(log_directory: Path) -> Path:
    """崩溃摘要在日志目录里的固定位置。"""
    return log_directory / CRASH_SUMMARY_FILE_NAME


def _exception_tuple(
    exception: BaseException,
) -> tuple[type[BaseException], BaseException, TracebackType | None]:
    return (type(exception), exception, exception.__traceback__)


def _exception_location(exception: BaseException) -> str:
    """异常最后抛出的位置，只保留文件名和行号，不带目录。"""
    extracted = traceback.extract_tb(exception.__traceback__)
    if not extracted:
        return ""
    frame = extracted[-1]
    return f"{Path(frame.filename).name}:{frame.lineno}"


def write_crash_summary(
    path: Path,
    *,
    clock: Clock,
    exception: BaseException,
    task_name: str,
    log_file: Path,
) -> None:
    """写崩溃摘要；不写异常正文、聊天内容、用户 ID 或密钥。

    Args:
        path: 摘要文件的位置。
        clock: 提供 now() 的时钟，时间从这里取（D205）。
        exception: 导致退出的异常；只读取类型和追踪位置。
        task_name: 触发的顶层任务名，例如 aureus-heartbeat。
        log_file: 完整异常链所在的日志文件。

    Raises:
        OSError: 摘要写不进去；调用方记录日志后仍按异常码退出。
    """
    now: datetime = clock.now()
    summary = CrashSummary(
        time=now.isoformat(),
        exception_type=type(exception).__name__,
        location=_exception_location(exception),
        task_name=task_name,
        log_file=str(log_file),
    )
    text = json.dumps(summary.as_dict(), ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")


def read_crash_summary(path: Path) -> CrashSummary | None:
    """读取崩溃摘要；文件不存在或已损坏时返回 None，损坏会留下警告日志。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        logger.exception("崩溃摘要读取失败：{}", path)
        return None
    try:
        payload = json.loads(text)
        summary = CrashSummary(
            time=payload["time"],
            exception_type=payload["exception_type"],
            location=payload["location"],
            task_name=payload["task_name"],
            log_file=payload["log_file"],
        )
    except (KeyError, TypeError, ValueError):
        logger.warning("崩溃摘要格式不正确，已忽略：{}", path)
        return None
    if not all(isinstance(value, str) for value in summary.as_dict().values()):
        logger.warning("崩溃摘要字段不是文本，已忽略：{}", path)
        return None
    return summary


def acknowledge_crash_summary(path: Path) -> None:
    """把摘要改名为已确认，网页不再提示；重复确认不报错。"""
    acknowledged = path.with_name(ACKNOWLEDGED_CRASH_SUMMARY_FILE_NAME)
    try:
        os.replace(path, acknowledged)
    except FileNotFoundError:
        return


def mark_crash_task(exception: BaseException, task_name: str) -> None:
    """给异常记下触发的顶层任务名；摘要里的任务名靠它。"""
    try:
        exception.aureus_task_name = task_name  # type: ignore[attr-defined]
    except (AttributeError, TypeError):
        # 个别异常不允许附加属性；摘要退回统一的启动器任务名，原始异常照常抛出。
        return


def crash_task_name(exception: BaseException) -> str:
    """取异常上记录的顶层任务名；异常组取第一个能确定的成员。"""
    recorded = getattr(exception, "aureus_task_name", None)
    if isinstance(recorded, str) and recorded:
        return recorded
    if isinstance(exception, BaseExceptionGroup):
        for inner in exception.exceptions:
            name = crash_task_name(inner)
            if name != "aureus-launcher":
                return name
    return "aureus-launcher"


def _log_uncaught(
    logger: Logger,
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_traceback: TracebackType | None,
    description: str,
) -> None:
    if exc_type is SystemExit:
        return
    logger.opt(exception=(exc_type, exc_value, exc_traceback)).error(description)


def _rotating_faulthandler(log_directory: Path) -> None:
    global _faulthandler_file
    if _faulthandler_file is not None:
        faulthandler.disable()
        _faulthandler_file.close()
        _faulthandler_file = None
    log_directory.mkdir(parents=True, exist_ok=True)
    current = log_directory / FAULTHANDLER_FILE_NAME
    previous = log_directory / FAULTHANDLER_PREVIOUS_FILE_NAME
    if current.exists():
        # 只保留上一份，避免这个文件无限增长（D205）。
        os.replace(current, previous)
    _faulthandler_file = open(current, "ab")  # noqa: SIM115 - faulthandler 要一直持有它
    faulthandler.enable(file=_faulthandler_file, all_threads=True)


def install_crash_handlers(logger: Logger, log_directory: Path) -> None:
    """在启动时安装异常钩子，并让 faulthandler 把致命错误写进日志目录。

    Args:
        logger: loguru 日志器；异常链经它进入 aureus.log。
        log_directory: 日志目录；faulthandler 文件在这里创建。

    Raises:
        OSError: 日志目录或 faulthandler 文件打不开。
    """

    def sys_excepthook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_traceback: TracebackType | None,
    ) -> None:
        _log_uncaught(logger, exc_type, exc_value, exc_traceback, "主线程未捕获的异常")

    def threading_excepthook(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is None:
            return
        thread_name = args.thread.name if args.thread is not None else "未知线程"
        _log_uncaught(
            logger,
            args.exc_type,
            args.exc_value,
            args.exc_traceback,
            f"线程 {thread_name} 未捕获的异常",
        )

    _rotating_faulthandler(log_directory)
    sys.excepthook = sys_excepthook
    threading.excepthook = threading_excepthook


def loop_exception_handler(loop: object, context: dict[str, object]) -> None:
    """事件循环里没人等待的任务或回调出错：记录完整上下文和异常追踪。"""
    message = str(context.get("message", "事件循环出现未处理的错误"))
    task = context.get("task") or context.get("future")
    details = message
    name = getattr(task, "get_name", None)
    if callable(name):
        details += f"（任务：{name()}）"
    source_traceback = context.get("source_traceback")
    if isinstance(source_traceback, list):
        details += "\n" + "".join(traceback.format_list(source_traceback))
    exception = context.get("exception")
    if isinstance(exception, BaseException):
        logger.opt(exception=_exception_tuple(exception)).error("事件循环未处理异常：{}", details)
    else:
        logger.error("事件循环未处理异常：{}", details)


def report_crash(
    logger: Logger,
    *,
    clock: Clock,
    exception: BaseException,
    task_name: str,
    log_file: Path,
    summary_path: Path,
) -> str | None:
    """记录异常并写摘要；返回可直接打印给启动器的摘要行。

    摘要写不进去时只记录日志并返回 None，调用方仍按异常码退出（D205）。
    """
    logger.opt(exception=_exception_tuple(exception)).error(
        "程序因未处理的异常退出（任务：{}）", task_name
    )
    try:
        write_crash_summary(
            summary_path,
            clock=clock,
            exception=exception,
            task_name=task_name,
            log_file=log_file,
        )
        payload = summary_path.read_bytes()
    except Exception:
        logger.exception("崩溃摘要写入失败")
        return None
    encoded = base64.b64encode(payload).decode("ascii")
    return CRASH_SUMMARY_MARKER + encoded


def record_crash_exit(
    logger: Logger,
    *,
    clock: Clock,
    exception: BaseException,
    log_file: Path,
    summary_path: Path,
) -> CrashExitError:
    """记录一次异常退出，返回启动入口可以直接抛出的 CrashExitError。"""
    summary_line = report_crash(
        logger,
        clock=clock,
        exception=exception,
        task_name=crash_task_name(exception),
        log_file=log_file,
        summary_path=summary_path,
    )
    return CrashExitError(summary_line)
