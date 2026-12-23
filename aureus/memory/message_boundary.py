"""按原件来源区分平台消息和长期记忆，不用称呼或正文判断归属。"""

from sqlite3 import Connection

from aureus.timeline.qzone_exclusions import unavailable_threads_sql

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


EPISODE_ONLY = ("qzone_feed_read", "qzone_action", "agenda_closed")
EPISODE_EVENTS = (*EPISODE_ONLY, "exploration_result")


def episode_only(column: str) -> str:
    """Never turn the new anchors into a second generic experience."""
    return f"{column} IN {EPISODE_ONLY}"


LIVED_SQL = f"""(CASE WHEN event.event_type IN {EPISODE_EVENTS} AND json_valid(event.metadata)
    AND json_type(event.metadata, '$.lived_episode')='integer'
    AND event.metadata ->> '$.lived_episode'=1 THEN
    CASE WHEN event.event_type='qzone_feed_read' THEN
        event.actor_type='person' AND event.metadata ->> '$.message_id'<>''
        AND event.metadata ->> '$.recipient_id'=event.metadata ->> '$.account_id'
        AND event.metadata ->> '$.author_id'<>event.metadata ->> '$.account_id'
    WHEN event.actor_type='me' AND json_type(event.metadata, '$.action_memory.version')='integer'
        AND event.metadata ->> '$.action_memory.version'=1
        AND event.metadata ->> '$.action_memory.status'='confirmed' THEN
        CASE event.event_type
        WHEN 'qzone_action' THEN event.metadata ->> '$.outcome'='success'
            AND event.metadata ->> '$.action'=event.metadata ->> '$.action_memory.action'
            AND event.metadata ->> '$.action' IN ('like','unlike','comment','post','delete')
        WHEN 'agenda_closed' THEN event.metadata ->> '$.status'='done'
            AND event.metadata ->> '$.action_memory.action'='agenda_done'
        WHEN 'exploration_result' THEN event.metadata ->> '$.outcome'='found'
            AND event.metadata ->> '$.action_memory.action'='explore'
            AND json_type(event.metadata, '$.finding_id')='integer'
            AND json_type(event.metadata, '$.started_id')='integer'
            AND event.metadata ->> '$.finding_id'>0
            AND EXISTS (SELECT 1 FROM timeline start
                WHERE start.id=event.metadata ->> '$.started_id' AND start.id<event.id
                AND start.actor_type='me' AND start.event_type='exploration_started'
                AND start.metadata ->> '$.interest_id' IS event.metadata ->> '$.interest_id'
                AND start.metadata ->> '$.open_loop_id' IS event.metadata ->> '$.open_loop_id')
        END
    END ELSE 0 END)"""


def eligible_event(connection: Connection) -> str:
    """Apply before paging, counting or limiting. Keep deletion receipts body-free."""
    return f"""(CASE
        WHEN NOT ({episode_only("event.event_type")}) THEN 1
        WHEN NOT coalesce({LIVED_SQL}, 0) THEN 0
        WHEN event.event_type='agenda_closed' THEN 1
        WHEN event.event_type='qzone_action' AND event.metadata ->> '$.action' IN ('post','delete')
            THEN 1
        WHEN event.event_type='qzone_action' AND event.metadata ->> '$.action_memory.observation_id'
            IN (SELECT entry_id FROM memory_exclusions WHERE kind='live'
                UNION ALL SELECT entry_id FROM memory_edits WHERE kind='live'
                    AND (is_removed OR NOT is_enabled OR edited_content IS NOT NULL)) THEN 0
        ELSE (event.metadata ->> '$.account_id',
              coalesce(event.metadata ->> '$.id', event.metadata ->> '$.target_id'))
             NOT IN ({unavailable_threads_sql(connection)}) END)"""
