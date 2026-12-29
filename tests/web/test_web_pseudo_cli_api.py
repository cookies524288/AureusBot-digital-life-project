"""观察页伪 CLI 快照只读接口。"""

from base64 import b64encode
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aureus.common import HeartbeatConfig
from aureus.common.prompt_text import PromptRuns, PromptSlot
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.conversation_recall_status import source_id
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.inline_vision import bind_vision
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot, ViewportPage
from aureus.heartbeat.pseudo_cli_context import RequestOrigin, idle_snapshot
from aureus.heartbeat.vision_selection import SelectedImage, VisionSelection
from aureus.organs import OrganCallCancelled, OrganCallError, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import ActorType
from tests.heartbeat.test_main_loop import said
from tests.heartbeat.test_qzone_idle_replay import space_rig as space_rig
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_vision_selection import source as image_source
from tests.organs.test_prompt_cache_transport import PlannerTransport
from tests.web.test_timeline_api import Rig


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scene", "outcome"),
    [
        ("plan", "completed"),
        ("lobby", "completed"),
        ("initiative_plan", "completed"),
        ("qzone_visit", "completed"),
        ("plan", "failed"),
        ("plan", "cancelled"),
        ("plan", "fallback"),
    ],
)
async def test_monitor_matches_attempted_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, space_rig: Any, scene: str, outcome: str
) -> None:
    harness, planner, _, _ = space_rig
    heart = harness.heartbeat
    navigation = heart._navigation
    platform = heart._conversation.qzone
    wire = PlannerTransport(tmp_path, harness.clock, outcome)
    monkeypatch.setattr(planner, "call", wire.organ.process)
    heart.attach_channel("web", harness.sent.append)
    lobby = replace(idle_snapshot(harness.clock.now()), mode="lobby", layers=("大厅",))
    heart.set_pseudo_cli_snapshot(lobby)
    if scene == "plan":
        navigation.current = PlatformConversationEntry(WEB_KEY, "web")
        navigation.pages.render_page(
            ViewportPage("房间", 0, 1, False, False, 0, None, ()), "聊天", ()
        )
    elif scene == "initiative_plan":
        job = SimpleNamespace(destination=said("主动联系"), display_name="合成对象")
        monkeypatch.setattr(heart, "_thought", SimpleNamespace(initiative=job))
    elif scene == "qzone_visit":
        platform.authorize_visit()
        heart.set_pseudo_cli_snapshot(replace(lobby, page_kind="qzone", layers=("QQ", "QQ 空间")))
    request = wire.request(scene)
    recall = heart._conversation.recall
    natural = ("timeline:241",)

    async def run() -> None:
        if scene in {"qzone_visit", "initiative_plan"}:
            await heart._call_organ(request)
        else:
            await recall.call_with_recall(
                request,
                heart._call_organ,
                natural,
                None,
                status=recall.status,
                prepare_context=navigation.dispatch.prepare,
            )

    if outcome in {"failed", "cancelled"}:
        with pytest.raises(OrganCallCancelled if outcome == "cancelled" else OrganCallError):
            await run()
    else:
        await run()
    expected, images = wire.expected()
    assert request.observe_dispatch is None
    previous = heart.pseudo_cli_snapshot()
    assert previous.request and previous.model_context_text == expected
    if scene == "plan" and outcome == "completed":

        async def reply(_: OrganRequest) -> OrganResponse:
            return OrganResponse("replyer", "合成回复")

        await recall.call_with_recall(
            OrganRequest("replyer", "本轮合成回复", context={"task": "reply"}),
            reply,
            (),
            None,
            status=recall.status,
            explicit=natural,
        )
    if scene == "qzone_visit":
        platform.finish_visit()
    if scene == "initiative_plan":
        monkeypatch.setattr(heart, "_thought", None)
    navigation.current = None
    heart.set_pseudo_cli_snapshot(lobby.with_request_from(previous))
    path = "/api/monitor/pseudo-cli"
    fast = path + "?include_memory=false"
    prefix = path + "/images/"
    rig = Rig(tmp_path)

    async def fail_memory(*args: object) -> None:
        pytest.fail("The monitor fast path must not query live memory")

    monkeypatch.setattr(rig.heartbeat, "pseudo_cli_snapshot", heart.pseudo_cli_snapshot)
    monkeypatch.setattr(rig.heartbeat, "pseudo_cli_image", heart.pseudo_cli_image)
    monkeypatch.setattr(rig.heartbeat, "pseudo_cli_memory_snapshot", fail_memory)
    try:
        assert rig.client.get(fast).status_code == 401
        if images:
            assert rig.client.get(prefix + previous.request.images[0].image_ref).status_code == 401
        rig.log_in()
        response = rig.client.get(fast)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        snapshot = response.json()
        assert snapshot["page_kind"] == "lobby" and snapshot["model_context_text"] == expected
        source = {
            "plan": "房间",
            "qzone_visit": "QQ 空间",
            "initiative_plan": "合成对象",
            "lobby": "大厅",
        }
        assert source[scene] in snapshot["request_source"]
        assert snapshot["request_status"] == ("completed" if outcome == "fallback" else outcome)
        assert snapshot["request_dispatched"] is True
        assert "base64," not in response.text
        dispatches = snapshot["recall_dispatches"]
        if scene == "plan":
            assert dispatches[0] == {
                "task": "plan",
                "sources": [source_id(natural[0])],
                "natural": [source_id(natural[0])],
                "explicit": [],
            }
            assert natural[0] not in response.text
            if outcome == "completed":
                assert dispatches[1] == {
                    "task": "reply",
                    "sources": [source_id(natural[0])],
                    "natural": [],
                    "explicit": [source_id(natural[0])],
                }
            else:
                assert len(dispatches) == 1
        else:
            assert dispatches == []
        refs = snapshot["request_images"]
        assert len({item["image_ref"] for item in refs}) == len(images)
        for i, (item, (label, mime, data)) in enumerate(zip(refs, images, strict=True), 1):
            assert (item["position"], item["label"], item["mime"]) == (i, label, mime)
            file = rig.client.get(prefix + item["image_ref"])
            assert file.headers["cache-control"] == "no-store"
            assert file.headers["x-content-type-options"] == "nosniff"
            assert file.headers["content-type"] == mime and file.content == data
        assert rig.client.get(prefix + "unknown").status_code == 404

        async def refuse(_: OrganRequest) -> OrganResponse:
            raise CallRejectedError("planner", "declined")

        with pytest.raises(CallRejectedError):
            await heart._conversation.recall.call_with_recall(
                request, refuse, set(), None, prepare_context=navigation.dispatch.prepare
            )
        assert rig.client.get(fast).json() == snapshot
        late = navigation.dispatch.prepare(OrganRequest("planner", "late"))
        assert late
        if scene == "qzone_visit":
            monkeypatch.setattr(
                platform, "config", platform.config.model_copy(update={"browse_enabled": False})
            )
        elif scene == "initiative_plan":
            heart.detach_channel("terminal")
        elif scene == "plan":
            heart.detach_channel("web")
        else:
            replacement = navigation.dispatch.prepare(
                OrganRequest("planner", "新请求", vision_images=request.vision_images)
            )
            assert replacement
            replacement("completed")
            late("completed")
            preview = rig.client.get(fast).json()
            assert "新请求" in preview["model_context_text"]
            assert "合成图甲" in preview["model_context_text"]
            assert not preview["request_dispatched"] and not preview["request_images"]
        for item in refs:
            expired = rig.client.get(prefix + item["image_ref"])
            assert expired.status_code == 404 and expired.headers["cache-control"] == "no-store"
            assert expired.headers["x-content-type-options"] == "nosniff"
        if scene != "lobby":
            assert not rig.client.get(fast).json()["model_context_text"]
            assert not rig.client.get(fast).json()["recall_dispatches"]
        heart.set_pseudo_cli_snapshot(None)
        late("completed")
        cleared = rig.client.get(fast).json()
        assert not cleared["model_context_text"] and not cleared["request_images"]
        assert not cleared["recall_dispatches"]
    finally:
        rig.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("revocation", ["withdraw", "grant", "edit"])
