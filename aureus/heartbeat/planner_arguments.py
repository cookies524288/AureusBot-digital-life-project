"""Normalize known variations in Planner tool arguments before strict validation (D180).

Models may use English length labels, strings for numbers, or a single keyword
instead of a list. Discard only known harmless legacy fields. Pydantic still
rejects missing required fields, out-of-range values, invalid enum members,
and other unknown arguments.
"""

import logging
import re
from typing import Any

from pydantic import ValidationError

logger = logging.getLogger(__name__)

_INT_STRING = re.compile(r"\s*-?\d+\s*")
_TARGET_RECORD_PREFIX = re.compile(r"^[mM]([1-9][0-9]*)$")
_POSITIVE_DIGITS = re.compile(r"^[1-9][0-9]*$")
_KEYWORD_SEPARATORS = re.compile(r"[，,、\s]+")
# 末尾数字前面不能紧挨小数点、正负号或另一个数字，避免把 "14.0" 或 "-5" 读成别的编号。
_TRAILING_DIGITS = re.compile(r"(?<![.\d+-])(\d{1,10})$")
_BOOL_ALIASES = {"true": True, "false": False}
INVALID_TOOL_CALLS_FEEDBACK = (
    "\n【系统提示：上一轮工具调用格式无效，请严格按已声明的工具名称和 JSON 参数格式重新调用。】"
)
MISSING_TOOL_CALLS_FEEDBACK = (
    "\n【系统提示：上一轮没有调用任何工具。请通过已声明的工具调用提交结构化决定，"
    "例如 reply、wait 或 stop，不要只输出普通文字。】"
)
_LENGTH_ALIASES = {
    "short": "短",
    "medium": "中",
    "long": "长",
    "短": "短",
    "中": "中",
    "长": "长",
}
# 各工具参数模型里的整数字段；只转换明确是十进制整数的字符串（D180）。
_INT_FIELDS = frozenset(
    {
        "limit",
        "page",
        "days",
        "offset",
        "inbox_id",
        "card",
        "note_id",
        "memo_id",
        "revision",
        "thought_id",
        "times",
        "source_id",
        "followup_seconds",
        "face_id",
        "read_count",
        "image_number",
        "duration_seconds",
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
            "monologue",
            "reply_reference",
            "intent",
            "motive",
            "reason",
            "length",
            "special_contact",
            "mention_target",
            "mention_user_id",
            "followup_seconds",
            "thought_id",
            "target_record_id",
            "commit",
            "resolve",
            "interest",
            "expression_intent",
            "reply_mode",
            "after_reply",
            "select_emoji",
            "allow_sticker_followup",
            "quote_source",
        }
    ),
    "stop": frozenset({"monologue"}),
    "wait": frozenset({"seconds", "monologue"}),
    "chat_lookup": frozenset(
        {"operation", "text", "seconds", "identifier", "target_kind", "target_id", "monologue"}
    ),
    "query_meme": frozenset({"keyword", "target_record_id", "monologue"}),
    "query_image_memory": frozenset(
        {
            "mode",
            "message_id",
            "component_path",
            "query",
            "memory_id",
            "limit",
            "include_similar",
            "monologue",
        }
    ),
    "query_memory": frozenset(
        {
            "keywords",
            "limit",
            "kind",
            "local_date",
            "person",
            "from_date",
            "before_date",
            "monologue",
        }
    ),
    "subagent": frozenset({"task", "context_hint", "monologue"}),
    "subagent_status": frozenset({"task_id", "monologue"}),
    "subagent_cancel": frozenset({"task_id", "reason", "monologue"}),
    "scroll_page": frozenset({"direction", "monologue"}),
    "start_exploration": frozenset({"topic", "thought_id", "monologue"}),
    "visit_qzone": frozenset({"monologue"}),
    "read_merged_forward": frozenset({"inbox_id", "card", "offset", "path", "monologue"}),
    "read_platform_history": frozenset({"limit", "keyword", "before", "days", "monologue"}),
    "propose_platform_history_cleanup": frozenset({"before_date", "monologue"}),
    "robot_mark": frozenset({"is_robot", "reason", "platform", "account_id", "monologue"}),
    "tool_search": frozenset({"query", "limit", "monologue"}),
    "read_tool_result": frozenset({"result_id", "offset", "limit", "monologue"}),
    "manage_memos": frozenset({"action", "memo_id", "revision", "content", "monologue"}),
    "manage_session_notes": frozenset(
        {"action", "content", "note_id", "reason", "evidence_ref", "monologue"}
    ),
    "qq_poke": frozenset({"target_record_id", "user_id", "monologue"}),
    "qq_react": frozenset({"target_record_id", "emoji_id", "monologue"}),
    "qq_recall": frozenset({"target_record_id", "message_id", "monologue"}),
    "qq_send_face": frozenset({"face_id", "monologue"}),
    "qq_send_asset": frozenset({"name", "monologue"}),
    "qq_resend_image": frozenset({"target_record_id", "image_number", "monologue"}),
    "qq_send_like": frozenset({"target_record_id", "user_id", "times", "monologue"}),
    "qq_open_private_chat": frozenset({"target_record_id", "user_id", "read_count", "monologue"}),
    "qq_plus_one": frozenset({"monologue"}),
    "qq_group_ban": frozenset({"target_record_id", "user_id", "duration_seconds", "monologue"}),
    "qq_group_kick": frozenset({"target_record_id", "user_id", "reject_add_request", "monologue"}),
    "qzone_browse_feeds": frozenset({"limit", "page", "include_read", "monologue"}),
    "qzone_like": frozenset({"feed_id", "unlike", "monologue"}),
    "qzone_post": frozenset({"source_id", "intent", "image_asset_ids", "monologue"}),
    "qzone_comment": frozenset({"feed_id", "intent", "monologue"}),
    "qzone_reply": frozenset({"feed_id", "message_id", "intent", "monologue"}),
    "qzone_delete_post": frozenset({"feed_id", "monologue"}),
}


