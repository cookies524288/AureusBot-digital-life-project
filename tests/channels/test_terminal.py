"""终端通道的测试：用假的输入输出，不碰真的键盘。"""

import asyncio
import threading
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.channels import CHANNEL_NAME, TERMINAL_USER_ID, TerminalChannel
from aureus.cli.worker import _install_worker_routes, _TerminalBridge, _WorkerState
from aureus.core.runtime import Core
from aureus.heartbeat import MessageKind, OutgoingMessage, Perception, TrustLevel, VisibilityScope
from aureus.web.core_bridge import CoreBridge
from tests.web.test_core_bridge import CoreLoop


class FakeHeartbeat:
    def __init__(self, accepting: bool = True) -> None:
        self.accepting = accepting
        self.bot_pronoun = "Ta"
        self.received: list[Perception] = []
        self.stop_requests = 0
        self.halts: list[str] = []
        self.resumes = 0
        self.halt_error: OSError | None = None
        self.thread_ids: list[int] = []

    def submit(self, perception: Perception) -> bool:
        self.thread_ids.append(threading.get_ident())
        self.received.append(perception)
        return self.accepting

    def describe_state(self) -> str:
        return "我现在待机中。"

    def request_stop(self) -> None:
        self.thread_ids.append(threading.get_ident())
        self.stop_requests += 1

    def halt(self, reason: str = "") -> bool:
        if self.halt_error is not None:
            raise self.halt_error
        self.halts.append(reason)
        return len(self.halts) == 1

    def resume(self) -> bool:
        if self.halt_error is not None:
            raise self.halt_error
        self.resumes += 1
        return self.resumes == 1


def scripted_input(*lines: str, end: BaseException | None = None) -> Iterator[str]:
    yield from lines
    raise end or EOFError


class Terminal:
    def __init__(
        self,
        *lines: str,
        accepting: bool = True,
        end: BaseException | None = None,
        request_stop: Callable[[], None] | None = None,
    ):
        self.heartbeat = FakeHeartbeat(accepting)
        self.output: list[str] = []
        source = scripted_input(*lines, end=end)
        self.channel = TerminalChannel(
            self.heartbeat,
            read_line=lambda: next(source),
            write_line=self.output.append,
            request_stop=request_stop,
        )


def test_text_becomes_a_verified_private_perception() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("  今天面试被拒了  ")

    assert terminal.heartbeat.received == [
        Perception(
            channel=CHANNEL_NAME,
            sender_id=TERMINAL_USER_ID,
            content="今天面试被拒了",
            visibility=VisibilityScope.USER_ONLY,
            trust=TrustLevel.VERIFIED_USER,
        )
    ]
    assert terminal.output == []


@pytest.mark.parametrize("line", ["", "   ", "\t"])
def test_blank_lines_are_ignored(line: str) -> None:
    terminal = Terminal()

    terminal.channel.handle_line(line)

    assert terminal.heartbeat.received == []
    assert terminal.output == []


def test_state_command_prints_the_heartbeat_state() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("/STATE")

    assert terminal.output == ["我现在待机中。"]
    assert terminal.heartbeat.received == []


@pytest.mark.parametrize("command", ["/quit", "/exit", " /Quit "])
def test_quit_commands_request_a_stop(command: str) -> None:
    terminal = Terminal()

    terminal.channel.handle_line(command)

    assert terminal.heartbeat.stop_requests == 1


def test_quit_uses_the_request_stop_callback() -> None:
    stops: list[bool] = []
    terminal = Terminal(request_stop=lambda: stops.append(True))

    terminal.channel.handle_line("/quit")

    assert stops == [True]
    assert terminal.heartbeat.stop_requests == 0


def test_help_and_unknown_commands() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("/help")
    terminal.channel.handle_line("/dance")

    assert "/state" in terminal.output[0]
    assert "不认识命令 /dance" in terminal.output[1]
    assert terminal.heartbeat.received == []


def test_terminal_copy_uses_the_current_identity_pronoun() -> None:
    terminal = Terminal()

    terminal.heartbeat.bot_pronoun = "她"
    terminal.channel.handle_line("/help")
    terminal.heartbeat.bot_pronoun = "他"
    terminal.channel.handle_line("/halt")

    assert "和她说话" in terminal.output[0]
    assert "看她此刻的状态" in terminal.output[0]
    assert "他不会再调用模型" in terminal.output[1]


def test_text_refused_during_shutdown_is_reported() -> None:
    terminal = Terminal(accepting=False)

    terminal.channel.handle_line("还在吗")

    assert terminal.output == ["正在关闭，这句没有收到。"]