async def test_inline_images_require_current_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, space_rig: Any, revocation: str
) -> None:
    harness, *_ = space_rig
    heart = harness.heartbeat
    store = heart._conversation.inbox_store
    heart.attach_channel("qq", harness.sent.append)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    wire = PlannerTransport(tmp_path, harness.clock)
    original = wire.request("plan")
    selected = []
    markers = []
    for index, image in enumerate(original.vision_images):
        row = store.add(image_source(f"synthetic-{index}", f"file-{index}"), sender_name="甲")
        assert row
        selected.append(
            SelectedImage(
                image,
                row.id,
                0,
                row.perception,
                row.perception.attachments[0],
                sha256(image.data).hexdigest(),
                "high" if index == 0 else "thumbnail",
                2,
                2,
                index,
            )
        )
        begin = 1 + 5 * index
        markers.append(PromptSlot(begin, begin + 4, (row.id, 0), image.record_id, "image"))
    prompt = PromptRuns("左[图片]中[图片]右", markers)
    request = await bind_vision(replace(original, prompt=prompt), VisionSelection(tuple(selected)))
    key = ConversationKey.from_perception(selected[0].source)
    publish = heart._navigation.dispatch.prepare(request, target_key=key)
    assert publish
    await wire.organ.process(request)
    publish("completed")
    path = "/api/monitor/pseudo-cli"
    fast = path + "?include_memory=false"
    rig = Rig(tmp_path)
    monkeypatch.setattr(rig.heartbeat, "pseudo_cli_snapshot", heart.pseudo_cli_snapshot)
    monkeypatch.setattr(rig.heartbeat, "pseudo_cli_image", heart.pseudo_cli_image)
    try:
        rig.log_in()
        response = rig.client.get(fast)
        snapshot = response.json()
        assert snapshot["request_dispatched"] and snapshot["request_status"] == "completed"
        cards = snapshot["request_images"]
        assert [item["tier"] for item in cards] == ["high", "thumbnail"]
        wire_parts = wire.received[0]["messages"][3]["content"]
        assert [part["type"] for part in wire_parts] == [
            "text",
            "image_url",
            "text",
            "image_url",
            "text",
        ]
        assert [part["text"] for part in wire_parts if part["type"] == "text"] == [
            "左" + cards[0]["label"],
            "中" + cards[1]["label"],
            "右",
        ]
        urls = []
        for index, (card, image) in enumerate(zip(cards, request.vision_images, strict=True), 1):
            assert (card["position"], card["width"], card["height"]) == (index, 2, 2)
            assert (
                card["label"] == image.source_label
                and image.source_label in snapshot["model_context_text"]
            )
            assert b64encode(image.data).decode() not in response.text
            assert "synthetic-" not in response.text and "file-" not in response.text
            urls.append(path + "/images/" + card["image_ref"])
            assert rig.client.get(urls[-1]).content == image.data
        if revocation == "withdraw":
            store.mark_recalled(key, "synthetic-0")
        elif revocation == "grant":
            heart.set_inbox_route_filter(lambda _: False)
        else:
            read = store.get_visible_image

            def edited(*args: object) -> Any:
                source, attachment, note = read(*args)
                return replace(source, content="已改"), attachment, note

            monkeypatch.setattr(store, "get_visible_image", edited)
        assert rig.client.get(urls[-1]).status_code == 404
        heart.set_inbox_route_filter(lambda _: True)
        assert rig.client.get(urls[0]).status_code == 404
        cleared = rig.client.get(fast).json()
        assert not cleared["model_context_text"] and not cleared["request_images"]
        assert not cleared["request_dispatched"] and cleared["request_status"] is None
    finally:
        rig.close()


