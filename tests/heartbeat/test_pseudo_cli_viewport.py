"""3.208 伪 CLI 页面内容、位置与快照投影。"""

from collections.abc import MutableSequence, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

import aureus.heartbeat.conversation_delivery as delivery_module
from aureus.common import HeartbeatConfig
from aureus.heartbeat.conversation import _RoundRecall
from aureus.heartbeat.conversation_context import ConversationRoundMaterial
from aureus.heartbeat.conversation_round import RoundViewport, _Heard
from aureus.heartbeat.inbox_media import DeferredImage, StickerReads
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.pseudo_cli import (
    PseudoCliSnapshot,
    ViewportPage,
    render_conversation_cli,
    render_lobby_cli,
    sync_viewport_page,
)
from aureus.organs import ModelPreference, OrganResponse
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig


async def _empty_agenda() -> str:
    return ""


def test_conversation_snapshot_is_complete_screen_for_observer_and_planner() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    message = TimelineRecord(
        id=42,
        timestamp=now,
        actor_type=ActorType.PERSON,
        actor_id="person-7",
        event_type="message",
        content="记得这个约定",
        visibility=VisibilityScope.GROUP,
    )
    tools = {"navigation": [{"name": "scroll_page", "description": "翻页"}]}
    snapshot = render_conversation_cli(
        "群聊：测试群",
        ViewportPage("测试群", 1, 3, True, True, 2, "已翻到更早一页", (message,)),
        tools,
        now,
        timezone=UTC,
    )

    assert snapshot.full_screen_text.startswith(snapshot.title_bar)
    assert snapshot.full_screen_text == "\n".join(
        (
            snapshot.title_bar,
            snapshot.body_text,
            snapshot.status_bar,
            "[窗口与翻页]\nscroll_page — 翻页",
        )
    )
    assert "42" in snapshot.body_text and "person-7" in snapshot.body_text
    assert "12-08 00:00" in snapshot.body_text
    assert "[来信编号 m42]" in snapshot.body_text and "记得这个约定" in snapshot.body_text
    assert "2 条新消息" in snapshot.status_bar
    assert snapshot.page_index == 1 and snapshot.has_older and snapshot.has_newer


def test_lobby_snapshot_renders_existing_tool_categories() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    snapshot = render_lobby_cli(
        "聊天软件大厅",
        "web [local] 用户 (local) 未读 1",
        {"lobby": [{"name": "start_exploration", "description": "探索"}]},
        now,
    )

    assert snapshot.mode == "lobby"
    assert "start_exploration — 探索" in snapshot.full_screen_text
    assert snapshot.full_screen_text == "\n".join(
        (
            snapshot.title_bar,
            snapshot.body_text,
            "[大厅行动]",
            "start_exploration — 探索",
        )
    )


@pytest.mark.asyncio
async def test_external_name_stays_in_one_location_layer(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None)
    navigation = rig.heartbeat._navigation
    target = Perception(
        "qq",
        "speaker",
        "你好",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "123", "message"),
    )
    entry = PlatformConversationEntry(ConversationKey.from_perception(target), "甲\\乙\r\n丙")
    navigation.current = entry
    try:
        title = await navigation.title(target)
        assert title.startswith(
            r"【当前界面】大厅\QQ\群聊「甲＼乙 丙」(123) ｜ 其他会话未读：共 0 条"
        )
        assert navigation.current is entry and entry.display_name == "甲\\乙\r\n丙"
    finally:
        await rig.heartbeat.shut_down()
        rig.timeline.close()
        rig.ledger.close()


def test_sync_viewport_page_replaces_only_real_records_and_preserves_page() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    original = TimelineRecord(
        id=42,
        timestamp=now,
        actor_type=ActorType.PERSON,
        actor_id="person-7",
        event_type="message",
        content="[图片]",
        visibility=VisibilityScope.GROUP,
    )
    enriched = original.model_copy(update={"content": "图片内容描述"})
    virtual = original.model_copy(update={"id": -1, "content": "虚拟内容"})
    page = ViewportPage("scope", 2, 4, True, True, 3, "翻页", (original,))

    updated = sync_viewport_page(page, (virtual, enriched))

    assert updated is not page
    assert updated.messages == (enriched,)
    assert updated.page_index == page.page_index
    assert updated.pending_newer_count == page.pending_newer_count


