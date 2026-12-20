"""按原件来源区分平台消息和长期记忆，不用称呼或正文判断归属。"""

MESSAGE_EVENT_TYPE = "message"
MESSAGE_EVENT_TYPES = (MESSAGE_EVENT_TYPE, "reply_delivered")
# 私有角色自白只留在时间线，不进入记忆索引。
NON_INDEXED_EVENT_TYPES = (
    *MESSAGE_EVENT_TYPES,
    "inner_monologue",
    # D440: the audit and its derived context cannot become independent evidence.
    "tool_called",
    "working_memory_summary",
    "initiative_result",
    "boredom_relieved",
)
MESSAGE_SOURCE_TABLES = ("mai_messages", "messages")
KNOWLEDGE_SOURCE_TABLES = ("paragraphs", "episodes", "fact_claims")


def is_message_source(source_key: str) -> str:
    """返回识别迁入消息的 SQL 条件；列名由调用方固定。"""
    tables = ", ".join(f"'{table}'" for table in MESSAGE_SOURCE_TABLES)
    return f"json_extract({source_key}, '$[2]') IN ({tables})"


def is_non_memory_event(event_type: str) -> str:
    """返回识别本地对话原件、内部独白及行动回执的 SQL 条件；列名由调用方固定。"""
    events = ", ".join(f"'{event}'" for event in NON_INDEXED_EVENT_TYPES)
    return f"{event_type} IN ({events})"


def is_message_excerpt(candidate: str, original: str) -> bool:
    """拒绝既有提取词中照抄的正文；仅与已绑定的那一条来源比较。"""
    candidate = " ".join(candidate.casefold().split())
    original = " ".join(original.casefold().split())
    return bool(candidate and original and (candidate in original or original in candidate))


def is_knowledge_source(source_key: str) -> str:
    """文字知识以来源表区分，关系、图节点和证据仍可由各自子系统读取。"""
    tables = ", ".join(f"'{table}'" for table in KNOWLEDGE_SOURCE_TABLES)
    return f"json_extract({source_key}, '$[2]') IN ({tables})"


def has_knowledge_text(text: str) -> bool:
    """与 MaiBot 的段落导入同样拒绝空白及单独的 MD5、SHA-1、SHA-256 标识。"""
    content = text.strip()
    return bool(content) and not (
        len(content) in (32, 40, 64) and all(ch in "0123456789abcdefABCDEF" for ch in content)
    )
