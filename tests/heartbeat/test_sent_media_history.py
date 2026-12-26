"""D520 synthetic QQ receipts across two runtime restarts."""

import asyncio
import json
from base64 import b64decode
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageSequence

from aureus.attention.focus_memory import FocusContext
from aureus.common import ManualClock
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.focus_media import focus_witnesses
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore, SentMedia
from aureus.heartbeat.media_context import MediaContext, media_witnesses, render_media
from aureus.heartbeat.navigation_context import lobby_context
from aureus.heartbeat.perception import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.planner_focus import fragment_focus
from aureus.heartbeat.platform_history import HistoryBoundary, HistoryQuery
from aureus.memory import EmojiStore, EmojiTags
from aureus.organs import KeyResolver, LLMOrgan, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from tests.channels import test_qq_behavior_replay as scenarios
from tests.channels.test_native_chat_actions import (
    KEY,
    SENDER,
    ActionPeer,
    native_step,
    png,
    settle,
    until,
)
from tests.channels.test_qq_behavior_replay import START, Replay, open_replay
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.channels.test_sticker_play_replay import ask
from tests.organs.test_llm_adapter import (
    FakeCompletion,
    fixed_counter,
    make_config,
    make_response,
    make_tool_fragment,
)
from tests.prompt_assertions import dialogue_text, selected_memory

STICKER_SCENE = "红球从左边滚到右边"
PICTURE_SCENE = "第二张是一片蓝色"
TAGS = EmojiTags(emotion=("欢快",), content=("红球",))
SENT = "-6001"


def _moving_ball() -> bytes:
    frames = []
    for left in (2, 15, 28):
        frame = Image.new("RGB", (44, 16), "white")
        ImageDraw.Draw(frame).ellipse((left, 2, left + 11, 13), fill="red")
        frames.append(frame)
    with BytesIO() as output:
        frames[0].save(
            output, format="GIF", append_images=frames[1:], save_all=True, duration=100, loop=0
        )
        return output.getvalue()


