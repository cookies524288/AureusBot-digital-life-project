"""chat 命令：启动核心，在终端里和它聊天（路线图 0.10）。

用法：`uv run python -m aureus --home 数据根目录 chat`；加 `--fake` 用假器官，不调用模型、不花钱。
"""

import argparse
import asyncio
from collections.abc import Callable
from contextlib import nullcontext

from loguru import logger

from aureus.channels import CHANNEL_NAME, TerminalChannel
from aureus.channels.onebot import account_id
from aureus.common import AureusPaths, WebConfig, watch_loop
from aureus.common.async_cleanup import finish_after
from aureus.core.crash_report import (
    mark_crash_task,
)
from aureus.core.runtime import Core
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

    from aureus.cli.host import run_chat_host

    try:
        code = run_chat_host(
            paths,
            fake_organs=args.fake,
            qq_test_group=getattr(args, "qq_test_group", None),
            read_line=read_line,
            write_line=write_line,
        )
    except KeyboardInterrupt:
        write_line("已关闭。")
        return EXIT_OK
    if code != EXIT_OK:
        return code
    write_line("已关闭。")
    return EXIT_OK
