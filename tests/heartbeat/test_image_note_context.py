"""D401 uses saved picture descriptions once and keeps them out of human evidence."""

# The compaction test adapts MaiBot 1.4.8 (GPL-3.0), pytests/maisaka/test_deferred_images.py.
import base64
import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from string import Template
from unittest.mock import patch

import pytest

from aureus.channels.onebot import read_message_segments
from aureus.channels.qq_inbound import apply_forward_data
from aureus.common import HeartbeatConfig
from aureus.common.prompt_text import PromptRuns, PromptTemplate, render_prompt, render_prompt_runs
from aureus.heartbeat.chat_history import ChatHistory
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.dialogue_format import (
    DialogueText,
    _dialogue_line,
    earlier_media_row,
    render_dialogue_media,
)
from aureus.heartbeat.inbox_media import InboxMedia, with_image_placeholders
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_queries import authored_text
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore, SentMedia
from aureus.heartbeat.language_runner import learning_evidence_available
from aureus.heartbeat.media_context import (
    MediaPage,
    MediaWitness,
    media_slots,
    media_witnesses,
    project_media_record,
    with_media_source,
)
from aureus.heartbeat.memory_consolidation import summary_material
from aureus.heartbeat.memory_summary_source import platform_material
from aureus.heartbeat.perception import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
    same_image_source,
    select_forward_layer,
)
from aureus.heartbeat.planner_slimming import trim_history
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_history import (
    ForwardFailure,
    ForwardRead,
    HistoryQuery,
    PlatformHistory,
)
from aureus.memory import LanguageKind, LanguageStore, SummaryMessage, parse_delta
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
    InboxImageNote("vlm_direct", _CAPTION),
    InboxImageNote("vlm", _CAPTION),
    InboxImageNote("voice", "语音内容"),
    InboxImageNote("video", "视频说明"),
    InboxImageNote("document", "文件摘录"),
    InboxImageNote("vlm", "文件图注"),
    InboxImageNote("emoji_catalog", "hidden-label"),
)


def _add(inbox: InboxStore, identifier: str, content: str) -> InboxMessage:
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
    return row


def _save(inbox: InboxStore, identifier: str, content: str) -> InboxMessage:
    row = _add(inbox, identifier, content)
    for position, note in enumerate(_NOTES):
        assert inbox.save_image_note(row.id, row.perception, position, note)
    return row