async def _send_sticker(replay: Replay, peer: ActionPeer, patch: pytest.MonkeyPatch) -> None:
    store = replay.core.emoji_store
    assert store is not None
    entry = store.collect(_moving_ball())
    assert entry.digest
    assert store.register_recognition(entry.digest, TAGS, description=STICKER_SCENE)
    assert store.update_catalog(entry.digest, is_registered=True)
    replay.planner.plan = {"reply": True, "intent": "用一张图回应", "reply_mode": "sticker"}

    async def select(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "emoji"
        return OrganResponse(request.organ_id, '{"selected":1}')

    with patch.context() as selection:
        selection.setattr(replay.replyer, "process", select)
        await ask(replay, 6200)
        await replay.step()
        await settle(replay)
    [(method, params)] = peer.writes
    [segment] = params["message"]
    assert (method, segment["type"], segment["data"]["sub_type"]) == ("send_msg", "image", 1)
    wire = b64decode(segment["data"]["file"].removeprefix("base64://"), validate=True)
    with Image.open(BytesIO(wire)) as image:
        assert len({f.convert("RGB").tobytes() for f in ImageSequence.Iterator(image)}) == 3
    [asset] = store.browse("", 0, 10)
    assert asset.grouped_tags == TAGS and asset.use_count == 1
    [receipt] = replay.records("reply_delivered")
    assert receipt.actor_type == ActorType.ME
    assert receipt.metadata["message_id"] == SENT
    assert receipt.metadata["recipient_id"] == str(GROUP)
    assert receipt.content == "发送了表情。"


async def _resend_picture(replay: Replay, peer: ActionPeer) -> None:
    store = replay.core.inbox_store
    assert store is not None
    peer.media.update(first=png("red"), second=png("blue"))
    await replay.receive(
        event(
            7401,
            SENDER,
            [
                {"type": "text", "data": {"text": "这两张风景"}},
                {"type": "image", "data": {"file": "first"}},
                {"type": "image", "data": {"file": "second"}},
            ],
            group=GROUP,
        )
    )
    await replay.step()
    original = store.find_platform_message(KEY, "7401")
    assert original is not None
    assert replay.core.qq is not None
    archive = replay.core.qq.attachments.archive
    assert archive is not None
    selected = original.perception.attachments[1]
    archive.save(original, selected, peer.media["second"], "image/png")
    assert archive.read(original, selected) == (peer.media["second"], "image/png")
    assert store.save_image_note(
        original.id, original.perception, 1, InboxImageNote("vlm", PICTURE_SCENE)
    )
    await replay.receive(event(7402, SENDER, "请发回指定图", group=GROUP))
    await native_step(
        replay,
        "qq_resend_image",
        "completed",
        history_query=ToolCall("read_platform_history", "images", {"keyword": "风景"}),
        image_number=2,
    )
    [(method, params)] = peer.writes
    [segment] = params["message"]
    assert (method, segment["type"]) == ("send_msg", "image")
    wire = b64decode(segment["data"]["file"].removeprefix("base64://"), validate=True)
    assert wire == peer.media["second"]


async def _ask_about_sent(
    replay: Replay, patch: pytest.MonkeyPatch, home: Path, scene: str, *, quote: bool
) -> dict[str, int]:
    planner = make_response(None)
    planner.choices[0].message.tool_calls = [
        make_tool_fragment('{"monologue":"我来回想一下"}', name="reply", call_id="reply")
    ]
    calls: dict[str, FakeCompletion] = {}
    with patch.context() as adapters:
        for role, response in (
            (replay.planner, planner),
            (replay.replyer, make_response("收到。")),
        ):
            capture = FakeCompletion(response)
            adapter = LLMOrgan(
                role.organ_id,
                make_config(organ_models=("small",)).routes_for("replyer"),
                KeyResolver(home / "unused", {}),
                capture,
                fixed_counter,
            )
            adapters.setattr(role, "process", adapter.process)
            calls[role.organ_id] = capture
        segments = [{"type": "text", "data": {"text": "你刚发的是什么？"}}]
        if quote:
            segments.insert(0, {"type": "reply", "data": {"id": SENT}})
        await replay.receive(event(7701 if quote else 7501, SENDER, segments, group=GROUP))
        await replay.step()
        await settle(replay)
    results = {}
    for role, provider in calls.items():
        [call] = provider.calls
        text = "\n".join(item["content"] or "" for item in call["messages"])
        results[f"{role}_question"] = int("你刚发的是什么" in text)
        results[f"{role}_text_only"] = int("base64" not in text)
        # The sender's original can contain the same caption. Check the actual speaker.
        own = [
            line
            for line in text.splitlines()
            if (line.startswith("引用原件") and '"作者":"你"' in line.replace(" ", ""))
            or f"消息 {SENT}] 你：" in line
        ]
        results[f"{role}_author"] = int(bool(own))
        if quote:
            results[f"{role}_off_page"] = int(not any(f"消息 {SENT}] 你：" in line for line in own))
        results[f"{role}_scene"] = sum(line.count(scene) for line in own)
    return results


@pytest.mark.qq_integration
@pytest.mark.asyncio
@pytest.mark.parametrize("sticker", [True, False], ids=["sticker", "resend"])
async def test_projection_after_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sticker: bool
) -> None:
    clock = ManualClock(START)
    peer = ActionPeer()
    monkeypatch.setattr(scenarios, "FakeOneBot", lambda: peer)
    scene = STICKER_SCENE if sticker else PICTURE_SCENE
    results = {}
    vision = scenarios.ReplayOrgan("vlm", clock)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        if sticker:
            await _send_sticker(replay, peer, monkeypatch)
        else:
            await _resend_picture(replay, peer)
        store = replay.core.inbox_store
        assert store is not None
        sent = store.find_platform_message(KEY, SENT)
        assert sent is not None and sent.direction == "outgoing"
        assert sent.perception.sender_id == str(ACCOUNT)
        assert not sent.perception.attachments
        history = replay.core.heartbeat._conversation.chat_history
        rows, _ = await asyncio.to_thread(history.inbox_page, KEY, None, 20)
        [message] = [row for row in rows if row.id == sent.id]
        assert message.actor_type == ActorType.ME
        results["history"] = message.content.count(scene)
        if sticker:
            [receipt] = replay.records("reply_delivered")
            projected = await history.project(receipt)
            assert projected is not None
            results["timeline"] = projected.content.count(scene)
            [focused] = await history.project_focus([receipt], public=False)
            assert focused.metadata["verified_inbox_id"] == sent.id
            assert focused.actor_type == ActorType.ME
            assert focused.content.count(scene) == 1 and receipt.content == "发送了表情。"
            copy = focused.model_copy()
            witnesses = media_witnesses(copy)
            assert witnesses and witnesses == media_witnesses(focused)
            [witness] = witnesses
            assert isinstance(witness.selection, SentMedia)
            assert witness.selection.digest not in copy.model_dump_json()
            assert "_witnesses" not in copy.model_dump() and "_source" not in copy.model_dump()
            assert not vision.calls
        followup = await _ask_about_sent(replay, monkeypatch, tmp_path, scene, quote=False)
        results.update({f"followup_{key}": value for key, value in followup.items()})
        # The active viewport has its own bound, independent of recent_message_limit.
        replay.planner.plan = {"reply": False, "reason": "群友交谈"}
        page_size = replay.core.settings.runtime.heartbeat.viewport_page_size
        await replay.receive(
            *(event(7600 + i, SENDER, f"换个话题 {i}", group=GROUP) for i in range(page_size))
        )
        await replay.step()
    clock.advance(timedelta(seconds=15))
    async with open_replay(
        tmp_path, monkeypatch, clock, history_limit=1, emoji_vlm=vision if sticker else None
    ) as replay:
        history = replay.core.heartbeat._conversation.chat_history
        recent, older = await asyncio.to_thread(history.inbox_page, KEY, None, page_size)
        assert older and all(row.id != sent.id for row in recent)
        platform = replay.core.heartbeat._conversation.platform_history
        assert platform and platform.permits(KEY)
        page = json.loads(
            await asyncio.to_thread(
                platform.read,
                KEY,
                sent.perception.visibility,
                HistoryQuery(1, None, HistoryBoundary("inbox", sent.id + 1)),
            )
        )
        [original] = page["messages"]
        assert original["id"] == sent.id and original["direction"] == "outgoing"
        assert original["content"].count(scene) == 1
        quoted = await _ask_about_sent(replay, monkeypatch, tmp_path, scene, quote=True)
        results.update({f"quoted_{key}": value for key, value in quoted.items()})
    clock.advance(timedelta(seconds=15))
    async with open_replay(
        tmp_path, monkeypatch, clock, history_limit=1, emoji_vlm=vision if sticker else None
    ) as replay:
        history = replay.core.heartbeat._conversation.chat_history
        incoming = replay.incoming("7701")
        assert incoming.metadata["quoted_message_id"] == SENT
        repeated = await asyncio.to_thread(history.references, incoming, set())
        assert repeated.metadata["chat_reference_ids"][0] == sent.id
        [reference, *_] = repeated.metadata["chat_references"]
        results["quote"] = reference.count(scene)
        if sticker:
            assert not vision.calls
            await _reaction(replay, peer)
    assert results == dict.fromkeys(results, 1)


