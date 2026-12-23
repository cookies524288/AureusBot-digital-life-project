"""Project local and platform conversation pages for the Planner."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from aureus.attention.focus_memory import focus_record_key
from aureus.heartbeat.chat_history import CHAT_EVENTS, record_route
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.planner_tool_catalog import PlannerTool
from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot, ViewportPage, render_conversation_cli
from aureus.heartbeat.tool_result_store import HistoryToolText
from aureus.organs.topology import resolve_task_organ
from aureus.timeline import TimelineQuery, TimelineRecord
from aureus.timeline.focus_memory import FocusItemKey

if TYPE_CHECKING:
    from aureus.heartbeat.heartbeat_navigation import PlannerNavigation


logger = logging.getLogger(__name__)


class NavigationPages:
    """Read and render pages for the current foreground window."""

    def __init__(self, navigation: PlannerNavigation) -> None:
        self.navigation = navigation
        self.host = navigation.host
        self.page_anchor: int | None = None
        self._platform_anchors: list[int] = []
        self.page_index = 0
        self.page_hops = 0
        self.pending_newer_count = 0
        self.last_scroll_note: str | None = None
        self._focus_review_ids: set[FocusItemKey] = set()
        self.title = ""
        self.tools: tuple[PlannerTool, ...] = ()

    def reset(self) -> None:
        """Discard the previous position, anchors and notices."""
        self.page_index = self.page_hops = self.pending_newer_count = 0
        self.page_anchor = None
        self._platform_anchors.clear()
        self.last_scroll_note = None

    def begin_round(self) -> None:
        """Reset the page budget for the new Planner turn."""
        self.page_hops = 0

    async def scroll(self, direction: str) -> str:
        """Return the new screen directly to the same Planner turn."""
        result = await self.navigate_page(direction)
        return result if isinstance(result, str) else HistoryToolText(result[1].full_screen_text)

    async def navigate_page(
        self, direction: str, *, current: Callable[[], bool] | None = None
    ) -> tuple[ViewportPage, PseudoCliSnapshot] | str:
        """Move within this Planner turn and publish one screen."""
        if current is None:
            current = self.navigation.window_check()
        if (
            not current()
            or self.navigation.current is None
            or not self.navigation._can_act()
            or not self.navigation.allows(self.navigation.current.key)
        ):
            return "当前会话不可用。"
        if self.page_hops >= self.host._config.viewport_max_page_hops:
            return "本轮翻页次数已到上限。"
        key = self.navigation.current.key
        old = await self.conversation_page(key) if direction == "older" else None
        if not current() or not self.navigation._can_act() or not self.navigation.allows(key):
            return "当前会话不可用。"
        self.page_hops += 1
        if old is not None and old.has_older:
            if key.kind != "local":
                self._platform_anchors[self.page_index :] = [old.messages[0].id]
                self.page_anchor = old.messages[0].id
            elif self.page_index == 0:
                self.page_anchor = old.messages[-1].id + 1
            self.page_index += 1
            self.last_scroll_note = "已翻到更早一页"
        elif direction == "older":
            self.last_scroll_note = "已到最早消息"
        else:
            self.page_index = 0 if direction == "latest" else max(0, self.page_index - 1)
            if self.page_index == 0:
                self.page_anchor = None
                self.pending_newer_count = 0
            elif key.kind != "local":
                self.page_anchor = self._platform_anchors[self.page_index - 1]
            self.last_scroll_note = "已回到最新页" if not self.page_index else "已翻到较新一页"
        page = await self.conversation_page(key)
        if not current() or not self.navigation._can_act() or not self.navigation.allows(key):
            return "当前会话不可用。"
        self.review_page(page)
        return page, self.render_page(page, self.title, self.tools)

    def review_page(self, page: ViewportPage) -> None:
        """Schedule focus selection outside the main thought slot."""
        host = self.host
        available = host._available_organs
        if (
            not page.messages
            or not self.navigation._can_act()
            or resolve_task_organ("focus", "working_memory_focus", available) not in available
        ):
            return

        records = tuple(
            record
            for record in page.messages
            if focus_record_key(record) not in self._focus_review_ids
        )
        record_ids = tuple(focus_record_key(record) for record in records)
        if not record_ids:
            return
        self._focus_review_ids.update(record_ids)
        current = self.navigation.window_check()

        async def review() -> None:
            try:
                await self.navigation.focus_memory.select_page(
                    records,
                    scope_label=page.scope_label,
                    user_name=host.identity.user.name,
                    timezone=self.navigation.timezone,
                    preference=host._current_strategy().model_preference,
                    now=self.navigation.clock.now(),
                    call=host._call_organ,
                    current=current,
                )
            except Exception:
                logger.exception("focus 当前页审阅失败")
                return
            if current():
                host._publish_pseudo_cli_change()

        task = asyncio.create_task(review(), name="aureus-focus-page")
        host._focus_tasks.add(task)

        def finished(completed: asyncio.Task[None]) -> None:
            host._focus_tasks.discard(completed)
            self._focus_review_ids.difference_update(record_ids)
            if completed.cancelled():
                return
            error = completed.exception()
            if error is not None:
                logger.error("focus 审阅后台任务失败", exc_info=error)

        task.add_done_callback(finished)

    async def conversation_page(
        self, key: ConversationKey, *, through_id: int | None = None
    ) -> ViewportPage:
        """Project original messages with the anchor fixed when leaving the latest page."""
        count = self.host._config.viewport_page_size
        if key.kind != "local":
            rows, older = await asyncio.to_thread(
                self.navigation.conversation.chat_history.inbox_page,
                key,
                self.page_anchor,
                count,
            )
            return ViewportPage(
                self.navigation.current.display_name
                if self.navigation.current
                else key.recipient_id,
                self.page_index,
                None,
                older,
                self.page_index > 0,
                self.pending_newer_count,
                self.last_scroll_note,
                tuple(rows),
            )
        limit = (self.page_index + 1) * count
        # D453 keeps queued owner overflow out of this batch's local viewport.
        before = self.page_anchor
        if not self.page_index and through_id is not None:
            before = through_id + 1
        newest: list[TimelineRecord] = []
        while len(newest) <= limit:
            records = await self.navigation.timeline.async_query(
                TimelineQuery(
                    event_types=CHAT_EVENTS,
                    metadata={"channel": key.platform},
                    latest=True,
                    limit=limit + 1,
                    before_id=before,
                )
            )
            page = await self.navigation.conversation.chat_history.project_many(
                [row for row in records if record_route(row) is None]
            )
            for projected in reversed(page):
                if projected.event_type == EVENT_MESSAGE:
                    newest.append(projected)
                    if len(newest) > limit:
                        break
            if len(records) <= limit:
                break
            before = records[0].id
        rows = list(reversed(newest))
        end = max(0, len(rows) - count * self.page_index)
        start = max(0, end - count)
        scope = (
            self.navigation.current.display_name if self.navigation.current else key.recipient_id
        )
        return ViewportPage(
            scope,
            self.page_index,
            None,
            start > 0,
            self.page_index > 0,
            self.pending_newer_count,
            self.last_scroll_note,
            tuple(rows[start:end]),
        )

    def render_page(
        self,
        page: ViewportPage,
        title: str,
        tools: tuple[PlannerTool, ...],
        *,
        reset_context: bool = False,
        current: Callable[[], bool] | None = None,
    ) -> PseudoCliSnapshot:
        """Publish the conversation screen with the tools available to this round."""
        snapshot = render_conversation_cli(
            title,
            page,
            self.group_tools(tools),
            self.navigation.clock.now(),
            platform=self.navigation.current.key.platform
            if self.navigation.current is not None
            else None,
            user_name=self.host.identity.user.name,
            timezone=self.navigation.timezone,
        )
        if current is not None and not current():
            return snapshot
        self.title = title
        self.tools = tools
        previous = self.host.pseudo_cli_snapshot()
        if not reset_context and previous is not None:
            snapshot = snapshot.with_request_from(previous)
        self.host.set_pseudo_cli_snapshot(snapshot)
        return snapshot

    @staticmethod
    def group_tools(tools: tuple[PlannerTool, ...]) -> dict[str, list[dict[str, str]]]:
        """Group the current tool definitions by category."""
        groups: dict[str, list[dict[str, str]]] = {}
        for tool in tools:
            groups.setdefault(tool.category, []).append(
                {"name": tool.name, "description": tool.brief or tool.description}
            )
        return groups
