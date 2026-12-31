"""网页服务组装的测试：开关、接到心跳上、默认密码下不开放局域网（路线图 1.10，D63 第 6、8 条）。"""

import asyncio
import textwrap
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from sqlite3 import Connection, connect
from threading import Event, Thread, current_thread
from typing import Any

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from aureus.channels import WEB_CHANNEL_NAME
from aureus.common import AureusPaths, ConfigError, ManualClock, shutdown_logging
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
)
from aureus.common.write_queue import WritePriority
from aureus.core.runtime import open_core
from aureus.heartbeat import EVENT_MESSAGE
from aureus.memory import (
    ExpressionVectorIndex,
    HistoricalMemory,
    ImportedLanguageRow,
    LanguageContent,
    LanguageKind,
    MemoryEntry,
    MemoryEvidence,
    MemoryGraphSource,
    MemorySource,
)
from aureus.memory import language_store as language_module
from aureus.memory.emoji import ImportedEmoji
from aureus.organs import CallPurpose, OrganRequest
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord
from aureus.web import PasswordStore, SessionStore, assemble
from aureus.web.app_context import WebAppContext
from aureus.web.assemble import open_web
from aureus.web.core_bridge import SameLoopBridge
from aureus.web.runner import WebServer

START = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
FAST_HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)

IDENTITY = textwrap.dedent(
    """\
    [facts]
    name = "测试助手"
    birthday = "2008-01-01"

    [user]
    name = "测试用户"

    [persona]
    immutable = "你是一个测试用的数字生命。"
    """
)


@pytest.fixture(autouse=True)
def _clean_logging() -> Iterator[None]:
    yield
    shutdown_logging()


@pytest.fixture
def paths(tmp_path: Path) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    return paths


def bind_bridge(server: WebServer, client: TestClient) -> None:
    """测试客户端的应用跑在自己的门户循环里；把桥指向它，模拟核心循环。"""
    assert client.portal is not None
    server.bind_core_loop(client.portal.call(asyncio.get_running_loop))


def write_web_config(paths: AureusPaths, text: str) -> None:
    paths.runtime_config_file.write_text(f"[web]\n{text}", encoding="utf-8")


def test_a_disabled_web_channel_assembles_nothing(paths: AureusPaths) -> None:
    write_web_config(paths, "enabled = false\n")
    clock = ManualClock(START)
    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
        with open_web(core, clock) as server:
            assert server is None
        # 没有接过网页通道：现在还能接。
        core.heartbeat.attach_channel(WEB_CHANNEL_NAME, lambda _message: None)


def test_an_enabled_web_channel_is_attached_to_the_heartbeat(paths: AureusPaths) -> None:
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert isinstance(server, WebServer)
        assert server.started is False  # 只是组装好，监听由调用方启动
        with pytest.raises(ValueError, match="已经接上"):
            core.heartbeat.attach_channel(WEB_CHANNEL_NAME, lambda _message: None)
    # 关闭后数据库连接都放掉了：Windows 上文件没被锁住，能删掉。
    paths.database_file.unlink()


def test_settings_reach_existing_outbox_and_keep_startup_options(paths: AureusPaths) -> None:
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert server is not None and isinstance(server.app, FastAPI)
        outbox = core.heartbeat._reply_outbox
        assert outbox._typing_delay("合成", 1) > 0
        with TestClient(server.app, client=("127.0.0.1", 50000)) as client:
            bind_bridge(server, client)
            assert client.post("/api/login", json={"password": password}).is_success
            changed = {
                "heartbeat": {"typing_delay_enabled": False, "thought_deadline_seconds": 0},
                "vision": {"text_image_wait_seconds": 0},
            }
            saved = client.put("/api/config", json={"changes": changed})
            assert saved.is_success and saved.json()["restart_required"]
            assert outbox._typing_delay("合成", 1) == 0
            assert core.heartbeat._conversation.vision.text_image_wait_seconds == 0
            assert core.heartbeat._config.thought_deadline_seconds == 180
            assert client.get("/api/config").json()["pending_runtime"] == {
                "heartbeat.thought_deadline_seconds": 180
            }
            restored = client.post(
                "/api/config/restore-default", json={"field": "heartbeat.typing_delay_enabled"}
            )
            assert restored.is_success and not restored.json()["restart_required"]
            assert outbox._typing_delay("合成", 1) > 0