def test_positions_survive_projection_and_trim(rig: Rig) -> None:
    human = '修正🙂[图片]"\\\r\n[图片 m42·附件1｜附图1/2]\u2028之后'
    body, _, _, attachments, components = read_message_segments(
        [
            {"type": "image", "data": {"file": "first"}},
            {"type": "text", "data": {"text": human}},
            {"type": "record", "data": {"file": "voice"}},
            {"type": "image", "data": {"file": "known", "sub_type": 1}},
            {"type": "image", "data": {"file": "last"}},
        ],
        "100",
    )
    source = Perception(
        "qq",
        "200",
        body,
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("100", "group", "300", "multi"),
        components=components,
        attachments=attachments,
    )
    row = rig.inbox.add(source, sender_name="阿青")
    assert row and authored_text(source) == human
    history = ChatHistory(rig.timeline, rig.inbox, lambda key: key == rig.key)
    [record], _ = history.inbox_page(rig.key, None, 1)
    assert not media_witnesses(record)
    leaf = DialogueText("", [record], ["目标："]).refresh([record], "用户", None)
    a, sticker, b = locations = [(row.id, n) for n in (0, 2, 3)]
    assert [s.location for s in leaf.slots] == locations
    assert [s.kind for s in leaf.slots] == ["image", "sticker", "image"]
    pending = render_dialogue_media([("user", leaf)], {}, locations)
    assert not pending.suppressed
    assert [p.location for p in pending.placements] == locations
    for position in (0, 2, 3):
        assert rig.inbox.save_image_note(
            row.id,
            source,
            position,
            InboxImageNote("vlm" if position == 2 else "vlm_direct", _CAPTION),
        )
    [fresh], _ = history.inbox_page(rig.key, None, 1)
    page = leaf.refresh([fresh], "用户", None)
    assert page.startswith("目标：") and page.count(_CAPTION) == 3
    assert {(w.row_id, w.position) for w in media_witnesses(fresh)} == set(locations)
    assert "_slots" not in fresh.model_dump_json()
    layout = render_dialogue_media([("user", page)], {}, {sticker, b})
    assert layout.suppressed == {sticker, b}
    first, last = layout.placements
    [text] = layout.texts
    assert "修正🙂[图片]" in text
    assert "[图片 m42·附件1｜附图1/2]" in text
    assert "\u2028" not in text and "\r" not in text
    assert text.count(_CAPTION) == 1 and f"[图片 m{fresh.id}·附件1｜{_CAPTION}]" in text
    assert text[: first.offset].endswith(f"[表情包 m{fresh.id}·附件3｜附图1/2]")
    assert text[first.offset : last.offset] == f"[图片 m{fresh.id}·附件4｜附图2/2]"
    assert text[last.offset :] == ""
    clipped = page.clipped(page.slots[0].start + 1, page.slots[-1].end - 1)
    result = render_dialogue_media([("user", clipped)], {}, locations, {sticker: a})
    assert [p.location for p in result.placements] == [sticker]
    assert "｜同 " not in result.texts[0]
    earlier = earlier_media_row(with_media_source(fresh, source), [0, 1, 2, 3], "用户", None)
    assert earlier and not earlier.records
    assert render_dialogue_media([("user", earlier)], {}, ()).texts == ("",)
    [minimal] = render_dialogue_media([("user", earlier)], {}, {a, b}).texts
    assert minimal.count("较早图片") == 1 and minimal.endswith("]\n")
    assert "阿青" in minimal and "修正" not in minimal and _CAPTION not in minimal
    assert history.media
    parts = history.media.resolve([row], purpose="live")[row.id]
    similar = [replace(p, similar=True, origin="labels") if p.position == 2 else p for p in parts]
    updated = project_media_record(record, row, similar)
    hint = leaf.refresh([updated], "用户", None)
    assert (
        f"（相似候选，未确认）{_CAPTION}（标签）"
        in render_dialogue_media([("user", hint)], {}, {a}).texts[0]
    )
    rig.inbox.mark_recalled(rig.key, "multi")
    assert history.media.invalid(media_witnesses(fresh)) == set(media_witnesses(fresh))
    assert not history.inbox_page(rig.key, None, 1)[0]


def test_interleaved_payload_and_template_order(rig: Rig) -> None:
    row = _save(rig.inbox, "mixed", '原话[图片]"\\$body')
    history = ChatHistory(rig.timeline, rig.inbox, lambda key: key == rig.key)
    [record], _ = history.inbox_page(rig.key, None, 1)
    [record] = with_image_placeholders([record], [row.perception])
    page = DialogueText("", [record]).refresh([record], "用户", None)
    assert [s.location[1] for s in page.slots] == [0, 1, 7]
    assert page.index(row.perception.content) < page.slots[0].start
    a, b = (row.id, 0), (row.id, 1)
    assert history.media
    parts = history.media.resolve([row], purpose="live")[row.id]
    quote = history._excerpt(row, parts)
    assert json.loads(quote)["原话"].startswith(row.perception.content)
    second = quote.slots[1]
    preview = quote.clipped(second.start, second.end)
    assert preview.slots[0].preview and preview.slots[0].location == b
    prompt = PromptTemplate("test", "测试", "$body$preview").fill(body=page, preview=preview)
    overrides = {"test": Template("🙂$$$preview|$$$body|$preview尾")}
    runs = render_prompt_runs(prompt, overrides)
    assert runs == render_prompt(prompt, overrides) == f"🙂${preview}|${page}|{preview}尾"
    assert runs.slots[0].start == 2
    assert runs.slots[1].start == 4 + len(preview) + page.slots[0].start
    assert runs.slots[-1].end == len(runs) - 1
    messages = [(role, page) for role in ("system", "assistant", "tool")]
    layout = render_dialogue_media([*messages, ("user", prompt)], overrides, {a, b})
    assert layout.texts[:3] == (page, page, page)
    assert layout.suppressed == {a}
    assert [p.location for p in layout.placements] == [a, b]
    for ordinal, placement in enumerate(layout.placements, 1):
        assert placement.message_index == 3 and placement.label.endswith(f"附图{ordinal}/2]")
        assert layout.texts[3][: placement.offset].endswith(placement.label)
    duplicate = render_dialogue_media([("user", page), ("user", page)], {}, {a, b})
    assert len(duplicate.placements) == 2 and not duplicate.suppressed
    assert all(p.message_index == 0 for p in duplicate.placements)
    assert not render_dialogue_media(
        [("user", prompt)], {"test": Template("省略")}, {a, b}
    ).placements
    with pytest.raises(ValueError):
        render_prompt_runs(prompt, {"test": Template("$!")})
    with pytest.raises(KeyError):
        render_prompt_runs(prompt, {"test": Template("$missing")})
    assert not render_dialogue_media([("user", PromptRuns(str(page)))], {}, {a, b}).placements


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