def is_meme_call(name: str, arguments: object) -> bool:
    """Recognize the composite operation before its strict model trims whitespace."""
    if name == "query_meme":
        return True
    if name != "chat_lookup" or not isinstance(arguments, dict):
        return False
    operation = arguments.get("operation")
    return isinstance(operation, str) and operation.strip() == "meme"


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
    if known_fields is None or name in ("query_image_memory", "query_meme"):
        return dict(arguments)
    normalized = dict(arguments)
    # A misspelled reply address on a public comment must reach strict validation.
    ignored_fields = sorted(
        key
        for key in normalized
        if key not in known_fields
        and key in _IGNORED_LEGACY_FIELDS
        and not (name == "qzone_comment" and key in ("reply", "should_reply"))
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
    if name == "chat_lookup":
        if "target_kind" in normalized and _is_blank(normalized["target_kind"]):
            del normalized["target_kind"]
        return normalized
    if name == "query_memory":
        if "keywords" in normalized:
            normalized["keywords"] = _normalize_keywords(normalized["keywords"])
        return normalized
    if name == "read_platform_history":
        if "keyword" in normalized and _is_blank(normalized["keyword"]):
            del normalized["keyword"]
        return _normalize_before(normalized)
    if name == "manage_session_notes":
        if "note_id" in normalized and _is_blank(normalized["note_id"]):
            del normalized["note_id"]
        if "evidence_ref" in normalized:
            normalized["evidence_ref"] = _normalize_evidence_ref(normalized["evidence_ref"])
        return normalized
    if name.startswith("qq_"):
        for field in ("user_id", "message_id"):
            if field in normalized:
                normalized[field] = _normalize_str_id(normalized[field], strip_str=True)
        if "emoji_id" in normalized:
            normalized["emoji_id"] = _normalize_emoji_id(normalized["emoji_id"])
        if "reject_add_request" in normalized:
            normalized["reject_add_request"] = _normalize_bool(normalized["reject_add_request"])
        return normalized
    if name == "qzone_browse_feeds" and "include_read" in normalized:
        normalized["include_read"] = _normalize_bool(normalized["include_read"])
    if name == "qzone_like":
        if "feed_id" in normalized:
            normalized["feed_id"] = _normalize_str_id(normalized["feed_id"])
        if "unlike" in normalized:
            normalized["unlike"] = _normalize_bool(normalized["unlike"])
        return normalized
    if name in ("qzone_comment", "qzone_reply", "qzone_delete_post"):
        if "feed_id" in normalized:
            normalized["feed_id"] = _normalize_str_id(normalized["feed_id"])
        if name == "qzone_reply" and "message_id" in normalized:
            normalized["message_id"] = _normalize_str_id(normalized["message_id"])
        return normalized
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


def _normalize_reply(arguments: dict[str, Any]) -> dict[str, Any]:
    """Normalize reply length, blank optional fields, and target, nested, and agenda IDs."""
    normalized = dict(arguments)
    # Only legacy reply calls used this field, so ignore it here alone (D394).
    normalized.pop("addressed_to_me", None)
    for field in ("reply_reference", "intent", "reason", "length"):
        if field in normalized and _is_blank(normalized[field]):
            del normalized[field]
    target_id = normalized.get("target_record_id")
    if isinstance(target_id, str):
        match = _TARGET_RECORD_PREFIX.fullmatch(target_id)
        if match is not None:
            normalized["target_record_id"] = int(match.group(1))
    if "length" in normalized:
        normalized["length"] = _normalize_length(normalized["length"])
    if "mention_user_id" in normalized:
        normalized["mention_user_id"] = _normalize_str_id(
            normalized["mention_user_id"], strip_str=True
        )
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


def _normalize_evidence_ref(value: Any) -> Any:
    """把正整数或纯正整数字符串归一化为 m<id> 形式。"""
    if type(value) is int and value > 0:
        return f"m{value}"
    if isinstance(value, str) and _POSITIVE_DIGITS.fullmatch(value):
        return f"m{value}"
    return value


def _normalize_str_id(value: Any, *, strip_str: bool = False) -> Any:
    """把非 bool 整数编号转成字符串；按需裁剪字符串首尾空白。"""
    if type(value) is int:
        return str(value)
    if strip_str and isinstance(value, str):
        return value.strip()
    return value


def _normalize_bool(value: Any) -> Any:
    """把 true/false 字符串（忽略大小写和前后空白）转成布尔值。"""
    if isinstance(value, str):
        return _BOOL_ALIASES.get(value.strip().lower(), value)
    return value


def interest_only_errors(error: ValidationError) -> bool:
    """所有校验错误都落在 interest 字段内时返回 True（D115）。"""
    errors = error.errors()
    return bool(errors) and all(item["loc"][:1] == ("interest",) for item in errors)


def validation_reason(error: ValidationError) -> str:
    """把校验错误写成带最多三个字段路径的拒绝原因（D180）。"""
    fields = list(
        dict.fromkeys(".".join(str(part) for part in item["loc"]) for item in error.errors())
    )
    fields = [field for field in fields if field][:3]
    return "工具参数无效" + (f"：{'、'.join(fields)}" if fields else "")


def log_validation_failure(name: str, error: ValidationError) -> None:
    """记录字段位置、错误类型和说明，不记录模型给出的值（D180）。"""
    logger.warning(
        "规划工具 %s 参数校验失败：%s",
        name,
        [(item["loc"], item["type"], item["msg"]) for item in error.errors()],
    )


def format_validation_feedback(
    name: str, error: ValidationError, *, deferred_hidden: bool = False
) -> str:
    """生成不含原始输入值的参数纠错提示，供 Planner 重试（D180）。"""
    if name == "query_image_memory":
        return '{"status":"invalid_arguments","hits":[],"truncated":false}'
    reason = validation_reason(error)
    if deferred_hidden:
        return f"{reason}。请先调用 tool_search 查看该工具完整参数后再试。"
    details = "；".join(
        f"{'.'.join(str(part) for part in item['loc']) or '参数'}: {item['msg']}"
        for item in error.errors()[:3]
    )
    return f"工具 {name} 参数校验失败（{details}），请按参数要求修正后重试。"


def format_semantic_feedback(name: str) -> str:
    """生成不含原始输入值的语义纠错提示，供 Planner 重试（D180）。"""
    return (
        f"工具 {name} 的参数组合不合法或目标无效"
        "（请检查目标编号、操作类型或互斥字段），请修正后重试。"
    )
