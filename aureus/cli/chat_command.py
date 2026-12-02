"""chat 命令：启动核心，在终端里和它聊天（路线图 0.10）。

用法：`uv run python -m aureus --home 数据根目录 chat`；加 `--fake` 用假器官，不调用模型、不花钱。
"""

import argparse
import asyncio
import sys
from collections.abc import Callable
from contextlib import nullcontext

from loguru import logger

from aureus.channels import CHANNEL_NAME, TerminalChannel
from aureus.channels.onebot import account_id
from aureus.common import AureusPaths, ConfigError, SystemClock, WebConfig, watch_loop
from aureus.common.async_cleanup import finish_after
from aureus.common.logging_setup import LOG_FILE_NAME
from aureus.common.vault import VaultError
from aureus.core.crash_report import (
    ABNORMAL_EXIT_CODE,
    CRASH_SUMMARY_FALLBACK_MESSAGE,
    CrashExitError,
    crash_summary_path,
    install_crash_handlers,
    loop_exception_handler,
    mark_crash_task,
    record_crash_exit,
)
from aureus.core.migrations import DatabaseVersionError, MigrationError
from aureus.core.runtime import Core, open_core
from aureus.identity.service import IdentityError
from aureus.web.assemble import open_web
from aureus.web.runner import LOOPBACK_HOST, WebServer, WebServerError

EXIT_OK = 0
EXIT_FAILURE = 1

ReadLine = Callable[[], str]
WriteLine = Callable[[str], None]


def qq_group_argument(value: str) -> str:
    """按 OneBot 的账号格式校验本次允许收发的群号。"""
    group = account_id(value)
    if group is None:
        raise argparse.ArgumentTypeError("请输入有效的 QQ 群号")
    return group


def _serve_web(web: WebServer, config: WebConfig, write_line: WriteLine) -> None:
    """跑网页服务；没能启动（比如端口被占用）只提示一行，不影响终端和心跳（D63）。"""

    def show_address() -> None:
        where = "本机地址，已开放局域网访问" if config.allow_remote else "本机可以打开"
        write_line(f"网页：http://{LOOPBACK_HOST}:{config.port}（{where}）")

    try:
        web.start(on_started=show_address)
    except WebServerError as error:
        write_line(f"网页没有开启：{error}")


async def _chat(
    core: Core,
    web: WebServer | None,
    terminal: TerminalChannel,
    write_line: WriteLine,
    *,
    first: bool,
) -> None:
    """先让心跳跳起来，再接上终端和网页；心跳停下（/quit、输入结束或出错）时返回。"""
    heartbeat = core.heartbeat
    if not first:
        terminal.reconnect(heartbeat)
    heartbeat.attach_channel(CHANNEL_NAME, terminal.show)

    async def stop_web() -> None:
        if web is not None and not await asyncio.to_thread(web.stop):
            logger.error("网页线程没有在限定时间内退出")

    if web is not None:
        web.set_crash_handler(lambda _error: heartbeat.request_stop())

    with watch_loop(
        asyncio.get_running_loop(),
        name="core",
        stall_seconds=core.settings.runtime.web.loop_stall_log_seconds,
    ):
        async with finish_after(heartbeat.finalize_shutdown), core.qq or nullcontext():
            beating = asyncio.create_task(heartbeat.run(finalize=False), name="aureus-heartbeat")
            async with finish_after(stop_web):
                try:
                    await asyncio.sleep(0)
                    if heartbeat.downtime is not None:
                        write_line(
                            f"{heartbeat.bot_pronoun}醒来了。{heartbeat.downtime.describe()}"
                        )
                    if web is not None:
                        _serve_web(web, core.settings.runtime.web, write_line)
                    if first:
                        terminal.start()
                except BaseException:
                    heartbeat.request_stop()
                    async with finish_after(lambda: beating):
                        raise
                try:
                    await beating
                except asyncio.CancelledError:
                    raise
                except BaseException as error:
                    mark_crash_task(error, "aureus-heartbeat")
                    raise
                # 网页线程异常结束时它自己已经记了完整追踪和任务名；这里按 3.117 的
                # 异常退出约定把它交给外层，而不是当成正常关闭。
                if web is not None and web.error is not None:
                    raise web.error


