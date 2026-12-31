"""Proactive entry identity propagation and settlement tests (R2 / H02)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from aureus.agenda import AgendaStore, InterestStore
from aureus.common import (
    AgendaConfig,
    HeartbeatConfig,
    InitiativeConfig,
    InterestsConfig,
    ManualClock,
    PeopleConfig,
)
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.heartbeat import Heartbeat, navigation_enter
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.people import (
    AffinityBook,
    HistoricalKind,
    HistoricalRecord,
    PeopleDirectory,
)
from aureus.people.social_ledger import SocialLedger
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_judging_flow import CALENDAR, NOW, ScriptedOrgans

pytestmark = pytest.mark.asyncio

OWNER_QQ = "100001"
FRIEND_QQ = "200002"
UNKNOWN_QQ = "999999"
GROUP_ID = "888888"
BOT_QQ = "777777"

OWNER_KEY = ConversationKey("qq", BOT_QQ, "private", OWNER_QQ)
FRIEND_KEY = ConversationKey("qq", BOT_QQ, "private", FRIEND_QQ)
UNKNOWN_KEY = ConversationKey("qq", BOT_QQ, "private", UNKNOWN_QQ)
TEMP_KEY = ConversationKey("qq", BOT_QQ, "private", FRIEND_QQ, temporary_group_id=GROUP_ID)
GROUP_KEY = ConversationKey("qq", BOT_QQ, "group", GROUP_ID)


class ProactiveOrgans(ScriptedOrgans):
    """Scripted organs that return planned tool calls for lobby/plan/replyer requests."""

    def __init__(
        self,
        *,
        on_plan: Callable[[OrganRequest], OrganResponse] | None = None,
        reply_text: str = "打个招呼",
    ) -> None:
        super().__init__(None)
        self._on_plan = on_plan
        self._reply_text = reply_text

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        task = request.context.get("task")
        if task == "reply":
            return OrganResponse("replyer", self._reply_text)
        if task == "plan" and self._on_plan is not None:
            return self._on_plan(request)
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))


@dataclass
class ProactiveEnv:
    clock: ManualClock
    writer: DatabaseWriteQueue
    ledger: Ledger
    timeline: TimelineDatabase
    people: PeopleDirectory
    affinity: AffinityBook
    social: SocialLedger
    agenda: AgendaStore
    interests: InterestStore
    inbox: InboxStore
    organs: ProactiveOrgans
    heartbeat: Heartbeat
    owner_id: int
    friend_id: int
    db_path: Path
    sent: list[object]
    allow_route: Callable[[ConversationKey], bool]

    def close_sync(self) -> None:
        for store in (
            self.interests,
            self.agenda,
            self.affinity,
            self.people,
            self.timeline,
            self.ledger,
        ):
            store.close()
        self.writer.close()


def _make_env(
    tmp_path: Path,
    *,
    organs: ProactiveOrgans | None = None,
    config: HeartbeatConfig | None = None,
    initiative: InitiativeConfig | None = None,
    split_reply_enabled: bool = False,
    typing_delay_enabled: bool = False,
) -> ProactiveEnv:
    db_path = tmp_path / "aureus.db"
    alembic_cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("AUREUS_DB_PATH", str(db_path))
        command.upgrade(alembic_cfg, "head")
    clock = ManualClock(NOW)
    writer = DatabaseWriteQueue(db_path)
    ledger = Ledger(db_path, clock, calendar=CALENDAR)
    timeline = TimelineDatabase(db_path, clock)
    people = PeopleDirectory(db_path, clock)
    people_config = PeopleConfig(social_ledger_enabled=True, history_in_reply_enabled=True)
    affinity = AffinityBook(db_path, clock, people_config, CALENDAR, min_confidence=0.3)
    social = SocialLedger(db_path, clock, people_config, people, writer)
    agenda = AgendaStore(db_path, clock, AgendaConfig(enabled=True, max_open_per_person=5))
    interests = InterestStore(db_path, clock, InterestsConfig(enabled=True, max_changes_per_day=5))
    inbox = InboxStore(db_path, clock)
    for store in (ledger, timeline, people, affinity, agenda, interests):
        store.open()
    owner = people.ensure_user("阿明", [("web", "local"), ("qq", OWNER_QQ)])
    friend = people.meet("qq", FRIEND_QQ, "小红")
    people.publish_history(
        [
            HistoricalRecord(
                instance="synthetic",
                kind=HistoricalKind.PROFILE,
                source_key=OWNER_QQ,
                subject_key=OWNER_QQ,
                account=("qq", OWNER_QQ),
                name="阿明",
            ),
            HistoricalRecord(
                instance="synthetic",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key=f"snapshot-{OWNER_QQ}",
                subject_key=OWNER_QQ,
                summary="维护员常在晚上聊咖啡",
            ),
            HistoricalRecord(
                instance="synthetic",
                kind=HistoricalKind.PROFILE,
                source_key="local",
                subject_key="local",
                account=("web", "local"),
                name="阿明",
            ),
            HistoricalRecord(
                instance="synthetic",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key="snapshot-local",
                subject_key="local",
                summary="维护员常在晚上聊咖啡",
            ),
            HistoricalRecord(
                instance="synthetic",
                kind=HistoricalKind.PROFILE,
                source_key=FRIEND_QQ,
                subject_key=FRIEND_QQ,
                account=("qq", FRIEND_QQ),
                name="小红",
            ),
            HistoricalRecord(
                instance="synthetic",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key=f"snapshot-{FRIEND_QQ}",
                subject_key=FRIEND_QQ,
                summary="小红喜欢聊猫和电影",
            ),
        ]
    )
    agenda.add(
        owner.id,
        "问维护员咖啡豆到了吗",
        due_at=NOW + timedelta(hours=2),
        source_record_id=None,
        feedback_id=None,
    )
    agenda.add(
        friend.id,
        "问小红猫最近怎么样",
        due_at=NOW + timedelta(hours=2),
        source_record_id=None,
        feedback_id=None,
    )
    route_state = {"allow": True}

    def allow_route(_key: ConversationKey) -> bool:
        return route_state["allow"]

    stop = EmergencyStop(tmp_path / "halt.json", clock)
    scripted = organs or ProactiveOrgans()
    hb_config = config or HeartbeatConfig(
        split_reply_enabled=split_reply_enabled,
        typing_delay_enabled=typing_delay_enabled,
        inbox_stale_message_seconds=300,
    )
    heartbeat = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=scripted,
        identity=Identity.model_validate(
            {
                "facts": {"name": "小测", "birthday": "2008-01-01"},
                "user": {"name": "阿明", "accounts": [{"platform": "qq", "id": OWNER_QQ}]},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=hb_config,
        initiative=initiative or InitiativeConfig(enabled=True, friend_min_affinity=0),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        timezone=UTC,
        people=people,
        people_config=people_config,
        affinity=affinity,
        social_ledger=social,
        agenda=agenda,
        interests=interests,
        inbox_store=inbox,
    )
    heartbeat._platform_route_allowed = allow_route
    if heartbeat._conversation.platform_history is not None:
        heartbeat._conversation.platform_history.allows = allow_route
    sent: list[object] = []
    heartbeat.attach_channel("web", sent.append, confirms_delivery=True)
    heartbeat.attach_channel("qq", sent.append, confirms_delivery=True)
    heartbeat.wake_up()
    return ProactiveEnv(
        clock=clock,
        writer=writer,
        ledger=ledger,
        timeline=timeline,
        people=people,
        affinity=affinity,
        social=social,
        agenda=agenda,
        interests=interests,
        inbox=inbox,
        organs=scripted,
        heartbeat=heartbeat,
        owner_id=owner.id,
        friend_id=friend.id,
        db_path=db_path,
        sent=sent,
        allow_route=allow_route,
    )


def _scope_for(key: ConversationKey) -> str:
    return key.language_scope_key()


def _reply_and_stop(
    intent: str = "打招呼",
    *,
    commit_what: str | None = None,
    interest_text: str | None = None,
) -> Callable[[OrganRequest], OrganResponse]:
    called = {"done": False}

    def handle(request: OrganRequest) -> OrganResponse:
        if request.tool_history and any(
            call.name == "reply" for entry in request.tool_history for call in entry.calls
        ):
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))
        if not called["done"]:
            called["done"] = True
            args: dict[str, object] = {"intent": intent, "reason": "主动来看看"}
            if commit_what is not None:
                args["commit"] = {"what": commit_what}
            if interest_text is not None:
                args["interest"] = {"action": "add", "text": interest_text, "reason": "聊起兴趣"}
            return OrganResponse("planner", "", tool_calls=(ToolCall("reply", "say", args),))
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))

    return handle


def _enter_entry(key: ConversationKey, name: str = "会话") -> EnterPlatformConversation:
    return EnterPlatformConversation(PlatformConversationEntry(key, name), 10)


def _reply_records(env: ProactiveEnv):
    return env.timeline.query(TimelineQuery(event_type="message", latest=True, limit=20))


def _request_text(request: OrganRequest) -> str:
    return "\n".join(str(message.get("content", "")) for message in assemble_messages(request))


def _append_inbox(
    env: ProactiveEnv,
    key: ConversationKey,
    text: str,
    *,
    message_id: str,
    timestamp: datetime,
    trust: TrustLevel,
    visibility: VisibilityScope,
):
    perception = Perception(
        key.platform,
        key.recipient_id,
        text,
        visibility,
        trust,
        route=MessageRoute(
            key.account_id, key.kind, key.recipient_id, message_id, key.temporary_group_id
        ),
        source_timestamp=int(timestamp.timestamp()),
    )
    stored = env.inbox.add(perception)
    assert stored is not None
    return stored


@pytest.mark.parametrize(
    (
        "key",
        "expected_agenda",
        "expected_affinity_label",
        "expected_note",
        "expected_topic",
        "timed",
    ),
    [
        (
            OWNER_KEY,
            "问维护员咖啡豆到了吗",
            "你对用户的好感",
            "维护员常在晚上聊咖啡",
            "咖啡话题",
            False,
        ),
        (
            WEB_KEY,
            "问维护员咖啡豆到了吗",
            "你对用户的好感",
            "维护员常在晚上聊咖啡",
            "咖啡话题",
            False,
        ),
        (
            FRIEND_KEY,
            "问小红猫最近怎么样",
            "你对这个人的好感",
            "小红喜欢聊猫和电影",
            "猫的话题",
            False,
        ),
        (
            OWNER_KEY,
            "问维护员咖啡豆到了吗",
            "你对用户的好感",
            "维护员常在晚上聊咖啡",
            "咖啡话题",
            True,
        ),
        (
            FRIEND_KEY,
            "问小红猫最近怎么样",
            "你对这个人的好感",
            "小红喜欢聊猫和电影",
            "猫的话题",
            True,
        ),
    ],
)
async def test_h02_1_proactive_entry_carries_person_context(
    tmp_path: Path,
    key: ConversationKey,
    expected_agenda: str,
    expected_affinity_label: str,
    expected_note: str,
    expected_topic: str,
    timed: bool,
) -> None:
    env = _make_env(tmp_path, organs=ProactiveOrgans(on_plan=_reply_and_stop()))
    try:
        person_id = env.friend_id if key == FRIEND_KEY else env.owner_id
        await env.social.add_thread(person_id, expected_topic, "synth:2", _scope_for(key))
        await navigation_enter.enter(
            env.heartbeat._navigation, _enter_entry(key, "测试私聊"), timed=timed
        )
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        plans = [r for r in env.organs.requests if r.context.get("task") == "plan"]
        replies = [r for r in env.organs.requests if r.context.get("task") == "reply"]
        assert plans and replies
        plan_text = _request_text(plans[0])
        reply_text = _request_text(replies[0])
        assert expected_agenda in plan_text
        assert expected_affinity_label in plan_text
        assert expected_topic in plan_text
        assert expected_topic in reply_text
        assert expected_note in reply_text
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_1_stale_only_unread_carries_person_context(tmp_path: Path) -> None:
    env = _make_env(tmp_path, organs=ProactiveOrgans(on_plan=_reply_and_stop()))
    try:
        await env.social.add_thread(
            env.friend_id, "旧未读话题", "synth:stale", _scope_for(FRIEND_KEY)
        )
        _append_inbox(
            env,
            FRIEND_KEY,
            "昨天的旧消息",
            message_id="stale-1",
            timestamp=NOW - timedelta(minutes=30),
            trust=TrustLevel.VERIFIED_CONTACT,
            visibility=VisibilityScope.PRIVATE,
        )
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(FRIEND_KEY, "小红"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        plans = [r for r in env.organs.requests if r.context.get("task") == "plan"]
        replies = [r for r in env.organs.requests if r.context.get("task") == "reply"]
        assert plans and replies
        plan_text = _request_text(plans[0])
        reply_text = _request_text(replies[0])
        assert "问小红猫最近怎么样" in plan_text
        assert "你对这个人的好感" in plan_text
        assert "旧未读话题" in plan_text
        assert "小红喜欢聊猫和电影" in reply_text
        assert "旧未读话题" in reply_text
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize(
    ("key", "is_owner", "multi_segment"),
    [
        (OWNER_KEY, True, False),
        (OWNER_KEY, True, True),
        (FRIEND_KEY, False, False),
        (FRIEND_KEY, False, True),
    ],
)
async def test_h02_2_confirmed_delivery_accounts_once_and_guards_interests(
    tmp_path: Path,
    key: ConversationKey,
    is_owner: bool,
    multi_segment: bool,
) -> None:
    reply_text = (
        "这是第一段专门用来测试多段主动发送的完整句子，长度足够被正常拆分。/// "
        "这是第二段专门用来测试多段主动发送的完整句子，确认只记账一次。"
        if multi_segment
        else "只说一句"
    )
    commit_what = "明天一起回顾进度"
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what=commit_what, interest_text="天文摄影"),
        reply_text=reply_text,
    )
    env = _make_env(tmp_path, organs=organs, split_reply_enabled=multi_segment)
    try:
        person_id = env.owner_id if is_owner else env.friend_id
        before_streak = env.social.interaction(person_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(key, "目标私聊"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        assert len(env.sent) >= 1
        # Advance clock so multi-segment replies are flushed through outbox.
        for _ in range(3):
            for msg in list(env.sent):
                confirm = getattr(msg, "confirm_delivery", None)
                if confirm is not None:
                    confirm()
            env.clock.advance(timedelta(seconds=5))
            await env.heartbeat.beat()
        if multi_segment:
            assert len(env.sent) == 2
        after_streak = env.social.interaction(person_id).unanswered_outbound_streak
        assert after_streak == before_streak + 1
        open_items = env.agenda.open_items(person_id)
        committed = [item for item in open_items if item.content == commit_what]
        assert len(committed) == 1
        active_interests = env.interests.active()
        if is_owner:
            assert len(active_interests) == 1
            assert active_interests[0].text == "天文摄影"
            assert active_interests[0].source_record_id is not None
            assert active_interests[0].source_record_id > 0
            reply_msgs = [r for r in _reply_records(env) if r.actor_type.value == "me"]
            assert active_interests[0].source_record_id == reply_msgs[-1].id
        else:
            assert active_interests == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_3_rejected_delivery_records_no_accounting_or_commitment(tmp_path: Path) -> None:
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what="不应该落库的承诺", interest_text="不应该写入的兴趣")
    )
    env = _make_env(tmp_path, organs=organs)
    try:
        before_streak = env.social.interaction(env.owner_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        [outgoing] = env.sent
        report_failure = getattr(outgoing, "report_delivery_failure", None)
        assert report_failure is not None
        report_failure("模拟投递被拒")
        await env.heartbeat.beat()
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == before_streak
        assert all(
            item.content != "不应该落库的承诺" for item in env.agenda.open_items(env.owner_id)
        )
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_3_identity_change_before_delivery_aborts(tmp_path: Path) -> None:
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what="改绑后不应写入", interest_text="改绑后不应改兴趣")
    )
    env = _make_env(tmp_path, organs=organs)
    try:
        before_streak = env.social.interaction(env.owner_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        # Simulate account ownership changing before outcome collection/delivery.
        new_contact = env.people.meet("qq", "300003", "新绑定者")
        with sqlite3.connect(env.db_path) as conn:
            conn.execute(
                "UPDATE accounts SET person_id = ? WHERE platform = ? AND account_id = ?",
                (new_contact.id, "qq", OWNER_QQ),
            )
            conn.commit()
        await env.heartbeat.beat()
        assert env.sent == []
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == before_streak
        assert all(item.content != "改绑后不应写入" for item in env.agenda.open_items(env.owner_id))
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_3_cancelled_delivery_during_typing_delay_records_nothing(
    tmp_path: Path,
) -> None:
    state = {"allow": True}
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what="取消后不应写入", interest_text="取消后不应改兴趣"),
        reply_text=(
            "这是第一段等待回执期间将被取消的回复内容。/// "
            "这是第二段因失权而不应再被发出的回复内容。"
        ),
    )
    env = _make_env(tmp_path, organs=organs, split_reply_enabled=True, typing_delay_enabled=True)
    env.heartbeat._platform_route_allowed = lambda _key: state["allow"]
    if env.heartbeat._conversation.platform_history is not None:
        env.heartbeat._conversation.platform_history.allows = lambda _key: state["allow"]
    try:
        before_streak = env.social.interaction(env.owner_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        assert len(env.sent) == 1
        state["allow"] = False
        env.clock.advance(timedelta(seconds=30))
        await env.heartbeat.beat()
        # Second segment is cancelled by can_deliver() before sending; reject first as well.
        assert len(env.sent) == 1
        report_failure = getattr(env.sent[0], "report_delivery_failure", None)
        assert report_failure is not None
        report_failure("模拟取消投递")
        await env.heartbeat.beat()
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == before_streak
        assert all(item.content != "取消后不应写入" for item in env.agenda.open_items(env.owner_id))
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_3_permission_revoked_before_delivery_aborts(tmp_path: Path) -> None:
    state = {"allow": True}
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what="失权后不应写入", interest_text="失权后不应改兴趣")
    )
    env = _make_env(tmp_path, organs=organs)
    env.heartbeat._platform_route_allowed = lambda _key: state["allow"]
    if env.heartbeat._conversation.platform_history is not None:
        env.heartbeat._conversation.platform_history.allows = lambda _key: state["allow"]
    try:
        before_streak = env.social.interaction(env.owner_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        state["allow"] = False
        await env.heartbeat.beat()
        assert env.sent == []
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == before_streak
        assert all(item.content != "失权后不应写入" for item in env.agenda.open_items(env.owner_id))
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize("key", [GROUP_KEY, UNKNOWN_KEY, TEMP_KEY])
async def test_h02_4_negative_controls_do_not_invent_person_or_inbound(
    tmp_path: Path,
    key: ConversationKey,
) -> None:
    organs = ProactiveOrgans(on_plan=_reply_and_stop(interest_text="禁止写入"))
    env = _make_env(tmp_path, organs=organs)
    try:
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(key, "负例会话"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        if env.sent:
            confirm = getattr(env.sent[0], "confirm_delivery", None)
            if confirm is not None:
                confirm()
            await env.heartbeat.beat()
        assert env.people.find("qq", UNKNOWN_QQ) is None
        assert env.interests.active() == []
        messages = _reply_records(env)
        assert all(record.actor_type.value == "me" for record in messages)
        for record in messages:
            assert "in_reply_to" not in record.metadata
            assert "in_reply_to_inbox_ids" not in record.metadata
        if key == FRIEND_KEY:
            assert env.social.interaction(env.friend_id).unanswered_outbound_streak == 0
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


def _delivered_records(env: ProactiveEnv):
    return env.timeline.query(
        TimelineQuery(event_type=EVENT_REPLY_DELIVERED, latest=True, limit=20)
    )


def _rebind_account(env: ProactiveEnv, platform: str, account_id: str, new_person_id: int) -> None:
    with sqlite3.connect(env.db_path) as conn:
        conn.execute(
            "UPDATE accounts SET person_id = ? WHERE platform = ? AND account_id = ?",
            (new_person_id, platform, account_id),
        )
        conn.commit()


async def test_h02_3_inflight_owner_rebind_preserves_delivery_and_blocks_settlement(
    tmp_path: Path,
) -> None:
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what="在途改绑不应写入", interest_text="在途改绑不应改兴趣")
    )
    env = _make_env(tmp_path, organs=organs)
    try:
        before_streak = env.social.interaction(env.owner_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        [out] = env.sent
        can_deliver = getattr(out, "can_deliver", None)
        confirm = getattr(out, "confirm_delivery", None)
        assert can_deliver is not None and can_deliver()
        assert confirm is not None
        new_contact = env.people.meet("qq", "300003", "新绑定者")
        _rebind_account(env, "qq", OWNER_QQ, new_contact.id)
        assert not can_deliver()
        confirm()
        await env.heartbeat.beat()
        assert _delivered_records(env)
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == before_streak
        assert env.social.interaction(new_contact.id).unanswered_outbound_streak == 0
        assert all(
            item.content != "在途改绑不应写入" for item in env.agenda.open_items(env.owner_id)
        )
        assert all(
            item.content != "在途改绑不应写入" for item in env.agenda.open_items(new_contact.id)
        )
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


@pytest.mark.parametrize("mode", ["route_revoked", "inbox_revoked", "session_disabled"])
async def test_h02_3_inflight_permission_loss_preserves_delivery_and_blocks_settlement(
    tmp_path: Path,
    mode: str,
) -> None:
    state = {"allow": True}
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what="在途失权不应写入", interest_text="在途失权不应改兴趣")
    )
    env = _make_env(tmp_path, organs=organs)
    if mode == "route_revoked":
        env.heartbeat._platform_route_allowed = lambda _key: state["allow"]
        if env.heartbeat._conversation.platform_history is not None:
            env.heartbeat._conversation.platform_history.allows = lambda _key: state["allow"]
    elif mode == "inbox_revoked":
        assert env.heartbeat._platform_inbox is not None
        env.heartbeat._platform_inbox.allows = lambda _key: state["allow"]
    else:
        env.heartbeat._session_enabled = lambda key: state["allow"]
    try:
        before_streak = env.social.interaction(env.owner_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        [out] = env.sent
        can_deliver = getattr(out, "can_deliver", None)
        confirm = getattr(out, "confirm_delivery", None)
        assert can_deliver is not None and can_deliver()
        assert confirm is not None
        state["allow"] = False
        if mode != "inbox_revoked":
            assert not can_deliver()
        confirm()
        await env.heartbeat.beat()
        assert _delivered_records(env)
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == before_streak
        assert all(
            item.content != "在途失权不应写入" for item in env.agenda.open_items(env.owner_id)
        )
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_3_deferred_settlement_rechecks_after_confirm_before_flush(
    tmp_path: Path,
) -> None:
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(
            commit_what="延迟结算改绑不应写入", interest_text="延迟结算改绑不应改兴趣"
        )
    )
    env = _make_env(tmp_path, organs=organs)
    try:
        before_streak = env.social.interaction(env.owner_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        [out] = env.sent
        can_deliver = getattr(out, "can_deliver", None)
        confirm = getattr(out, "confirm_delivery", None)
        assert can_deliver is not None and can_deliver()
        assert confirm is not None
        confirm()
        new_contact = env.people.meet("qq", "300004", "回执后改绑者")
        _rebind_account(env, "qq", OWNER_QQ, new_contact.id)
        await env.heartbeat.beat()
        assert _delivered_records(env)
        assert env.social.interaction(env.owner_id).unanswered_outbound_streak == before_streak
        assert env.social.interaction(new_contact.id).unanswered_outbound_streak == 0
        assert all(
            item.content != "延迟结算改绑不应写入" for item in env.agenda.open_items(env.owner_id)
        )
        assert all(
            item.content != "延迟结算改绑不应写入" for item in env.agenda.open_items(new_contact.id)
        )
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_3_mid_settlement_rebind_blocks_remaining_writes(tmp_path: Path) -> None:
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(
            commit_what="结算途中改绑不应写入", interest_text="结算途中改绑不应改兴趣"
        )
    )
    env = _make_env(tmp_path, organs=organs)
    new_contact = env.people.meet("qq", "300005", "中途改绑者")
    original_note = env.social.note_interaction

    async def note_then_rebind(
        person_id: int,
        *,
        outbound: bool,
        at: datetime | None = None,
        inbox_order: int | None = None,
    ) -> None:
        await original_note(person_id, outbound=outbound, at=at, inbox_order=inbox_order)
        _rebind_account(env, "qq", OWNER_QQ, new_contact.id)

    env.social.note_interaction = note_then_rebind  # type: ignore[method-assign]
    try:
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(OWNER_KEY, "维护员"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        [out] = env.sent
        confirm = getattr(out, "confirm_delivery", None)
        assert confirm is not None
        confirm()
        await env.heartbeat.beat()
        assert _delivered_records(env)
        assert all(
            item.content != "结算途中改绑不应写入" for item in env.agenda.open_items(env.owner_id)
        )
        assert all(
            item.content != "结算途中改绑不应写入" for item in env.agenda.open_items(new_contact.id)
        )
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_3_inflight_friend_rebind_preserves_delivery_and_blocks_settlement(
    tmp_path: Path,
) -> None:
    organs = ProactiveOrgans(
        on_plan=_reply_and_stop(commit_what="好友改绑不应写入", interest_text="禁止写入")
    )
    env = _make_env(tmp_path, organs=organs)
    try:
        before_streak = env.social.interaction(env.friend_id).unanswered_outbound_streak
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(FRIEND_KEY, "小红"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        [out] = env.sent
        can_deliver = getattr(out, "can_deliver", None)
        confirm = getattr(out, "confirm_delivery", None)
        assert can_deliver is not None and can_deliver()
        assert confirm is not None
        new_contact = env.people.meet("qq", "300006", "好友新绑定者")
        _rebind_account(env, "qq", FRIEND_QQ, new_contact.id)
        assert not can_deliver()
        confirm()
        await env.heartbeat.beat()
        assert _delivered_records(env)
        assert env.social.interaction(env.friend_id).unanswered_outbound_streak == before_streak
        assert env.social.interaction(new_contact.id).unanswered_outbound_streak == 0
        assert all(
            item.content != "好友改绑不应写入" for item in env.agenda.open_items(env.friend_id)
        )
        assert all(
            item.content != "好友改绑不应写入" for item in env.agenda.open_items(new_contact.id)
        )
        assert env.interests.active() == []
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()


async def test_h02_4_fresh_unread_preserves_intake_and_in_reply_to(tmp_path: Path) -> None:
    organs = ProactiveOrgans(on_plan=_reply_and_stop())
    env = _make_env(tmp_path, organs=organs, initiative=InitiativeConfig())
    try:
        msg = _append_inbox(
            env,
            FRIEND_KEY,
            "刚发的新消息",
            message_id="fresh-1",
            timestamp=NOW,
            trust=TrustLevel.VERIFIED_CONTACT,
            visibility=VisibilityScope.PRIVATE,
        )
        await navigation_enter.enter(env.heartbeat._navigation, _enter_entry(FRIEND_KEY, "小红"))
        await env.heartbeat.wait_for_thought()
        await env.heartbeat.beat()
        assert len(env.sent) == 1
        confirm = getattr(env.sent[0], "confirm_delivery", None)
        assert confirm is not None
        confirm()
        await env.heartbeat.beat()
        reply_msgs = [r for r in _reply_records(env) if r.actor_type.value == "me"]
        assert reply_msgs
        assert reply_msgs[-1].metadata.get("in_reply_to_inbox_ids") == [msg.id]
        assert not reply_msgs[-1].metadata.get("initiative")
        assert env.social.interaction(env.friend_id).unanswered_outbound_streak == 1
    finally:
        await env.heartbeat.shut_down()
        env.close_sync()
