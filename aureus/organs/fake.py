"""假器官（用于测试和演示）"""

from __future__ import annotations

import json

from aureus.organs.interface import (
    RERANKER,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    RerankResponse,
    RerankScore,
    ToolCall,
)


class FakeReplyer:
    """假的回复器官，返回固定模板"""

    def __init__(self, organ_id: str = "fake_replyer"):
        self.organ_id = organ_id

    async def process(self, request: OrganRequest) -> OrganResponse:
        """返回一个简单的模板回复（D66、D69：假器官不再读旧的生物模型）。"""
        reply = f"收到。{request.prompt[:20]}... 让我想想。"
        return OrganResponse(
            organ_id=self.organ_id,
            suggestion=reply,
            confidence=0.7,
            metadata={"type": "fake"},
        )


class FakePlanner:
    """假的规划器官，返回固定建议"""

    def __init__(self, organ_id: str = "fake_planner"):
        self.organ_id = organ_id

    async def process(self, request: OrganRequest) -> OrganResponse:
        """返回一个简单的规划建议（D66、D69：假器官不再读旧的生物模型）。"""
        task = request.context.get("task")
        if task in ("reply", "initiative_reply"):
            return await FakeReplyer(self.organ_id).process(request)
        if task == "plan":
            calls = ()
            available = {tool.name for tool in request.tools}
            replied = any(
                call.name == "reply" for step in request.tool_history for call in step.calls
            )
            if "reply" in available and not replied:
                calls = (
                    ToolCall(
                        "reply",
                        "fake_reply",
                        {
                            "monologue": "我想回应用户",
                            "reason": "模拟规划建议",
                        },
                    ),
                )
            elif "stop" in available:
                calls = (ToolCall("stop", "fake_stop", {}),)
            return OrganResponse(self.organ_id, "", metadata={"type": "fake"}, tool_calls=calls)
        if task == "inbox_select":
            candidates = json.loads(request.prompt.splitlines()[-1])
            if candidates:
                choice = candidates[0]
                plan = json.dumps(
                    {
                        "conversation": choice["id"],
                        "count": min(choice["unread"], request.context["read_limit"]),
                    }
                )
            else:
                plan = '{"conversation":null}'
        elif task == "initiative_plan":
            plan = '{"reach_out":false,"reason":"模拟规划建议"}'
        else:
            plan = '{"reply":true,"intent":"回应用户","reason":"模拟规划建议"}'
        return OrganResponse(
            organ_id=self.organ_id,
            suggestion=plan,
            confidence=0.8,
            metadata={"type": "fake"},
        )


class FakeReranker:
    """离线为候选按共有字符计分，平局沿用输入顺序。"""

    organ_id = RERANKER

    async def process(self, request: OrganRequest) -> OrganResponse:
        """提供确定性分数，无外部请求和记账。"""
        ranking = request.rerank
        if ranking is None:
            raise OrganCallError(self.organ_id, ["没有重排序请求"])
        query = set(ranking.query.casefold())
        scores = [
            RerankScore(index, float(len(query.intersection(document.casefold()))))
            for index, document in enumerate(ranking.documents)
        ]
        scores.sort(key=lambda result: -result.score)
        return OrganResponse(
            self.organ_id,
            "",
            ranking=RerankResponse(tuple(scores[: ranking.top_n]), "fake_reranker"),
        )