def test_compaction_uses_image_descriptions_without_encoding_binary(rig: Rig) -> None:
    history = ChatHistory(rig.timeline, rig.inbox, lambda key: key == rig.key)
    for i in range(6):
        _save(rig.inbox, str(i), f"sample {i}")
    with patch.object(base64, "b64encode", wraps=base64.b64encode) as encode:
        entries, _ = history.inbox_page(rig.key, None, 6)
        retained = trim_history(entries, lambda row: _dialogue_line(row, "user", None), 0)
        batches = [_dialogue_line(row, "user", None) for row in retained]
    assert len(entries) == 6 and retained == entries[-2:]
    assert encode.call_count == 0
    assert all("base64" not in batch and _CAPTION in batch for batch in batches)


def test_batched_notes_and_verified_resent_originals(rig: Rig) -> None:
    source = _add(rig.inbox, "m1", "sample")
    exact = InboxImageNote("emoji_catalog", "a" * 64, exact_emoji=True)
    data = b"\x89PNG\r\n\x1a\nsynthetic"
    digest = sha256(data).hexdigest()
    archive = InboxMediaArchive(
        rig.path,
        rig.path.parent / "media",
        rig.clock,
        max_bytes=100,
        total_bytes=200,
        retention_days=1,
    )
    archive.save(source, source.perception.attachments[1], data, "image/png")
    for position, note in enumerate(_NOTES):
        assert rig.inbox.save_image_note(source.id, source.perception, position, note)
    assert not rig.inbox.save_image_note(source.id, source.perception, 7, exact, expected_note=None)
    assert rig.inbox.save_image_note(
        source.id, source.perception, 7, exact, expected_note=_NOTES[7]
    )
    link = SentMedia(0, "resend", digest, source.id, "ordinary", 1)
    sent = rig.inbox.add_delivered(
        Perception(
            "qq",
            "100",
            "[图片]",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "300", "m2"),
            components=(MessageComponent("image", 0),),
        ),
        sender_name="bot",
        sent_media=(link,),
        media_source=source,
    )
    assert sent
    associations = rig.inbox.sent_media_for([sent])
    rows = rig.inbox.media_rows_for([sent], associations)
    assert set(rows) == {sent.id, source.id}
    assert rows[source.id].attachment_notes == (*_NOTES[:-1], exact)
    assert rig.inbox.sent_originals_for(associations) == {link: ("image/png", len(data))}
    wrong_scope = replace(sent, conversation=replace(sent.conversation, account_id="999"))
    assert not rig.inbox.media_rows_for([wrong_scope], associations)
    forged = {sent.id: (replace(link, source_position=2),)}
    assert not rig.inbox.sent_originals_for(forged)
    assert set(rig.inbox.media_rows_for([sent], forged)) == {sent.id}
    with closing(sqlite3.connect(rig.path)) as db, db:
        db.execute("UPDATE inbox_media_assets SET available=0")
    assert not rig.inbox.sent_originals_for(associations)
    assert rig.inbox.media_rows_for([source], {})[source.id].attachment_notes[1] == _NOTES[1]
    rig.inbox.mark_recalled(rig.key, "m1")
    assert set(rig.inbox.media_rows_for([sent, source], associations)) == {sent.id}


