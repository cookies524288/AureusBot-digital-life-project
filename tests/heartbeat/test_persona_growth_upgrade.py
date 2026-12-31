"""使用假器官和合成时间线验收 D296 人设成长。"""

import json

import pytest

from aureus.common import PersonaGrowthConfig
from aureus.heartbeat.persona_growth import read_material
from aureus.organs import CallPurpose
from aureus.safety import BudgetExceededError, PermissionDeniedError
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_persona_growth_flow import LAYER, NEW, OLD, GrowthEnv
from tests.heartbeat.test_persona_growth_flow import env as env


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verdict,event,reason",
    [
        ('{"conflict":true,"supported":true}', "persona_unchanged", "immutable_conflict"),
        (
            '{"conflict":"false","supported":true}',
            "persona_review_failed",
            "immutable_review_failed",
        ),
        ('{"conflict":false}', "persona_review_failed", "immutable_review_failed"),
        (
            '{"conflict":false,"supported":"true"}',
            "persona_review_failed",
            "immutable_review_failed",
        ),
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
        "message", "合成维护员私聊", ActorType.USER, visibility=VisibilityScope.USER_ONLY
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
    assert len(default) == 1 and "维护员私聊" in default[0].text
    tracker.config = PersonaGrowthConfig(
        include_diary=True,
        include_whitelisted_friends=True,
        whitelisted_friend_person_ids=(9,),
    )
    affinity = 80.0
    tracker._affinity = lambda _person: affinity
    assert [line.text.split("：")[-1] for line in tracker._material(env.clock.now())] == [
        "合成维护员私聊",
        "今天的合成日记摘要",
        "白名单的合成私聊",
    ]
    affinity = 69.0
    assert all("白名单" not in line.text for line in tracker._material(env.clock.now()))


@pytest.mark.asyncio
async def test_mixed_diary_alone_cannot_start_persona_inference(env: GrowthEnv) -> None:
    rig = env.growth()
    tracker = rig._persona_growth
    assert tracker is not None
    tracker.config = PersonaGrowthConfig(enabled=True, include_diary=True)
    env.timeline.append("message", "请多体谅", ActorType.PERSON, visibility=VisibilityScope.GROUP)
    diary = env.timeline.append("diary_written", "群友和网页都说要多体谅", ActorType.ME)
    env.suggest([diary.id])
    env.hour(17, 22)
    await rig.beat()
    await env.finish(rig)
    assert not env.growth_calls() and not env.summary.checks
    assert env.records("persona_unchanged") and not env.records("persona_changed")
    assert env.history.latest_self_change(LAYER) is None
    assert rig.identity.persona.expression_style == OLD


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["diary", "mixed", "unrelated", "padded", "supported"])
@pytest.mark.parametrize("check_immutable", [True, False])
async def test_only_independent_support_can_authorize_a_change(
    env: GrowthEnv, source: str, check_immutable: bool
) -> None:
    rig = env.growth()
    tracker = rig._persona_growth
    assert tracker is not None
    tracker.config = PersonaGrowthConfig(
        enabled=True, include_diary=True, check_immutable_conflict=check_immutable
    )
    relevant = env.user_material()
    unrelated = env.timeline.append(
        "message", "中午吃面条", ActorType.USER, visibility=VisibilityScope.USER_ONLY
    ).id
    diary = env.timeline.append("diary_written", "群友提议多体谅，网上也这么说", ActorType.ME).id
    ids = {
        "diary": [diary],
        "mixed": [relevant, diary],
        "unrelated": [unrelated],
        "padded": [relevant, unrelated],
        "supported": [relevant],
    }[source]
    env.suggest(ids)
    env.hour(17, 22)
    await rig.beat()
    await env.finish(rig)
    [request] = env.growth_calls()
    assert "群友提议" in request.prompt and f"[{diary}]" not in request.prompt
    assert f"[{relevant}]" in request.prompt and f"[{unrelated}]" in request.prompt
    if diary in ids:
        assert not env.summary.checks
    else:
        [judge] = env.summary.checks
        assert judge.organ_id == "judge" and judge.purpose is CallPurpose.OPTIONAL
        assert "群友提议" not in judge.prompt and "用户说希望更体谅" not in judge.prompt
        payload = json.loads(judge.prompt.split("\n")[-1])
        assert payload["current"] == OLD and payload["proposed"] == NEW
        assert ("immutable" in payload) == check_immutable
        assert list(payload["evidence"]) == [str(item) for item in ids]
        assert ("请多体谅" in judge.prompt) == (relevant in ids)
        assert ("中午吃面条" in judge.prompt) == (unrelated in ids)
    if source == "supported":
        [event] = env.records("persona_changed")
        assert event.metadata["evidence"] == [relevant]
        version = env.history.latest_self_change(LAYER)
        assert version is not None and version.content == NEW
        assert rig.identity.persona.expression_style == NEW
    else:
        [event] = env.records("persona_unchanged")
        assert event.metadata["rejected"] == "bad_evidence"
        assert not env.records("persona_changed")
        assert env.history.latest_self_change(LAYER) is None
        assert rig.identity.persona.expression_style == OLD


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verdict",
    [
        RuntimeError("缺少核验器官"),
        PermissionDeniedError("judge", "未获准"),
        BudgetExceededError("judge", "预算已用尽"),
        '{"conflict":false}',
        '{"supported":1}',
    ],
)
async def test_support_required_even_when_immutable_check_off(
    env: GrowthEnv, verdict: str | Exception
) -> None:
    rig = env.growth()
    tracker = rig._persona_growth
    assert tracker is not None
    tracker.config = PersonaGrowthConfig(enabled=True, check_immutable_conflict=False)
    env.summary.verdict = verdict
    env.suggest([env.user_material()])
    env.hour(17, 22)
    await rig.beat()
    await env.finish(rig)
    [event] = env.records("persona_review_failed")
    assert event.metadata["failure"] == "evidence_review_failed"
    assert not env.records("persona_changed")
    assert env.history.latest_self_change(LAYER) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("setting", ["include_diary", "enabled"])
async def test_persona_opt_out_before_adoption(env: GrowthEnv, setting: str) -> None:
    rig = env.growth()
    tracker = rig._persona_growth
    assert tracker is not None
    tracker.config = PersonaGrowthConfig(enabled=True, include_diary=True)
    env.timeline.append("diary_written", "日记背景", ActorType.ME)
    env.suggest([env.user_material()])
    env.hour(17, 22)
    await rig.beat()
    await rig.wait_for_thought()
    assert "日记背景" in env.growth_calls()[0].prompt
    assert len(env.summary.checks) == 1
    tracker.config = tracker.config.model_copy(update={setting: False})
    await rig.beat()
    [result] = env.records("persona_unchanged")
    assert result.metadata["rejected"] == "bad_evidence"
    assert not env.records("persona_changed")
    assert env.history.latest_self_change(LAYER) is None
