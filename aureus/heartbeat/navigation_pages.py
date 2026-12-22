"""Project local and platform conversation pages for the Planner."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from aureus.heartbeat.chat_history import CHAT_EVENTS, record_route
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.planner_tool_catalog import PlannerTool
from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot, ViewportPage, render_conversation_cli
from aureus.timeline import TimelineQuery, TimelineRecord

if TYPE_CHECKING:
    from aureus.heartbeat.heartbeat_navigation import PlannerNavigation


class NavigationPages:
    """Read and render pages for the current foreground window."""

    def __init__(self, navigation: PlannerNavigation) -> None:
        self.navigation = navigation
        self.host = navigation.host
        self.title = ""
        self.tools: tuple[PlannerTool, ...] = ()

    async def conversation_page(
        self, key: ConversationKey, *, through_id: int | None = None
    ) -> ViewportPage:
        """Project original messages with the anchor fixed when leaving the latest page."""
        count = self.host._config.viewport_page_size
        if key.kind != "local":
            rows, older = await asyncio.to_thread(
                self.host._conversation.chat_history.inbox_page,
                key,
                self.navigation.page_anchor,
                count,
            )
            return ViewportPage(
                self.navigation.current.display_name
                if self.navigation.current
                else key.recipient_id,
                self.navigation.page_index,
                None,
                older,
                self.navigation.page_index > 0,
                self.navigation.pending_newer_count,
                self.navigation.last_scroll_note,
                tuple(rows),
            )
        limit = (self.navigation.page_index + 1) * count
        # D453 keeps queued owner overflow out of this batch's local viewport.
        before = self.navigation.page_anchor
        if not self.navigation.page_index and through_id is not None:
            before = through_id + 1
        newest: list[TimelineRecord] = []
        while len(newest) <= limit:
            records = await self.host._timeline.async_query(
                TimelineQuery(
                    event_types=CHAT_EVENTS,
                    metadata={"channel": key.platform},
                    latest=True,
                    limit=limit + 1,
                    before_id=before,
                )
            )
            page = await self.host._conversation.chat_history.project_many(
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
        end = max(0, len(rows) - count * self.navigation.page_index)
        start = max(0, end - count)
        scope = (
            self.navigation.current.display_name if self.navigation.current else key.recipient_id
        )
        return ViewportPage(
            scope,
            self.navigation.page_index,
            None,
            start > 0,
            self.navigation.page_index > 0,
            self.navigation.pending_newer_count,
            self.navigation.last_scroll_note,
            tuple(rows[start:end]),
        )

    def render_page(
        self,
        page: ViewportPage,
        title: str,
        tools: tuple[PlannerTool, ...],
        *,
        reset_context: bool = False,
    ) -> PseudoCliSnapshot:
        """Publish the conversation screen with the tools available to this round."""
        self.title = title
        self.tools = tools
        snapshot = render_conversation_cli(
            title,
            page,
            self.group_tools(tools),
            self.host._clock.now(),
            platform=self.navigation.current.key.platform
            if self.navigation.current is not None
            else None,
            user_name=self.host._identity.user.name,
            timezone=self.host._timezone,
        )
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