def test_settings_report_saved_but_unapplied_when_core_is_offline(paths: AureusPaths) -> None:
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert server is not None and isinstance(server.app, FastAPI)
        with TestClient(server.app, client=("127.0.0.1", 50000)) as client:
            assert client.post("/api/login", json={"password": password}).is_success
            changes = {"heartbeat": {"typing_delay_enabled": False}}
            result = client.put("/api/config", json={"changes": changes})
            assert result.status_code == 503 and "已保存" in result.json()["detail"]
            assert core.heartbeat._config.typing_delay_enabled
            view = client.get("/api/config").json()
            assert not view["config"]["heartbeat"]["typing_delay_enabled"]
            assert view["pending_runtime"] == {"heartbeat.typing_delay_enabled": True}


@pytest.mark.parametrize("enabled", [False, True])
def test_open_web_passes_overview_snapshot_config(
    paths: AureusPaths, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    write_web_config(paths, f"overview_snapshot_cache_enabled = {str(enabled).lower()}\n")
    received: list[bool] = []

    build = assemble.create_app_from_context

    def build_app(context: WebAppContext) -> FastAPI:
        received.append(context.flags.overview_snapshot_cache_enabled)
        assert context.core.clock is clock
        assert context.core.live_hub is core.heartbeat.live_events
        assert context.stores.timeline_db is core.timeline
        return build(context)

    monkeypatch.setattr(assemble, "create_app_from_context", build_app)
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert isinstance(server, WebServer)
    assert received == [enabled]


@pytest.mark.parametrize("mode", ["enabled", "disabled", "assembly_error"])
def test_web_exit_waits_for_workbench_id_connection(
    paths: AureusPaths, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    if mode == "disabled":
        write_web_config(paths, "enabled = false\n")
    clock = ManualClock(START)
    core_ready = Future[None]()
    connection_opened = Event()
    release_connection = Event()
    web_entered = Event()
    allow_web_exit = Event()
    exit_started_or_finished = Event()
    worker_joining = Event()
    web_finished = Event()
    workers: list[Thread] = []
    errors: list[BaseException] = []
    original_open = language_module.open_connection

    class ObservedWorker(Thread):
        def start(self) -> None:
            workers.append(self)
            super().start()

        def join(self, timeout: float | None = None) -> None:
            worker_joining.set()
            exit_started_or_finished.set()
            super().join(timeout)

    def hold_backfill_read(path: Path, **options: Any) -> Connection:
        connection = original_open(path, **options)
        if (
            current_thread().name == "aureus-workbench-ids"
            and options.get("read_only")
            and not connection_opened.is_set()
        ):
            connection_opened.set()
            if not release_connection.wait(timeout=10):
                connection.close()
                raise TimeoutError("未释放编号整理的 SQLite 连接")
        return connection

    def fail_assembly(_context: WebAppContext) -> FastAPI:
        assert connection_opened.wait(timeout=5)
        raise ValueError("合成网页装配失败")

    def run_web() -> None:
        try:
            with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
                core_ready.set_result(None)
                with open_web(core, clock) as server:
                    assert (server is None) == (mode == "disabled")
                    web_entered.set()
                    assert allow_web_exit.wait(timeout=5)
                assert core.workbench_id_backfill is not None
                assert core.workbench_id_backfill.progress().finished
        except BaseException as error:
            if core_ready.done():
                errors.append(error)
            else:
                core_ready.set_exception(error)
        finally:
            web_finished.set()
            exit_started_or_finished.set()

    monkeypatch.setattr(assemble, "Thread", ObservedWorker)
    monkeypatch.setattr(language_module, "open_connection", hold_backfill_read)
    if mode == "assembly_error":
        monkeypatch.setattr(assemble, "create_app_from_context", fail_assembly)
    web_runner = Thread(target=run_web)
    web_runner.start()
    try:
        core_ready.result(timeout=30)
        assert connection_opened.wait(timeout=5)
        if mode != "assembly_error":
            assert web_entered.wait(timeout=5), "启动不能等待编号整理完成"
        allow_web_exit.set()
        assert exit_started_or_finished.wait(timeout=5)
        assert worker_joining.is_set(), "网页退出时需等待编号线程释放数据库"
        assert not web_finished.is_set()
    finally:
        release_connection.set()
        allow_web_exit.set()
        web_runner.join(timeout=10)
        for worker in workers:
            Thread.join(worker, timeout=10)
    assert not web_runner.is_alive()
    assert len(workers) == 1 and not workers[0].is_alive()
    if mode == "assembly_error":
        assert len(errors) == 1 and str(errors[0]) == "合成网页装配失败"
    else:
        assert not errors
    paths.database_file.unlink()


@pytest.mark.parametrize("limit", [10, 0])
def test_web_connections_share_the_inbound_limit_and_only_record_accepted_messages(
    paths: AureusPaths, limit: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    write_web_config(paths, f"inbound_queue_limit = {limit}\n")
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert server is not None
        app = server.app
        assert isinstance(app, FastAPI)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            bind_bridge(server, client)
            assert client.portal is not None
            assert client.post("/api/login", json={"password": password}).status_code == 200
            origin = {"Origin": "http://testserver"}
            with (
                client.websocket_connect("/ws", headers=origin) as first,
                client.websocket_connect("/ws", headers=origin) as second,
            ):
                accepted: dict[str, str] = {}
                rejected: list[str] = []
                for number in range(1, 7):
                    first.send_json({"text": f"甲 {number}", "request_id": number})
                    second.send_json({"text": f"乙 {number}", "request_id": number})
                for label, socket in (("甲", first), ("乙", second)):
                    for number in range(1, 7):
                        receipt = socket.receive_json()
                        assert receipt["request_id"] == number
                        text = f"{label} {number}"
                        if receipt["type"] == "accepted":
                            accepted[text] = receipt["message_key"]
                        else:
                            assert receipt["type"] == "error"
                            assert receipt["code"] == "inbound_queue_full"
                            assert "没有收到" in receipt["detail"]
                            rejected.append(text)
                assert len(accepted) == (limit or 12)
                assert len(set(accepted.values())) == len(accepted)
                assert client.get("/api/history").json() == []

                started, release = Event(), Event()
                write_record = core.timeline._write_record
                insert_record = core.timeline._insert_record

                def hold_write(*args: Any, **kwargs: Any) -> TimelineRecord:
                    started.set()
                    assert release.wait(timeout=5), "测试未按时释放时间线写线程"
                    return write_record(*args, **kwargs)

                def hold_insert(*args: Any, **kwargs: Any) -> TimelineRecord:
                    started.set()
                    assert release.wait(timeout=5), "测试未按时释放时间线写线程"
                    return insert_record(*args, **kwargs)

                monkeypatch.setattr(core.timeline, "_write_record", hold_write)
                monkeypatch.setattr(core.timeline, "_insert_record", hold_insert)
                pending = client.portal.start_task_soon(core.heartbeat._take_in_perceptions)
                try:
                    assert started.wait(timeout=5), "第一条来信未提交时间线写线程"
                    assert client.get("/api/history").json() == []
                    second.send_json({"text": "写入期间到达", "request_id": 7})
                    receipt = second.receive_json()
                    assert receipt["request_id"] == 7
                    assert not pending.done()
                    if limit:
                        assert receipt["type"] == "error"
                        assert receipt["code"] == "inbound_queue_full"
                        rejected.append("写入期间到达")
                    else:
                        assert receipt["type"] == "accepted"
                        accepted["写入期间到达"] = receipt["message_key"]
                finally:
                    release.set()
                    pending.result(timeout=5)

                first.send_json({"text": "已经写入但还没处理", "request_id": 8})
                receipt = first.receive_json()
                assert receipt["request_id"] == 8
                if limit:
                    assert receipt["code"] == "inbound_queue_full"
                    rejected.append("已经写入但还没处理")
                else:
                    assert receipt["type"] == "accepted"
                    accepted["已经写入但还没处理"] = receipt["message_key"]

                client.portal.call(core.heartbeat._take_in_perceptions)
                history = client.get("/api/history").json()
                assert {row["content"]: row["message_key"] for row in history} == accepted
                records = core.timeline.query(TimelineQuery(event_type=EVENT_MESSAGE, limit=25))
                assert {record.content for record in records} == accepted.keys()
                assert not set(rejected).intersection(accepted)


def test_normal_web_emoji_approval_writes_on_the_dedicated_queue(paths: AureusPaths) -> None:
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    clock = ManualClock(START)
    with Image.new("RGB", (8, 8), "red") as image, BytesIO() as buffer:
        image.save(buffer, format="PNG")
        data = buffer.getvalue()
    observed: list[tuple[str, str]] = []

    def observe(timing: WriteTiming) -> None:
        if timing.operation == "memory.emoji.review_catalog":
            observed.append((current_thread().name, timing.result))

    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert server is not None and core.emoji_store is not None
        store = core.emoji_store
        digest, _ = store.upload(data, registration_description="合成审批")
        app = server.app
        assert isinstance(app, FastAPI)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            bind_bridge(server, client)
            assert client.post("/api/login", json={"password": password}).status_code == 200
            headers = {"Origin": "http://testserver"}
            [row] = client.get("/api/webui/emoji/list").json()["data"]
            identifier = row["id"]
            add_write_timing_observer(observe)
            try:
                rejected = client.patch(
                    f"/api/resources/emoji/{digest}/review",
                    json={"verdict": "rejected"},
                    headers=headers,
                )
                assert rejected.status_code == 200
                assert rejected.json() == {
                    "review": "rejected",
                    "is_registered": True,
                    "reason": None,
                }
                assert store.read_sendable(digest) is None
                approved = client.patch(
                    f"/api/webui/emoji/{identifier}/review",
                    json={"verdict": "approved"},
                    headers=headers,
                )
                assert approved.status_code == 200
                assert approved.json()["data"]["review"] == "approved"
                assert approved.json()["data"]["is_registered"]
                assert store.read_sendable(digest) == data
            finally:
                remove_write_timing_observer(observe)
        assert observed == [("aureus-db-writes", "committed")] * 2
    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as reopened:
        assert reopened.emoji_store is not None
        assert reopened.emoji_store.read_sendable(digest) == data


def test_normal_web_connects_published_graph_display_grants(paths: AureusPaths) -> None:
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    clock = ManualClock(START)
    source = MemorySource("demo", "memory", "entities", (43,))
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert server is not None and core.memory is not None
        core.memory.publish(
            [HistoricalMemory(source, "只供测试")],
            snapshot=("demo", "synthetic-fingerprint"),
            graph_sources=[MemoryGraphSource(source, "entity", "active", name="合成图节点")],
        )
        app = server.app
        assert isinstance(app, FastAPI)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            bind_bridge(server, client)
            assert client.post("/api/login", json={"password": password}).status_code == 200
            graph = "/api/resources/memory/graph"
            assert client.get(graph).json()["total"] == 0
            catalog = client.get(graph + "/grants").json()
            assert catalog["enabled"]
            [batch] = catalog["items"]
            assert batch["instance"] == "demo" and not batch["categories"]
            result = client.put(
                graph + "/grants/" + batch["batch_id"],
                headers={"Origin": "http://testserver"},
                json={"password": password, "categories": ["entities"]},
            )
            assert result.status_code == 200
            [node] = client.get(graph).json()["items"]
            assert node["name"] == "合成图节点"


def test_normal_web_grants_and_revokes_only_selected_expression(paths: AureusPaths) -> None:
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert server is not None and core.language is not None
        language = core.language
        key = language.add_entry(LanguageKind.EXPRESSION, LanguageContent("获准表达", "合成情景"))
        language.add_entry(LanguageKind.EXPRESSION, LanguageContent("未授权表达", "另一情景"))
        entries = language.expression_candidates(None)
        index = ExpressionVectorIndex(paths.database_file)
        index.publish("synthetic", entries, ((1.0, 2.0), (1.0, 2.0)))
        app = server.app
        assert isinstance(app, FastAPI)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            bind_bridge(server, client)
            clusters = "/api/resources/learning/clusters"
            grants = clusters + "/grants"
            origin = {"Origin": "http://testserver"}
            assert client.get(grants, params={"entry_key": key}).status_code == 401
            assert client.post("/api/login", json={"password": password}).status_code == 200
            assert client.get(clusters).json() == {"items": [], "total": 0, "next_offset": None}
            selected = client.get(grants, params={"entry_key": key}).json()
            assert selected["enabled"] and not selected["granted"] and selected["version"]
            body = {"entry_key": key, "version": selected["version"], "password": password}
            assert client.put(grants, json=body).status_code == 403
            stale = client.put(grants, headers=origin, json={**body, "version": "0" * 64})
            assert stale.status_code == 409
            assert client.put(grants, headers=origin, json=body).status_code == 200
            [cluster] = client.get(clusters).json()["items"]
            assert cluster["count"] == 1 and cluster["title"] == "获准表达"
            detail = clusters + "/detail"
            params = {"location": cluster["location"]}
            visible = client.get(detail, params=params)
            assert visible.headers["cache-control"] == "no-store"
            assert visible.json()["members"] == [{"text": "获准表达", "detail": "合成情景"}]
            revoked = client.put(grants, headers=origin, json={**body, "version": None})
            assert revoked.status_code == 200
            assert client.get(clusters).json() == {"items": [], "total": 0, "next_offset": None}
            old = client.get(detail, params=params)
            unknown = client.get(detail, params={"location": "0" * 64})
            assert old.status_code == unknown.status_code == 404 and old.content == unknown.content
            assert language.expression_candidates(None) == entries
            assert client.put(grants, headers=origin, json=body).status_code == 200
            assert language.update_entry(
                LanguageKind.EXPRESSION, key, LanguageContent("获准表达", "合成  情景"), None
            )
            index.publish("synthetic", language.expression_candidates(None), ((1.0, 2.0),) * 2)
            assert client.get(clusters).json()["total"] == 0
            assert client.get(detail, params=params).content == unknown.content


def test_normal_web_start_reads_imports_and_manages_recall(paths: AureusPaths) -> None:
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    clock = ManualClock(START)
    source = MemorySource("demo", "memory", "paragraphs", (43,))
    evidence = MemoryEvidence("message", "demo:55")
    record = HistoricalMemory(source, "合成原件木卫二", evidence=(evidence,))
    emoji_source = MemorySource("demo", "main", "images", (4,))
    image = b"GIF89a"
    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
        assert core.memory and core.language and core.emoji_store
        digest = sha256(image).hexdigest()
        archive = paths.memory_dir / "attachments"
        archive.mkdir(exist_ok=True, parents=True)
        (archive / digest).write_bytes(image)
        core.emoji_store.import_records(
            [
                ImportedEmoji(
                    emoji_source, digest, "测试表情", True, False, 1, 3, None, None, "{}"
                ),
                ImportedEmoji(
                    MemorySource("demo", "main", "images", (5,)),
                    "a" * 64,
                    "缺件表情",
                    False,
                    True,
                    1,
                    0,
                    None,
                    None,
                    "{}",
                ),
            ]
        )
        core.memory.publish(
            [
                record,
                HistoricalMemory(
                    emoji_source,
                    "测试表情",
                    evidence=(MemoryEvidence("attachment_archived", f"attachments/{digest}"),),
                ),
            ]
        )
        core.language.publish(
            "demo",
            "manifest",
            {"jargons": 1},
            [
                ImportedLanguageRow(
                    "jargons",
                    "[7]",
                    {"id": 7},
                    "received",
                    "",
                    "灶台月",
                    "合成释义",
                    evidence=("[55]",),
                )
            ],
        )
        snapshot = HistoricalRecord(
            instance="demo",
            kind=HistoricalKind.PROFILE_SNAPSHOT,
            source_key="[3]",
            subject_key="demo-person",
            summary="合成人物画像",
            evidence=[55],
        )
        core.people.publish_history([snapshot])
        message = core.timeline.append("message", "聊天原文钴蓝鹭", ActorType.USER)
        live = core.timeline.append("experience", "本地记录纸鸢", ActorType.USER)
        assert core.memory.index_more(100, lambda row: MemoryEntry("合成用户", row.content)) > 0
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert server is not None and core.memory and core.language
        app = server.app
        assert isinstance(app, FastAPI)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            bind_bridge(server, client)
            learning = "/api/resources/learning"
            memory = "/api/resources/memory"
            assert (
                client.patch(
                    memory, json={"kind": "live", "entry_id": live.id, "text": "未授权"}
                ).status_code
                == 401
            )
            assert client.get("/api/resources/media/" + digest).status_code == 401
            assert client.post("/api/login", json={"password": password}).status_code == 200
            assert client.get("/assets/memory-graph.js").status_code == 404
            assert client.get("/assets/organ-tile.png").status_code == 200
            assert (
                client.patch(
                    memory, json={"kind": "live", "entry_id": message.id, "text": "不应写入"}
                ).status_code
                == 404
            )
            assert not core.memory.search(["钴蓝鹭"], (), 10)
            assert not core.memory.search(["不应写入"], (), 10)
            flow = client.get(memory + "/flow").json()["items"]
            [profile_event] = flow
            assert profile_event["event_type"] == "profile_snapshot"
            assert profile_event["source"]["key"] == [3]
            package = client.get(memory + "/transfer")
            assert package.status_code == 200 and b'"records":1' in package.content
            [jargon] = client.get(learning, params={"kind": "jargon"}).json()["items"]
            assert jargon["source_refs"] == ["[7]", "[55]"]
            assert "合成释义" in core.language.jargon_reference(["灶台月"])
            target = {"kind": "jargon", "entry_key": jargon["entry_key"]}
            assert (
                client.patch(
                    learning,
                    json={
                        **target,
                        "content": {"text": "灶台月", "detail": "新释义"},
                        "is_enabled": False,
                    },
                ).status_code
                == 200
            )
            assert not core.language.jargon_reference(["灶台月"])
            [hidden] = client.get(learning, params={"kind": "jargon", "recall": "disabled"}).json()[
                "items"
            ]
            assert hidden["original"][:2] == ["灶台月", "合成释义"]
            assert hidden["source_refs"] == jargon["source_refs"]
            assert client.patch(learning, json={**target, "is_enabled": True}).status_code == 200
            assert "新释义" in core.language.jargon_reference(["灶台月"])
            assert (
                client.post(
                    learning,
                    json={
                        "kind": "expression",
                        "content": {"text": "平稳着陆", "detail": "合成跑步"},
                    },
                ).status_code
                == 201
            )
            assert "平稳着陆" in core.language.expression_reference("跑步", "", (), "")

            payload = client.get(
                memory, params={"kind": "history", "source_table": "text", "recall": "enabled"}
            ).json()
            [history] = payload["items"]
            assert payload["counts"]["paragraphs"] == 1
            profiles = "/api/resources/profiles"
            assert client.get(profiles, params={"q": "合成"}).json()["items"] == []
            core.people.publish_history(
                [
                    HistoricalRecord(
                        instance="demo",
                        kind=HistoricalKind.PROFILE,
                        source_key="[1]",
                        subject_key=snapshot.subject_key,
                        account=("qq", "demo-account"),
                    ),
                    snapshot,
                ]
            )
            [profile] = client.get(profiles, params={"q": "合成"}).json()["items"]
            assert profile["record"]["source_key"] == "[3]"
            assert profile["record"]["evidence"] == [55]
            media = "/api/resources/media"
            [entry] = client.get(media, params={"status": "registered"}).json()["items"]
            assert entry["digest"] == digest and entry["has_file"] and entry["is_registered"]
            assert entry["source"] == emoji_source.encode()
            assert entry["use_count"] == 3
            [missing] = client.get(media, params={"status": "banned"}).json()["items"]
            assert missing["text"] == "缺件表情" and missing["digest"] is None
            assert not missing["has_file"] and missing["is_banned"]
            original = client.get(f"{media}/{digest}", params={"kind": "emoji"})
            assert original.headers["content-type"] == "image/gif" and original.content == image
            assert client.get(f"{media}/{'a' * 64}", params={"kind": "emoji"}).status_code == 404
            for kind, entry_id, old, revised in (
                ("history", history["entry_id"], "木卫二", "土卫六"),
                ("live", live.id, "纸鸢", "风筝架"),
            ):
                target_memory = {"kind": kind, "entry_id": entry_id}
                assert (
                    client.patch(memory, json={**target_memory, "text": revised}).status_code == 200
                )
                assert not core.memory.search([old], (), 10)
                [hit] = core.memory.search([revised], (), 10)
                assert hit.text == revised
                if kind == "history":
                    assert hit.source == source and hit.evidence == (evidence,)
                assert (
                    client.patch(memory, json={**target_memory, "is_enabled": False}).status_code
                    == 200
                )
                assert not core.memory.search([revised], (), 10)
                assert (
                    client.patch(memory, json={**target_memory, "is_enabled": True}).status_code
                    == 200
                )
                assert core.memory.search([revised], (), 10)
            assert core.memory.get_history(source) == record
    with closing(connect(paths.database_file)) as connection:
        connection.execute("DROP TABLE memory_edits_fts")
    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
        assert core.memory and core.language
        assert core.memory.search(["土卫六"], (), 10)[0].source == source
        assert core.memory.search(["风筝架"], (), 10)[0].record_id == live.id
        assert "新释义" in core.language.jargon_reference(["灶台月"])


@pytest.mark.asyncio
@pytest.mark.parametrize("reply_organ", ["replyer", "custom-replyer"])
async def test_first_provider_save_keeps_fake_replies(paths: AureusPaths, reply_organ: str) -> None:
    paths.runtime_config_file.write_text(
        f'[heartbeat]\nreply_organ = "{reply_organ}"\n', encoding="utf-8"
    )
    password = "correct horse"
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password(password)
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock, bridge=SameLoopBridge()) as server,
    ):
        assert server is not None
        app = server.app
        assert isinstance(app, FastAPI)
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            assert client.post("/api/login", json={"password": password}).status_code == 200
            config = client.get("/api/models").json()["config"]
            assert not config["organs"]
            config["providers"] = [{"name": "local", "protocol": "openai"}]
            assert client.put("/api/models", json={"config": config}).status_code == 200
            response = await core.gateway.call(
                OrganRequest(organ_id="replyer", prompt="测试", purpose=CallPurpose.USER_REPLY)
            )
            assert response.metadata["type"] == "fake"
            assert response.attempts == []


def test_remote_access_with_the_default_password_refuses_to_assemble(paths: AureusPaths) -> None:
    write_web_config(paths, "allow_remote = true\n")
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        pytest.raises(ConfigError, match="allow_remote"),
        open_web(core, clock),
    ):
        pass