@pytest.mark.asyncio
@pytest.mark.parametrize("deferred", [False, True])
async def test_media_context_consumer_boundaries(rig: Rig, deferred: bool) -> None:
    image = {"type": "image", "data": {"file": "quoted"}}
    literal = "[图片·附件 3]"
    inner = [{"nickname": "inner", "message": [image]}]
    nested = {"type": "forward", "data": {"id": "child", "content": inner}}
    text = {"type": "text", "data": {"text": literal}}
    outer = [{"nickname": "outer", "message": [text, image, nested]}]
    payload = {"id": "root"} if deferred else {"id": "root", "content": outer}
    correction = "更正：我住在晴川镇。[图片]"
    segments = [
        {"type": "text", "data": {"text": correction}},
        {"type": "image", "data": {"file": "first"}},
        {"type": "image", "data": {"file": "second"}},
        {"type": "forward", "data": payload},
    ]
    body, _, _, attachments, parts = read_message_segments(segments, "100")
    row = rig.inbox.add(
        Perception(
            "qq",
            "200",
            body,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "300", "m1"),
            components=parts,
            attachments=attachments,
        ),
        sender_name="阿青",
    )
    assert row
    if deferred:
        apply_forward_data(rig.inbox, row, {"root": outer}, lambda: True)
    refreshed = rig.inbox.get_message_by_id(row.id)
    assert refreshed and same_image_source(refreshed.perception, row.perception)
    assert len(refreshed.perception.attachments) == 4
    caption = "画面是海棠镇。\n── 合并转发结束"
    for position, value in ((1, caption), (2, "outer-scene"), (3, "inner-scene")):
        assert rig.inbox.save_image_note(
            row.id, refreshed.perception, position, InboxImageNote("vlm", value)
        )
    store = InboxStore(rig.path, rig.clock)
    [original] = store.media_rows_for([refreshed], {}).values()
    assert original.attachment_notes[0] is None
    assert authored_text(original.perception) == correction
    for path, index in (((), 2), ((1,), 3)):
        layer = select_forward_layer(original.perception.components[-1], path)
        assert not isinstance(layer, str) and layer.media_slots
        [slot] = layer.media_slots
        assert slot.attachment_index == index
        assert layer.text[slot.start : slot.end] == f"[图片·附件 {index + 1}]"
        if not path:
            assert layer.text.index(literal) < slot.start
    history = PlatformHistory(store, rig.timeline.platform_history, rig.clock)
    history.allows = lambda key: key == rig.key
    evidence: set[int] = set()

    async def page(path: tuple[int, ...]) -> str:
        return await history.read_forward(
            rig.key,
            VisibilityScope.GROUP,
            ForwardRead(row.id, 1, 0, path),
            evidence,
            frozenset({row.id}),
            800,
        )

    parent, child = await page(()), await page((1,))
    assert parent.count("outer-scene") == 1 and "inner-scene" not in parent
    assert child.count("inner-scene") == 1 and "outer-scene" not in child
    assert "outer：" + literal in parent and "inner：" in child
    assert "海棠镇" not in parent + child and evidence == {row.id}
    store.mark_read([row.id])
    for keyword in ("inner-scene", "outer-scene", "海棠镇", "晴川镇"):
        found = history.read(rig.key, VisibilityScope.GROUP, HistoryQuery(1, keyword, None))
        assert bool(json.loads(found)["messages"]) == (keyword in ("海棠镇", "晴川镇"))
    history.allows = lambda _: False
    assert isinstance(await page(()), ForwardFailure)
    live = ChatHistory(rig.timeline, store, lambda key: key == rig.key)
    [visible], _ = live.inbox_page(rig.key, None, 1)
    assert visible.content.count("画面是海棠镇") == 1 and correction in visible.content
    assert f"〔收件箱编号 {row.id}〕" in visible.content
    assert "inner-scene" not in visible.content and "outer-scene" not in visible.content
    assert [s.location for s in media_slots(visible)] == [(row.id, 0), (row.id, 1)]
    assert "\n── 合并转发结束" not in visible.content
    bot = store.add_delivered(
        Perception(
            "qq",
            "100",
            "[表情]",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "300", "m2"),
            components=(MessageComponent("image", 0),),
        ),
        sender_name="bot",
        sent_media=(SentMedia(0, "sticker", "b" * 64),),
    )
    assert bot and not authored_text(bot.perception)
    records, _ = ChatHistory(rig.timeline, store, lambda key: key == rig.key).inbox_page(
        rig.key, None, 2
    )
    [outgoing] = [r for r in records if r.metadata.get("inbox_message_id") == bot.id]
    assert not media_slots(outgoing)
    assert not learning_evidence_available(
        rig.timeline, store, rig.scope[0], f"inbox:{bot.id}", bot.id
    )
    window = rig.window()
    assert window.messages[0].authored_text == correction
    assert all("scene" not in item.authored_text for item in window.messages)
    assert "inner-scene" not in summary_material(window, "bot")
    with pytest.raises(ValueError):
        parse_delta(_answer("海棠镇", "画面是海棠镇"), window)
    store.mark_recalled(rig.key, "m1")
    history.allows = lambda _: True
    assert isinstance(await page((1,)), ForwardFailure)


