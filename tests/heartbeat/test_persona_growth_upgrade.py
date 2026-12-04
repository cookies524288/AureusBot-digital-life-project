"""使用假器官和合成时间线验收 D296 人设成长。"""

import pytest

from aureus.common import PersonaGrowthConfig
from aureus.heartbeat.persona_growth import read_material
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_persona_growth_flow import LAYER, GrowthEnv
from tests.heartbeat.test_persona_growth_flow import env as env


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verdict,event,reason",
    [
        ('{"conflict":true}', "persona_unchanged", "immutable_conflict"),
        ('{"conflict":"false"}', "persona_review_failed", "immutable_review_failed"),
        (RuntimeError("无 judge"), "persona_review_failed", "immutable_review_failed"),
    ],
)
async def test_immutable_conflict_rejects_and_fails_closed_on_judge_error(
    env: GrowthEnv,
    verdict: str | Exception,
    event: str,
    reason: str,
) -> None:
    env.summary.verdict = verdict
    heartbeat = env.growth()
    env.suggest([env.user_material()])
    env.hour(17, 22)
    await heartbeat.beat()
    await env.finish(heartbeat)
    [record] = env.records(event)
    assert record.metadata.get("failure", record.metadata.get("rejected")) == reason
    assert env.history.latest_self_change(LAYER) is None


@pytest.mark.asyncio
async def test_persona_growth_optional_diary_and_whitelisted_high_affinity_friend(
    env: GrowthEnv,
) -> None:
    heartbeat = env.growth()
    actor = {"message_type": "private", "trust": "verified_contact", "person_id": 9}
    env.timeline.append(
        "message", "合成主人私聊", ActorType.USER, visibility=VisibilityScope.USER_ONLY
    )
    env.timeline.append("diary_written", "今天的合成日记摘要", ActorType.ME)
    env.timeline.append(
        "message",
        "白名单的合成私聊",
        ActorType.PERSON,
        visibility=VisibilityScope.USER_ONLY,
        metadata=actor,
    )
    env.timeline.append(
        "message", "合成群聊", ActorType.PERSON, visibility=VisibilityScope.GROUP, metadata=actor
    )
    env.timeline.append(
        "message",
        "另一人的合成私聊",
        ActorType.PERSON,
        visibility=VisibilityScope.USER_ONLY,
        metadata={**actor, "person_id": 10},
    )
    tracker = heartbeat._persona_growth
    assert tracker is not None
    default = read_material(env.timeline, env.calendar, env.clock.now(), 6000)
    assert len(default) == 1 and "主人私聊" in default[0].text
    tracker.config = PersonaGrowthConfig(
        include_diary=True,
        include_whitelisted_friends=True,
        whitelisted_friend_person_ids=(9,),
    )
    affinity = 80.0
    tracker._affinity = lambda _person: affinity
    assert [line.text.split("：")[-1] for line in tracker._material(env.clock.now())] == [
        "合成主人私聊",
        "今天的合成日记摘要",
        "白名单的合成私聊",
    ]
    affinity = 69.0
    assert all("白名单" not in line.text for line in tracker._material(env.clock.now()))
