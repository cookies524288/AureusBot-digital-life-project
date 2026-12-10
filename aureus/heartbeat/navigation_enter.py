"""导航打开会话的前台入口。"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from aureus.common.web_identity import WEB_CHANNEL_NAME, WEB_USER_ID
from aureus.heartbeat.conversation_round import _Heard, _RoundTrace, _Thought
from aureus.heartbeat.events import EVENT_MESSAGE
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.round_timing import RoundTiming
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.heartbeat_navigation import PlannerNavigation

ENTERED_TASK = "aureus-navigation-conversation"
WEB_KEY = ConversationKey(WEB_CHANNEL_NAME, "", "local", WEB_USER_ID)


async def enter(
    navigation: PlannerNavigation, entry: EnterPlatformConversation, *, timed: bool = False
) -> None:
    """复核并打开选中的会话。"""
    host = navigation.host
    key = entry.entry.key
    arrivals = host._bound_arrivals

    def allowed() -> bool:
        return navigation.allows(key) and navigation._can_act() and arrivals == host._bound_arrivals

    if not allowed():
        navigation.rest()
        return
    inbox = host._platform_inbox
    if key != WEB_KEY:
        if inbox is None:
            navigation.rest()
            return
        messages = await inbox.enter_navigation(
            key, entry.read_count, now=host._clock.now(), allowed=allowed
        )
        if messages:
            host._submit_inbox(messages)
            await host._take_in_perceptions(browsing=True, residence=inbox.residence)
            if not host._unanswered:
                navigation.rest()
                return
            navigation.current = entry.entry
            await host._maybe_start_thought(navigation_opened=True)
            if host._thought is None:
                navigation.rest()
            return
        if inbox.active_conversation != key:
            navigation.rest()
            return
    if not allowed():
        navigation.rest()
        return
    navigation.current = entry.entry
    navigation.page_index = navigation.page_hops = navigation.pending_newer_count = 0
    navigation.activity_at = host._clock.now()
    target = navigation._destination(key)
    if timed:
        target = replace(target, content="之前决定等待，现在到点回看。")
    record = TimelineRecord(
        id=0,
        timestamp=host._clock.now(),
        actor_type=ActorType.SYSTEM,
        event_type="conversation_recheck" if timed else "conversation_opened",
        content=target.content,
        visibility=target.visibility,
    )
    heard = _Heard(target, record, target.trust is TrustLevel.VERIFIED_USER)
    trace = _RoundTrace(
        0,
        timing=RoundTiming(heard.queued_at),
        started_at=record.timestamp,
        navigation_recheck=timed,
    )
    job = replace(
        await host._reply_job((heard,)),
        round_trace=trace,
        target_candidates=(),
        effects=None,
        can_quote=False,
        navigation_opened=True,
        planner_continuation=navigation.take_continuation(),
    )
    if inbox is not None and key != WEB_KEY:
        rows = await asyncio.to_thread(
            inbox.store.list_read_history,
            key,
            target.visibility,
            before_id=None,
            keyword=None,
            limit=entry.read_count,
        )
        job = replace(
            job,
            history=tuple(
                TimelineRecord(
                    id=-message.id,
                    timestamp=message.timestamp,
                    actor_type=ActorType.PERSON
                    if message.direction == "incoming"
                    else ActorType.ME,
                    actor_id=message.sender_name,
                    visibility=target.visibility,
                    event_type=EVENT_MESSAGE,
                    content=message.perception.content,
                    metadata={
                        "channel": key.platform,
                        "message_id": (
                            message.perception.route.message_id if message.perception.route else ""
                        ),
                        "account_id": key.account_id,
                        "recipient_id": key.recipient_id,
                        "message_type": key.kind,
                        "temporary_group_id": key.temporary_group_id,
                    },
                )
                for message in rows
            ),
        )
    if not allowed():
        navigation.current = None
        navigation.rest()
        return
    task = asyncio.create_task(host._conversation._think(job), name=ENTERED_TASK)
    task.add_done_callback(host._on_thought_done)
    host._thought = _Thought(
        task,
        (heard,),
        job.strategy,
        round_trace=trace,
        navigation_opened=True,
    )


def destination(navigation: PlannerNavigation, key: ConversationKey) -> Perception:
    """按会话通道和绑定关系确定主动进房的感知范围。"""
    host = navigation.host
    route = (
        None
        if key.kind == "local"
        else MessageRoute(
            key.account_id,
            key.kind,
            key.recipient_id,
            "",
            key.temporary_group_id,
        )
    )
    owner = key == WEB_KEY or (
        key.kind == "private"
        and key.temporary_group_id is None
        and host._people is not None
        and (person := host._people.find(key.platform, key.recipient_id)) is not None
        and person.is_user
    )
    return Perception(
        key.platform,
        key.recipient_id,
        "你主动打开了聊天窗口。",
        VisibilityScope.GROUP
        if key.kind == "group"
        else (VisibilityScope.USER_ONLY if owner else VisibilityScope.PRIVATE),
        TrustLevel.VERIFIED_USER if owner else TrustLevel.VERIFIED_CONTACT,
        route=route,
    )
