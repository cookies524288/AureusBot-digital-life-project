"""用回环 OneBot 和假器官验证 QQ 的正常命令行入口。"""

import asyncio
import json
import os
import re
import socket
import sys
from base64 import b64encode
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image
from websockets.asyncio.server import ServerConnection, serve

from aureus.channels.onebot import decode_message
from aureus.common import (
    AcceleratedClock,
    AureusPaths,
    HeartbeatConfig,
    ManualClock,
    QQConfig,
)
from aureus.core import runtime
from aureus.core.model_runtime import ModelRuntime
from aureus.heartbeat.delivery_options import ReplyDeliveryOptions
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.language_runner import MIN_LEARNING_MESSAGES
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.heartbeat.session_notes import SessionSettings
from aureus.memory import LanguageKind, LanguageStore
from aureus.organs import FakePlanner, KeyResolver, OrganBus, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery
from aureus.web import PasswordStore
from tests.channels.test_gif_normalize import _make_animated_image
from tests.prompt_assertions import dialogue_text
from tests.test_language_runtime import LanguageOrgan, learning_samples

ACCOUNT = 9000
GROUP = 8000
EVENT_TIMESTAMP = 1_795_360_000
REPLAY_START = datetime.fromtimestamp(EVENT_TIMESTAMP, UTC) + timedelta(minutes=5)
PASSWORD = "only a synthetic password"
TOKEN = "qq-synthetic-token"
TOKEN_ENV = "AUREUS_KEY_QQ_PHASE36_TEST"
IDENTITY = b"""
[facts]
name = "Aureus Test"
birthday = "2008-01-01"

[user]
name = "Test Owner"

[persona]
immutable = "Preserve this personality."
"""


def event(
    message_id: int,
    sender_id: int,
    text: str | list[dict[str, Any]],
    *,
    group: int | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "post_type": "message",
        "self_id": ACCOUNT,
        "user_id": sender_id,
        "message_id": message_id,
        "message_type": "group" if group else "private",
        "time": EVENT_TIMESTAMP,
        "message": text,
        **({"group_id": group} if group else {}),
        **extra,
    }


def mention_bot(text: str) -> list[dict[str, Any]]:
    return [
        {"type": "at", "data": {"qq": str(ACCOUNT)}},
        {"type": "text", "data": {"text": text}},
    ]


def assert_quoted_text(reply: dict[str, Any], message_id: int) -> None:
    """核对文字首段仅引用指定原件。"""
    quote, text = reply["message"]
    assert quote == {"type": "reply", "data": {"id": str(message_id)}}
    assert text["type"] == "text" and text["data"]["text"]


def assert_plain_text(reply: dict[str, Any]) -> None:
    """An adjacent private reply stays unquoted despite the replay clock's five-minute offset."""
    assert reply["message_type"] == "private" and "group_id" not in reply
    [part] = reply["message"]
    assert part["type"] == "text"
    text = part["data"]["text"]
    assert isinstance(text, str) and text.strip()


def inbox_rows(paths: AureusPaths, *expected: ConversationKey) -> list[InboxMessage]:
    """核对完整会话集合，并按收件箱序号还原各会话收发顺序。"""
    inbox = InboxStore(paths.database_file, ManualClock(REPLAY_START))
    assert {item.key for item in inbox.list_conversations()} == set(expected)
    return sorted(
        (row for key in expected for row in inbox.list_messages(key, limit=100)),
        key=lambda row: row.id,
    )


