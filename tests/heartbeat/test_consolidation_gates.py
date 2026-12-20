"""用同一个合成网页窗口对照验证整理开关、预算与来源授权。"""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from aureus.body import Body, EnergyTier
from aureus.common import BodyConfig, MemoryConfig
from aureus.organs import CallAttempt
from aureus.safety import Ledger
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_recall_flow import MemoryEnv


@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["allowed", "disabled", "no_extract", "overdraft", "no_web"])
@pytest.mark.parametrize("night", [True, False])
async def test_platform_summary_respects_gates(tmp_path: Path, gate: str, night: bool) -> None:
    env = MemoryEnv(tmp_path)
    ledger = Ledger(env.database, env.clock, calendar=env.calendar)
    ledger.open()
    try:
        if night:
            env.clock.advance(timedelta(hours=3))
        body = Body(
            BodyConfig(night_start_hour=23),
            1000,
            ledger,
            env.clock,
            env.calendar,
            timeline=env.timeline,
        )
        if gate == "overdraft":
            ledger.record("replyer", [CallAttempt("offline", "fixture", 1000, 0)])
        assert body.read_sleep().night is night
        assert (body.read_energy().tier is EnergyTier.OVERDRAFT) == (gate == "overdraft")
        heart = env.build(
            MemoryConfig(
                consolidation_enabled=gate != "disabled",
                consolidation_extract_enabled=gate != "no_extract",
                consolidation_batch=1,
            ),
            body=body,
        )
        if gate != "no_web":
            heart.attach_channel("web", env.sent.append)
        heart.update_available_organs(frozenset({"summarizer"}))
        env.timeline.append(
            "message",
            "合成的网页来信",
            ActorType.USER,
            actor_id="local",
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web", "trust": "verified_user"},
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart._collect_finished_thought()
        assert [r.context.get("task") for r in env.organs.requests] == (
            ["memory_consolidation"] if gate == "allowed" else []
        )
        state = await heart.async_describe_state()
        line = next(line for line in state.splitlines() if line.startswith("长期记忆整理"))
        assert {
            "allowed": "格式",
            "disabled": "已关闭",
            "no_extract": "会话提取已关闭",
            "overdraft": "精力透支",
            "no_web": "暂无",
        }[gate] in line
        assert "合成的网页来信" not in state
        if gate == "allowed":
            reading = heart._reading
            assert reading is not None
            heart._reading = replace(reading, sleep=replace(reading.sleep, night=False))
            assert "等待夜间" not in heart.describe_state()
            assert "冷却" in heart.describe_state()
            heart._reading = replace(
                reading, energy=replace(reading.energy, optional_ceiling=10, used_today=10)
            )
            assert "可选预算" in heart.describe_state()
            heart._reading = reading
            await heart.beat()
            await heart.wait_for_thought()
            await heart._collect_finished_thought()
            assert "冷却" in heart.describe_state() and "格式" in heart.describe_state()
            heart.update_available_organs(frozenset())
            assert "缺少总结模型" in heart.describe_state()
            assert "格式" in heart.describe_state()
            assert len(env.organs.requests) == 1
    finally:
        for heart in env.rigs:
            await heart.shut_down()
        for store in (env.index, env.findings, env.people, env.timeline, ledger):
            store.close()