def test_remote_access_is_allowed_once_the_password_was_changed(paths: AureusPaths) -> None:
    PasswordStore(paths.web_password_file, FAST_HASHER).set_password("correct horse")
    write_web_config(paths, "allow_remote = true\n")
    clock = ManualClock(START)
    with (
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock) as server,
    ):
        assert isinstance(server, WebServer)


def test_borrowers_drain_before_queue_close(
    paths: AureusPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    sessions: list[SessionStore] = []
    build = assemble.create_app_from_context

    def capture(context: WebAppContext) -> FastAPI:
        session = context.stores.session_store
        assert session is not None
        sessions.append(session)
        return build(context)

    monkeypatch.setattr(assemble, "create_app_from_context", capture)
    evidence: list[WriteTiming] = []
    with open_core(paths, fake_organs=True, clock=clock, to_console=False) as core:
        queue = core.write_queue
        assert queue is not None
        add_write_timing_observer(evidence.append)
        try:
            with open_web(core, clock, bridge=SameLoopBridge()) as web:
                assert web is not None
                (session,) = sessions
                assert session._write_queue is queue
                thread = session._flush_thread
                assert thread is not None
                token = session.create()
                clock.advance(timedelta(seconds=31))
                assert asyncio.run(session.touch(token))
            assert not thread.is_alive()
            assert queue.submit("test.still_open", WritePriority.USER, lambda _: 1).result(5) == 1
        finally:
            remove_write_timing_observer(evidence.append)
        (flush,) = [item for item in evidence if item.operation == "session.touch"]
        assert flush.queued and flush.priority == WritePriority.BACKGROUND
        assert flush.result == "committed"
    assert not queue._worker.is_alive()
    with closing(connect(paths.database_file)) as reader:
        (row,) = reader.execute("SELECT last_active_at FROM web_sessions").fetchall()
        assert datetime.fromisoformat(row[0]) == clock.now()


def test_failed_web_drain_still_closes_the_core_writer(
    paths: AureusPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    failure = RuntimeError("synthetic drain failure")
    producers: list[Thread] = []

    def fail_flush(_: SessionStore, session_id: int, moment: datetime) -> None:
        producers.append(current_thread())
        raise failure

    def trigger_flush(context: WebAppContext) -> FastAPI:
        session = context.stores.session_store
        assert session is not None
        token = session.create()
        clock.advance(timedelta(seconds=31))
        assert asyncio.run(session.touch(token))
        return FastAPI()

    monkeypatch.setattr(SessionStore, "_write_last_active", fail_flush)
    monkeypatch.setattr(assemble, "create_app_from_context", trigger_flush)
    writer: Thread | None = None
    with (
        pytest.raises(RuntimeError, match="synthetic drain failure") as caught,
        open_core(paths, fake_organs=True, clock=clock, to_console=False) as core,
        open_web(core, clock, bridge=SameLoopBridge()) as server,
    ):
        assert server is not None and core.write_queue is not None
        writer = core.write_queue._worker
    assert caught.value is failure
    (producer,) = producers
    assert writer is not None and not producer.is_alive() and not writer.is_alive()