class FakeOneBot:
    def __init__(self) -> None:
        self.connections: asyncio.Queue[ServerConnection] = asyncio.Queue()
        self.messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.likes: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.reply_with = ["failed", "timeout"]
        self.receipt_ids: list[int] = []
        self.handshakes: list[tuple[str, str | None]] = []

    async def send(self, remote: ServerConnection, **payload: Any) -> None:
        await remote.send(json.dumps(payload))

    async def handle(self, remote: ServerConnection) -> None:
        assert remote.request is not None
        self.handshakes.append((remote.request.path, remote.request.headers.get("Authorization")))
        async for frame in remote:
            request = json.loads(frame)
            response = {"status": "ok", "retcode": 0, "echo": request["echo"]}
            if request["action"] == "get_login_info":
                await self.send(remote, **response, data={"user_id": ACCOUNT})
                self.connections.put_nowait(remote)
                continue
            if request["action"] == "get_group_info":
                await self.send(remote, **response, data={"group_name": "合成群"})
                continue
            if request["action"] == "get_group_member_info":
                params = request["params"]
                group = params["group_id"]
                assert group.isdecimal() and int(group) > 0
                assert params == {"group_id": group, "user_id": str(ACCOUNT), "no_cache": True}
                await self.send(
                    remote,
                    **response,
                    data={"group_id": group, "user_id": ACCOUNT, "role": "member"},
                )
                continue
            if request["action"] == "get_group_list":
                await self.send(
                    remote,
                    **response,
                    data=[
                        {
                            "group_id": GROUP,
                            "group_name": "合成群",
                        }
                    ],
                )
                continue
            if request["action"] == "get_friend_list":
                await self.send(remote, **response, data=[])
                continue
            if request["action"] == "send_like":
                self.likes.put_nowait(request["params"])
                await self.send(remote, **response, data=None)
                continue
            if request["action"] in ("download_file_image_stream", "download_file_stream"):
                content = b"synthetic-download"
                for packet in (
                    {"type": "stream", "data_type": "file_info", "file_size": len(content)},
                    {
                        "type": "stream",
                        "data_type": "file_chunk",
                        "index": 0,
                        "data": b64encode(content).decode(),
                        "size": len(content),
                    },
                    {
                        "type": "response",
                        "data_type": "file_complete",
                        "total_chunks": 1,
                        "total_bytes": len(content),
                    },
                ):
                    await self.send(remote, **response, stream="stream-action", data=packet)
                continue
            assert request["action"] == "send_msg"
            self.messages.put_nowait(request["params"])
            behavior = self.reply_with.pop(0) if self.reply_with else "ok"
            if behavior == "failed":
                await self.send(remote, **{**response, "status": "failed", "retcode": 100})
            elif behavior == "ok":
                receipt_id = self.receipt_ids.pop(0) if self.receipt_ids else 6000
                await self.send(remote, **response, data={"message_id": receipt_id})


def available_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def replay_environment(
    paths: AureusPaths,
    *,
    request_log: Path | None = None,
    browse_inbox: bool = False,
    clock_start: datetime | None = None,
) -> dict[str, str]:
    """为 CLI 和托盘启动的子进程安装同一套合成时钟与器官。"""
    bootstrap = paths.home / ".pytest-bootstrap"
    bootstrap.mkdir(parents=True, exist_ok=True)
    fixture_lines = [
        "from tests.channels.test_qq_runtime import capture_language_requests, drive_inbox_clock",
        *(
            [
                "from datetime import datetime",
                "from aureus.common import ManualClock",
                "from aureus.core import runtime",
                f"clock = ManualClock(datetime.fromisoformat({clock_start.isoformat()!r}))",
                "runtime.SystemClock = lambda: clock",
            ]
            if clock_start is not None
            else [
                "drive_inbox_clock()",
            ]
        ),
    ]
    if request_log is not None:
        fixture_lines.append(f"capture_language_requests({str(request_log)!r}, {browse_inbox!r})")
    (bootstrap / "sitecustomize.py").write_text("\n".join(fixture_lines) + "\n", encoding="utf-8")
    project_root = str(Path(__file__).resolve().parents[2])
    python_path = os.pathsep.join(
        [project_root, str(bootstrap), os.environ.get("PYTHONPATH", "")]
    ).rstrip(os.pathsep)
    return {**os.environ, TOKEN_ENV: TOKEN, "PYTHONUTF8": "1", "PYTHONPATH": python_path}