@pytest.mark.asyncio
async def test_layer_inspection_is_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path)
    env = MemoryEnv(tmp_path)
    heart = env.build(heartbeat=HeartbeatConfig(working_memory_capacity=4, working_memory_retain=2))
    focus = heart._focus_memory
    store = focus.store
    path = "/api/monitor/pseudo-cli"
    source = "/api/timeline?memory_record_id="
    monkeypatch.setattr(
        rig.heartbeat, "pseudo_cli_memory_snapshot", heart.pseudo_cli_memory_snapshot
    )
    monkeypatch.setattr(rig.heartbeat, "selected_timeline_record", heart.selected_timeline_record)

    async def fail_reinforcement(*args: object) -> None:
        raise AssertionError("Inspecting a source must never reinforce it")

    monkeypatch.setattr(env.index, "reinforce_recall", fail_reinforcement)
    try:
        assert rig.client.get(source + "1").status_code == 401
        rig.log_in()
        assert rig.client.get(source + "0").status_code == 422
        assert rig.client.get(source + "2&before_id=1").status_code == 422
        empty = rig.client.get(path).json()["working_memory"]
        assert empty["short_term"]["groups"] == []
        assert empty["short_term"]["next_before"] is None
        assert empty["mid_term"]["state"] == "empty"
        assert empty["index_available"]
        focus.set_nightly_reflection("明天继续")
        entries = [env.timeline.append("message", f"第 {i} 条", ActorType.USER) for i in range(20)]
        long_text = "路" * 48000 + "尽头"
        for i in range(2):
            entries.append(
                env.timeline.append(
                    "qzone_feed_read",
                    long_text if i else "开头",
                    ActorType.USER,
                    metadata={
                        "id": "post",
                        "account_id": "me",
                        "author": f"用户{i}",
                        "author_id": f"user{i}",
                        "observation_batch": "batch",
                        "observation_chunk": 0,
                        "message_id": str(i) if i else "",
                    },
                )
            )
        absent = env.timeline.append("message", "未入选正文", ActorType.USER)
        store.add_items(
            [(entry.id, "直接提及") for entry in entries],
            source="rule",
            scope_label="群聊",
            now=env.clock.now(),
        )
        store.add_activity("navigation", "进入聊天", scope_label="", now=env.clock.now())
        before = store.items()
        response = rig.client.get(path + "?include_memory=true")
        assert response.status_code == 200 and "未入选正文" not in response.text
        memory = response.json()["working_memory"]
        assert memory["summary"] == "【自主反思】\n明天继续"
        assert memory["mid_term"]["reflection_text"] == "明天继续"
        assert memory["mid_term"]["rolling_text"] == "" and memory["mid_term"]["state"] == "pending"
        assert memory["items"][0]["source"] == "rule" and len(memory["items"]) == 22
        short = memory["short_term"]
        assert (short["visible_groups"], short["pending_groups"], short["source_count"]) == (
            4,
            21,
            22,
        )
        assert len(short["groups"]) == 20 and short["has_older"]
        assert short["activities"][0]["summary"] == "进入聊天"
        assert sum(group["protected"] for group in short["groups"]) == 2
        last = short["groups"][-1]["members"]
        assert [item["text"] for item in last] == ["开头", long_text]
        assert last[1]["timeline_id"] == entries[-1].id
        next_page = path + "?memory_before=" + short["next_before"]
        older = rig.client.get(next_page).json()["working_memory"]["short_term"]
        assert older["next_before"] is None and not older["has_older"]
        assert len(older["groups"]) == 1 and older["groups"][0]["members"][0]["text"] == "第 0 条"
        assert rig.client.get(next_page + "&include_memory=false").status_code == 422
        assert rig.client.get(path + "?memory_before=123").status_code == 422
        assert rig.client.get(source + str(entries[0].id)).json()["record"]["content"] == "第 0 条"
        direct = rig.client.get(source + str(entries[-1].id)).json()["record"]
        assert direct["content"] == long_text and direct["metadata"] == {}
        unauthorized = rig.client.get(source + str(absent.id))
        assert unauthorized.status_code == 404 and absent.content not in unauthorized.text
        assert store.items() == before and not env.index.searches
        store.add_items(
            [(absent.id, "新消息")], source="rule", scope_label="群聊", now=env.clock.now()
        )
        assert rig.client.get(next_page).status_code == 409
        with write_transaction(env.database, operation="test.clear") as connection:
            store.clear_active(connection)
        assert rig.client.get(source + str(entries[0].id)).status_code == 404
        assert rig.client.get(path).json()["working_memory"]["short_term"]["groups"] == []
    finally:
        await heart.shut_down()
        for opened in (env.index, env.findings, env.people, env.timeline):
            opened.close()
        rig.close()