async def _reaction(replay: Replay, peer: ActionPeer) -> None:
    qq = replay.core.qq
    assert qq
    actor = SENDER + 1
    replay.planner.plan = {"reply": False, "reason": "已记录这次回应"}
    await peer.send(
        replay.remote,
        post_type="notice",
        notice_type="group_msg_emoji_like",
        self_id=ACCOUNT,
        group_id=GROUP,
        user_id=actor,
        operator_id=actor,
        message_id=int(SENT),
        message_seq=773,
        time=1795360000,
        sub_type="add",
        likes=[{"emoji_id": "264", "count": 1}],
    )
    await until(lambda: bool(qq._recent_notices))
    await replay.step()
    [response] = [
        line
        for line in dialogue_text(replay.planner.calls[-1][1]).splitlines()
        if "表情回应的原件" in line
    ]
    assert '"作者":"你"' in response.replace(" ", "")
    assert response.count(STICKER_SCENE) == 1


@pytest.mark.qq_integration
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changed", "focus_only"),
    [(True, False), (False, False), (True, True)],
    ids=["changed", "same", "changed-after-focus"],
)
async def test_media_rechecked_before_adoption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: bool, focus_only: bool
) -> None:
    peer = ActionPeer()
    monkeypatch.setattr(scenarios, "FakeOneBot", lambda: peer)
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        await _send_sticker(replay, peer, monkeypatch)
        heartbeat = replay.core.heartbeat
        heartbeat._conversation.inbox_media.image_match_enabled = False
        if focus_only:
            [receipt] = replay.records("reply_delivered")
            await heartbeat._focus_memory.record_rule_items(
                [receipt], reason="确认发送", scope_label="群聊", now=START
            )
            replay.planner.plan = {"reply": False, "reason": "群友交谈"}
            page_size = replay.core.settings.runtime.heartbeat.viewport_page_size
            await replay.receive(
                *(event(7600 + i, SENDER, f"换个话题 {i}", group=GROUP) for i in range(page_size))
            )
            await replay.step()
        replay.planner.plan = {"reply": True, "intent": "回答刚才图片的问题"}
        await replay.receive(event(7779, SENDER, "刚才的图片是什么？", group=GROUP))
        await heartbeat.beat()
        await heartbeat.wait_for_thought()
        assert len(peer.writes) == 1
        assert replay.replyer.calls and STICKER_SCENE in dialogue_text(replay.replyer.calls[-1][1])
        if focus_only:
            for role in (replay.planner, replay.replyer):
                request = role.calls[-1][1]
                memory = selected_memory(request)
                assert (
                    dialogue_text(request).count(STICKER_SCENE) == memory.count(STICKER_SCENE) == 1
                )
                assert f"消息 {SENT}]" not in dialogue_text(request)
                assert focus_witnesses((memory,))
        catalog = replay.core.emoji_store
        assert catalog is not None
        [entry] = catalog.browse("", 0, 10)
        assert entry.digest
        if changed:
            assert catalog.update_catalog(entry.digest, description="蓝球跳到左侧")
        await heartbeat.beat()
        await settle(replay)
        assert len(peer.writes) == (1 if changed else 2)
        if changed:
            [interruption] = replay.records(EVENT_PLANNING_INTERRUPTED)
            assert "已读媒体说明或来源已变化" in interruption.content


