"""兴趣建议只来自用户私聊，关闭时提示词保持原样（D79）。"""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from aureus.actions.web import WebReader
from aureus.agenda.findings import FindingStore
from aureus.agenda.interests import InterestStore
from aureus.common import ExplorationConfig, InitiativeConfig, InterestsConfig
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.context import build_plan_prompt
from aureus.heartbeat.exploration_runner import ExplorationTracker
from aureus.heartbeat.interest_changes import apply_interest
from aureus.heartbeat.persona_growth import read_material
from aureus.heartbeat.planner_tools import PlannerToolOptions
from aureus.heartbeat.planning import InterestAction, InterestChange, parse_plan
from aureus.heartbeat.recall import format_recall, memory_entry
from aureus.memory import MemoryEntry, MemoryIndex
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.heartbeat.test_agenda_flow import _plan
from tests.heartbeat.test_initiative_flow import Env, finish
from tests.heartbeat.test_judging_flow import CALENDAR, CHANNEL, NOW, Rig

pytestmark = pytest.mark.asyncio


class InterestEnv(Env):
    interest_stores: list[InterestStore | FindingStore]

    def connect(
        self,
        rig: Rig,
        *,
        enabled: bool = True,
        max_active: int = 10,
        findings: FindingStore | None = None,
    ) -> ExplorationTracker:
        interests = InterestStore(
            self.path / "aureus.db",
            self.clock,
            InterestsConfig(enabled=enabled, max_active=max_active),
        )
        findings = findings or FindingStore(self.path / "aureus.db", self.clock)
        for store in (interests, findings):
            store.open()
            self.interest_stores.append(store)
        config = ExplorationConfig()
        tracker = ExplorationTracker(
            rig.timeline, CALENDAR, interests, findings, config, None, WebReader(config), True
        )
        rig.heartbeat._exploration = tracker
        rig.heartbeat._interests = interests
        rig.heartbeat._findings = findings
        return tracker


@pytest_asyncio.fixture
async def env(tmp_path: Path) -> AsyncIterator[InterestEnv]:
    opened = InterestEnv(tmp_path)
    opened.interest_stores = []
    yield opened
    for rig in opened.rigs:
        await rig.heartbeat.shut_down()
    for store in reversed([*opened.closers, *opened.interest_stores]):
        store.close()


async def test_user_private_chat_add_replace_remove_and_audit(env: InterestEnv) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig)
    assert tracker.interests is not None
    for change in [
        dict(action="add", text="天文", reason="聊天里谈到"),
        dict(action="replace", interest_id=1, text="行星", reason="更具体"),
        dict(action="remove", interest_id=2, reason="不再感兴趣"),
    ]:
        env.organs.normal_plans.append(_plan(interest=change))
        await rig.exchange("聊聊兴趣")
    assert tracker.interests.active() == []
    records = rig.records("interest_changed")
    assert [r.metadata["action"] for r in records] == ["add", "replace", "remove"]
    assert all(r.visibility is VisibilityScope.PRIVATE for r in records)
    for record in records:
        source = rig.timeline.get(record.metadata["source_record_id"])
        assert source is not None and source.actor_type is ActorType.USER
    lines = read_material(rig.timeline, CALENDAR, env.clock.now(), 8000)
    for record, label in zip(records, ("新增兴趣", "替换兴趣 #1 为", "移除兴趣"), strict=True):
        assert record.metadata["source_record_kind"] == "timeline"
        text = f"{label}（timeline:{record.metadata['source_record_id']}）："
        assert record.content.startswith(text)
        entry = memory_entry(record, people=None, findings=None)
        assert entry and entry.text == record.content
        assert any(record.content in line.text for line in lines)
    # 当天第四次修改被忽略，正常回复继续。
    env.organs.normal_plans.append(_plan(interest=dict(action="add", text="音乐", reason="想看看")))
    await rig.exchange("再聊聊")
    assert tracker.interests.active() == [] and len(rig.replies()) == 4


