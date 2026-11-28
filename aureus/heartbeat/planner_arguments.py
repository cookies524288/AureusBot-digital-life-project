"""Planner 工具参数的显式归一化（D180）。

模型常把篇幅写成英文、把是否判断写成中文或布尔、把数字写成字符串，
或把单个关键词写成字符串。这里只修正这些明确的写法差异；
归一化后的参数仍交给 Pydantic 严格校验，真正缺失、越界或不认识的枚举照常拒绝。
未知顶层字段只丢弃明确无副作用的旧规划字段，其他未知字段保留给严格校验拒绝。
"""

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_INT_STRING = re.compile(r"\s*-?\d+\s*")
_KEYWORD_SEPARATORS = re.compile(r"[，,、\s]+")
# 末尾数字前面不能紧挨小数点、正负号或另一个数字，避免把 "14.0" 或 "-5" 读成别的编号。
_TRAILING_DIGITS = re.compile(r"(?<![.\d+-])(\d{1,10})$")
_LENGTH_ALIASES = {
    "short": "短",
    "medium": "中",
    "long": "长",
    "短": "短",
    "中": "中",
    "长": "长",
}
_ADDRESSED_ALIASES = {
    "yes": "yes",
    "true": "yes",
    "是": "yes",
    "no": "no",
    "false": "no",
    "否": "no",
    "uncertain": "uncertain",
    "不确定": "uncertain",
}
# 各工具参数模型里的整数字段；只转换明确是十进制整数的字符串（D180）。
_INT_FIELDS = frozenset(
    {
        "limit",
        "followup_seconds",
        "history_record_id",
        "image_number",
        "seconds",
        "identifier",
        "id",
        "interest_id",
        "target_record_id",
    }
)
# 只忽略这些明确无副作用的旧规划字段；其他未声明字段继续让 extra="forbid" 拒绝（D180）。
_IGNORED_LEGACY_FIELDS = frozenset(
    {"reply", "should_reply", "thought", "analysis", "confidence", "explanation", "reason"}
)
# 每个工具允许出现的顶层字段；用于区分合法字段和可忽略的旧规划字段（D180）。
_KNOWN_FIELDS: dict[str, frozenset[str]] = {
    "reply": frozenset(
        {
            "addressed_to_me",
            "reply_reference",
            "intent",
            "reason",
            "length",
            "read_inbox",
            "special_contact",
            "stay_in_conversation",
            "qq_action",
            "followup_seconds",
            "target_record_id",
            "commit",
            "resolve",
            "interest",
            "expression_intent",
            "reply_mode",
            "select_emoji",
            "quote_source",
        }
    ),
    "stop": frozenset(),
    "wait": frozenset({"seconds"}),
    "chat_lookup": frozenset(
        {"operation", "text", "seconds", "identifier", "target_kind", "target_id"}
    ),
    "query_memory": frozenset({"keywords", "limit"}),
    "read_platform_history": frozenset({"limit", "keyword", "before"}),
    "propose_platform_history_cleanup": frozenset({"before_date"}),
    "inbox_attention": frozenset({"read_inbox", "special_contact", "stay_in_conversation"}),
    "robot_mark": frozenset({"is_robot", "reason", "platform", "account_id"}),
}