@pytest.mark.qq_integration
@pytest.mark.asyncio
async def test_focus_resolves_only_selected_sources_for_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = ManualClock(START)
    peer = ActionPeer()
    monkeypatch.setattr(scenarios, "FakeOneBot", lambda: peer)
    async with open_replay(tmp_path, monkeypatch, clock) as replay:
        await _send_sticker(replay, peer, monkeypatch)
        store = replay.core.inbox_store
        assert store is not None
        sent = store.find_platform_message(KEY, SENT)
        assert sent is not None
        heart = replay.core.heartbeat
        focus = heart._focus_memory
        media = heart._conversation.chat_history.media
        assert media is not None
        [receipt] = replay.records("reply_delivered")
        await focus.record_rule_items(
            [inbox_message_to_record(sent), receipt],
            reason="确认发送",
            scope_label="群聊",
            now=clock.now(),
        )
        _, raw = await focus.context()
        assert STICKER_SCENE not in raw and "发送了表情。" in raw
        assert STICKER_SCENE not in (await lobby_context(heart, clock.now()))[1]
        _, page, _ = await lobby_context(heart, clock.now(), media=media)
        assert page.count(STICKER_SCENE) == 2
        [witness] = focus_witnesses((page,))
        assert witness.row_id == sent.id
        replay.planner.plan = {"reply": True, "intent": "回答刚才图片的问题"}
        await replay.receive(event(7799, SENDER, "刚才那张是什么？", group=GROUP))
        await replay.step()
        await settle(replay)
        for role in (replay.planner, replay.replyer):
            request = role.calls[-1][1]
            memory = selected_memory(request)
            assert STICKER_SCENE not in memory
            text = dialogue_text(request)
            count = text.count(STICKER_SCENE)
            assert count == 1
            if role == replay.planner:
                assert f"{sent.id}　我：见当前对话" in text
                assert "刚才那张是什么？" in text.split("【QQ 动作可选消息记录编号】")[1]
            own = [
                line for line in dialogue_text(request).splitlines() if f"消息 {SENT}] 你：" in line
            ]
            assert len(own) == 1 and own[0].count(STICKER_SCENE) == 1
            assert "见当前对话" in memory and f"见来信 m{sent.id}" in memory
            assert not focus_witnesses((memory,))
        catalog = replay.core.emoji_store
        assert catalog is not None and isinstance(witness.selection, SentMedia)
        long_scene = STICKER_SCENE * 10
        assert catalog.update_catalog(witness.selection.digest, description=long_scene)
        _, verbose, _ = await lobby_context(heart, clock.now(), media=media)
        assert isinstance(verbose, FocusContext) and long_scene in verbose
        paged: list[str] = []

        def retain(_key: object, content: str) -> str:
            paged.append(content)
            return "result"

        fragment = fragment_focus(verbose, 1, retain)
        assert "发送了表情。" in fragment and STICKER_SCENE not in fragment
        assert not focus_witnesses((fragment,)) and not any(STICKER_SCENE in text for text in paged)
        store.mark_recalled(KEY, SENT)
        _, after, _ = await lobby_context(heart, clock.now(), media=media)
        assert STICKER_SCENE not in after and "发送了表情。" in after
        assert not focus_witnesses((after,))
        assert media.invalid({witness})