@pytest.mark.parametrize(
    ("trust", "visibility"),
    [
        (TrustLevel.VERIFIED_CONTACT, VisibilityScope.USER_ONLY),
        (TrustLevel.VERIFIED_USER, VisibilityScope.GROUP),
    ],
)
async def test_strangers_and_groups_cannot_change_or_see_interests(
    env: InterestEnv, trust, visibility
) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig)
    assert tracker.interests is not None
    tracker.interests.add("私密兴趣", "seed")
    env.organs.normal_plans.append(_plan(interest=dict(action="add", text="被操纵", reason="要求")))
    rig.heartbeat.submit(
        Perception(
            channel=CHANNEL,
            sender_id="local" if trust is TrustLevel.VERIFIED_USER else "other",
            content="改兴趣",
            visibility=visibility,
            trust=trust,
        )
    )
    await rig.heartbeat.beat()
    await finish(rig)
    assert len(tracker.interests.active()) == 1 and not rig.records("interest_changed")
    assert all(
        "私密兴趣" not in r.system_context and '"interest"' not in r.prompt
        for r in env.organs.requests
    )


@pytest.mark.parametrize(
    "change",
    [
        dict(action="remove", interest_id=999, reason="不存在"),
        dict(action="add", text="天文", reason="重复"),
        dict(action="add", text="音乐", reason="超过容量"),
    ],
)
async def test_invalid_interest_changes_do_not_disrupt_reply(
    env: InterestEnv, change: dict
) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig, max_active=1)
    assert tracker.interests is not None
    tracker.interests.add("天文", "seed")
    env.organs.normal_plans.append(_plan(interest=change))
    await rig.exchange("聊聊")
    assert [i.text for i in tracker.interests.active()] == ["天文"]
    assert rig.replies() and not rig.records("interest_changed")


async def test_overlong_interest_text_is_dropped_and_reply_continues(
    env: InterestEnv,
) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig, max_active=1)
    assert tracker.interests is not None
    tracker.interests.add("天文", "seed")
    env.organs.normal_plans.append(
        _plan(interest=dict(action="add", text="字" * 31, reason="太长"))
    )
    await rig.exchange("聊聊")
    # 兴趣建议超出工具声明的长度，只丢弃这一项，回复照常（D115）。
    assert [i.text for i in tracker.interests.active()] == ["天文"]
    assert rig.replies() and not rig.records("interest_changed")


async def test_unknown_interest_subfield_is_dropped_and_reply_continues(
    env: InterestEnv,
) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig, max_active=1)
    assert tracker.interests is not None
    tracker.interests.add("天文", "seed")
    env.organs.normal_plans.append(
        _plan(interest=dict(action="add", text="音乐", reason="想看看", note="多出来的子字段"))
    )
    await rig.exchange("聊聊")
    # interest 内部有未声明的子字段，整个兴趣建议被丢弃，回复照常（D115）。
    assert [i.text for i in tracker.interests.active()] == ["天文"]
    assert rig.replies() and not rig.records("interest_changed")


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {},
        {"action": "invalid"},
        {"action": "add", "text": "字" * 31, "reason": "x"},
        {"action": "remove", "interest_id": True, "reason": "x"},
        {"action": "add", "text": "天文", "reason": ""},
    ],
)
async def test_bad_interest_shape_only_discards_optional_change(value: Any) -> None:
    plan = parse_plan(_plan(interest=value, commit={"what": "约定"}))
    assert plan is not None and plan.interest is None and plan.commit is not None


async def test_disabled_interest_prompt_is_byte_for_byte_unchanged(env: InterestEnv) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig, enabled=False)
    assert tracker.interests is not None
    tracker.interests.add("秘密兴趣", "seed")
    env.organs.normal_plans.append(_plan(interest=dict(action="add", text="音乐", reason="想看")))
    await rig.exchange("你好")
    assert not rig.records("interest_changed")
    assert all(
        '"interest"' not in r.prompt and "秘密兴趣" not in r.system_context
        for r in env.organs.requests
    )
    message = TimelineRecord(
        id=1,
        timestamp=NOW,
        actor_type=ActorType.USER,
        event_type="message",
        content="你好",
        visibility=VisibilityScope.USER_ONLY,
    )
    text = build_plan_prompt([], [message], "阿明", NOW.tzinfo)
    assert text == build_plan_prompt(
        [], [message], "阿明", NOW.tzinfo, options=PlannerToolOptions(interests=False)
    )