@asynccontextmanager
async def run_chat(
    paths: AureusPaths,
    *chat_args: str,
    request_log: Path | None = None,
    browse_inbox: bool = False,
    clock_start: datetime | None = None,
) -> AsyncIterator[asyncio.subprocess.Process]:
    arguments = ["--home", str(paths.home), "chat", *chat_args]
    if request_log is None:
        arguments.append("--fake")
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import sys; from aureus.cli.main import main; sys.exit(main())",
        *arguments,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=replay_environment(
            paths, request_log=request_log, browse_inbox=browse_inbox, clock_start=clock_start
        ),
    )
    try:
        yield process
    finally:
        assert process.stdin is not None
        if process.returncode is None:
            process.stdin.write(b"/quit\n")
        try:
            output, _ = await asyncio.wait_for(process.communicate(), 10)
        except TimeoutError:
            process.kill()
            await process.communicate()
            raise
        assert process.returncode == 0, output.decode("utf-8", errors="replace")
        assert TOKEN.encode() not in output


def drive_inbox_clock() -> None:
    """以消息发送后五分钟为起点，保留真实防抖、引用和陈旧判断。"""
    import aureus.common as common
    from aureus.cli import windows_launcher

    clock = AcceleratedClock(REPLAY_START, 1, common.SystemClock())
    common.SystemClock = lambda: clock
    runtime.SystemClock = lambda: clock
    windows_launcher.SystemClock = lambda: clock