def test_replies_and_notices_look_different() -> None:
    terminal = Terminal()

    terminal.channel.show(OutgoingMessage("terminal", "local", "早呀。", MessageKind.REPLY, "小绿"))
    terminal.channel.show(
        OutgoingMessage("terminal", "local", "预算用完了", MessageKind.NOTICE, "系统")
    )

    assert terminal.output == ["小绿：早呀。", "【系统】预算用完了"]


async def wait_until(condition: object, timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():  # type: ignore[operator]
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
@pytest.mark.parametrize("end", [EOFError(), KeyboardInterrupt(), OSError("console gone")])
async def test_reader_thread_hands_lines_to_the_event_loop_then_stops(end: BaseException) -> None:
    terminal = Terminal("你好", "/state", end=end)
    loop_thread = threading.get_ident()

    terminal.channel.start()
    await wait_until(lambda: terminal.heartbeat.stop_requests == 1)

    assert [p.content for p in terminal.heartbeat.received] == ["你好"]
    assert "我现在待机中。" in terminal.output
    # 心跳只在事件循环的线程里被调用，读键盘的线程不直接碰它。
    assert set(terminal.heartbeat.thread_ids) == {loop_thread}


@pytest.mark.asyncio
async def test_starting_twice_is_a_programming_error() -> None:
    terminal = Terminal()
    terminal.channel.start()

    with pytest.raises(RuntimeError, match="已经开始"):
        terminal.channel.start()
    await wait_until(lambda: terminal.heartbeat.stop_requests == 1)


def test_end_of_input_after_quit_does_not_announce_twice() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("/quit")
    terminal.channel.handle_end_of_input()

    assert terminal.output == ["正在关闭……"]
    assert terminal.heartbeat.stop_requests == 2  # 再请一次也无妨，心跳那边是幂等的


def test_halt_command_halts_with_the_reason() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("/halt 我要睡了")

    assert terminal.heartbeat.halts == ["我要睡了"]
    assert terminal.heartbeat.received == []  # 命令不会当成消息发给它
    assert "已急停" in terminal.output[0]


def test_halt_without_a_reason_and_repeated_halt() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("/halt")
    terminal.channel.handle_line("/HALT")

    assert terminal.heartbeat.halts == ["", ""]
    assert "已急停" in terminal.output[0]
    assert "本来就在急停中" in terminal.output[1]


def test_resume_command() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("/resume")
    terminal.channel.handle_line("/resume")

    assert "已解除" in terminal.output[0]
    assert "本来就没有急停" in terminal.output[1]


def test_halt_that_cannot_be_written_says_so() -> None:
    terminal = Terminal()
    terminal.heartbeat.halt_error = PermissionError("拒绝访问")

    terminal.channel.handle_line("/halt")
    terminal.channel.handle_line("/resume")

    assert "没有生效" in terminal.output[0]
    assert "还在急停中" in terminal.output[1]


def test_a_word_that_merely_starts_with_halt_is_a_message() -> None:
    terminal = Terminal()

    terminal.channel.handle_line("/halting")

    assert terminal.heartbeat.halts == []


def test_worker_terminal_reconnect_and_controls_use_core_loop() -> None:
    class TerminalHeartbeat(FakeHeartbeat):
        downtime = None
        attached = False

        def attach_channel(self, name: str, sink: object) -> None:
            assert name == CHANNEL_NAME and not self.attached
            self.attached = True
            self.thread_ids.append(threading.get_ident())

        def detach_channel(self, name: str) -> None:
            assert name == CHANNEL_NAME and self.attached
            self.attached = False
            self.thread_ids.append(threading.get_ident())

    heart = TerminalHeartbeat()
    core = cast(Core, SimpleNamespace(heartbeat=heart))
    loop = CoreLoop().start()
    bridge = CoreBridge(loop.loop)
    controls: list[tuple[str, int]] = []

    def stop() -> None:
        controls.append(("stop", threading.get_ident()))

    def restart() -> None:
        controls.append(("restart", threading.get_ident()))

    app = FastAPI()
    terminal = _TerminalBridge(core, bridge, request_stop=stop, request_restart=restart)
    _install_worker_routes(
        app,
        state=_WorkerState(),
        core=core,
        request_stop=stop,
        request_restart=restart,
        terminal=terminal,
        bridge=bridge,
    )
    try:
        with TestClient(app) as client:
            for i in range(2):
                with client.websocket_connect("/ws/terminal") as socket:
                    assert socket.receive_text()
                    socket.send_text(f"来信{i}")
                    socket.send_text("/help")
                    assert socket.receive_text()
                assert not heart.attached
            for action in ("shutdown", "restart"):
                assert client.post(f"/control/{action}").json() == {"ok": True}
        assert [p.content for p in heart.received] == ["来信0", "来信1"]
        assert heart.thread_ids == [loop.thread.ident] * 6
        assert controls == [("stop", loop.thread.ident), ("restart", loop.thread.ident)]
    finally:
        loop.close()
