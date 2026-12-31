"""把已有合成场景意图编成真实规划器工具响应。"""

import json
from typing import Any

from aureus.organs import OrganRequest, OrganResponse, ToolCall


def is_reply_review(request: OrganRequest) -> bool:
    """只认最新工具回执确认的送达，查询、切窗和无效调用都不算。"""
    return bool(
        request.tool_history
        and request.tool_history[-1].results[-1].content.startswith("回复已送达。")
    )


def plan_response(request: OrganRequest, fixture: str | dict[str, Any]) -> OrganResponse:
    """无效的旧夹具继续模拟普通文本，绝不产生发言工具。"""
    if isinstance(fixture, str):
        try:
            data = json.loads(fixture)
        except ValueError:
            return OrganResponse(request.organ_id, fixture)
    else:
        data = fixture.copy()
    if not isinstance(data, dict):
        return OrganResponse(request.organ_id, "不是规划对象")
    reply = data.pop("reply", None)
    keywords = data.pop("recall", None)
    stay = data.pop("stay_in_conversation", None)
    read_inbox = data.pop("read_inbox", None)
    available = {tool.name for tool in request.tools}
    navigation = None
    if read_inbox is True or (stay is False and reply is False):
        navigation = ToolCall(
            "leave_conversation",
            "synthetic_leave",
            {
                "open_lobby": read_inbox is True,
            },
        )
    elif stay is True:
        navigation = ToolCall("wait", "synthetic_wait", {"seconds": 300})
    if is_reply_review(request):
        call = navigation or ToolCall("stop", "synthetic_end", {})
        assert call.name in available
    elif reply is True and keywords is not None and not request.tool_history:
        call = ToolCall("query_memory", "synthetic_query", {"keywords": keywords})
    elif reply is True:
        direction = data.pop("intent", None)
        reference = data.pop("reply_reference", None)
        if direction or reference:
            data.setdefault("monologue", f"我想{reference or direction}")
        call = ToolCall("reply", "synthetic_reply", data)
    elif reply is False:
        call = navigation or ToolCall("stop", "synthetic_stop", {})
    else:
        return OrganResponse(request.organ_id, json.dumps(data))
    return OrganResponse(request.organ_id, "", tool_calls=(call,))