def _receipt() -> Perception:
    return Perception(
        "qq",
        str(ACCOUNT),
        "左边[表情]右边",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute(str(ACCOUNT), "group", str(GROUP), SENT),
        components=(
            MessageComponent("text", 0, text="左边[表情]"),
            MessageComponent("image", 1),
            MessageComponent("text", 2, text="右边"),
        ),
    )


@pytest.mark.parametrize("change", ["ban", "reject", "remove", "recall", "cleanup", "permission"])
def test_current_catalog_replaces_only_the_confirmed_slot(tmp_path: Path, change: str) -> None:
    clock = ManualClock(START)
    db = tmp_path / "app.db"
    store = InboxStore(db, clock)
    catalog = EmojiStore(db, tmp_path / "emoji", clock)
    catalog.open()
    entry = catalog.collect(_moving_ball())
    digest = entry.digest
    assert digest and catalog.register_recognition(digest, TAGS)
    assert catalog.update_catalog(digest, is_registered=True)
    sent = store.add_delivered(
        _receipt(), sender_name="合成助手", sent_media=(SentMedia(1, "sticker", digest),)
    )
    assert sent is not None
    other = store.add_delivered(
        replace(_receipt(), route=MessageRoute(str(ACCOUNT), "group", str(GROUP + 1), SENT)),
        sender_name="同名助手",
        sent_media=(SentMedia(1, "sticker", digest),),
    )
    assert other is not None
    allows = True
    context = MediaContext(store, catalog, lambda key: allows and key == KEY)
    assert context.resolve([other], purpose="live") == {}
    assert context.resolve([replace(sent, conversation=other.conversation)], purpose="live") == {}

    def visible() -> str:
        page = context.resolve([sent], purpose="live")
        result = render_media(sent, page.get(sent.id, ()), purpose="live")
        assert not result.rendered_attachments
        assert digest not in result.text
        return result.text

    [labels] = context.resolve([sent], purpose="console")[sent.id]
    assert labels.sent and labels.position == 1 and labels.origin == "labels"
    assert "欢快" in visible() and "红球" in visible()
    assert catalog.fill_missing_scene(digest, STICKER_SCENE)
    assert visible() == f"左边[表情]【表情包】{STICKER_SCENE}右边"
    assert catalog.update_catalog(digest, description="球动了")
    assert visible() == "左边[表情]【表情包】球动了右边"
    assert catalog.update_catalog(digest, description="改成红色小球")
    assert visible() == "左边[表情]【表情包】改成红色小球右边"
    assert store.find_platform_message(KEY, SENT) == sent
    if change == "ban":
        assert catalog.update_catalog(digest, is_banned=True)
    elif change == "reject":
        assert catalog.review_catalog(digest, "rejected")
    elif change == "remove":
        assert catalog.set_removed([entry.entry_key], True)
    elif change == "recall":
        store.mark_recalled(KEY, SENT)
    elif change == "cleanup":
        with write_transaction(db, operation="test.cleanup") as connection:
            connection.execute("DELETE FROM inbox_messages WHERE id = ?", (sent.id,))
    else:
        allows = False
    assert "改成红色小球" not in visible()
    assert STICKER_SCENE not in visible()


