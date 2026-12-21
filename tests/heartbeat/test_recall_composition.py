"""D172 explicit recall, D402 natural recall and D454 packing in the same turn."""

from datetime import timedelta
from typing import Any

import pytest

from aureus.common import MemoryConfig
from aureus.memory import HistoricalMemory, MemoryHit, MemorySource
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(
    "mode", ["empty", "mixed", "overlap", "withdraw", "expired", "denied", "error", "disabled"]
)
async def test_empty_query_preserves_memory(
    env: MemoryEnv, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    natural = "蓝湾的日出记录"
    other = "红岩旧地图"
    both = "蓝湾和红岩的行程"
    automatic, explicit, common = [
        MemorySource("test", "memory", "paragraphs", (i,)) for i in range(3)
    ]
    env.index.publish(
        [
            HistoricalMemory(automatic, natural, valid_to=env.clock.now() + timedelta(seconds=1)),
            HistoricalMemory(explicit, other),
            *([HistoricalMemory(common, both)] if mode == "overlap" else []),
        ]
    )
    rig = env.build(MemoryConfig(knowledge_vector_enabled=False, recall_enabled=mode != "disabled"))
    env.organs.keywords = ["红岩"] if mode in {"overlap", "mixed"} else ["星图"]
    search = env.index.search

    def lookup(*args: Any, **kwargs: Any) -> list[MemoryHit]:
        if mode == "error" and args[0] == ("星图",):
            raise OSError("synthetic transport error")
        return search(*args, **kwargs)

    monkeypatch.setattr(env.index, "search", lookup)
    answer = env.organs.call

    async def call(request: OrganRequest) -> OrganResponse:
        if mode == "denied" and request.tool_history:
            raise CallRejectedError(request.organ_id, "synthetic denial")
        result = await answer(request)
        if request.tool_history:
            if mode == "withdraw":
                assert env.index.set_resources_removed([("history", 1)], True)
            elif mode == "expired":
                env.clock.advance(timedelta(seconds=1))
        return result

    env.organs.call = call
    await env.exchange(rig, content="还记得蓝湾吗？")
    first = env.organs.requests[0]
    assert (natural in dialogue_text(first)) is (mode != "disabled")
    if mode == "disabled":
        assert "query_memory" not in {tool.name for tool in first.tools}
        assert not env.index.searches
        return
    if mode in {"withdraw", "expired", "denied", "error"}:
        assert all(r.context["task"] != "reply" for r in env.organs.requests)
        assert ("来源已变化" in rig._conversation.recall.describe_recall()) is (
            mode in {"withdraw", "expired"}
        )
        assert rig._conversation.recall.status.query_failed is (mode == "error")
        return
    _, continued, reply = env.organs.requests
    query = continued.tool_history[0].results[0].content
    text = dialogue_text(reply)
    assert text.count(natural) == 1
    if mode == "empty":
        assert "命中：0 条" in query and other not in text
    else:
        assert other in query and text.index(other) < text.index(natural)
        assert text.count(both) == int(mode == "overlap")
    record = env.records("message")[-1]
    assert record.metadata["recall_source_keys"][-1] == automatic.encode()
    assert (
        len(record.metadata["recall_source_keys"]) == {"empty": 1, "mixed": 2, "overlap": 3}[mode]
    )