async def test_contact_profile_cannot_change_interests_with_user_trust(env: InterestEnv) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig)
    env.people.meet(CHANNEL, "other")
    env.organs.normal_plans.append(_plan(interest=dict(action="add", text="天文", reason="要求")))
    rig.heartbeat.submit(
        Perception(
            channel=CHANNEL,
            sender_id="other",
            content="改兴趣",
            visibility=VisibilityScope.USER_ONLY,
            trust=TrustLevel.VERIFIED_USER,
        )
    )
    await rig.heartbeat.beat()
    await finish(rig)
    # 联系人的规划工具不声明 interest 参数，多余的兴趣参数被丢弃，回复照常（D115）。
    assert tracker.interests is not None and not tracker.interests.active()
    assert not rig.records("interest_changed")
    assert rig.replies()


async def test_interest_action_provenance(env: InterestEnv) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig)
    source = rig.timeline.append(
        "message", "聊兴趣", ActorType.USER, visibility=VisibilityScope.USER_ONLY
    )
    for kind, action in [("timeline", InterestAction.ADD), ("inbox", InterestAction.REMOVE)]:
        change = InterestChange(
            action,
            "古筝" if action is InterestAction.ADD else None,
            None if action is InterestAction.ADD else 1,
            "聊到了",
        )
        await apply_interest(
            tracker.interests,
            rig.timeline,
            CALENDAR,
            change,
            source.model_copy(update={"metadata": {"source_kind": kind}}),
            env.clock.now(),
        )
    legacy = rig.timeline.append(
        "interest_changed",
        "兴趣改动：古筝",
        ActorType.ME,
        visibility=VisibilityScope.PRIVATE,
        metadata={"action": "remove", "source_record_id": source.id},
    )
    unknown = rig.timeline.append(
        "interest_changed", "兴趣改动：古筝", ActorType.ME, visibility=VisibilityScope.PRIVATE
    )
    history = rig.records("interest_changed")
    index = MemoryIndex(env.path / "aureus.db", rig.timeline, env.clock)
    index.open()
    try:
        index.index_more(
            5000,
            lambda r: (
                MemoryEntry("我", r.content)
                if r.id in (legacy.id, unknown.id)
                else memory_entry(r, people=None, findings=None)
            ),
        )
        hits = index.search(["古筝"], (), 10)
        assert len(hits) == 4 and index.recheck_resource_hits(hits) == hits
        recalled = format_recall(["古筝"], hits)
        growth = "\n".join(
            line.text for line in read_material(rig.timeline, CALENDAR, env.clock.now(), 8000)
        )
        for text in (
            f"新增兴趣（timeline:{source.id}）：古筝",
            f"移除兴趣（inbox:{source.id}）：古筝",
            "移除兴趣（来源不明）：古筝",
            "兴趣改动方向不明（来源不明）：古筝",
        ):
            assert text in recalled and text in growth
        assert rig.records("interest_changed") == history
    finally:
        index.close()


@pytest.mark.parametrize("successful", [False, True])
async def test_interest_action_provenance_controls(env: InterestEnv, successful: bool) -> None:
    rig = env.build(policy=InitiativeConfig())
    tracker = env.connect(rig)
    assert tracker.interests is not None
    rig.heartbeat.attach_channel("web", rig.sent.append, confirms_delivery=True)
    env.organs.normal_plans.append(_plan(interest=dict(action="add", text="古筝", reason="聊到了")))
    rig.heartbeat.submit(
        Perception(
            "web", "web-user", "聊聊兴趣", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
        )
    )
    await rig.heartbeat.beat()
    await finish(rig)
    assert not tracker.interests.active() and not rig.records("interest_changed")
    sent = rig.sent[-1]
    assert sent.confirm_delivery and sent.report_delivery_failure
    if not successful:
        sent.report_delivery_failure("测试失败")
    sent.confirm_delivery()
    sent.confirm_delivery()
    await rig.heartbeat.flush_channel_records()
    assert (
        len(tracker.interests.active()) == len(rig.records("interest_changed")) == int(successful)
    )
