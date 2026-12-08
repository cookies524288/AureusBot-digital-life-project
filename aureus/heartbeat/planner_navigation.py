"""大厅和会话导航的工具参数与规划建议（D340）。"""

from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import Field

from aureus.heartbeat.platform_directory import ConversationKind, PlatformConversationEntry
from aureus.heartbeat.subagent_tools import _Arguments


class ListConversations(_Arguments):
    """筛选平台内可用会话。"""

    kind: Literal["all", "group", "private"] = "all"
    only_unread: bool = False
    limit: int = Field(default=30, ge=1, le=100)


class EnterConversation(_Arguments):
    """选择大厅目录中一个确切的会话。"""

    platform: str = Field(min_length=1, max_length=32)
    kind: ConversationKind
    recipient_id: str = Field(min_length=1, max_length=64)
    temporary_group_id: str | None = Field(default=None, min_length=1, max_length=64)
    read_count: int = Field(default=12, ge=1, le=30)


class LeaveConversation(_Arguments):
    """离开会话并决定是否打开大厅。"""

    open_lobby: bool = True
    reason: str = Field(default="", max_length=160)


class ScrollPage(_Arguments):
    """在当前会话窗口翻页。"""

    direction: Literal["older", "newer", "latest"]


@dataclass(frozen=True)
class LobbyAction:
    """验证过的大厅自主行动，供心跳在规划结束后复核。"""

    kind: Literal["exploration", "qzone"]
    topic: str | None = None
    open_loop_id: int | None = None


@dataclass(frozen=True)
class ListPlatformConversations:
    """固定平台的目录查询。"""

    platform: str
    search: ListConversations


@dataclass(frozen=True)
class EnterPlatformConversation:
    """经过验证，可在心跳采用的会话切换建议。"""

    entry: PlatformConversationEntry
    read_count: int


type NavigationRequest = (
    ListPlatformConversations
    | EnterConversation
    | LeaveConversation
    | ScrollPage
    | LobbyAction
)
type NavigationPlan = EnterPlatformConversation | LeaveConversation


class PlannerUiSnapshot(TypedDict):
    """操作台可公开的界面状态。"""

    mode: Literal["lobby", "in_conversation", "idle"]
    platform: str | None
    kind: str | None
    conversation_name: str | None
    unread_total: int
