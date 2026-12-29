"""按当前会话的可见范围组装视觉请求，并在规划后复核图片说明。"""

import asyncio
import logging
import sqlite3
from dataclasses import replace
from hashlib import sha256
from typing import TYPE_CHECKING

from aureus.heartbeat.chat_history import record_route
from aureus.heartbeat.conversation_round import _ReplyJob
from aureus.heartbeat.dialogue_format import earlier_media_row
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inline_vision import bind_vision
from aureus.heartbeat.media_attempt import ImageSupplement
from aureus.heartbeat.media_context import RENDERED_ATTACHMENTS, MediaWitness, with_media_source
from aureus.heartbeat.platform_history import PlatformHistory
from aureus.heartbeat.prompt_sources import _rewrite, _sections, dialogue_records
from aureus.heartbeat.vision_selection import (
    VisionSelection,
    VisionSelectionLimits,
    prepare_vision_selection,
    visible_images,
)
from aureus.organs import OrganRequest, join_prompt

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_context import ConversationContext

logger = logging.getLogger(__name__)


def _include_earlier_rows(request: OrganRequest, rows: list[str]) -> OrganRequest:
    """将初始窗口里的原件放在第一条实际用户对话之前。"""
    messages = [*request.preceding_messages, ("user", request.prompt)]
    for index, (role, text) in enumerate(messages):
        if role != "user":
            continue
        for part in _sections(text):
            if not any(dialogue_records(part)):
                continue
            updated = _rewrite(text, {id(part): join_prompt([*rows, part], "")})
            if index == len(request.preceding_messages):
                return replace(request, prompt=updated)
            preceding = list(request.preceding_messages)
            preceding[index] = ("user", updated)
            return replace(request, preceding_messages=tuple(preceding))
    return request


async def attach_vision(
    context: "ConversationContext", job: _ReplyJob, request: OrganRequest
) -> OrganRequest:
    """复核原图及其位置，回复阶段仅沿用规划器看过的图片。"""
    key, history = job.history_route, context.platform_history
    inventory = job.vision_inventory
    if not (
        request.organ_id in context._capabilities.vision_organs
        and context.vision.enabled
        and context.vision.max_images_per_request
        and inventory is not None
        and key
        and key == inventory.key
        and history
        and context.inbox_store
        and history.permits(key)
    ):
        return request
    final = request.context.get("task") == "reply"
    visible = {
        row.metadata.get("inbox_message_id")
        for role, text in (*request.preceding_messages, ("user", request.prompt))
        if role == "user"
        for row in dialogue_records(text)
    }
    # 初始窗口里被裁掉的锚点不属于更早的媒体记录。
    opening = {row.metadata.get("inbox_message_id") for row in job.window_records()}
    earlier = {
        identifier: row
        for row in job.image_history
        if not (job.viewport and job.viewport.scrolled)
        and type(identifier := row.metadata.get("inbox_message_id")) is int
        and identifier not in opening | visible | inventory.current
        and identifier in inventory.sources
    }
    allowed = frozenset(
        slot.location
        for slot in inventory.slots
        if slot.inbox_id in visible or slot.inbox_id in earlier
    )
    initial = job.vision_selection
    priorities = inventory.priorities(target=job.vision_target, final=final)
    carryover = inventory.planner_locations if final else None
    same_initial_window = (
        initial is not None
        and not (job.viewport and job.viewport.scrolled)
        and job.vision_target == job.vision_selection_target
        and allowed == job.vision_selection_allowed
        and (not final or priorities == inventory.priorities(target=job.vision_target))
    )
    if same_initial_window:
        assert initial is not None
        candidates = tuple(
            item for item in initial.selected if carryover is None or item.location in carryover
        )
        checked = await asyncio.to_thread(
            visible_images, context.inbox_store, key, candidates, context.inbox_media
        )
        verified = {id(image) for image in checked}
        selection = VisionSelection(
            tuple(item for item in candidates if id(item.image) in verified),
            dict(initial.aliases),
        )
    else:
        selection = await prepare_vision_selection(
            inventory,
            priorities,
            VisionSelectionLimits(
                context.vision.max_images_per_request,
                context.vision.high_detail_images_per_request,
            ),
            allowed=allowed,
            carryover=carryover,
        )
    if not selection.selected or not history.permits(key):
        return request
    rows: list[str] = []
    for identifier, record in earlier.items():
        positions = [item.position for item in selection.selected if item.inbox_id == identifier]
        if positions and (
            row := earlier_media_row(
                with_media_source(record, inventory.sources[identifier]),
                positions,
                job.user_name,
                context._timezone,
            )
        ):
            rows.append(row)
    if rows:
        request = _include_earlier_rows(request, rows)

    overrides = context._prompts.snapshot() if context._prompts else {}
    return await bind_vision(request, selection, overrides)


async def reply_image_updates(
    job: _ReplyJob, history: PlatformHistory | None, inbox_media: InboxMedia
) -> str:
    """规划结束后，只更新已获准使用的附件说明。"""
    key = job.history_route
    if not key or not history or not history.permits(key):
        return ""
    sources = {source.route.message_id: source for source in job.media_sources if source.route}
    digests = {}
    inventory = job.vision_inventory
    if inventory:
        for location in inventory.planner_locations or ():
            source = inventory.sources[location[0]]
            if source.route:
                sources.setdefault(source.route.message_id, source)
                digests[location] = inventory.digests[location]
    if not sources:
        return ""
    pending = {(item.identifier, item.position): item for item in job.deferred_images or ()}
    records = {
        row.metadata.get("inbox_message_id"): row
        for row in (*job.window_records(), *job.messages)
        if row.visibility is job.history_visibility and record_route(row) == key
    }

    def read() -> tuple[dict[tuple[int, int], str], set[MediaWitness]]:
        lines = {}
        media: set[MediaWitness] = set()
        for identifier, row in records.items():
            source = sources.get(row.metadata.get("message_id", ""))
            if type(identifier) is not int or not source or source.sender_id != row.actor_id:
                continue
            shown = row.metadata.get(RENDERED_ATTACHMENTS, ())
            for position, attachment in enumerate(source.attachments):
                if attachment.forward_sender or attachment.kind not in ("image", "file"):
                    continue
                location = identifier, position
                item = pending.get(location)
                digest = digests.get(location)
                # 已选的表情可能只显示了旧标签，仍需补上场景。
                if position in shown and not (
                    attachment.is_emoji and (digest or (item and item.scene_target))
                ):
                    continue
                if attachment.is_emoji and item and not digest:
                    digest = sha256(item.data).hexdigest()
                scene = inbox_media.reply_scene(key, identifier, source, position, digest, media)
                if scene:
                    label = "表情包" if attachment.is_emoji else "图片"
                    lines[location] = f"来信 m{row.id} 附件 {position + 1} · {label}：{scene}"
        return lines, media

    try:
        updates, media = await asyncio.to_thread(read)
    except sqlite3.Error:
        logger.warning("读取回复前的图片说明失败", exc_info=True)
        return ""
    if not updates or not history.permits(key):
        return ""
    return ImageSupplement(updates, media)