@pytest.mark.parametrize("change", ["corrupt", "evict", "recalled"])
def test_resend_requires_the_verified_original(tmp_path: Path, change: str) -> None:
    clock = ManualClock(START)
    db = tmp_path / "app.db"
    store = InboxStore(db, clock)
    files = InboxMediaFiles(tmp_path / "media", 4096)
    archive = InboxMediaArchive(
        db, files.directory, clock, max_bytes=files.max_bytes, total_bytes=8192, retention_days=30
    )
    data = png("blue")
    item = MediaReference("image", "original")
    source = store.add(
        replace(
            _receipt(),
            sender_id=str(SENDER),
            content="[图片]",
            route=MessageRoute(str(ACCOUNT), "group", str(GROUP), "501"),
            attachments=(item,),
            components=(MessageComponent("image", 0, attachment_index=0),),
        )
    )
    assert source is not None
    archive.save(source, item, data, "image/png")
    digest = sha256(data).hexdigest()
    link = SentMedia(1, "resend", digest, source.id, item.file_id, 0)
    sent = store.add_delivered(
        _receipt(), sender_name="合成助手", sent_media=(link,), media_source=source
    )
    assert sent is not None
    context = MediaContext(store, None, lambda key: key == KEY, files=files)
    [initial] = context.resolve([sent], purpose="live")[sent.id]
    assert initial.availability == "pending"
    assert store.save_image_note(
        source.id, source.perception, 0, InboxImageNote("vlm", PICTURE_SCENE)
    )
    [ready] = context.resolve([sent], purpose="live")[sent.id]
    assert ready.origin == "legacy" and ready.text == PICTURE_SCENE
    if change == "corrupt":
        files.path(digest).write_bytes(bytes(len(data)))
    elif change == "evict":
        files.path(digest).unlink()
    else:
        store.mark_recalled(KEY, "501")
    parts = context.resolve([sent], purpose="live").get(sent.id, ())
    assert not any(part.text for part in parts)
    assert store.find_platform_message(KEY, SENT) == sent


def test_replacing_an_approved_asset_invalidates_its_identity(tmp_path: Path) -> None:
    clock = ManualClock(START)
    path = tmp_path / "app.db"
    store = InboxStore(path, clock)
    assets = ApprovedAssets(tmp_path / "assets")
    image = assets.root / KEY.account_id / KEY.kind / KEY.recipient_id / "example.png"
    image.parent.mkdir(parents=True)
    original = png("green")
    image.write_bytes(original)
    link = SentMedia(1, "asset", sha256(original).hexdigest(), asset_name=image.name)
    sent = store.add_delivered(_receipt(), sender_name="合成助手", sent_media=(link,))
    assert sent is not None
    context = MediaContext(store, None, lambda key: key == KEY, assets=assets)
    [before] = context.resolve([sent], purpose="console")[sent.id]
    assert before.text is None and before.availability == "pending"
    other = replace(KEY, recipient_id="another-room")
    item = MediaReference("image", "source")
    source = store.add(
        replace(
            _receipt(),
            sender_id=str(SENDER),
            content="[图片]",
            route=MessageRoute(str(ACCOUNT), "group", other.recipient_id, "501"),
            attachments=(item,),
            components=(MessageComponent("image", 0, attachment_index=0),),
        )
    )
    assert source and source.conversation == other
    files = InboxMediaFiles(tmp_path / "media", 4096)
    archive = InboxMediaArchive(
        path, files.directory, clock, max_bytes=files.max_bytes, total_bytes=8192, retention_days=30
    )
    archive.save(source, item, original, "image/png")

    async def no_inference(request: OrganRequest) -> OrganResponse:
        pytest.fail(request.organ_id)

    context.caption_index = InboxImageIndex(
        path, no_inference, lambda: True, clock=clock, files=files, allows=lambda _: True
    )
    legacy = InboxImageNote("vlm", "旧图注")
    assert store.save_image_note(source.id, source.perception, 0, legacy)
    context.allows = lambda _: True
    [missing] = context.resolve([sent], purpose="live")[sent.id]
    assert missing.text is None
    assert store.save_image_note(
        source.id,
        source.perception,
        0,
        InboxImageNote("vlm_direct", "绿色方块"),
        expected_note=legacy,
    )
    [exact] = context.resolve([sent], purpose="live")[sent.id]
    assert exact.text == "绿色方块" and exact.origin == "exact"
    assert not context.invalid([exact.witness])
    context.allows = lambda key: key == KEY
    assert context.invalid([exact.witness]) == {exact.witness}
    [denied] = context.resolve([sent], purpose="console")[sent.id]
    assert denied.text is None
    context.allows = lambda _: True
    image.write_bytes(png("red"))
    assert context.invalid([exact.witness]) == {exact.witness}
    [after] = context.resolve([sent], purpose="console")[sent.id]
    assert after.text is None and after.availability == "unavailable"
