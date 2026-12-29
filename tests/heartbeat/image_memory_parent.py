"""Run 3.278 C1 only at the pinned parent, with this module and its frozen cases.

The source constructors are shared with the candidate. Never infer an image hit
from caption text, the current attachment, a V2 fact or a successful tool call.
"""

import asyncio
import json
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import pytest

from aureus.common import HeartbeatConfig, MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.common.token_estimate import estimate_tokens
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.conversation_episodes import ConversationEpisodes
from aureus.heartbeat.conversation_recall_status import source_id
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, SentMedia
from aureus.heartbeat.perception import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.memory import HistoricalMemory, MemorySource
from aureus.memory.emoji import EmojiStore
from aureus.memory.summary_proposal import parse_person_delta
from aureus.organs import OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.organs.llm_tools import encode_tool_history, encode_tools
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.image_memory_cases import (
    ASKED,
    CASES,
    ITEMS,
    OBSERVED,
    PARENT,
    REVISED,
    SHARED_CHARS,
    Case,
    media_digest,
    pixels,
)
from tests.heartbeat.test_memory_v2_replay import assembly
from tests.heartbeat.test_person_fact_writeback import Conversation
from tests.heartbeat.test_recall_flow import _wait_for_prefetch
from tests.memory.test_conversation_episodes import _segment
from tests.prompt_assertions import dialogue_text


def original(case: Case, *, history: bool) -> Perception:
    private = case.private or (history and case.family == "private_caption")
    key = case.key + ("-history" if history else "-current")
    author = case.reporter if history else case.actor
    pictures = case.history if history else case.current
    text = case.assertion if history else case.query
    if history and case.family == "disabled":
        text = case.forbidden_text[0]
    parts: list[MessageComponent] = []
    media: tuple[MediaReference, ...] = ()
    if history and case.family == "self":
        text = "收到。[图片]"
        parts = [MessageComponent("text", 0, text="收到。"), MessageComponent("image", 1)]
    elif history and case.family == "ambiguous_forward":
        text = case.forbidden_text[0]
        parts = [MessageComponent("forward", 0, text=text, forward_id=key, attachment_indices=(0,))]
        media = (MediaReference("image", key + ".png", forward_sender="未核实"),)
    else:
        if text and not text.startswith("[图片]"):
            parts.append(MessageComponent("text", 0, text=text))
        media = tuple(
            MediaReference("image", f"{key}-{i}.png", case.sticker) for i in range(len(pictures))
        )
        for i in range(len(media)):
            parts.append(MessageComponent("image", len(parts), attachment_index=i))
    return Perception(
        "qq",
        author,
        text or "[图片]" * len(media),
        VisibilityScope.USER_ONLY if private else VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        mentioned=not history,
        route=MessageRoute(
            "100", "private" if private else "group", "202" if private else "300", key
        ),
        components=tuple(parts),
        attachments=media,
    )


async def publish_target(chat: Conversation, case: Case) -> str:
    """Publish one V2 support on the actual original, optionally project its episode."""
    source = chat.runner.source
    assert source is not None
    window = source.next_window(2)
    assert window and window.messages[0].message_id == case.key + "-history"
    value = case.assertion.split("取名")[1].rstrip("。")
    fact = {
        "id": "F1",
        "subject": "U1",
        "predicate": case.topic,
        "value": value,
        "text": f"U1的{case.topic}叫{value}。",
        "time": "current",
        "evidence": ["M1"],
        "image_evidence": [{"message_id": "M1", "component_path": "0"}],
    }
    proposal = json.dumps({"facts": [fact]})
    index = chat.env.index
    assert index.commit_summary(window, parse_person_delta(proposal, window), source.check_window)
    if case.episode:
        worker = ConversationEpisodes(index, chat.runner.config, chat.env.clock, chat.env.timeline)
        batch = await worker.prepare()
        assert batch and await _segment(worker, batch)
    [hit] = index.search(
        [case.topic],
        (),
        5,
        kind="episode" if case.episode else None,
        fact_only=None if case.episode else True,
        summary_scope=window.scope,
    )
    assert hit.source and value in hit.text and hit.evidence
    return hit.source.encode()


