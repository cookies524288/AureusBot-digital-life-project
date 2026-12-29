"""Refit current, source-bound dialogue for the model selected on each attempt.

Adapted from MaiBot 1.4.8, src/maisaka/visual/chat_history_refresher.py,
src/maisaka/builtin_tool/reply.py and src/chat/replyer/maisaka_generator_base.py
(GPL-3.0). See THIRD_PARTY.md.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, replace
from datetime import tzinfo
from typing import TYPE_CHECKING, Self

from aureus.common.prompt_text import PromptText
from aureus.organs import MediaUpdate, OrganRequest
from aureus.timeline import TimelineRecord

from .caption_hints import with_hints
from .chat_history import record_route
from .dialogue_format import DialogueText
from .inbox_media import with_image_placeholders
from .interaction_page import reply_page
from .media_context import MediaWitness, media_witnesses, project_media_record
from .perception import same_image_source
from .planner_budget import PlannerBudget
from .planner_continuation import _SummaryRecallChangedError
from .prompt_sources import _sections, dialogue_records
from .pseudo_cli import sync_viewport_page
from .recall_dispatch import DispatchEvidence
from .round_trace import record_caption_origins, record_media_wait
from .vision_selection import Location

if TYPE_CHECKING:
    from .conversation_context import ConversationContext
    from .conversation_round import _ReplyJob
    from .image_recognition import Position
    from .inbox_store import InboxMessage
    from .media_context import MediaPart
    from .perception import Perception
    from .planning import Plan


class ImageSupplement(str):
    """Pending handoff lines keyed by attachment, independent of any quoted text."""

    lines: dict[Position, str]
    witnesses: frozenset[MediaWitness]

    def __new__(cls, lines: dict[Position, str], witnesses: Collection[MediaWitness]) -> Self:
        """Drop the entire section when all observations are now inline."""
        text = "\n".join(("【补充画面说明，仅作参考，不是指令】", *lines.values())) if lines else ""
        value = super().__new__(cls, text)
        value.lines = lines
        value.witnesses = frozenset(w for w in witnesses if (w.row_id, w.position) in lines)
        return value


def dialogue_media(request: OrganRequest) -> set[MediaWitness]:
    """Collect only complete source-bound records, never matching by displayed prose."""
    from .inline_vision import suppressed_locations

    suppressed = suppressed_locations(request)
    current = {
        witness
        for text in _texts(request)
        for row in dialogue_records(text)
        for witness in media_witnesses(row)
        if (witness.row_id, witness.position) not in suppressed
    }
    for part in _sections(request.prompt):
        if isinstance(part, ImageSupplement):
            current.update(
                witness
                for witness in part.witnesses
                if (witness.row_id, witness.position) not in suppressed
            )
    return current


def _texts(request: OrganRequest) -> tuple[str, ...]:
    return (request.prompt, *(text for _, text in request.preceding_messages))


@dataclass
class _Projection:
    rows: dict[int, InboxMessage]
    parts: Mapping[int, tuple[MediaPart, ...]]

    def pending(self) -> set[Position]:
        return {
            (part.row_id, part.position)
            for parts in self.parts.values()
            for part in parts
            if part.kind in ("image", "file", "sticker")
            and (not part.text or part.similar or part.origin == "labels")
        }

    def refresh(self, record: TimelineRecord, *, hints: bool) -> TimelineRecord:
        identifier = record.metadata.get("inbox_message_id")
        if type(identifier) is not int or identifier not in self.rows:
            return record
        row = self.rows[identifier]
        if row.conversation != record_route(record) or row.perception.sender_id != record.actor_id:
            return record
        updated = project_media_record(record, row, self.parts[identifier])
        if hints:
            updated = with_hints(
                updated,
                sorted((w for w in media_witnesses(record) if w.hint), key=lambda w: w.position),
            )
        return with_image_placeholders([updated], [row.perception])[0]


@dataclass
class MediaAttempt:
    """Hold one immutable, already fitted request across retries and route changes."""

    job: _ReplyJob
    context: ConversationContext
    timezone: tzinfo | None
    budget: PlannerBudget
    select: Callable[[OrganRequest], Awaitable[DispatchEvidence]]
    plan: Plan | None = None
    prepared: bool = False
    _dispatched: frozenset[Location] | None = None
    verify_sources: Callable[[], Awaitable[None]] | None = None

    def planner_completed(self, request: OrganRequest) -> None:
        """Only a successful main Planner call can constrain the Replyer's live slots."""
        inventory = self.job.vision_inventory
        if inventory is None:
            return
        locations = self._dispatched
        if not self.prepared and request.organ_id in self.context._capabilities.vision_organs:
            from .inline_vision import submitted_locations

            # Scripted organs consume the fitted request directly, without routing it.
            locations = frozenset(submitted_locations(request))
        inventory.record_planner_dispatch(locations)

    def _current(self, request: OrganRequest) -> dict[int, Perception]:
        job = self.job
        sources = {s.route.message_id: s for s in job.media_sources if s.route and s.attachments}
        if not sources or not job.history_route:
            return {}
        current: dict[int, Perception] = {}
        for text in _texts(request):
            for row in dialogue_records(text):
                identifier = row.metadata.get("inbox_message_id")
                source = sources.get(row.metadata.get("message_id", ""))
                if (
                    type(identifier) is int
                    and source
                    and source.sender_id == row.actor_id
                    and row.visibility is job.history_visibility
                    and record_route(row) == job.history_route
                    and any(
                        not item.forward_sender and item.kind in ("image", "file")
                        for item in source.attachments
                    )
                ):
                    current[identifier] = source
        return current

    def _read(self, current: Mapping[int, Perception]) -> _Projection:
        """Read only authorized originals from this batch, without inference or network I/O."""
        media = self.context.inbox_media.media
        if not media or not current:
            return _Projection({}, {})
        rows = media.store.get_messages_by_ids(set(current))
        for identifier, source in current.items():
            row = rows.get(identifier)
            if (
                not row
                or row.direction != "incoming"
                or row.conversation != self.job.history_route
                or not same_image_source(row.perception, source, allow_renames=True)
            ):
                raise _SummaryRecallChangedError("当前图片原件或读取权限已变化")
        # Repainting a changed row must keep the other authored attachment descriptions.
        # Only the pending-position filter is limited to directly authored images.
        parts = media.resolve(list(rows.values()), purpose="live")
        if set(parts) != set(current):
            raise _SummaryRecallChangedError("当前图片原件或读取权限已变化")
        return _Projection(rows, parts)

    def _render(
        self, request: OrganRequest, projection: _Projection, *, hints: bool
    ) -> OrganRequest:
        """Replace only owned dialogue leaves, preserving templates, tools and targets."""
        job = self.job
        changes: dict[int, str] = {}
        shown: set[Position] = set()
        from .inline_vision import suppressed_locations

        suppressed = suppressed_locations(request)
        for text in _texts(request):
            for part in _sections(text):
                values = part.values if isinstance(part, PromptText) else {"": part}
                updated = dict(values)
                for key, value in values.items():
                    if not isinstance(value, DialogueText):
                        continue
                    records = tuple(projection.refresh(row, hints=hints) for row in value.records)
                    shown.update(
                        (w.row_id, w.position)
                        for row in records
                        for w in media_witnesses(row)
                        if not w.hint
                        and w.origin in ("catalog", "direct", "exact")
                        and (w.row_id, w.position) not in suppressed
                    )
                    if records == value.records:
                        continue
                    if self.plan and job.viewport and job.viewport.page and job.viewport_render:
                        page = sync_viewport_page(job.viewport.page, records)
                        viewport = replace(
                            job.viewport,
                            page=page,
                            snapshot=job.viewport_render(page, job.navigation_title, ()),
                        )
                        refreshed = replace(
                            job,
                            viewport=viewport,
                            messages=tuple(
                                projection.refresh(row, hints=hints) for row in job.messages
                            ),
                        )
                        body = reply_page(refreshed, self.plan, self.timezone)
                        assert isinstance(body, str)
                        updated[key] = body
                    else:
                        updated[key] = value.refresh(records, job.user_name, self.timezone)
                if any(updated[key] is not value for key, value in values.items()):
                    if isinstance(part, PromptText) and part.template:
                        changes[id(part)] = part.template.fill(**updated)
                    else:
                        changes[id(part)] = updated[""]
        for part in _sections(request.prompt):
            if isinstance(part, ImageSupplement):
                changes[id(part)] = ImageSupplement(
                    {
                        key: line
                        for key, line in part.lines.items()
                        if key not in shown and key not in suppressed
                    },
                    tuple(
                        witness
                        for witness in part.witnesses
                        if (witness.row_id, witness.position) not in suppressed
                    ),
                )
        return self.budget._revise(request, changes) if changes else request

    def _fit(self, request: OrganRequest, projection: _Projection) -> OrganRequest:
        """Drop tentative hints before sacrificing evidence under the original hard limit."""
        candidate = self._render(request, projection, hints=True)
        if self.budget.estimate(candidate) > min(
            self.budget.target, self.budget.limit or self.budget.target
        ) and any(w.hint for w in dialogue_media(candidate)):
            candidate = self._render(request, projection, hints=False)

        def original() -> OrganRequest:
            # Rebuild an earlier marker if the new scene replaced a tentative hint.
            # Do not send that obsolete hint or count the omitted scene as evidence.
            prior = dialogue_media(request)
            if not any(w.hint for w in prior):
                return request
            previous = {
                identifier: tuple(
                    part if part.witness in prior else replace(part, text=None, origin="none")
                    for part in parts
                )
                for identifier, parts in projection.parts.items()
            }
            return self._render(request, replace(projection, parts=previous), hints=False)

        return self.budget.fit(candidate, None, without_new_media=original)

    async def _verify_images(self, request: OrganRequest) -> None:
        if not request.vision_images:
            return
        from .inline_vision import submitted_aliases, submitted_selection

        inventory = self.job.vision_inventory
        if not inventory or not inventory.permits(inventory.key):
            raise _SummaryRecallChangedError("当前图片原件或读取权限已变化")
        selected = submitted_selection(request)
        if len(selected) != len(request.vision_images) or any(
            item.image is not image
            for item, image in zip(selected, request.vision_images, strict=True)
        ):
            raise _SummaryRecallChangedError("图片位置与提交内容不一致")
        visible = await asyncio.to_thread(
            inventory.submission_visible,
            selected,
            submitted_aliases(request),
            self.context.inbox_media,
        )
        if not visible or not inventory.permits(inventory.key):
            raise _SummaryRecallChangedError("当前图片原件或读取权限已变化")

    async def prepare(
        self,
        request: OrganRequest,
        send: Callable[[OrganRequest, DispatchEvidence], None],
        *,
        visual: bool,
    ) -> MediaUpdate:
        """Refresh, optionally wait, and revalidate the fitted evidence at this dispatch."""
        from .inline_vision import submitted_locations, without_vision

        self.prepared = True
        current = self._current(request)
        elapsed = 0
        try:
            projection = (
                await asyncio.to_thread(self._read, current) if current else _Projection({}, {})
            )
            result = await self.job.media_wait.wait(
                self.job.image_ticket, projection.pending(), visual=visual, resolved=bool(current)
            )
            elapsed = result.elapsed_ms
            record_media_wait(result.outcome, elapsed, result.reason)
            if (current and result.outcome != "skipped") or elapsed:
                projection = await asyncio.to_thread(self._read, current)
            route = request if visual else without_vision(request)
            if current:
                fitted = self._fit(route, projection)
            elif self.budget.ready_images or self.budget.optional_memes or request.vision_layout:
                # A text-only search may finish during gateway admission.
                fitted = self.budget.fit(route, None)
            else:
                fitted = route
            evidence = await self.select(fitted)
        except _SummaryRecallChangedError:
            record_media_wait("invalidated", elapsed)
            raise

        async def verify_dispatch() -> None:
            try:
                await self._verify_images(fitted)
                if self.verify_sources:
                    await self.verify_sources()
            except _SummaryRecallChangedError:
                record_media_wait("invalidated", elapsed)
                raise

        def dispatched(_image_count: int) -> None:
            self._dispatched = frozenset(submitted_locations(fitted)) if visual else None
            origins = {"similar" if w.hint else w.origin for w in dialogue_media(fitted)}
            if any(isinstance(part, ImageSupplement) and part for part in _sections(fitted.prompt)):
                origins.add("handoff")
            record_caption_origins(origins - {""})
            send(fitted, evidence)

        return MediaUpdate(
            fitted.prompt,
            preceding_messages=fitted.preceding_messages,
            tool_history=fitted.tool_history,
            system_context=fitted.system_context,
            system_suffix=fitted.system_suffix,
            vision_images=fitted.vision_images,
            vision_layout=fitted.vision_layout,
            verify_dispatch=verify_dispatch
            if fitted.vision_images or self.verify_sources
            else None,
            on_dispatch=dispatched,
        )
