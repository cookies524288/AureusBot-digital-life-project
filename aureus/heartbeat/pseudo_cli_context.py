"""One access-checked Planner dispatch, independent of the live viewport (D500)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from secrets import token_hex
from string import Template
from typing import TYPE_CHECKING, Any, Literal

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.organs import OrganRequest, VisionImage, assemble_image_messages
from aureus.organs.llm_organ import render_messages
from aureus.organs.llm_tools import encode_tool_history, encode_tools
from aureus.organs.prompts import PromptStore

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_recall_status import RecallDispatch
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot
    from aureus.heartbeat.qzone_platform import QzonePlatform
    from aureus.heartbeat.vision_selection import SelectedImage

type DispatchStatus = Literal["completed", "failed", "cancelled"]
type PrepareContext = Callable[[OrganRequest], Callable[[DispatchStatus], None] | None]


@dataclass(frozen=True)
class RequestImage:
    """The snapshot never carries a path or a copy of the image bytes."""

    position: int
    label: str
    mime: str
    image_ref: str
    tier: Literal["high", "thumbnail"] | None
    width: int | None
    height: int | None


@dataclass(frozen=True)
class _SpaceAccess:
    account: str
    friends: tuple[str, ...]
    browse: bool
    post: bool
    comment: bool

    def allows(self, platform: QzonePlatform | None) -> bool:
        return bool(
            platform
            and self.account == platform.qq.account_id
            and self.friends == platform.config.allowed_friend_account_ids
            and (self.browse or self.post or self.comment)
            and (not self.browse or platform._can_read())
            and (not self.post or platform._can_write("post"))
            and (not self.comment or platform._can_write("comment"))
        )


@dataclass(frozen=True)
class RequestOrigin:
    """Keep timing, status and authorization tied to the original request."""

    source: str
    started_at: datetime
    status: DispatchStatus
    key: ConversationKey | None
    images: tuple[RequestImage, ...] = ()
    serial: int = 0
    space: _SpaceAccess | None = None
    dispatches: list[RecallDispatch] = field(default_factory=list, repr=False, compare=False)
    dispatched: bool = True
    verify: Callable[[RequestOrigin], Awaitable[bool]] | None = field(
        default=None, repr=False, compare=False
    )


def idle_snapshot(now: datetime) -> PseudoCliSnapshot:
    """An out-of-window decision can finish before the first navigation."""
    from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot

    title = "【当前界面】待机中"
    body = "[待机中 · 等待新来信或下次大厅巡检]"
    return PseudoCliSnapshot(
        "idle",
        now,
        title,
        body,
        "当前没有活动界面。",
        {},
        f"{title}\n{body}",
        "",
        None,
        0,
        False,
        False,
        0,
        ("待机",),
    )


def _context_text(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> str:
    """Render ordered model input. Image labels already precede each binary part."""
    blocks: list[str] = []
    for message in messages:
        role = message["role"]
        if "tool_call_id" in message:
            role += f" · {message['tool_call_id']}"
        content = message.get("content")
        if isinstance(content, list):
            content = "\n".join(part["text"] for part in content if part["type"] == "text")
        lines = [f"【{role}】"]
        if content is not None:
            lines.append(content)
        if "tool_calls" in message:
            lines.append(json.dumps(message["tool_calls"], ensure_ascii=False))
        blocks.append("\n".join(lines))
    if tools:
        blocks.append("【tools】\n" + json.dumps(tools, ensure_ascii=False))
    return "\n\n".join(blocks)


def _preview(request: OrganRequest, overrides: Mapping[str, Template]) -> str:
    """Offline and scripted organs receive the un-routed request directly."""
    messages, _, _ = render_messages(request, overrides)
    images = request.vision_images
    if images and request.vision_layout is None:
        messages = assemble_image_messages(
            messages,
            *(
                {"type": "text", "text": image.label(i, len(images))}
                for i, image in enumerate(images, 1)
            ),
        )
    if request.tools:
        messages.extend(encode_tool_history(request.tool_history))
    return _context_text(messages, encode_tools(request.tools))


def model_context_text(request: OrganRequest, prompts: PromptStore | None = None) -> str:
    """Resolve an offline request without making a model call."""
    return _preview(request, prompts.snapshot() if prompts is not None else {})


class DispatchRecorder:
    """Bind every attempted route to its origin, publishing only the final attempt."""

    def __init__(self, host: Heartbeat) -> None:
        self._host = host
        self._issued = 0
        self._retired = 0
        self._published: RequestOrigin | None = None
        self._images: dict[str, VisionImage] = {}
        self._selected: tuple[SelectedImage, ...] = ()

    def clear(self) -> None:
        """Retire the bytes and prevent a late result from restoring cleared text."""
        self._retired = self._issued
        self._discard_snapshot()

    def _discard_snapshot(self) -> None:
        self._published = None
        self._images.clear()
        self._selected = ()

    def _allowed(self, origin: RequestOrigin) -> bool:
        host = self._host
        if origin.space is not None:
            return origin.space.allows(host._conversation.qzone)
        return origin.key is None or host._navigation.allows(origin.key)

    def available(self, origin: RequestOrigin) -> bool:
        """Revalidate the original access without looking up any remembered material."""
        if origin.serial and origin is not self._published:
            return False
        if self._allowed(origin):
            return True
        self._discard_snapshot()
        return False

    async def _verify(self, origin: RequestOrigin) -> bool:
        """Recheck the exact submitted sources before either monitor read."""
        from .vision_selection import visible_images

        if not self.available(origin):
            return False
        selected = self._selected
        if not selected:
            return True
        conversation = self._host._conversation
        store = conversation.inbox_store
        visible = (
            await asyncio.to_thread(
                visible_images, store, origin.key, selected, conversation.inbox_media
            )
            if store is not None and origin.key is not None
            else ()
        )
        if not self.available(origin):
            return False
        if len(visible) == len(selected):
            return True
        self._discard_snapshot()
        return False

    def image(self, image_ref: str) -> VisionImage | None:
        """Look up an opaque handle only on the current authenticated snapshot."""
        current = self._host.pseudo_cli_snapshot()
        if current is None or current.request is None or current.request is not self._published:
            return None
        return self._images.get(image_ref)

    def prepare(
        self, request: OrganRequest, *, target_key: ConversationKey | None = None
    ) -> Callable[[DispatchStatus], None] | None:
        """Freeze provenance before admission. The organ provides the final resolved parts."""
        host = self._host
        page = host.pseudo_cli_snapshot()
        task = request.context.get("task")
        turn = host._conversation.recall.status if task == "plan" else None
        previous_count = len(turn.dispatches) if turn is not None else 0
        key = target_key
        space = None
        current_window = None
        if task == "initiative_plan":
            from aureus.heartbeat.social_observer import social_scope

            job = host._thought.initiative if host._thought else None
            if job is None or job.destination is None:
                return None
            key = social_scope(job.destination)
            source = f"主动联系 / {key.platform} / {job.display_name or key.recipient_id}"

            def same_job() -> bool:
                return host._thought is not None and host._thought.initiative is job

            current_window = same_job
        elif task == "qzone_visit":
            platform = host._conversation.qzone
            if platform is None:
                return None
            generation = platform._visit_generation
            space = _SpaceAccess(
                platform.qq.account_id,
                platform.config.allowed_friend_account_ids,
                platform._can_read(),
                platform._can_write("post"),
                platform._can_write("comment"),
            )

            def same_visit() -> bool:
                return (
                    host._conversation.qzone is platform
                    and platform._visit_generation == generation
                )

            current_window = same_visit
            source = "QQ / QQ 空间"
            if page and page.page_kind == "qzone":
                source += f" · 第 {page.page_index + 1} 页"
        elif key is not None:
            source = f"{key.platform} / {key.recipient_id}"
            current_window = host._navigation.window_check()
        elif page is not None:
            source = " / ".join(page.layers) or page.title_bar
            if page.mode == "in_conversation":
                entry = host._navigation.current
                if entry is None:
                    return None
                key = entry.key
                source += f" · 第 {page.page_index + 1} 页"
            current_window = host._navigation.window_check()
        else:
            return None
        self._issued += 1
        serial = self._issued
        started = host._clock.now()
        overrides = host._prompts.snapshot() if host._prompts is not None else {}
        text: str | None = None
        images: tuple[VisionImage, ...] = ()

        def observe(
            messages: list[dict[str, Any]],
            tools: list[dict[str, Any]] | None,
            submitted: tuple[VisionImage, ...],
        ) -> None:
            nonlocal text, images, started
            started = host._clock.now()
            text = _context_text(messages, tools)
            images = submitted

        request.observe_dispatch = observe

        def publish(status: DispatchStatus) -> None:
            if serial <= self._retired:
                return
            self._retired = serial
            if current_window is not None and not current_window():
                return
            refs = tuple(
                RequestImage(
                    i,
                    image.label(i, len(images)),
                    image.mime,
                    token_hex(16),
                    image.tier,
                    image.width or None,
                    image.height or None,
                )
                for i, image in enumerate(images, 1)
            )
            dispatches = (
                turn.dispatches
                if text is not None and turn is not None and len(turn.dispatches) > previous_count
                else []
            )
            origin = RequestOrigin(
                source,
                started,
                status,
                key,
                refs,
                serial,
                space,
                dispatches,
                dispatched=text is not None,
                verify=self._verify
                if any(image.location is not None for image in images)
                else None,
            )
            if not self._allowed(origin):
                return
            from .inline_vision import submitted_selection

            # A retry may have removed or downscaled images. Keep only the final
            # bytes, paired with their original attachment witnesses.
            sources = {item.location: item for item in submitted_selection(request)}
            selected = []
            for image in images:
                if image.location is None:
                    continue
                witness = sources.get(image.location)
                if witness is None or witness.image.record_id != image.record_id:
                    return
                selected.append(replace(witness, image=image))
            current = host.pseudo_cli_snapshot() or idle_snapshot(started)
            body = _preview(request, overrides) if text is None else text
            self._images = {ref.image_ref: item for ref, item in zip(refs, images, strict=True)}
            self._selected = tuple(selected)
            self._published = origin
            host.set_pseudo_cli_snapshot(replace(current, model_context_text=body, request=origin))

        return publish