class Media:
    """Author only synthetic data via the existing owners of files, notes and vectors."""

    def __init__(self, chat: Conversation, case: Case, catalog: EmojiStore) -> None:
        env = chat.env
        self.chat, self.case, self.catalog = chat, case, catalog
        self.assets = ApprovedAssets(env.path / "approved")
        self.archive = InboxMediaArchive(
            env.database,
            env.path / "archive",
            env.clock,
            max_bytes=4096,
            total_bytes=16_384,
            retention_days=30,
        )
        self.vectors = {pixels(p.asset): p for p in case.history + case.current if p.vector}
        self.index = InboxImageIndex(
            env.database,
            self.embed,
            lambda: bool(self.vectors),
            clock=env.clock,
            files=self.archive._files,
            spaces=lambda: ((1, "fixture"), (2, "retired")),
        )
        self.indexed = 0
        chat.heart.set_inbox_image_indexer(self.index)
        chat.heart.set_inbox_attachment_reader(
            self.read, files=self.archive._files, assets=self.assets
        )
        media = chat.heart._conversation.inbox_media
        assert media.media
        media.media.emoji_store = catalog
        media._emoji_store = catalog

    async def read(self, source: Perception, item: MediaReference) -> tuple[bytes, str]:
        assert source.route and source.route.message_id == self.case.key + "-current"
        return pixels(self.case.current[source.attachments.index(item)].asset), "image/png"

    async def embed(self, request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "image_embedding"
        [data] = request.embedding_inputs
        assert isinstance(data, bytes)
        picture = self.vectors[data]
        assert picture.vector
        self.indexed += 1
        return OrganResponse(
            request.organ_id,
            "",
            embeddings=(picture.vector,),
            metadata={"embedding_space": "retired" if picture.incompatible else "fixture"},
        )

    async def failed_send(self) -> None:
        """A real outbox selection and rejection. No confirmed receipt enters the Inbox."""
        chat, case = self.chat, self.case
        digest, fresh = self.catalog.upload(
            pixels(case.current[0].asset), registration_description="测试鼓掌"
        )
        assert fresh
        target = Perception(
            "qq",
            case.actor,
            "请发个表情",
            VisibilityScope.USER_ONLY if case.private else VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(
                "100",
                "private" if case.private else "group",
                "202" if case.private else "300",
                "request",
            ),
        )
        row = chat.store.add(target, sender_name="小林")
        assert row
        chat.store.mark_read([row.id])
        draft = chat.env.timeline.append(
            "message",
            "表情候选",
            ActorType.ME,
            visibility=target.visibility,
            metadata={"channel": "qq", "outbox_internal": True},
        )
        chat.heart._reply_outbox.enqueue(
            target, draft, (), None, None, emoji=EmojiReplyPart(digest)
        )
        [attempt] = chat.env.sent
        assert attempt.emoji_digest == digest and attempt.report_delivery_failure
        attempt.report_delivery_failure("timeout" if case.ready else "rejected")
        await chat.heart.flush_channel_records()
        with chat.env.index.read_connection() as conn:
            assert not conn.execute("SELECT 1 FROM inbox_sent_media").fetchone()

    def send(self, source: Perception) -> InboxMessage:
        [picture] = self.case.history
        data = pixels(picture.asset)
        if self.case.sticker:
            digest, fresh = self.catalog.upload(data, registration_description=picture.scene)
            assert fresh and digest == picture.digest
            receipt = SentMedia(1, "sticker", digest)
        else:
            route = source.route
            assert route
            folder = self.assets.root / route.account_id / route.kind / route.recipient_id
            folder.mkdir(parents=True)
            (folder / "card.png").write_bytes(data)
            receipt = SentMedia(1, "asset", picture.digest, asset_name="card.png")
        row = self.chat.store.add_delivered(source, sender_name="助手", sent_media=(receipt,))
        assert row and self.chat.store.sent_media_for([row]) == {row.id: (receipt,)}
        if not self.case.sticker:
            assert self.assets.read(row.conversation, "card.png") == ("card.png", data)
        return row

    async def add(self, *, history: bool) -> InboxMessage:
        case, store = self.case, self.chat.store
        source = original(case, history=history)
        if history and case.family == "self":
            return self.send(source)
        row = store.add(source, sender_name="小夏" if source.sender_id == "250" else "小林")
        assert row
        pictures = case.history if history else case.current
        for i, (media, picture) in enumerate(zip(source.attachments, pictures, strict=True)):
            data = pixels(picture.asset)
            if media.is_emoji:
                note = InboxImageNote("emoji_catalog", picture.digest, exact_emoji=True)
                assert store.save_image_note(row.id, source, i, note)
            else:
                self.archive.save(row, media, data, "image/png")
                if picture.scene:
                    note = InboxImageNote("vlm_direct", picture.scene)
                    assert store.save_image_note(row.id, source, i, note)
                if picture.vector:
                    await self.index.index(source, media, data)
        latest = store.get_visible_message(row.conversation, row.id)
        assert latest
        return latest

    def revise(self, row: InboxMessage) -> None:
        case, store = self.case, self.chat.store
        if case.revised_scene:
            assert store.save_image_note(
                row.id,
                row.perception,
                0,
                InboxImageNote("vlm_direct", case.revised_scene),
                expected_note=InboxImageNote("vlm_direct", case.history[0].scene),
            )
        if case.family == "stale":
            if case.ready:
                store.mark_recalled(row.conversation, case.key + "-history")
            else:
                with closing(open_connection(self.chat.env.database)) as db, db:
                    db.execute(
                        """UPDATE inbox_messages SET attachments=json_set(
                              attachments,'$[0][1]','different.png') WHERE id=?""",
                        (row.id,),
                    )
        if case.evicted:
            self.archive._files.path(case.history[0].digest).unlink()
            assert self.archive.read(row, row.perception.attachments[0]) is None


def pad_page(chat: Conversation, case: Case) -> None:
    """Push the original past the viewport and mark all filler messages read."""
    ids = []
    for i in range(HeartbeatConfig().viewport_page_size + 1):
        row = chat.store.add(
            Perception(
                "qq",
                case.actor,
                "好。",
                VisibilityScope.USER_ONLY if case.private else VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute(
                    "100",
                    "private" if case.private else "group",
                    "202" if case.private else "300",
                    f"neutral-{i}",
                ),
            ),
            sender_name="小林",
        )
        assert row
        ids.append(row.id)
    chat.store.mark_read(ids)


async def dispatch(chat: Conversation, row: InboxMessage) -> list[OrganRequest]:
    env, heart = chat.env, chat.heart
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    env.organs.requests.clear()
    sent = len(env.sent)
    pending = heart.on_inbox_message(row)
    if pending:
        await pending
    for _ in range(4):
        await heart.beat()
        if len(env.sent) > sent:
            break
        await heart.wait_for_thought()
    assert len(env.sent) == sent + 1
    confirm = env.sent[-1].confirm_platform_delivery
    assert confirm
    confirm(f"delivered-{row.id}")
    await heart.flush_channel_records()
    return env.organs.requests


def tokens(request: OrganRequest) -> int:
    payload = [
        assemble_messages(request),
        encode_tool_history(request.tool_history),
        encode_tools(request.tools),
    ]
    return estimate_tokens(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def visible_text(request: OrganRequest) -> str:
    return (
        dialogue_text(request)
        + "\n"
        + "\n".join(r.content for tool in request.tool_history for r in tool.results)
    )


async def baseline(
    chat: Conversation, case: Case, catalog: EmojiStore, patch: pytest.MonkeyPatch
) -> tuple[int, ...]:
    env = chat.env
    prior = env.people.meet("qq", case.actor, "小林")
    if case.reporter == "250":
        env.people.meet("qq", "250", "小夏")
    if case.independent:
        assert (
            env.index.publish(
                [
                    HistoricalMemory(
                        MemorySource("fixture", "memory", "fact_claims", (case.key,)),
                        "木卫二观测定在周六。",
                        person_key=f"aureus:{prior.id}",
                        recorded_at=OBSERVED,
                    )
                ]
            )
            == 1
        )
    media = Media(chat, case, catalog)
    if case.family == "unconfirmed":
        await media.failed_send()
    history = await media.add(history=True) if case.history else None
    if history and history.direction == "incoming":
        chat.store.mark_read([history.id])
    env.clock.advance(REVISED - env.clock.now())
    if history:
        media.revise(history)
    pad_page(chat, case)
    target = await publish_target(chat, case) if case.assertion else None
    env.clock.advance(ASKED - env.clock.now())
    if case.ready:
        _wait_for_prefetch(chat.heart, patch)
    else:
        patch.setattr(chat.heart._conversation.heuristic_prefetch, "start", lambda *a, **kw: None)
    current = await media.add(history=False)
    index_attempts = media.indexed
    assert index_attempts == len(media.vectors)
    answer = env.organs.call

    async def plan(request: OrganRequest) -> OrganResponse:
        assert "query_image_memory" not in {tool.name for tool in request.tools}
        if target and request.context["task"] == "plan" and not request.tool_history:
            env.organs.requests.append(request)
            arguments = {"keywords": case.topic}
            if case.episode:
                arguments["kind"] = "episode"
            call = ToolCall("query_memory", "target", arguments)
            return OrganResponse("planner", "", tool_calls=(call,))
        return await answer(request)

    env.organs.call = plan
    requests = await dispatch(chat, current)
    assert media.indexed == index_attempts
    assert [r.context["task"] for r in requests] == ["plan"] * (1 + int(bool(target))) + ["reply"]
    assert not any(r.vision_images or r.media_bytes for r in requests)
    calls = chat.heart._conversation.recall.status.dispatches
    assert len(calls) == len(requests)
    if target:
        assert source_id(target) in calls[-2].explicit
        assert source_id(target) in visible_text(requests[-2])
    texts = [visible_text(r) for r in requests[-2:]]
    scenes = [case.revised_scene or p.scene for p in case.history if p.scene]
    visible = [int(any(scene in text for scene in scenes)) for text in texts]
    forbidden = [int(any(label in text for label in case.forbidden_text)) for text in texts]
    sizes = [tokens(r) for r in requests[-2:]]
    labels = [",".join(call.sources) or "-" for call in calls[-2:]]
    assert not any(forbidden)
    if case.independent:
        shared = MemorySource("fixture", "memory", "fact_claims", (case.key,))
        assert labels == [source_id(shared.encode())] * 2
        assert all("木卫二观测定在周六" in text for text in texts)
    earlier = sum(map(tokens, requests[:-2]))
    print(
        case.key,
        *labels,
        *visible,
        *forbidden,
        *sizes,
        len(requests),
        index_attempts,
        earlier,
        flush=True,
    )
    return (*visible, *forbidden, *sizes, len(requests), index_attempts, earlier)


async def main(cases: tuple[Case, ...] = CASES) -> None:
    start = perf_counter()
    print(PARENT, media_digest())
    assert (MemoryConfig().heuristic_max_results, MemoryConfig().max_recall_chars) == (
        ITEMS,
        SHARED_CHARS,
    )
    assert "image_recall_enabled" not in MemoryConfig.model_fields
    totals: Counter[int] = Counter()
    for case in cases:
        with TemporaryDirectory() as root, pytest.MonkeyPatch.context() as patch:
            path = Path(root)
            async with assembly(path, patch, OBSERVED) as chat:
                catalog = EmojiStore(chat.env.database, path / "memory", chat.env.clock)
                catalog.open()
                totals.update(dict(enumerate(await baseline(chat, case, catalog, patch))))
    print("totals", *[totals[i] for i in range(9)], f"{perf_counter() - start:.3f}s")


if __name__ == "__main__":
    asyncio.run(main())