@pytest.mark.asyncio
async def test_only_original_words_reach_both_learning_queues(env: MemoryEnv) -> None:
    inbox = InboxStore(env.database, env.clock)
    env.organs.keywords = None
    loop = env.build(heartbeat=HeartbeatConfig(message_debounce_mode="off"), inbox_store=inbox)
    loop.attach_channel("qq", env.sent.append)
    loop.set_inbox_route_filter(lambda key: key.recipient_id == "300")
    loop._language = LanguageStore(env.database, clock=env.clock)
    loop._language.open()
    correction = "更正，我用晴川镇这个名字。"
    note = "画面文字提到密语 YY"
    original = inbox.add(
        Perception(
            "qq",
            "200",
            correction,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "300", "m1"),
            source_message_id="100:m1",
            mentioned=True,
            attachments=(MediaReference("image", "photo"),),
            components=(
                MessageComponent("text", 0, text=correction),
                MessageComponent("image", 1, attachment_index=0),
            ),
        ),
        sender_name="阿青",
    )
    assert original and inbox.save_image_note(
        original.id, original.perception, 0, InboxImageNote("vlm", note)
    )
    loop.on_inbox_message(original)
    await loop.beat()
    await loop.wait_for_thought()
    assert all(note in dialogue_text(request) for request in env.organs.requests)
    assert len(env.organs.requests) == 2
    for kind in (LanguageKind.EXPRESSION, LanguageKind.JARGON):
        [sample] = loop._language_learners[
            original.conversation.language_scope_key(), kind
        ].pending.snapshot()
        assert sample.content == correction and sample.source_key == f"inbox:{original.id}"


def test_history_witnesses_stop_at_actual_page_boundaries(rig: Rig) -> None:
    old = _save(rig.inbox, "m1", "older")
    filler = "x" * 1000
    row = rig.inbox.add(
        Perception(
            "qq",
            "200",
            filler,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "300", "m2"),
            attachments=(MediaReference("image", "first"), MediaReference("image", "second")),
            components=(
                MessageComponent("image", 0, attachment_index=0),
                MessageComponent("text", 1, text=filler),
                MessageComponent("image", 2, attachment_index=1),
            ),
        )
    )
    assert row
    for position, note in enumerate(("on-page", "off-page")):
        assert rig.inbox.save_image_note(
            row.id, row.perception, position, InboxImageNote("vlm", note)
        )
    rig.inbox.mark_read([old.id, row.id])
    history = PlatformHistory(rig.inbox, rig.timeline.platform_history, rig.clock)
    history.allows = lambda key: key == rig.key
    for limit in (1, 2):
        ids: set[int] = set()
        witnesses: set[MediaWitness] = set()
        result = history.read(
            rig.key,
            VisibilityScope.GROUP,
            HistoryQuery(limit, None, None),
            inbox_ids=ids,
            media_witnesses=witnesses,
        )
        assert ids == {row.id} and {(w.row_id, w.position) for w in witnesses} == {(row.id, 0)}
        assert "on-page" in result and "off-page" not in result and _CAPTION not in result
        assert json.loads(result)["messages"][0]["content"].endswith("…")
    history.allows = lambda _: False
    assert not json.loads(
        history.read(rig.key, VisibilityScope.GROUP, HistoryQuery(1, None, None))
    )["messages"]