def run_chat_command(
    args: argparse.Namespace,
    paths: AureusPaths,
    read_line: ReadLine = input,
    write_line: WriteLine = print,
) -> int:
    """执行 chat 命令。

    Args:
        args: 解析好的命令行参数，要有 fake。
        paths: 数据根目录的路径集合。
        read_line: 读一行输入的函数；测试时传假的。
        write_line: 打印一行的函数；测试时传假的。

    Returns:
        退出码：0 正常关闭，1 启动失败，70 因未处理的异常退出（D205）。
    """
    if args.fake:
        write_line("用的是假器官：不调用模型，不花钱。")

    async def run() -> None:
        asyncio.get_running_loop().set_exception_handler(loop_exception_handler)
        terminal: TerminalChannel | None = None
        clock = SystemClock()
        stopping = False
        crash_exit: CrashExitError | None = None
        try:
            while True:
                restarting = False
                stopping = False
                crash_exit = None
                with open_core(
                    paths, fake_organs=args.fake, qq_test_group=getattr(args, "qq_test_group", None)
                ) as core:
                    # 异常记录必须在 with 内部完成：open_core 退出时会关闭日志（D205）。
                    try:

                        def request_restart() -> None:
                            nonlocal restarting, stopping
                            restarting = True
                            stopping = True
                            core.heartbeat.request_stop()

                        def request_stop() -> None:
                            nonlocal stopping
                            stopping = True
                            core.heartbeat.request_stop()

                        first = terminal is None
                        if terminal is None:
                            terminal = TerminalChannel(
                                core.heartbeat,
                                read_line,
                                write_line,
                                request_restart=request_restart,
                                request_stop=request_stop,
                            )
                        with open_web(
                            core,
                            clock,
                            request_restart=request_restart,
                            request_shutdown=request_stop,
                        ) as web:
                            await _chat(core, web, terminal, write_line, first=first)
                    except (KeyboardInterrupt, SystemExit):
                        raise
                    except (ConfigError, VaultError, IdentityError, OSError) as error:
                        if stopping:
                            logger.opt(exception=(type(error), error, error.__traceback__)).error(
                                "关闭时出错，已按维护者要求退出"
                            )
                            return
                        raise
                    except BaseException as error:
                        if stopping:
                            logger.opt(exception=(type(error), error, error.__traceback__)).error(
                                "关闭时出错，已按维护者要求退出"
                            )
                            return
                        crash_exit = record_crash_exit(
                            logger,
                            clock=clock,
                            exception=error,
                            log_file=paths.log_dir / LOG_FILE_NAME,
                            summary_path=crash_summary_path(paths.log_dir),
                        )
                        raise crash_exit from error
                if not restarting:
                    return
        except CrashExitError:
            # 异常已经带着完整追踪写进日志和摘要，外层只负责转成异常退出码。
            raise
        except (KeyboardInterrupt, SystemExit):
            raise
        except (ConfigError, VaultError, IdentityError, OSError) as error:
            if stopping:
                return
            if crash_exit is not None:
                raise crash_exit from error
            raise
        except BaseException as error:
            if stopping:
                return
            if crash_exit is not None:
                raise crash_exit from error
            raise

    try:
        install_crash_handlers(logger, paths.log_dir)
        asyncio.run(run())
    except CrashExitError:
        write_line(CRASH_SUMMARY_FALLBACK_MESSAGE)
        return ABNORMAL_EXIT_CODE
    except (ConfigError, VaultError, IdentityError, OSError) as error:
        # 启动前就发现的问题：说清楚原因就退出，不带一大段追踪信息。
        print(f"错误：{error}", file=sys.stderr)
        return EXIT_FAILURE
    except DatabaseVersionError as error:
        print(f"数据库版本不兼容，启动已停止：{error}", file=sys.stderr)
        return EXIT_FAILURE
    except MigrationError as error:
        print(f"数据库迁移失败，启动已停止：{error}", file=sys.stderr)
        return EXIT_FAILURE
    except KeyboardInterrupt:
        # 心跳被取消时已经走完关闭流程（写了 shut_down），这里只是安静地退出。
        write_line("已关闭。")
        return EXIT_OK
    write_line("已关闭。")
    return EXIT_OK
