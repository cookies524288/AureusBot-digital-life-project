"""导航打开会话的前台入口。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from aureus.common.web_identity import (
    TERMINAL_CHANNEL_NAME,
    TERMINAL_USER_ID,
    WEB_CHANNEL_NAME,
    WEB_USER_ID,
)
from aureus.heartbeat import thought_slot
from aureus.heartbeat.boredom_stimulation import EffectiveActivity
from aureus.heartbeat.conversation_round import _Heard, _RoundTrace
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage
from aureus.heartbeat.lobby_motives import current_material
from aureus.heartbeat.native_contact import guard_native_contact
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.round_timing import RoundTiming
from aureus.people import Person
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope

if TYPE_CHECKING:
    from aureus.heartbeat.heartbeat_navigation import PlannerNavigation

ENTERED_TASK = "aureus-navigation-conversation"
WEB_KEY = ConversationKey(WEB_CHANNEL_NAME, "", "local", WEB_USER_ID)
TERMINAL_KEY = ConversationKey(TERMINAL_CHANNEL_NAME, "", "local", TERMINAL_USER_ID)


async def enter(
    navigation: PlannerNavigation, entry: EnterPlatformConversation, *, timed: bool = False
) -> None:
    """复核并打开选中的会话。"""
    host = navigation.host
    key = entry.entry.key
    # Claim the chain before asynchronous reads. A superseded entry cannot pass it
    # to a new foreground window, even when both windows have the same address.
    continuation = navigation.take_continuation()
    resuming = bool(continuation and continuation.reply_delivered)
    reviewing_reply = bool(continuation and continuation.reviewing_reply)
    window_current = navigation.window_check()
    offered, navigation.motives.offered = navigation.motives.offered, None
    arrivals = host._bound_arrivals
    inbox = host._platform_inbox
    local = key in (WEB_KEY, TERMINAL_KEY)

    def allowed() -> bool:
        return (
            navigation.allows(key)
            and navigation._can_act()
            and (local or (inbox is not None and inbox.allows(key)))
            and (
                navigation.current == entry.entry
                if reviewing_reply
                else key != TERMINAL_KEY
                and navigation._can_browse(key.platform, continuation=continuation)
            )
            and (not resuming or not host._priority_inbox_pending)
            and arrivals == host._bound_arrivals
        )

    if not allowed():
        navigation.rest()
        return
    stale_age = None
    if not local:
        assert inbox is not None

        def accept(messages: list[InboxMessage]) -> None:
            nonlocal stale_age
            if host._config.inbox_stale_message_seconds > 0:
                latest = max(inbox_message_to_record(row).timestamp for row in messages)
                age = (navigation.clock.now() - latest).total_seconds()
                if age > host._config.inbox_stale_message_seconds:
                    stale_age = age
                    return
            host._submit_inbox(messages)

        messages = await inbox.enter_navigation(
            key,
            entry.read_count,
            now=navigation.clock.now(),
            allowed=lambda: allowed() and (not resuming or window_current()),
            on_enter=accept,
            allow_empty=not reviewing_reply,
        )
        if resuming and not window_current():
            return
        if not allowed() or (
            inbox.active_conversation != key
            and not (reviewing_reply and inbox.active_conversation is None and not messages)
        ):
            if resuming or not navigation._can_browse(key.platform):
                navigation.rest()
            return
        if messages:
            await _record_read(navigation)
            if resuming and not window_current():
                return
        if messages and stale_age is None:
            await host._take_in_perceptions(browsing=True, residence=inbox.residence)
            if resuming and not window_current():
                return
            if not host._unanswered:
                navigation.rest()
                return
            navigation.current = entry.entry
            current = navigation.window_check()
            # 旧额度只够结束判断时，新收件须独立处理，不能将其当作空闲复查消耗掉。
            config = host._config
            if (
                reviewing_reply
                and continuation is not None
                and not continuation.can_resume(
                    config.planner_max_rounds,
                    config.planner_max_total_calls,
                    config.planner_tool_budget_seconds,
                )
            ):
                continuation = None
            await host._maybe_start_thought(
                navigation_opened=not reviewing_reply or continuation is not None,
                continuation=continuation,
            )
            if not host.is_thinking and current():
                navigation.rest()
            return
    if not allowed():
        navigation.rest()
        return
    navigation.current = entry.entry
    navigation.pages.reset()
    navigation.activity_at = navigation.clock.now()
    target = navigation._destination(key)
    person = _destination_person(navigation, key, target)
    if stale_age is not None:
        age_minutes = int(stale_age // 60)
        target = replace(target, content=f"浏览旧未读，最近一条距今约 {age_minutes} 分钟。")
    if timed:
        target = replace(target, content="之前决定等待，现在到点回看。")
    metadata: dict[str, Any] = {
        "channel": target.channel,
        "trust": target.trust.value,
    }
    if target.route is not None:
        metadata.update(
            account_id=target.route.account_id,
            recipient_id=target.route.recipient_id,
            message_type=target.route.kind,
            temporary_group_id=target.route.temporary_group_id,
        )
    if person is not None:
        metadata["person_id"] = person.id
        metadata["destination_account_id"] = key.recipient_id
    record = TimelineRecord(
        id=0,
        timestamp=navigation.clock.now(),
        actor_type=ActorType.SYSTEM,
        event_type="conversation_recheck" if timed else "conversation_opened",
        content=target.content,
        visibility=target.visibility,
        metadata=metadata,
    )
    heard = _Heard(target, record, target.trust is TrustLevel.VERIFIED_USER)
    trace = _RoundTrace(
        0,
        timing=RoundTiming(heard.queued_at),
        started_at=record.timestamp,
        navigation_recheck=timed,
        reviewing_reply=reviewing_reply,
    )
    note = ""
    if not timed and offered and offered.target == key:
        generation = navigation.window_generation
        trace.lobby_offer, note = await current_material(
            host, target, person.id if person else None, offered
        )
        if generation != navigation.window_generation or navigation.current != entry.entry:
            return
        if not allowed() or not trace.lobby_offer:
            navigation.rest()
            return
    job = await host._reply_job((heard,), recheck=trace if timed else None, initiative_note=note)
    if job.window_generation != navigation.window_generation or navigation.current != entry.entry:
        return
    if reviewing_reply and inbox is not None and inbox.has_suspended:
        # 临时交接结束后应恢复原驻留，不向本轮开放换房或窗口等待。
        job = replace(job, navigation_call=None)
    if not local:
        current = navigation.window_check()
        page = await navigation.pages.conversation_page(key)
        if not current():
            return
        job = replace(
            job,
            history=page.messages,
            image_history=job.image_history or page.messages,
        )
    job = replace(
        job,
        lobby_motives=trace.lobby_offer.kinds if trace.lobby_offer else (),
        round_trace=trace,
        target_candidates=(),
        effects=None,
        can_quote=False,
        navigation_opened=True,
        planner_continuation=continuation,
    )
    if trace.lobby_offer:
        trace.lobby_window = job.window_generation
    if not allowed() or not navigation.conversation.source_available(heard):
        navigation.current = None
        navigation.rest()
        return
    thought_slot.start(
        host,
        navigation.conversation._think(guard_native_contact(host, job, target)),
        name=ENTERED_TASK,
        strategy=job.strategy,
        replying_to=(heard,),
        round_trace=trace,
        navigation_opened=True,
    )


async def _record_read(navigation: PlannerNavigation) -> None:
    """真实阅读完成；后续选择等待或沉默不影响浏览回执。"""
    host = navigation.host
    if host._body is None or host._reading is None:
        return
    await host._boredom_stimulation.relieve(
        EffectiveActivity.READ_INBOX,
        host._reading.boredom.level,
        "翻阅了会话消息。",
    )
    if host._boredom_drive.action is EffectiveActivity.READ_INBOX:
        host._boredom_drive.record_inbox_read(navigation.clock.now(), host._body.config)
        navigation.boredom = False


def _destination_person(
    navigation: PlannerNavigation, key: ConversationKey, target: Perception
) -> Person | None:
    """Resolve an existing person for an authorized private proactive destination only."""
    people = navigation.host._people
    if people is None:
        return None
    if key in (WEB_KEY, TERMINAL_KEY):
        if target.trust is not TrustLevel.VERIFIED_USER:
            return None
        person = people.find(key.platform, key.recipient_id)
        return person if person is not None and person.is_user else None
    if key.kind != "private" or key.temporary_group_id is not None or not key.recipient_id:
        return None
    person = people.find(key.platform, key.recipient_id)
    if person is None or person.is_user != (target.trust is TrustLevel.VERIFIED_USER):
        return None
    return person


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
    owner = key in (WEB_KEY, TERMINAL_KEY) or (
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