@pytest.mark.parametrize(
    "path", ["/api/monitor/pseudo-cli", "/api/monitor/pseudo-cli?include_memory=false"]
)
def test_pseudo_cli_requires_login_and_returns_idle_snapshot(tmp_path: Path, path: str) -> None:
    rig = Rig(tmp_path)
    try:
        assert rig.client.get(path).status_code == 401
        rig.log_in()
        response = rig.client.get(path)
        assert response.status_code == 200
        assert response.json()["mode"] == "idle"
        assert response.json()["layers"] == ["待机"]
        assert "等待新来信" in response.json()["full_screen_text"]
        assert response.json()["model_context_text"] == ""
        assert response.json()["request_status"] is None
        assert response.json()["request_started_at"] is None
        assert response.json()["working_memory"] == rig.heartbeat.pseudo_memory
    finally:
        rig.close()


def test_pseudo_cli_returns_model_screen_and_focus_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path)
    try:
        rig.log_in()
        rig.heartbeat.pseudo_snapshot = PseudoCliSnapshot(
            mode="in_conversation",
            updated_at=datetime(2026, 12, 8, tzinfo=UTC),
            title_bar="【当前界面】测试群",
            body_text="一条消息",
            status_bar="第 1 页",
            tools_by_category={
                "communicate": [{"name": "reply", "description": "回复会话"}],
                "navigation": [{"name": "scroll_page", "description": "翻页"}],
                "memory": [],
                "lobby": [],
            },
            full_screen_text="【当前界面】测试群\n一条消息\n第 1 页",
            active_scope="测试群",
            page_index=0,
            has_older=True,
            has_newer=False,
            pending_newer_count=0,
            model_context_text="完整 Planner 上下文\n状态与视野",
            layers=("大厅", "QQ", "测试群"),
            request=RequestOrigin("earlier", datetime(2026, 12, 7, tzinfo=UTC), "failed", None),
        )
        rig.heartbeat.pseudo_memory = {
            "summary": "记住了约定",
            "items": [
                {
                    "record_id": 17,
                    "source_kind": "inbox",
                    "scope": "测试群",
                    "source": "focus",
                    "why": "約定",
                    "content": "周五见面",
                }
            ],
            "activities": [
                {
                    "timestamp": datetime(2026, 12, 8, tzinfo=UTC).isoformat(),
                    "kind": "navigation",
                    "summary": "进入测试群",
                }
            ],
            "monologues": ["先读最新一页。"],
        }

        response = rig.client.get("/api/monitor/pseudo-cli")

        assert response.status_code == 200
        payload = response.json()
        assert payload["full_screen_text"] == rig.heartbeat.pseudo_snapshot.full_screen_text
        assert payload["model_context_text"] == rig.heartbeat.pseudo_snapshot.model_context_text
        assert payload["layers"] == ["大厅", "QQ", "测试群"]
        assert payload["request_source"] == "earlier"
        assert payload["request_started_at"].startswith("2026-12-07")
        assert payload["updated_at"].startswith("2026-12-08")
        assert payload["request_status"] == "failed"
        assert payload["tools_by_category"]["窗口与翻页"] == [
            {"name": "scroll_page", "brief": "翻页"}
        ]
        assert payload["working_memory"]["items"][0]["source_kind"] == "inbox"
        assert payload["working_memory"]["items"][0]["content"] == "周五见面"
        assert payload["working_memory"]["monologues"] == ["先读最新一页。"]

        async def fail_live_read() -> dict[str, object]:
            raise AssertionError("The monitor must not rebuild live working memory.")

        monkeypatch.setattr(rig.heartbeat, "pseudo_cli_memory_snapshot", fail_live_read)
        fast = rig.client.get("/api/monitor/pseudo-cli?include_memory=false")
        assert fast.status_code == 200
        assert fast.json() == {
            **payload,
            "working_memory": {"summary": "", "items": [], "activities": [], "monologues": []},
        }
    finally:
        rig.close()