def capture_language_requests(log_file: str, browse_inbox: bool = False) -> None:
    """子进程保留 CLI 和器官网关，器官总线只注册本地替身。"""
    path = Path(log_file)

    class RecordingOrgan(LanguageOrgan):
        async def process(self, request: OrganRequest) -> OrganResponse:
            with path.open("a", encoding="utf-8") as output:
                output.write(
                    json.dumps(
                        {
                            "organ": self.organ_id,
                            "task": request.context["task"],
                            "prompt": dialogue_text(request),
                            "system_context": request.system_context,
                            "samples": learning_samples(request)
                            if request.context["task"] in ("learn_style", "learn_jargon")
                            else [],
                            "in_reply_to": request.context.get("in_reply_to", []),
                            "in_reply_to_inbox_ids": request.context.get(
                                "in_reply_to_inbox_ids", []
                            ),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            if request.context["task"] == "learn_jargon" and "月兔冲线" not in dialogue_text(
                request
            ):
                return OrganResponse(organ_id=self.organ_id, suggestion="[]")
            if request.context["task"] == "inbox_select":
                return await FakePlanner(self.organ_id).process(request)
            if request.context["task"] == "lobby":
                available = {tool.name for tool in request.tools}
                if not browse_inbox:
                    return OrganResponse(
                        self.organ_id,
                        "",
                        tool_calls=(ToolCall("stop", "synthetic_lobby_stop", {}),),
                    )
                if not request.tool_history:
                    list_tool = "qq_list_conversations"
                    assert list_tool in available
                    return OrganResponse(
                        self.organ_id,
                        "",
                        tool_calls=(
                            ToolCall(list_tool, "synthetic_list_inbox", {"only_unread": True}),
                        ),
                    )
                page = request.prompt.split("【当前页面信息】", 1)[1].split("【本轮触发原因】")[0]
                unread = [
                    {
                        "platform": "qq",
                        "kind": kind,
                        "recipient_id": recipient,
                        "unread_count": int(count),
                        "temporary_group_id": temporary,
                    }
                    for kind, recipient, count, temporary in re.findall(
                        r"\[(private|group)\] \(([^)]+)\) 未读 ([1-9][0-9]*)"
                        r"(?: · 临时群 temporary_group_id=(\S+))?",
                        page,
                    )
                ]
                if not unread:
                    return OrganResponse(
                        self.organ_id,
                        "",
                        tool_calls=(ToolCall("stop", "synthetic_lobby_stop", {}),),
                    )
                entry = unread[0]
                return OrganResponse(
                    self.organ_id,
                    "",
                    tool_calls=(
                        ToolCall(
                            "enter_conversation",
                            "synthetic_enter_unread",
                            {
                                "platform": entry["platform"],
                                "kind": entry["kind"],
                                "recipient_id": entry["recipient_id"],
                                "read_count": min(entry["unread_count"], 12),
                                **(
                                    {"temporary_group_id": entry["temporary_group_id"]}
                                    if entry["temporary_group_id"]
                                    else {}
                                ),
                            },
                        ),
                    ),
                )
            return await super().process(request)

    def build_bus(
        _paths: AureusPaths,
        _heartbeat: HeartbeatConfig,
        resolver: KeyResolver,
        *,
        fake_organs: bool,
        **_kwargs: object,
    ) -> ModelRuntime:
        assert not fake_organs
        bus = OrganBus()
        for organ_id in ("planner", "replyer", "summarizer", "utils"):
            bus.register(RecordingOrgan(organ_id, []))
        return ModelRuntime(bus, resolver, fake_organs=True)

    runtime._build_organ_bus = build_bus


async def login(client: httpx.AsyncClient) -> None:
    async with asyncio.timeout(15):
        while True:
            try:
                response = await client.post("/api/login", json={"password": PASSWORD})
            except httpx.ConnectError:
                await asyncio.sleep(0.05)
                continue
            if response.status_code == 503 and response.json().get("detail") in {
                "核心正在启动，请稍候。",
                "核心正在重启，请稍候。",
            }:
                await asyncio.sleep(0.05)
                continue
            assert response.status_code == 200, response.text
            return


@pytest.mark.asyncio
@pytest.mark.qq_integration
@pytest.mark.cli_integration
async def test_qq_chat_entry_reconnect_routing_and_account_link(tmp_path: Path) -> None:
    fake = FakeOneBot()
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_bytes(IDENTITY)
    PasswordStore(paths.web_password_file).set_password(PASSWORD)
    web_port = available_port()
    url = f"http://127.0.0.1:{web_port}"
    headers = {"Origin": url}

    async with asyncio.timeout(60), serve(fake.handle, "127.0.0.1", 0) as server:
        qq_port = server.sockets[0].getsockname()[1]
        paths.runtime_config_file.write_text(
            f"""[web]
port = {web_port}
[heartbeat]
split_reply_enabled = false
tick_interval_seconds = 1
[body]
sleep_enabled = false
[qq]
enabled = true
account_id = "{ACCOUNT}"
endpoint = "ws://127.0.0.1:{qq_port}/onebot"
token_key = "{TOKEN_ENV}"
reconnect_seconds = 0.05
action_timeout_seconds = 0.4
""",
            encoding="utf-8",
        )
        runtime_config_bytes = paths.runtime_config_file.read_bytes()
        async with (
            run_chat(paths),
            httpx.AsyncClient(base_url=url, trust_env=False) as web,
        ):
            remote = await fake.connections.get()
            await login(web)
            assert fake.handshakes == [(f"/onebot?access_token={TOKEN}", f"Bearer {TOKEN}")]
            group_message = event(101, 2100, "", group=GROUP)
            group_message["message"] = [
                {"type": "at", "data": {"qq": str(ACCOUNT)}},
                {"type": "reply", "data": {"id": -99}},
                {"type": "text", "data": {"text": "合成群聊甲"}},
            ]
            await fake.send(remote, **group_message)
            first = await fake.messages.get()
            second_message = event(102, 2200, mention_bot("合成群聊乙"), group=GROUP)
            await fake.send(remote, **second_message)
            second_reply = await fake.messages.get()
            await fake.send(remote, **event(103, 2100, mention_bot("合成私聊")))
            await fake.send(remote, **event(6000, ACCOUNT, "机器人回显", group=GROUP))
            await fake.send(
                remote, **{**event(6000, ACCOUNT, "机器人回显"), "post_type": "message_sent"}
            )
            private = await fake.messages.get()
            assert_quoted_text(first, 101)
            assert_quoted_text(second_reply, 102)
            assert first["group_id"] == second_reply["group_id"] == str(GROUP)
            assert private["message_type"] == "private"
            assert private["user_id"] == "2100" and "group_id" not in private
            assert_plain_text(private)

            await remote.close()
            remote = await fake.connections.get()
            await fake.send(remote, **group_message)
            await fake.send(remote, **event(104, 2300, mention_bot("重连新消息"), group=GROUP))
            assert_quoted_text(await fake.messages.get(), 104)

            link_path = "/api/qq-link"
            request = {"account_id": "2400"}
            assert (await web.post(link_path, json=request)).status_code == 403
            assert (await web.post(link_path, json=request, headers=headers)).status_code == 200
            revoked = await web.delete(link_path, headers=headers)
            assert revoked.status_code == 200 and revoked.json() == {"ok": True}
            assert (await web.post(f"{link_path}/confirm", headers=headers)).status_code == 409
            issued = await web.post(link_path, json=request, headers=headers)
            assert issued.status_code == 200
            assert issued.headers["Cache-Control"] == "no-store"
            assert issued.json()["effect"] == "new"
            reviewed = {"challenge_id": issued.json()["challenge_id"]}
            command = issued.json()["command"]
            confirm_path = f"{link_path}/confirm"
            assert (await web.post(confirm_path, headers=headers, json=reviewed)).status_code == 409
            await fake.send(remote, **event(105, 2401, command))
            await fake.send(remote, **event(106, 2400, command, group=GROUP))
            await fake.send(remote, **event(107, 2400, command))
            async with httpx.AsyncClient(base_url=url, trust_env=False) as second:
                assert (
                    await second.post(confirm_path, headers=headers, json=reviewed)
                ).status_code == 401
                await login(second)
                assert (
                    await second.post(confirm_path, headers=headers, json=reviewed)
                ).status_code == 409
            async with asyncio.timeout(5):
                while (
                    confirmed := await web.post(confirm_path, headers=headers, json=reviewed)
                ).status_code == 409:
                    await asyncio.sleep(0.02)
            assert confirmed.json() == request
            assert (await web.post(confirm_path, headers=headers, json=reviewed)).status_code == 409
            assert (
                await web.post(link_path, json={"account_id": "2100"}, headers=headers)
            ).status_code == 409
            assert (await web.get("/api/history")).json() == []

        async with run_chat(paths), httpx.AsyncClient(base_url=url, trust_env=False) as web:
            remote = await fake.connections.get()
            await login(web)
            await fake.send(remote, **event(108, 2400, "重启后用户私聊"))
            restarted = await fake.messages.get()
            assert restarted["user_id"] == "2400"
            assert_plain_text(restarted)
            history = (await web.get("/api/history")).json()
            assert not any(item["who"] == "user" for item in history)
            thread = await web.get(
                "/api/inbox/messages",
                params={
                    "platform": "qq",
                    "account_id": str(ACCOUNT),
                    "kind": "private",
                    "recipient_id": "2400",
                },
            )
            assert thread.status_code == 200
            assert [
                (item["platform_message_id"], item["content"])
                for item in thread.json()["messages"]
                if item["direction"] == "incoming"
            ] == [("108", "重启后用户私聊")]

    assert paths.identity_file.read_bytes() == IDENTITY
    assert paths.runtime_config_file.read_bytes() == runtime_config_bytes
    group_key = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
    private_key = ConversationKey("qq", str(ACCOUNT), "private", "2100")
    reconnect_key = ConversationKey("qq", str(ACCOUNT), "private", "2400")
    messages = inbox_rows(paths, group_key, private_key, reconnect_key)
    inbound = [inbox_message_to_record(row) for row in messages if row.direction == "incoming"]
    assert [(item.metadata["message_id"], item.actor_id) for item in inbound] == [
        ("101", "2100"),
        ("102", "2200"),
        ("103", "2100"),
        ("104", "2300"),
        ("108", "2400"),
    ]
    assert inbound[0].metadata["quoted_message_id"] == "-99"
    assert inbound[0].metadata["mentioned"] is True
    assert inbound[0].metadata["source_timestamp"] == EVENT_TIMESTAMP
    assert inbound[-1].actor_type is ActorType.USER
    assert command not in repr(messages)
    timeline = TimelineDatabase(paths.database_file, ManualClock(REPLAY_START))
    timeline.open()
    try:
        records = timeline.query(TimelineQuery(event_type="message", limit=100))
        assert not any(item.actor_type in (ActorType.PERSON, ActorType.USER) for item in records)
        assert command not in repr(records)
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.qq_integration
@pytest.mark.cli_integration
async def test_qq_chat_entry_learns_once_and_recalls_across_group_and_private(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_bytes(IDENTITY)
    fake = FakeOneBot()
    fake.reply_with.clear()
    store = LanguageStore(paths.database_file)
    request_log = tmp_path / "organ-requests.jsonl"
    comments = [f"跑步第 {number} 场：GG，月兔冲线。" for number in range(101, 112)]
    # D419 removes a platform mention, but the same characters typed by the author stay.
    comments[1] = "@9000 " + comments[1]
    samples = [
        event(number, 2100, mention_bot(comment), group=GROUP)
        for number, comment in enumerate(comments, 101)
    ]
    async with asyncio.timeout(60), serve(fake.handle, "127.0.0.1", 0) as server:
        qq_port = server.sockets[0].getsockname()[1]
        paths.runtime_config_file.write_text(
            f"""[web]
port = {available_port()}
[heartbeat]
planning_enabled = true
message_debounce_mode = "off"
planner_message_steering = false
focus_working_memory_enabled = false
working_memory_enabled = true
working_memory_capacity = 11
working_memory_retain = 1
split_reply_enabled = false
tick_interval_seconds = 1
[body]
sleep_enabled = false
[judge]
enabled = false
[language]
learning_enabled = true
expression_quality_enabled = false
[diary]
enabled = false
[qq]
enabled = true
account_id = "{ACCOUNT}"
endpoint = "ws://127.0.0.1:{qq_port}/onebot"
token_key = "{TOKEN_ENV}"
""",
            encoding="utf-8",
        )
        monkeypatch.setenv(TOKEN_ENV, TOKEN)
        with runtime.open_core(paths, fake_organs=True, to_console=False) as core:
            settings = core.heartbeat.session_settings
            assert settings is not None
            scope = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP)).language_scope_key()
            await settings.set_settings(scope, SessionSettings(learning_enabled=True))
        async with run_chat(paths, request_log=request_log):
            remote = await fake.connections.get()
            for number, sample in enumerate(samples, 1):
                await fake.send(remote, **sample)
                reply = await fake.messages.get()
                assert reply["group_id"] == str(GROUP)
                assert_quoted_text(reply, sample["message_id"])
                if number == MIN_LEARNING_MESSAGES:
                    async with asyncio.timeout(10):
                        while not (
                            store.entries(LanguageKind.EXPRESSION)
                            and any(entry.detail for entry in store.entries(LanguageKind.JARGON))
                        ):
                            await asyncio.sleep(0.05)

        async with run_chat(paths, request_log=request_log):
            remote = await fake.connections.get()
            await fake.send(remote, **samples[0])
            await fake.send(remote, **event(112, 2200, mention_bot("gg，来聊跑步。")))
            reply = await fake.messages.get()
            assert reply == {
                "message_type": "private",
                "message": [{"type": "text", "data": {"text": "收到。"}}],
                "user_id": "2200",
            }

    assert paths.identity_file.read_bytes() == IDENTITY
    group_key = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
    private_key = ConversationKey("qq", str(ACCOUNT), "private", "2200")
    inbound = [
        inbox_message_to_record(item)
        for item in inbox_rows(paths, group_key, private_key)
        if item.direction == "incoming"
    ]
    assert [message.metadata["source_message_id"] for message in inbound] == [
        *(f"9000:{number}" for number in range(101, 113)),
    ]
    assert [message.content for message in inbound] == [
        *(f"@9000 {comment}" for comment in comments),
        "@9000 gg，来聊跑步。",
    ]
    assert all(message.metadata["mentioned"] is True for message in inbound)
    evidence_ids = tuple(message.id for message in inbound[:10])
    expression = store.entries(LanguageKind.EXPRESSION)
    assert [(entry.text, entry.count, entry.evidence_ids) for entry in expression] == [
        ("月兔冲线", 10, evidence_ids)
    ]
    jargon = store.entries(LanguageKind.JARGON)
    assert [(entry.text, entry.detail, entry.count, entry.evidence_ids) for entry in jargon] == [
        ("GG", "抵达终点", 10, evidence_ids)
    ]

    requests = [json.loads(line) for line in request_log.read_text(encoding="utf-8").splitlines()]
    for task in ("plan", "reply"):
        group_requests = [
            request
            for request in requests
            if request["task"] == task and request["in_reply_to_inbox_ids"] == [inbound[1].id]
        ]
        assert group_requests
        assert all(
            "@9000 @9000 跑步第 102 场：GG，月兔冲线。" in request["prompt"]
            for request in group_requests
        )
    for task in ("learn_style", "learn_jargon"):
        [batch] = [request["samples"] for request in requests if request["task"] == task]
        assert batch == [
            {"id": number, "text": comment} for number, comment in enumerate(comments[:10], 1)
        ]
    private_requests = {
        request["organ"]: request
        for request in requests
        if request["task"] in ("plan", "reply")
        and request["in_reply_to_inbox_ids"] == [inbound[-1].id]
    }
    assert "GG：抵达终点" in private_requests["planner"]["prompt"]
    assert "当「庆祝跑步成绩」时，可用「月兔冲线」" in private_requests["replyer"]["prompt"]
    assert "Preserve this personality." in private_requests["replyer"]["system_context"]


@pytest.mark.asyncio
@pytest.mark.qq_integration
@pytest.mark.cli_integration
async def test_qq_chat_entry_debounces_two_rapid_messages_into_one_reply(
    tmp_path: Path,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_bytes(IDENTITY)
    fake = FakeOneBot()
    fake.reply_with.clear()
    request_log = tmp_path / "organ-requests.jsonl"
    async with asyncio.timeout(60), serve(fake.handle, "127.0.0.1", 0) as server:
        qq_port = server.sockets[0].getsockname()[1]
        paths.runtime_config_file.write_text(
            f"""[web]
port = {available_port()}
[heartbeat]
message_debounce_mode = "steady"
split_reply_enabled = false
tick_interval_seconds = 1
[body]
sleep_enabled = false
[judge]
enabled = false
[diary]
enabled = false
[qq]
enabled = true
account_id = "{ACCOUNT}"
endpoint = "ws://127.0.0.1:{qq_port}/onebot"
token_key = "{TOKEN_ENV}"
""",
            encoding="utf-8",
        )
        async with run_chat(paths, request_log=request_log):
            remote = await fake.connections.get()
            await fake.send(remote, **event(201, 2100, mention_bot("连发甲"), group=GROUP))
            await fake.send(remote, **event(202, 2100, mention_bot("连发乙"), group=GROUP))
            reply = await asyncio.wait_for(fake.messages.get(), timeout=20)
            assert reply["group_id"] == str(GROUP)
            assert_quoted_text(reply, 202)
            await asyncio.sleep(6)
            assert fake.messages.empty()

    requests = [json.loads(line) for line in request_log.read_text(encoding="utf-8").splitlines()]
    plans = [request for request in requests if request["task"] == "plan"]
    replies = [request for request in requests if request["task"] == "reply"]
    initial, review = plans
    assert all(text in initial["prompt"] for text in ("连发甲", "连发乙"))
    assert len(initial["in_reply_to_inbox_ids"]) == 2
    assert "上一条回复已送达。" in review["prompt"]
    assert "收到新消息。" not in review["prompt"]
    assert not review["in_reply_to_inbox_ids"]
    assert len(replies) == 1
    assert replies[0]["in_reply_to_inbox_ids"] == initial["in_reply_to_inbox_ids"]

    key = ConversationKey("qq", str(ACCOUNT), "group", str(GROUP))
    inbound = [row for row in inbox_rows(paths, key) if row.direction == "incoming"]
    assert initial["in_reply_to_inbox_ids"] == [row.id for row in inbound]
    assert [message.perception.content for message in inbound] == ["@9000 连发甲", "@9000 连发乙"]


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_qq_emoji_order_scope_and_successful_use(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_bytes(IDENTITY)
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    fake = FakeOneBot()
    fake.reply_with[:] = ["failed", "ok", "ok", "ok"]
    image = _make_animated_image("GIF", size=(8, 8), frames=2, duration=50)
    with Image.open(BytesIO(image)) as sticker:
        assert getattr(sticker, "is_animated", False)

    async with asyncio.timeout(10), serve(fake.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        paths.runtime_config_file.write_text(
            f'[qq]\nenabled = true\naccount_id = "{ACCOUNT}"\n'
            f'endpoint = "ws://127.0.0.1:{port}"\nallowed_group_id = "{GROUP}"\n'
            "[heartbeat]\ntyping_delay_enabled = false\n",
            encoding="utf-8",
        )
        with runtime.open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
            channel, store = core.qq, core.emoji_store
            assert channel is not None and store is not None
            digest = store.collect(image).digest
            assert digest is not None
            store.set_status(digest, is_registered=True, is_banned=False)
            core.heartbeat.wake_up()
            record = core.timeline.append("message", "测试回复", ActorType.ME)
            async with channel:
                await fake.connections.get()
                while channel._transport.socket is None:
                    await asyncio.sleep(0)
                target = decode_message(event(1, 2100, "表情", group=GROUP), str(ACCOUNT))
                other = decode_message(event(2, 2100, "表情", group=GROUP + 1), str(ACCOUNT))
                assert target is not None and other is not None
                delivered = core.heartbeat._deliver_reply
                emoji = ReplyDeliveryOptions(emoji=EmojiReplyPart(digest))
                assert not delivered(other, record, ("拒绝",), options=emoji)

                assert delivered(
                    target,
                    record,
                    ("前置",),
                    options=ReplyDeliveryOptions(
                        emoji=EmojiReplyPart(digest, True), quote_source=True
                    ),
                )
                assert delivered(
                    target,
                    record,
                    ("后置",),
                    options=ReplyDeliveryOptions(emoji=EmojiReplyPart(digest), quote_source=True),
                )
                messages = [await fake.messages.get() for _ in range(3)]
                await asyncio.gather(*channel._sending)
                assert fake.messages.empty()
                await core.heartbeat.beat()
                messages.append(await fake.messages.get())
                assert {message["group_id"] for message in messages} == {str(GROUP)}
                parts = [message["message"] for message in messages]
                quote = {"type": "reply", "data": {"id": "1"}}
                expected = {
                    "type": "image",
                    "data": {"file": "base64://" + b64encode(image).decode(), "sub_type": 1},
                }
                assert parts == [
                    [expected],
                    [quote, {"type": "text", "data": {"text": "前置"}}],
                    # 同一原件已有引用在途，后续回复直接发正文（D299）。
                    [{"type": "text", "data": {"text": "后置"}}],
                    [expected],
                ]
                await asyncio.gather(*channel._sending)
                assert store.browse("", 0, 10)[0].use_count == 1

                assert delivered(target, record, ("暂停前",), options=emoji)
                core.heartbeat.set_maintenance_paused(True)
                assert (await fake.messages.get())["message"][0]["data"]["text"] == "暂停前"
                await asyncio.gather(*channel._sending)
                await core.heartbeat.beat()
                assert fake.messages.empty() and store.browse("", 0, 10)[0].use_count == 1

                core.heartbeat.set_maintenance_paused(False)
                assert delivered(target, record, ("急停前",), options=emoji)
                assert core.heartbeat.halt("合成急停")
                assert (await fake.messages.get())["message"][0]["data"]["text"] == "急停前"
                await asyncio.gather(*channel._sending)
                await core.heartbeat.beat()
                assert fake.messages.empty() and store.browse("", 0, 10)[0].use_count == 1


@pytest.mark.asyncio
@pytest.mark.qq_integration
@pytest.mark.cli_integration
async def test_qq_disabled_in_the_normal_entry(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_bytes(IDENTITY)
    fake = FakeOneBot()
    async with serve(fake.handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        paths.runtime_config_file.write_text(
            f'[web]\nport = {available_port()}\n[qq]\nendpoint = "ws://127.0.0.1:{port}"\n',
            encoding="utf-8",
        )
        PasswordStore(paths.web_password_file).set_password(PASSWORD)
        from aureus.common import load_settings

        url = f"http://127.0.0.1:{load_settings(paths).runtime.web.port}"
        async with run_chat(paths), httpx.AsyncClient(base_url=url, trust_env=False) as web:
            await login(web)
            assert "qq_link" not in (await web.get("/api/status")).json()
        assert fake.handshakes == []
        assert QQConfig().enabled is False
