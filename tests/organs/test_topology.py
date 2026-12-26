"""器官关系由登记表和正在使用的职责配置生成。"""

import pytest

from aureus.common.config import RuntimeConfig
from aureus.organs.topology import (
    ORGAN_DEFINITIONS,
    OrganDefinition,
    organ_connections,
    organ_tasks,
)


def test_registered_organ_inherits_core_ports_and_declares_its_successor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        ORGAN_DEFINITIONS, "observer", OrganDefinition("观察", "结果", (("planner", "传递观察"),))
    )
    edges = organ_connections([], RuntimeConfig())
    assert {
        (e["source"], e["target"], e["kind"])
        for e in edges
        if "observer" in (e["source"], e["target"])
    } == {
        (None, "observer", "call"),
        ("observer", None, "return"),
        ("observer", "planner", "relay"),
    }


def test_flow_shows_builtin_planner_and_replyer_despite_legacy_names() -> None:
    runtime = RuntimeConfig.model_validate(
        {"heartbeat": {"plan_organ": "legacy", "reply_organ": "legacy"}}
    )
    edges = organ_connections(["legacy"], runtime)
    relays = {(e["source"], e["target"]) for e in edges if e["kind"] == "relay"}
    assert relays == {
        ("planner", "replyer"),
        ("reranker", "fast_model"),
    }
    tasks = organ_tasks(runtime, {"planner", "fast_model", "judge"})
    assert "judge" not in tasks
    assert tasks["expression_quality"] == "judge"
    assert any(e["target"] == "planner" and "判断来信情绪" in (e["label"] or "") for e in edges)
    assert any(
        e["source"] is None and e["target"] == "replyer" and "生成回复" in (e["label"] or "")
        for e in edges
    )


def test_working_memory_summary_is_a_utils_job() -> None:
    runtime = RuntimeConfig()
    for available in ({"summarizer"}, {"summarizer", "utils"}):
        tasks = organ_tasks(runtime, available)
        assert tasks["working_memory_summary"] == "utils"
        assert tasks["memory_consolidation"] == "summarizer"
        assert tasks["fact_deduplication"] == "summarizer"
        assert tasks["conversation_episodes"] == "summarizer"
        assert tasks["expression_selection"] == "fast_model"
    tasks = organ_tasks(runtime, {"memory", "summarizer", "utils"})
    assert tasks["fact_deduplication"] == tasks["memory_consolidation"] == "memory"
    assert tasks["conversation_episodes"] == "memory"
    links = organ_connections([], runtime, {"summarizer", "utils"})
    assert [
        edge["target"]
        for edge in links
        if edge["kind"] == "call" and "压缩工作记忆" in (edge["label"] or "")
    ] == ["utils"]
