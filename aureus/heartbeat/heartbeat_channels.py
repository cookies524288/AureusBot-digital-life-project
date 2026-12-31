"""渠道接线、收件箱入口与能力更新（D312）。"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, Literal

from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import WriteGateTimeoutError
from aureus.common.web_identity import WEB_CHANNEL_NAME
from aureus.heartbeat import (
    heartbeat_flow,
    interest_changes,
    language_runner,
    thought_slot,
)
from aureus.heartbeat.chat_assets import ApprovedAssets
from aureus.heartbeat.chat_plugins import AssetNames, GroupReader
from aureus.heartbeat.heartbeat_lifecycle import (
    _Phase,
)
from aureus.heartbeat.heartbeat_routing import (
    _debounce_shape,
)
from aureus.heartbeat.idle_memory import EPISODE_TASK
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import AttachmentReader
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore
from aureus.heartbeat.live import (
    TOPIC_INBOX,
    LiveEvent,
)
from aureus.heartbeat.maintainer_commands import answer_qq_plugin, local_maintainer, match_command
from aureus.heartbeat.memory_consolidation import (
    ORGAN as MEMORY_CONSOLIDATION_ORGAN,
)
from aureus.heartbeat.memory_consolidation import (
    TASK as CONSOLIDATION_TASK,
)
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK
from aureus.heartbeat.perception import (
    InboundQueueFullError,
    MessageRoute,
    MessageSink,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.planner_tool_catalog import navigation_tools
from aureus.heartbeat.planner_tools import (
    planner_tools,
)
from aureus.heartbeat.platform_history import ForwardResolver
from aureus.heartbeat.profile_refresh import TASK as PROFILE_REFRESH_TASK
from aureus.heartbeat.qq_native_tools import QQ_NATIVE_NAMES
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.heartbeat.reply_strategy import judge_allowed
from aureus.organs import (
    ToolDefinition,
)
from aureus.organs.topology import resolve_task_organ

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat
    from aureus.organs.context_window import ContextAllowance

logger = logging.getLogger(__name__)


def update_available_organs(
    self: Heartbeat,
    available: frozenset[str],
    *,
    expression_space: str | None = None,
    text_spaces: tuple[tuple[int, str], ...] = (),
    image_spaces: tuple[tuple[int, str], ...] = (),
    vision_organs: frozenset[str] = frozenset(),
    context_allowances: dict[str, ContextAllowance] | None = None,
) -> None:
    """模型热重载后同步可选总结任务的可用性，不改当天执行记录（D86）。

    嵌入路线变化时先停下后台构建；下一拍按新空间重新开始（D125）。
    """
    self._index_lifecycle.cancel()
    self._index_lifecycle.reset_cooldown()
    self._text_spaces = text_spaces
    self._image_spaces = image_spaces
    # The reload hook runs even when a model changes behind the same organ names.
    self._image_provider_generation += 1
    self._cancel_background_images()
    self._available_organs = available
    self._context_allowances.clear()
    if context_allowances:
        self._context_allowances.update(context_allowances)
    if selector := self._conversation.emoji_selector:
        selector.update_spaces(text_spaces, image_spaces)
    if "vlm" not in available:
        self._cancel_emoji_label()
    if (
        self._thought is not None
        and self._thought.task.get_name() == language_runner.TASK_NAME
        and not self._has_language_organ()
    ):
        thought_slot.cancel(self, self._thought)
    self._conversation.has_text_embedding = "text_embedding" in available
    self._conversation.knowledge_space = (
        text_spaces[0][1] if text_spaces and "text_embedding" in available else None
    )
    if self._conversation.expression_recall is not None:
        self._conversation.expression_recall.space = expression_space
        self._conversation.expression_recall.has_reranker = "reranker" in available
    if self._language_curation is not None:
        self._language_curation.space = expression_space
        self._language_curation.has_judge = "judge" in available
        self._language_curation.has_vision = "vlm" in available
        self._language_curation.emoji_space = image_spaces[0][1] if image_spaces else None
    self._conversation.has_fast_model = "fast_model" in available
    self._conversation.has_memory_reranker = "reranker" in available
    self._conversation.inbox_media.available = available
    self._conversation.vision_organs = vision_organs
    self._conversation.inbox_media.image_spaces = image_spaces
    for task, tracker in (
        ("diary", self._diary),
        ("persona_review", self._persona_growth),
        ("exploration_summary", self._exploration),
    ):
        if tracker is not None:
            tracker.has_organ = (
                resolve_task_organ(tracker.config.organ, task, available) in available
            )
    if self._memory_consolidator is not None:
        self._memory_consolidator.has_person_organ = "utils" in available
        self._memory_consolidator.has_organ = (
            resolve_task_organ(MEMORY_CONSOLIDATION_ORGAN, "memory_consolidation", available)
            in available
        )


def _inbox_attention_enabled(self: Heartbeat) -> bool:
    return (
        self._platform_inbox is not None
        and self._config.inbox_attention_enabled
        and not self._config.roleplay_mode
    )


type PlannerToolMode = Literal["lobby", "in_conversation", "qq_group", "qq_private", "subagent"]


def planner_tool_definitions(
    self: Heartbeat,
    mode: PlannerToolMode = "in_conversation",
) -> tuple[ToolDefinition, ...]:
    """返回当前运行中任一适用会话可声明的规划工具，不读取会话或调用模型。"""
    if self._config.plan_organ not in self._available_organs:
        return ()
    platforms = self._navigation.platforms()
    if mode == "lobby":
        return self._conversation.planning.lobby_tool_definitions(platforms) if platforms else ()
    options = self._conversation.planner_tool_options(
        interests=interest_changes.interests_enabled(self._interests),
        emoji=self._platform_inbox is not None,
        inbox=self._inbox_attention_enabled(),
        special_contact=self._people is not None,
        robot_marks=self._people_attention is not None,
        stay_in_conversation=self._platform_inbox is not None,
        quote_source=bool(self._quote_routes),
        platform_history=True,
        platform_cleanup=True,
        has_messages=True,
    )
    chat = self._conversation.chat_plugins
    if chat and options.platform_history and "qq" in platforms:
        # Union over possible authorized sources, without reading any actual chat.
        operations = chat.available_operations(group=True, owner=True, shared=False, writable=True)
        options = replace(
            options,
            chat_operations=operations,
            query_meme=mode == "in_conversation" and "meme" in operations,
        )
    if mode == "subagent":
        if not options.subagent:
            return ()
        available = planner_tools(
            replace(
                options,
                subagent=False,
                platform_cleanup=options.platform_cleanup and not options.subagent_async,
            ),
            slimming=True,
        )
        tools = self._conversation.planning.subagent_tools(available)
    elif mode in ("qq_group", "qq_private"):
        if "qq" not in platforms or not self._conversation.qq_actions_enabled:
            return ()
        group = mode == "qq_group"
        platform = self._conversation.qzone
        available = planner_tools(
            replace(
                options,
                qq_conversation="group" if group else "private",
                viewport_enabled=True,
                qq_plus_one=True,
                qq_profile_like=bool(platform and platform.qq.profile_like_enabled),
            )
        )
        group_names = {
            "qq_react",
            "qq_open_private_chat",
            "qq_group_ban",
            "qq_group_kick",
            "reply",
        }
        tools = tuple(
            tool
            for tool in available
            if (
                tool.name in group_names
                if group
                else tool.name in QQ_NATIVE_NAMES and tool.name not in group_names
            )
        )
    else:
        tools = planner_tools(
            replace(options, conversation_wait=bool(platforms), viewport_enabled=bool(platforms)),
            slimming=True,
        )
        if platforms:
            tools += navigation_tools((), lobby=False)
    with_judgment = (
        mode in ("in_conversation", "qq_group")
        and self._judge is not None
        and self._judge.enabled
        and judge_allowed(self._current_strategy().effective_tier)
    )
    return tuple(
        tool.definition(
            with_monologue=self._config.inner_monologue_enabled, with_judgment=with_judgment
        )
        for tool in tools
    )


def attach_channel(
    self: Heartbeat,
    name: str,
    sink: MessageSink,
    *,
    can_quote: Callable[[MessageRoute], bool] | None = None,
    confirms_delivery: bool = False,
) -> None:
    """接上消息通道，并可提供按目的路由检查引用能力的接口。

    confirms_delivery 表示通道接手后会报告成功或失败，不能把接手当作发完。

    Raises:
        ValueError: 同名的通道已经接上了。
    """
    if name in self._sinks:
        raise ValueError(f"通道 {name} 已经接上了")
    self._sinks[name] = sink
    if confirms_delivery:
        self._receipt_channels.add(name)
    if can_quote is not None:
        self._quote_routes[name] = can_quote


def detach_channel(self: Heartbeat, name: str) -> None:
    """卸载已断开的通道及其回执和引用能力。"""
    self._sinks.pop(name, None)
    self._revoke_background_images(lambda route: route.platform != name)
    self._conversation.heuristic_prefetch.cancel_disallowed(lambda route: route.platform != name)
    self._receipt_channels.discard(name)
    self._quote_routes.pop(name, None)
    if name == WEB_CHANNEL_NAME and self._memory_consolidator is not None:
        self._defer_record(self._memory_consolidator.discard_unavailable)


def _can_quote_reply(self: Heartbeat, target: Perception) -> bool:
    can_quote = self._quote_routes.get(target.channel)
    return target.route is not None and can_quote is not None and can_quote(target.route)


def submit(self: Heartbeat, perception: Perception) -> bool:
    """通道交来一条感知。心跳会立即跳一拍来处理它。

    Returns:
        收下了返回 True；正在关闭或已经关闭时不再收，返回 False。

    Raises:
        ValueError: 感知来自没有接上的通道（回复没处发，是程序写错了）。
        InboundQueueFullError: 网页共享的待处理来信已满，本条没有入队。
    """
    if perception.channel not in self._sinks:
        raise ValueError(f"通道 {perception.channel} 没有接到心跳上")
    if self._stop_requested or self._maintenance_paused or self._phase is _Phase.STOPPED:
        logger.info("心跳正在关闭，没有收下来自 %s 的消息", perception.channel)
        return False
    command = match_command(perception)
    if command is not None and (command.qq_plugin_enabled or not local_maintainer(perception)):
        return True
    if perception.channel == WEB_CHANNEL_NAME and _web_inbound_full(self):
        raise InboundQueueFullError("网页待处理消息已满，这句没有收到。请稍后再发。")
    self._pending.append((perception, None))
    if self._thought and self._thought.task.get_name() in (
        CONSOLIDATION_TASK,
        PROFILE_REFRESH_TASK,
        EPISODE_TASK,
        REFLECTION_TASK,
    ):
        thought_slot.cancel(self, self._thought)
    if command is not None:
        self._wake.set()
        return True
    if self._config.typing_hurry_on_new_message:
        self._reply_outbox.hurry_for(perception)
    self._cancel_language_maintenance()
    self._cancel_emoji_label()
    self._wake.set()
    return True


def _web_inbound_full(self: Heartbeat) -> bool:
    """待写时间线和已记下但未开始处理的网页消息共用容量。"""
    limit = self._web_inbound_queue_limit
    if not limit or len(self._pending) + len(self._unanswered) < limit:
        return False
    queued = sum(perception.channel == WEB_CHANNEL_NAME for perception, _ in self._pending)
    queued += sum(heard.perception.channel == WEB_CHANNEL_NAME for heard in self._unanswered)
    return queued >= limit


def set_inbox_route_filter(
    self: Heartbeat,
    allows: Callable[[ConversationKey], bool],
    *,
    resolve_forward: ForwardResolver | None = None,
) -> None:
    """让已保存的未读也继续遵守当前通道允许的会话范围。"""
    self._conversation.heuristic_prefetch.cancel_disallowed(
        lambda route: route.kind == "local" or allows(route)
    )
    self._revoke_background_images(allows)
    if chat := self._conversation.chat_plugins:
        chat.allows = allows
    if self._platform_inbox is not None:
        if self.image_memory:
            self.image_memory.source.change_route()
        self._platform_route_allowed = allows
        self._platform_inbox.allows = lambda key: allows(key) and self._session_enabled(key)
        if self._platform_inbox.residence is not None:
            self._wake.set()
    if self.session_settings is not None:
        self.session_settings.on_change = self._handle_session_settings_changed
    if self._language is not None:
        self._language.set_learning_source_filter(
            lambda scope: (
                language_runner.allows_learning_scope(scope, allows)
                and self._session_learning_enabled(scope)
            )
        )
    if self._conversation.platform_history is not None:
        self._conversation.platform_history.allows = allows
        self._conversation.platform_history.resolve_forward = resolve_forward
    if self._platform_summary_source is not None:
        self._platform_summary_source.allows = allows
        if self._memory_consolidator is not None:
            # At assembly Web is attached after QQ. Recheck once channels are ready.
            self._defer_record(self._memory_consolidator.discard_unavailable)


def attach_qzone(self: Heartbeat, platform: QzonePlatform) -> None:
    """把独立空间通道接到已有 QQ 连接。"""
    platform.focus_memory = self._focus_memory
    self._conversation.qzone = platform


def qzone_status(self: Heartbeat) -> dict[str, object] | None:
    """向控制台提供只读的平台状态。"""
    platform = self._conversation.qzone
    return platform.snapshot() if platform is not None else None


def set_chat_group_reader(
    self: Heartbeat, reader: GroupReader, *, is_owner: Callable[[str], bool]
) -> None:
    """绑定通道的当前群名单与热更新后的真实维护员身份。"""
    self._is_qq_owner = is_owner
    if chat := self._conversation.chat_plugins:
        chat.groups, chat.is_owner = reader, is_owner


def set_chat_asset_names(self: Heartbeat, names: AssetNames) -> None:
    """规划器只能查看当前会话的素材名，不获取路径或文件字节。"""
    if chat := self._conversation.chat_plugins:
        chat.assets = names


def enable_qq_actions(self: Heartbeat, enabled: bool) -> None:
    """只有已装配、允许动作的通道才向规划器开放原生动作。"""
    self._conversation.qq_actions_enabled = enabled


def set_inbox_attachment_reader(
    self: Heartbeat,
    reader: AttachmentReader,
    *,
    files: InboxMediaFiles | None = None,
    assets: ApprovedAssets | None = None,
) -> None:
    """接上通道提供的后台收件箱附件读取器。"""
    self._conversation.inbox_media.read = reader
    if media := self._conversation.inbox_media.media:
        media.files, media.assets = files, assets


def set_inbox_image_indexer(self: Heartbeat, indexer: InboxImageIndex) -> None:
    """把已经取回的图片交给同一收件箱的图像索引，并保留后台回填与相似图注召回入口。"""
    self._inbox_image_index = indexer
    self._conversation.inbox_media.index_image = indexer.index
    self._conversation.inbox_media.caption_index = indexer
    if self._background_image_worker is not None:
        self._background_image_worker.caption_index = indexer


async def _mark_muted_inbox_read(
    store: InboxStore, conversation: ConversationKey, message_id: int, *, heard: bool
) -> None:
    """静音平台会话的来信直接推进已读水位，不进入全局时间线和工作记忆。"""
    try:
        await asyncio.to_thread(
            store.read_latest_and_clear, conversation, limit=1, through=message_id
        )
        if heard:
            await store.async_note_heard([message_id])
    except (sqlite3.Error, RuntimeError, WriteGateTimeoutError):
        logger.exception("静音会话标记已读失败，消息已保存在收件箱中")


def on_inbox_message(self: Heartbeat, message: InboxMessage) -> Awaitable[None] | None:
    """来信已保存，重要来信立即叫醒心跳；提及只唤醒，不抢占（D94、D137）。

    这个回调由 OneBot 读取任务直接调用；查库或认人失败只记日志，不能让它把读取任务带崩。
    """
    inbox = self._platform_inbox
    if self._maintenance_paused or inbox is None:
        return
    chat_write: Awaitable[None] | None = None
    try:
        allowed = inbox.allows(message.conversation)
        if self._platform_route_allowed(message.conversation):
            self.live_events.publish(
                LiveEvent(
                    TOPIC_INBOX,
                    {"id": message.id, "conversation": asdict(message.conversation)},
                )
            )
        if (
            allowed
            and message.direction == "archived"
            and (command := match_command(message.perception))
        ):
            if command.qq_plugin_enabled is not None:
                return answer_qq_plugin(self, command, message)
            self._pending.append((message.perception, message))
            self._wake.set()
            return None
        if (
            not self._session_enabled(message.conversation)
            and self._platform_route_allowed(message.conversation)
            and message.direction == "incoming"
        ):
            # Admit this verified arrival only. The read-through cursor can cover older,
            # unobserved messages and must never authorize them as reflection evidence.
            heard = (
                self._reflection.enabled
                and message.conversation.platform == "qq"
                and message.perception.trust is not TrustLevel.UNVERIFIED
                and message.conversation.platform in self._sinks
            )
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                inbox.store.read_latest_and_clear(message.conversation, limit=1, through=message.id)
                if heard:
                    inbox.store.note_heard([message.id])
                return None
            return self._schedule_chat_write(
                _mark_muted_inbox_read(inbox.store, message.conversation, message.id, heard=heard)
            )
        if allowed and message.direction == "incoming":
            if self._config.typing_hurry_on_new_message:
                self._reply_outbox.hurry_for(message.perception)
            self._navigation.note_new_messages(message.conversation, 1)
            heartbeat_flow.note_incoming(self, message.perception)
            self._cancel_language_maintenance()
            self._cancel_emoji_label()
            if message.conversation.platform == "qq":
                self._social_receipts.note_incoming(
                    message.conversation, message.id, self._clock.now()
                )
                self._cancel_social_conversation(message.conversation, action="duel")
            self._sticker_followups.cancel(message.conversation)
            self._observe_qq_social(message, inbox.store)
            if (chat := self._conversation.chat_plugins) and chat.has_timed_items():
                chat_write = self._schedule_chat_write(self._cancel_chat_rechecks(chat, message))
            # 命令、通知和机器人自己不会走到这里；它们由通道直接归档（D142）。
            self._observe_debounce(message)
        if allowed and message.direction == "incoming" and inbox.is_priority(message.perception):
            self._priority_inbox_pending = True
            if inbox.preempts(message.perception):
                self._preempt_inbox()
            elif (
                self._config.priority_preempt_background
                and message.direction == "incoming"
                and (message.perception.mentioned or inbox.is_special(message.perception))
            ):
                self._preempt_background_thought("高优先级来信抢占后台思考")
            self._wake.set()
        if (
            allowed
            and message.direction == "incoming"
            and self._accepts_inbox_followup(message.conversation)
        ):
            perception = message.perception
            media_only = (
                any(_debounce_shape(perception))
                and all(item.kind == "image" for item in perception.attachments)
                and all(item.kind in ("image", "text") for item in perception.components)
            )
            self._inbox_followups[message.conversation] = (
                self._inbox_followups.get(message.conversation, False)
                or not media_only
                or inbox.is_priority(perception)
            )
            self._wake.set()
    except (sqlite3.Error, RuntimeError):
        logger.exception("处理收件箱来信时读库失败，消息已保存，下一拍照常处理")
    return chat_write
