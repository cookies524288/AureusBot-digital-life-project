"""D401 uses saved picture descriptions once and keeps them out of human evidence."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from aureus.common import HeartbeatConfig
from aureus.heartbeat.chat_history import ChatHistory
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.memory_consolidation import summary_material
from aureus.heartbeat.perception import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.planning import Plan
from aureus.memory import parse_delta
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_memory_summary import _PREFERENCE, Rig, _answer, _proposal
from tests.heartbeat.test_memory_summary import rig as rig
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.memory.summary_inputs import summary_inputs
from tests.prompt_assertions import dialogue_text

_CAPTION = "雨天拍摄的海棠小镇"
_MEDIA = (
    MediaReference("image", "emoji", is_emoji=True),
    MediaReference("image", "ordinary"),
    MediaReference("image", "other", forward_sender="转发作者"),
    MediaReference("record", "audio"),
    MediaReference("video", "video"),
    MediaReference("file", "report"),
    MediaReference("file", "photo"),
    MediaReference("image", "catalog", is_emoji=True),
)
_NOTES = (
    InboxImageNote("vlm", "合成表情"),
    InboxImageNote("vlm", _CAPTION),
    InboxImageNote("vlm", _CAPTION),
    InboxImageNote("voice", "语音内容"),
    InboxImageNote("video", "视频说明"),
    InboxImageNote("document", "文件摘录"),
    InboxImageNote("vlm", "文件图注"),
    InboxImageNote("emoji_catalog", "hidden-label"),
)


def _save(inbox: InboxStore, identifier: str, content: str) -> InboxMessage:
    perception = Perception(
        "qq",
        "200",
        content,
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("100", "group", "300", identifier),
        attachments=_MEDIA,
        mentioned=True,
    )
    row = inbox.add(perception, sender_name="阿青")
    assert row is not None
    for position, note in enumerate(_NOTES):
        assert inbox.save_image_note(row.id, perception, position, note)
    return row


@pytest.mark.asyncio
@pytest.mark.parametrize("page", ["visible", "scrolled", "truncated"])
async def test_each_saved_picture_description_appears_once_per_prompt(
    env: MemoryEnv, page: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox = InboxStore(env.database, env.clock)
    env.organs.keywords = None
    loop = env.build(heartbeat=HeartbeatConfig(message_debounce_mode="off"), inbox_store=inbox)
    loop.attach_channel("qq", env.sent.append)
    loop.set_inbox_route_filter(lambda key: key.recipient_id == "300")
    old = _save(inbox, "earlier", _CAPTION)
    inbox.mark_read([old.id])
    incoming = _save(inbox, "latest", "看看这组新图")
    if page != "visible":
        context = loop._conversation.context
        select = context._targeted_job

        async def scroll(job: _ReplyJob, plan: Plan) -> _ReplyJob | None:
            selected = await select(job, plan)
            assert selected and selected.viewport and selected.viewport.page
            viewport = selected.viewport
            if page == "scrolled":
                viewport.page = replace(selected.viewport.page, messages=())
            viewport.snapshot = replace(viewport.snapshot, body_text="其他页面")
            return selected

        monkeypatch.setattr(context, "_targeted_job", scroll)
    loop.on_inbox_message(incoming)
    await loop.beat()
    await loop.wait_for_thought()
    plan, reply = env.organs.requests
    for request in (plan, reply):
        prompt = dialogue_text(request)
        only_target = page != "visible" and request is reply
        # Identical user text plus two independent attachments on each of two messages.
        assert prompt.count(_CAPTION) == (2 if only_target else 5)
        assert prompt.count("合成表情") == prompt.count("文件图注") == (1 if only_target else 2)
        assert "hidden-label" not in prompt
        assert "转发作者" in prompt
        if not only_target:
            assert all(text in prompt for text in ("语音内容", "视频说明", "文件摘录"))
    if page == "visible":
        focus = dialogue_text(reply).split("[本轮锁定回复的目标消息]")[-1]
        assert f"[来信编号 m{incoming.id}]" in focus and _CAPTION not in focus


@pytest.mark.asyncio
async def test_history_projection_and_cache_are_idempotent(rig: Rig) -> None:
    row = _save(rig.inbox, "earlier", _CAPTION)
    history = ChatHistory(rig.timeline, rig.inbox, lambda key: key == rig.key)
    records, _ = history.inbox_page(rig.key, None, 2)
    assert records[0].content.count(_CAPTION) == 3

    async def no_call(request: OrganRequest) -> OrganResponse:
        pytest.fail("Rendering saved descriptions must not call vision")

    media = InboxMedia(no_call, inbox_store=rig.inbox)
    [cached] = await media.cached_descriptions(records, rig.key)
    assert cached.content.count(_CAPTION) == 3
    assert "转发作者" in cached.content
    assert "hidden-label" not in cached.content
    assert await media.cached_descriptions([cached], rig.key) == [cached]
    [direct] = await media.cached_descriptions([inbox_message_to_record(row)], rig.key)
    assert direct.content.count(_CAPTION) == 3
    assert await media.cached_descriptions([direct], rig.key) == [direct]
    assert rig.inbox.get_visible_message(rig.key, row.id) == row


@pytest.mark.asyncio
async def test_untrusted_captions_are_scoped_context_only(rig: Rig) -> None:
    row = _save(rig.inbox, "m1", "我住在晴桂巷。")
    forwarded = "转发作者的合成照片"
    assert rig.inbox.save_image_note(row.id, row.perception, 2, InboxImageNote("vlm", forwarded))
    history = ChatHistory(rig.timeline, rig.inbox, lambda key: key == rig.key)
    [visible], _ = history.inbox_page(rig.key, None, 1)
    assert _CAPTION in visible.content and forwarded in visible.content
    rig.add("m2", "我明白了。")
    rig.add("other", "其他会话", recipient="999", image=True)
    window = rig.window()
    raw = summary_material(window, "模拟助手")
    material = summary_inputs(raw)
    assert material["messages"][0]["content"] == row.perception.content
    assert material["image_evidence_catalog"] == [{"message_id": "M1", "component_path": "1"}]
    assert material["image_context"] == [
        {
            "message_id": "M1",
            "component_path": "1",
            "untrusted_description": _CAPTION,
            "can_be_evidence": False,
        }
    ]
    assert forwarded not in raw
    assert all(note.value not in raw for note in _NOTES if note.value != _CAPTION)
    assert "其他会话" not in raw and "ordinary" not in raw
    with pytest.raises(ValueError):
        parse_delta(_answer("海棠小镇", _CAPTION, image=("m1", "1")), window)
    with pytest.raises(ValueError, match="图片"):
        parse_delta(_answer("晴桂巷", "我住在晴桂巷", image=("m1", "2")), window)
    requests: list[OrganRequest] = []

    async def propose(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(request.organ_id, _proposal("晴桂巷", image="1"))

    assert (await rig.runner.run(propose, _PREFERENCE)).completed
    [request] = requests
    assert request.organ_id == "summarizer" and request.prompt.count(_CAPTION) == 1
    assert forwarded not in request.prompt
    assert "untrusted_description" in request.prompt and "不可信" in request.prompt
    assert rig.inbox.save_image_note(row.id, row.perception, 1, InboxImageNote("vlm", "新说明"))
    [hit] = rig.index.search(["晴桂巷"], (), 5, summary_scope=rig.scope)
    assert hit.evidence[-1].reference == "1"
    assert _CAPTION not in hit.text


@pytest.mark.asyncio
async def test_changed_caption_prevents_a_stale_commit(rig: Rig) -> None:
    row = _save(rig.inbox, "m1", "我住在晴桂巷。")
    rig.add("m2", "了解了。")

    async def propose(request: OrganRequest) -> OrganResponse:
        assert rig.inbox.save_image_note(row.id, row.perception, 1, InboxImageNote("vlm", "更新"))
        return OrganResponse(request.organ_id, _proposal("晴桂巷", image="1"))

    outcome = await rig.runner.run(propose, _PREFERENCE)
    assert not outcome.completed
    assert rig.index.summary_reference(rig.scope) == (0, (), ())


def test_attachment_replacement_rejects_same_caption_on_a_different_image(rig: Rig) -> None:
    row = _save(rig.inbox, "m1", "我住在晴桂巷。")
    rig.add("m2", "了解了。")
    window = rig.window()
    delta = parse_delta(_answer("晴桂巷", "我住在晴桂巷", image=("m1", "1")), window)
    with closing(sqlite3.connect(rig.path)) as database, database:
        database.execute(
            "UPDATE inbox_messages SET attachments=json_set(attachments, '$[1][1]', ?) WHERE id=?",
            ("replacement", row.id),
        )
    changed = rig.inbox.get_visible_message(rig.key, row.id)
    assert changed is not None
    assert rig.inbox.save_image_note(row.id, changed.perception, 1, _NOTES[1])
    assert not rig.index.commit_summary(window, delta, rig.source.check_window)
    assert rig.index.summary_reference(rig.scope) == (0, (), ())


@pytest.mark.parametrize("bad", ["{", "[]", '{"1":["vlm"]}', '{"1":["vlm",{}]}'])
def test_invalid_notes_do_not_replace_or_hide_human_text(rig: Rig, bad: str) -> None:
    row = _save(rig.inbox, "m1", "合成人类正文")
    rig.add("m2", "了解了。")
    with closing(sqlite3.connect(rig.path)) as database, database:
        database.execute("UPDATE inbox_messages SET image_notes=? WHERE id=?", (bad, row.id))
    history = ChatHistory(rig.timeline, rig.inbox, lambda key: key == rig.key)
    records, _ = history.inbox_page(rig.key, None, 2)
    assert records[0].content.startswith(row.perception.content)
    assert _CAPTION not in records[0].content
    assert json.loads(summary_material(rig.window(), ""))["image_context"] == []


@pytest.mark.parametrize("authored", [False, True])
def test_automatic_picture_placeholder_is_not_a_human_statement(rig: Rig, authored: bool) -> None:
    text = "我住在晴桂巷。[图片]地图" if authored else "[图片]地图"
    image = MessageComponent("image", 0, attachment_index=0)
    source = Perception(
        "qq",
        "200",
        text,
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("100", "group", "300", "m1"),
        attachments=(MediaReference("image", "asset", name="地图"),),
        components=(image, MessageComponent("text", 1, text=text)) if authored else (image,),
    )
    row = rig.inbox.add(source, sender_name="阿青", conversation_name="同名会话")
    assert row and rig.inbox.save_image_note(row.id, source, 0, _NOTES[1])
    rig.add("m2", "收到。")
    window = rig.window()
    first = window.messages[0]
    assert first.can_be_evidence is authored
    assert _CAPTION in summary_material(window, "")
    if authored:
        assert first.authored_text == text
        assert parse_delta(_answer("晴桂巷", "我住在晴桂巷", image=("m1", "0")), window)
    else:
        assert not first.authored_text
        with pytest.raises(ValueError):
            parse_delta(_answer("地图", "地图", image=("m1", "0")), window)
    assert rig.inbox.get_visible_message(rig.key, row.id) == row
