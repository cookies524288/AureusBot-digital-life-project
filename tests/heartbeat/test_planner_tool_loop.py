"""Planner 工具循环配置骨架，D158 第 1 小步仍保持旧执行行为。"""

from aureus.heartbeat.planner_tools import PlannerToolLoopConfig


def test_planner_tool_loop_config_defaults_match_d158() -> None:
    assert PlannerToolLoopConfig() == PlannerToolLoopConfig(8, 4, 12, 2)


def test_planner_tool_loop_config_accepts_explicit_limits() -> None:
    assert PlannerToolLoopConfig(3, 2, 5, 1) == PlannerToolLoopConfig(
        max_rounds=3,
        max_calls_per_round=2,
        max_total_calls=5,
        duplicate_call_limit=1,
    )