@pytest.mark.asyncio
async def test_forward_uses_only_this_layer_and_visible_spans(rig: Rig) -> None:
    image = {"type": "image", "data": {"file": "quoted"}}
    card = {"type": "forward", "data": {"id": "pending"}}
    text = {"type": "text", "data": {"text": "x" * 200}}
    nodes = [
        {"nickname": "甲", "message": [image, text]},
        {"nickname": "乙", "message": [card, image]},
    ]
    body, _, _, attachments, components = read_message_segments(
        [{"type": "forward", "data": {"id": "root", "content": nodes}}], "100"
    )
    original = rig.inbox.add(
        Perception(
            "qq",
            "200",
            body,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("100", "group", "300", "m1"),
            attachments=attachments,
            components=components,
        )
    )
    assert original
    history = PlatformHistory(rig.inbox, rig.timeline.platform_history, rig.clock)
    history.allows = lambda key: key == rig.key
    ids: set[int] = set()
    witnesses: set[MediaWitness] = set()

    async def page(offset: int = 0, path: tuple[int, ...] = ()) -> str:
        witnesses.clear()
        return await history.read_forward(
            rig.key,
            VisibilityScope.GROUP,
            ForwardRead(original.id, 1, offset, path),
            ids,
            frozenset({original.id}),
            250,
            witnesses,
        )

    assert "[图片·附件 1]" in await page() and not witnesses
    assert isinstance(await page(path=(1,)), ForwardFailure)
    for position, value in enumerate(("first-scene", "last-scene")):
        assert rig.inbox.save_image_note(
            original.id, original.perception, position, InboxImageNote("vlm", value)
        )
    first = await page()
    assert "first-scene" in first and {w.position for w in witnesses} == {0}
    closing_bracket = first.splitlines()[1].index("]")
    assert "first-scene" not in await page(closing_bracket) and not witnesses
    last = await page(int(first.rsplit("offset=", 1)[1]))
    assert "last-scene" in last and {w.position for w in witnesses} == {1}

    async def resolve(row: InboxMessage, position: int, path: tuple[int, ...] = ()) -> None:
        assert path == (1,)
        data = {"pending": [{"nickname": "丙", "message": [image]}]}
        result = apply_forward_data(rig.inbox, row, data, lambda: True, (position, path))
        assert result == {(position, path): None}
        expanded = rig.inbox.get_message_by_id(row.id)
        assert expanded and same_image_source(expanded.perception, row.perception)
        assert rig.inbox.save_image_note(
            row.id, expanded.perception, 2, InboxImageNote("vlm", "child-scene")
        )

    history.resolve_forward = resolve
    with patch.object(history.media, "resolve", wraps=history.media.resolve) as lookup:
        child = await page(path=(1,))
        assert "丙：" in child and "child-scene" in child and {w.position for w in witnesses} == {2}
        assert lookup.call_args.kwargs["positions"] == {(original.id, 2)}
    assert await page() == first
    prior = set(witnesses)
    assert rig.inbox.save_image_note(
        original.id, original.perception, 0, InboxImageNote("vlm", "revised")
    )
    assert history.media.invalid(prior) == prior and "revised" in await page()
    stale = history.media.resolve([original], purpose="forward", positions={(original.id, 0)})

    def revoked(*args: object, **kwargs: object) -> MediaPage:
        history.allows = lambda _: False
        return stale

    ids.clear()
    with patch.object(history.media, "resolve", side_effect=revoked):
        assert isinstance(await page(), ForwardFailure) and not witnesses and not ids
    history.allows = lambda key: key == rig.key
    with closing(sqlite3.connect(rig.path)) as db, db:
        db.execute(
            """UPDATE inbox_messages SET components=json_remove(components,
            '$[0].forward_media_slots','$[0].forward_children[0].media_slots') WHERE id=?""",
            (original.id,),
        )
    with patch.object(history.media, "resolve", side_effect=AssertionError("legacy marker")):
        assert "[图片·附件 1]" in await page() and not witnesses
        assert "[图片·附件 3]" in await page(path=(1,)) and not witnesses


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
    assert rig.inbox.save_image_note(
        row.id, row.perception, 1, InboxImageNote("vlm_direct", "新说明"), expected_note=_NOTES[1]
    )
    [hit] = rig.index.search(["晴桂巷"], (), 5, summary_scope=rig.scope)
    assert hit.evidence[-1].reference == "1"
    assert _CAPTION not in hit.text