@pytest.mark.asyncio
async def test_viewport_syncs_enriched_media_and_references(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(
        [],
        tmp_path,
        None,
        organs=ScriptedOrgans(None),
        config=HeartbeatConfig(viewport_page_size=10),
    )
    host = rig.heartbeat
    host.attach_channel("qq", rig.sent.append)
    route = MessageRoute("bot", "private", "friend", "image-1")
    record = TimelineRecord(
        id=45,
        timestamp=host._clock.now(),
        actor_type=ActorType.PERSON,
        actor_id="friend",
        event_type="message",
        content="[图片]",
        visibility=VisibilityScope.PRIVATE,
        metadata={
            "channel": "qq",
            "account_id": "bot",
            "message_type": "private",
            "recipient_id": "friend",
            "inbox_message_id": 77,
            "sender_name": "青木",
            "sender_group_card": "私聊伪名片",
        },
    )
    page = ViewportPage("friend", 0, 1, False, False, 0, None, (record,))
    snapshot = render_conversation_cli(
        "QQ 私聊：friend", page, {}, host._clock.now(), timezone=host._timezone
    )
    changed: list[str] = []
    host._pseudo_cli_snapshot = snapshot

    def render(updated: ViewportPage, title: str, tools) -> PseudoCliSnapshot:
        result = render_conversation_cli(
            title, updated, {}, host._clock.now(), timezone=host._timezone
        )
        host.set_pseudo_cli_snapshot(result)
        changed.append(updated.messages[0].content)
        return result

    source = Perception(
        "qq",
        "friend",
        "看图",
        VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_CONTACT,
        route=route,
        attachments=(MediaReference("image", "synthetic.png"),),
    )

    job = await host._conversation._conversation_job(
        Perception(
            "qq",
            "friend",
            "看图",
            VisibilityScope.PRIVATE,
            TrustLevel.VERIFIED_CONTACT,
            route=route,
        ),
        (record,),
        None,
        viewer_is_user=False,
        material=ConversationRoundMaterial(
            strategy=host._current_strategy(),
            identity=host._identity,
            body=host._body,
            reading=host._reading,
            downtime=None,
            identity_layers=(),
            live_identity_changes=[],
            interests=host._interests,
            findings=host._findings,
            affinity_for_context=lambda _person_id: "",
            read_mood=None,
            agenda_for_context=lambda _person_id: _empty_agenda(),
        ),
    )
    job = replace(
        job,
        viewport_page=page,
        viewport=RoundViewport(snapshot, page),
        viewport_render=render,
        navigation_title="QQ 私聊：friend",
        media_sources=(source,),
    )
    enriched = record.model_copy(update={"content": "[图片] 一只猫"})

    async def enrich(
        messages: Sequence[TimelineRecord],
        sources: Sequence[Perception],
        preference: ModelPreference,
        *,
        deferred: MutableSequence[DeferredImage] | None = None,
        sticker_reads: StickerReads | None = None,
    ) -> Sequence[TimelineRecord]:
        return [enriched]

    host._conversation.inbox_media.enrich = enrich
    flow = host._conversation
    try:
        await flow._generate_reply(job, None)
        assert changed and set(changed) == {"[图片] 一只猫"}
        current = host.pseudo_cli_snapshot()
        assert current is not None
        assert "一只猫" in current.body_text
        assert any("[图片] 一只猫" in request.prompt for request in rig.organs.requests)
        selected = replace(job, target_candidates=(_Heard(source, record, False),))
        captured: dict[str, object] = {}
        original_build = delivery_module.build_reply_request

        def capture(organ, history, messages, *args, **kwargs):
            captured["history"] = history
            captured["messages"] = messages
            return original_build(organ, history, messages, *args, **kwargs)

        monkeypatch.setattr(delivery_module, "build_reply_request", capture)

        async def call_reply(request):
            return OrganResponse("replyer", "好的。")

        flow.delivery._call = call_reply
        await flow.delivery._reply(
            selected,
            Plan(True, "回复这条", None, "目标锁定", target_record_id=record.id),
            _RoundRecall(),
            None,
        )
        assert captured["history"] == ()
        messages = captured["messages"]
        assert isinstance(messages, str)
        assert "[本轮锁定回复的目标消息]" in messages
        assert "- 青木（账号 friend）：" in messages
        assert "私聊伪名片" not in messages
        assert "[图片] 一只猫" in messages
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()


def test_pseudo_cli_layers_for_lobby_platform_and_conversation() -> None:
    now = datetime(2026, 12, 8, tzinfo=UTC)
    lobby = render_lobby_cli("【当前界面】大厅", "大厅正文", {}, now)
    assert lobby.layers == ("大厅",)

    qq_lobby = render_lobby_cli("【当前界面】qq 收件箱", "会话列表", {}, now, platform="qq")
    assert qq_lobby.layers == ("大厅", "QQ")

    convo = render_conversation_cli(
        "群聊：测试群",
        ViewportPage("测试群", 0, 1, False, False, 0, None, ()),
        {},
        now,
        platform="qq",
        timezone=UTC,
    )
    assert convo.layers == ("大厅", "QQ", "测试群")
