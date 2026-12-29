"""Bind the active interaction page, its evidence and its controls to one planning round."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import tzinfo
from typing import TYPE_CHECKING

from aureus.common.prompt_text import PromptRuns
from aureus.heartbeat.context_templates import NEW_MESSAGES
from aureus.heartbeat.dialogue_format import (
    DialoguePage,
    DialogueText,
    _dialogue_line,
    qq_record_author,
)
from aureus.heartbeat.image_tool_handles import image_label
from aureus.heartbeat.inbox_projection import record_source_kind, reply_handle
from aureus.heartbeat.prompt_sources import _rewrite
from aureus.heartbeat.tool_result_store import HistoryToolText, PageToolText

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_round import _ReplyJob
    from aureus.heartbeat.planner_budget import PlannerBudget
    from aureus.heartbeat.planner_tool_catalog import PlannerTool
    from aureus.heartbeat.planning import Plan
    from aureus.heartbeat.planning_permissions import PlanningPermissions
    from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot, ViewportPage
    from aureus.organs import OrganRequest
    from aureus.timeline import TimelineRecord


class ViewedPage(HistoryToolText, PageToolText):
    """A successful navigation result. Retain the identity of the page it supplied."""

    page: object

    def __new__(cls, content: str, page: object) -> ViewedPage:
        """Keep the observation even when a later tool replaces the page."""
        result = super().__new__(cls, content)
        result.page = page
        return result


def current_page_request(
    request: OrganRequest, original: str, screen: str, current: object
) -> OrganRequest:
    """Preserve native pairs. Only the matching observation can point to the current page."""
    history = []
    for exchange in request.tool_history:
        results = []
        for result in exchange.results:
            value = result.content
            if isinstance(value, ViewedPage):
                content = (
                    "已打开页面，内容见当前页面信息。"
                    if value.page is current
                    else f"[历史页面，仅供回顾]\n{value}"
                )
                result = replace(result, content=HistoryToolText(content))
            results.append(result)
        history.append(replace(exchange, results=tuple(results)))
    prompt = (
        request.prompt if original is screen else _rewrite(request.prompt, {id(original): screen})
    )
    return replace(request, prompt=prompt, tool_history=tuple(history))


def _data_key(record: TimelineRecord) -> tuple[str, int]:
    return record_source_kind(record), record.id


class ConversationPage:
    """The request template keeps the opening screen. The round owns the current one."""

    def __init__(
        self,
        job: _ReplyJob,
        permissions: PlanningPermissions,
        timezone: tzinfo | None,
        visible_tools: tuple[PlannerTool, ...],
        judgment: str,
        *,
        fresh: bool,
    ) -> None:
        self.job = job
        self.permissions = permissions
        self.timezone = timezone
        self.judgment = judgment
        self.incoming = (
            {_data_key(row) for row in job.messages if row.event_type == "message"}
            if fresh
            else set()
        )
        self.screen = ""
        self._page = job.viewport_page
        if self._page is not None and job.viewport_render:
            snapshot = job.viewport_render(self._page, job.navigation_title, visible_tools)
            if job.viewport is not None:
                job.viewport.snapshot = snapshot
                job.viewport.page = self._page
            self.screen = self._render(self._page, snapshot)
        self._current = self.screen

    def _render(
        self, page: ViewportPage, snapshot: PseudoCliSnapshot, *, compact: bool = False
    ) -> DialoguePage:
        job = self.job
        rows = page.messages
        controls = self.permissions
        slots = job.reply_targets
        if compact:
            handles = (
                slots.keys()
                if slots
                else {row.id for row in job.messages if row.metadata.get("channel") == "web"}
            )
            rows = tuple(row for row in rows if reply_handle(row) in handles) or rows[-2:]
        visible = {_data_key(row) for row in rows}
        lines = [snapshot.title_bar]
        if compact and len(rows) < len(page.messages):
            lines.append("【仅保留本轮或最近消息】")
        lines.append("[页面内容]")
        if not rows:
            lines.append("当前页没有消息。")

        def message(row: TimelineRecord, label: str) -> str:
            line = _dialogue_line(row, job.user_name, self.timezone)
            if controls.options.image_recall:
                label = (label + " " + image_label(row)).rstrip()
            original = DialogueText(PromptRuns.combine((label, " ", line)), [row], [f"{label} "])
            if _data_key(row) in self.incoming and reply_handle(row) > 0:
                return NEW_MESSAGES.fill(messages=original)
            return original

        for row in rows:
            lines.append(message(row, f"[来信编号 m{reply_handle(row)}]"))
        supplements, notices = [], []
        for row in job.messages:
            if _data_key(row) in visible or row.id <= 0 or row.event_type == "conversation_opened":
                continue
            handle = reply_handle(row)
            if handle < 0:
                notices.append(row)
            elif handle in slots or row.metadata.get("channel") == "web":
                supplements.append(row)
        for label, records in (("本轮未在当前页显示的来信", supplements), ("本轮通知", notices)):
            if records:
                lines.append(f"[{label}]")
                for row in records:
                    lines.append(message(row, f"候选记录 {reply_handle(row)}"))
        lines.append(f"[页面状态] {snapshot.status_bar}")
        native = controls.native
        if native and (guide := native.target_guide(plus_one=controls.plus_one)):
            lines.append(guide)
        if slots:
            identifiers = "、".join(map(str, slots))
            lines.append(
                f"[本轮可回复的消息] 本轮来信记录序号：{identifiers}。"
                "本轮可回复的 target_record_id 限以上编号（按到达顺序），通知保留负号。"
            )
        elif self.judgment:
            identifiers = "、".join(str(reply_handle(row)) for row in job.messages)
            lines.append(f"本轮来信记录序号：{identifiers}。")
        return DialoguePage(lines)

    def compact(self) -> str:
        """Render a reduction without publishing it as the actual live window."""
        viewport = self.job.viewport
        if viewport is None or self._page is None:
            return self._current
        return self._render(self._page, viewport.snapshot, compact=True)

    def refresh(self, request: OrganRequest, budget: PlannerBudget) -> OrganRequest:
        """Rebind the screen and budget to the latest successful navigation."""
        viewport = self.job.viewport
        if viewport is None or viewport.page is None or not self.screen:
            return request
        if self._page is not viewport.page:
            self._page = viewport.page
            viewport.scrolled = True
            self._current = self._render(viewport.page, viewport.snapshot)
            budget.set_screen(self._current, self.compact)
        return current_page_request(request, self.screen, self._current, viewport.page)


def reply_page(
    job: _ReplyJob, plan: Plan, timezone: tzinfo | None
) -> str | Sequence[TimelineRecord]:
    """Supply the last validated page without Planner controls, plus an off-page original."""
    if job.viewport is None:
        return job.messages
    snapshot = job.viewport.snapshot
    page = job.viewport.page
    records = list(page.messages) if page else []
    displayed = {_data_key(row): row for row in records}
    lines = [
        snapshot.title_bar,
        "[页面内容]",
        snapshot.body_text or "当前页没有消息。",
        f"[页面状态] 第 {snapshot.page_index + 1} 页",
    ]
    locked = plan.target_record_id is not None or (
        job.target_candidates
        and {reply_handle(row) for row in job.messages} != job.reply_targets.keys()
    )
    targets = []
    for row in job.messages:
        if row.event_type == "conversation_opened":
            continue
        handle = reply_handle(row)
        if plan.target_record_id is not None and handle != plan.target_record_id:
            continue
        reference = f"[来信编号 m{handle}]"
        line = _dialogue_line(row, job.user_name, timezone)
        same = displayed.get(_data_key(row)) == row and f"{reference} {line}" in snapshot.body_text
        if same and not locked:
            continue
        if not same:
            records.append(row)
        author = qq_record_author(row) if row.metadata.get("channel") == "qq" else job.user_name
        content = reference if same else PromptRuns.combine((f"[页外原文] {reference} ", line))
        targets.append(PromptRuns.combine((f"- {author}：", content)))
    if targets:
        lines.extend(("[本轮锁定回复的目标消息]", *targets))
    return DialogueText(PromptRuns.combine(lines, "\n"), records)
