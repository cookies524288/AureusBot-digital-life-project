"""收件箱路由共用的网页会话参数。"""

from typing import Annotated

from fastapi import Query

from aureus.heartbeat.inbox_store import ConversationKey


def conversation_key(
    platform: Annotated[str, Query(min_length=1)],
    account_id: Annotated[str, Query(min_length=1)],
    kind: Annotated[str, Query(min_length=1)],
    recipient_id: Annotated[str, Query(min_length=1)],
    temporary_group_id: Annotated[str | None, Query(min_length=1)] = None,
) -> ConversationKey:
    """解码网页当前所选会话，不代表该会话已经授权。"""
    return ConversationKey(platform, account_id, kind, recipient_id, temporary_group_id)