def normalize_tool_arguments(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """归一化一个已解析的 Planner 工具调用参数。

    Args:
        name: 工具名；未知工具不处理。
        arguments: 模型给出的原始参数。

    Returns:
        新的参数字典。已知字段按工具规则修正；没有副作用的旧规划字段记录后丢弃；
        其他未知字段保留，交给调用方的严格校验拒绝。无法确认的写法也保持原样。
    """
    known_fields = _KNOWN_FIELDS.get(name)
    if known_fields is None:
        return dict(arguments)
    normalized = dict(arguments)
    ignored_fields = sorted(
        key for key in normalized if key not in known_fields and key in _IGNORED_LEGACY_FIELDS
    )
    if ignored_fields:
        logger.warning("规划工具 %s 忽略无副作用的旧规划参数：%s", name, "、".join(ignored_fields))
        for key in ignored_fields:
            del normalized[key]
    for field in _INT_FIELDS:
        if field in normalized:
            normalized[field] = _normalize_int(normalized[field])
    if name == "reply":
        return _normalize_reply(normalized)
    if name == "query_memory":
        if "keywords" in normalized:
            normalized["keywords"] = _normalize_keywords(normalized["keywords"])
        return normalized
    if name == "read_platform_history":
        return _normalize_before(normalized)
    if name == "robot_mark":
        for field in ("platform", "account_id"):
            value = normalized.get(field)
            if isinstance(value, str):
                normalized[field] = value.strip()
            elif field == "account_id" and type(value) is int:
                normalized[field] = str(value)
    return normalized


def _is_blank(value: Any) -> bool:
    """只有空白字符的字符串视为没写。"""
    return isinstance(value, str) and not value.strip()


def _normalize_int(value: Any) -> Any:
    """把明确的十进制整数字符串转成整数，其他写法原样保留。"""
    if isinstance(value, str) and _INT_STRING.fullmatch(value):
        return int(value)
    return value


def _normalize_length(value: Any) -> Any:
    """把英文篇幅映射为中文枚举；其他写法原样保留。"""
    if not isinstance(value, str):
        return value
    return _LENGTH_ALIASES.get(value.strip().lower(), value)


def _normalize_addressed(value: Any) -> Any:
    """把中文判断和布尔值映射为 addressed_to_me 的英文枚举。"""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if not isinstance(value, str):
        return value
    return _ADDRESSED_ALIASES.get(value.strip().lower(), value)


def _normalize_keywords(value: Any) -> Any:
    """把单个关键词字符串拆成数组；数组输入保持原样。"""
    if not isinstance(value, str):
        return value
    words = [word for word in _KEYWORD_SEPARATORS.split(value) if word]
    return list(dict.fromkeys(words))[:3]


def _normalize_emoji_id(value: Any) -> Any:
    """提取表情编号末尾的 1–10 位数字；没有数字时保留原值交给校验拒绝。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    if not isinstance(value, str):
        return value
    text = value.strip()
    match = _TRAILING_DIGITS.search(text)
    return match.group(1) if match is not None else text


def _normalize_qq_action(arguments: dict[str, Any]) -> dict[str, Any]:
    """归一化 qq_action 的嵌套数字和表情编号；不认识的键留给严格校验拒绝。"""
    normalized = dict(arguments)
    for field in ("history_record_id", "image_number"):
        if field in normalized:
            normalized[field] = _normalize_int(normalized[field])
    if "emoji_id" in normalized:
        if _is_blank(normalized["emoji_id"]):
            del normalized["emoji_id"]
        else:
            normalized["emoji_id"] = _normalize_emoji_id(normalized["emoji_id"])
    return normalized


def _normalize_reply(arguments: dict[str, Any]) -> dict[str, Any]:
    """归一化 reply 的篇幅、判断、可选空串、嵌套编号和日程编号。"""
    normalized = dict(arguments)
    for field in ("intent", "reason", "length"):
        if field in normalized and _is_blank(normalized[field]):
            del normalized[field]
    if "length" in normalized:
        normalized["length"] = _normalize_length(normalized["length"])
    if "addressed_to_me" in normalized:
        normalized["addressed_to_me"] = _normalize_addressed(normalized["addressed_to_me"])
    qq_action = normalized.get("qq_action")
    if isinstance(qq_action, dict):
        normalized["qq_action"] = _normalize_qq_action(qq_action)
    resolve = normalized.get("resolve")
    if isinstance(resolve, list):
        normalized["resolve"] = [
            {**item, "id": _normalize_int(item["id"])}
            if isinstance(item, dict) and "id" in item
            else item
            for item in resolve
        ]
    interest = normalized.get("interest")
    if isinstance(interest, dict) and "interest_id" in interest:
        normalized["interest"] = {
            **interest,
            "interest_id": _normalize_int(interest["interest_id"]),
        }
    return normalized


def _normalize_before(arguments: dict[str, Any]) -> dict[str, Any]:
    """把旧消息游标里的数字字符串转成整数。"""
    before = arguments.get("before")
    if not isinstance(before, dict) or "id" not in before:
        return arguments
    return {**arguments, "before": {**before, "id": _normalize_int(before["id"])}}