@pytest.mark.asyncio
async def test_changed_caption_prevents_a_stale_commit(rig: Rig) -> None:
    row = _save(rig.inbox, "m1", "我住在晴桂巷。")
    rig.add("m2", "了解了。")

    async def propose(request: OrganRequest) -> OrganResponse:
        assert rig.inbox.save_image_note(
            row.id, row.perception, 1, InboxImageNote("vlm_direct", "更新"), expected_note=_NOTES[1]
        )
        return OrganResponse(request.organ_id, _proposal("晴桂巷", image="1"))

    outcome = await rig.runner.run(propose, _PREFERENCE)
    assert not outcome.completed
    assert rig.index.summary_reference(rig.scope) == (0, (), ())


def test_3276_support_survives_origin_upgrade_and_direct_replacement(rig: Rig) -> None:
    source = Perception(
        "qq",
        "200",
        "我住在晴川镇。",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("100", "group", "300", "m1"),
        attachments=_MEDIA[:2],
    )
    row = rig.inbox.add(source, sender_name="阿青")
    legacy = InboxImageNote("vlm", _CAPTION)
    assert row and rig.inbox.save_image_note(row.id, source, 1, legacy)
    rig.add("m2", "了解了。")

    def before_upgrade(message: InboxMessage) -> SummaryMessage:
        # Reproduce the 3.276 context while using its real commit and support validation.
        material = platform_material(message)
        if message.id == row.id and message.attachment_notes:
            assert message.attachment_notes[1] == legacy
            return replace(material, image_context=(("1", "ordinary", legacy.value),))
        return material

    with patch("aureus.heartbeat.memory_summary_source.platform_material", before_upgrade):
        previous = rig.window()
        assert _CAPTION in summary_material(previous, "")
        delta = parse_delta(_answer("晴川镇", "我住在晴川镇", image=("m1", "1")), previous)
        assert rig.index.commit_summary(previous, delta, rig.source.check_window)

    def support() -> tuple[str, str]:
        with closing(sqlite3.connect(rig.path)) as database:
            [stored] = database.execute("SELECT locations,revisions FROM memory_fact_supports")
            return stored

    old = support()
    assert json.loads(old[0]) == [[row.id, "m1", ["1"]]]
    # Frozen from 221d8b56f source_revision, including the attachment and timestamp.
    assert json.loads(old[1]) == [
        "0b43f6caa195eb6a68d6a24b9e7def06223da9654ff56a12716290ff26df9df7"
    ]
    reopened = InboxStore(rig.path, rig.clock)
    original = reopened.media_rows_for([row], {})[row.id]
    current = platform_material(original)
    assert current.images == ("1",) and current.image_ids == ("ordinary",)
    assert not current.image_context
    assert _CAPTION not in summary_material(
        replace(previous, messages=(current, *previous.messages[1:])), ""
    )
    [hit] = rig.index.search(["晴川镇"], (), 5, summary_scope=rig.scope)
    assert hit.evidence[-1].reference == "1" and _CAPTION not in hit.text
    fresh = InboxImageNote("vlm_direct", "独立识别")
    assert not reopened.save_image_note(row.id, source, 1, fresh)
    assert reopened.save_image_note(row.id, source, 1, fresh, expected_note=legacy)
    assert not reopened.save_image_note(row.id, source, 1, fresh, expected_note=legacy)
    assert not reopened.save_image_note(row.id, source, 1, legacy)
    assert platform_material(reopened.media_rows_for([row], {})[row.id]).image_context == (
        ("1", "ordinary", fresh.value),
    )
    assert support() == old and rig.index.search(["晴川镇"], (), 5, summary_scope=rig.scope)
    rig.inbox.mark_recalled(rig.key, "m1")
    assert not rig.index.search(["晴川镇"], (), 5, summary_scope=rig.scope)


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
