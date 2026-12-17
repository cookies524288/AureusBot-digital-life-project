"""Planner 的 QQ 空间工具参数和目录。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from aureus.heartbeat.subagent_tools import _Arguments, _ToolArguments

if TYPE_CHECKING:
    from aureus.heartbeat.planner_tool_catalog import PlannerToolOptions


class _SpaceBrowseArguments(_ToolArguments):
    limit: int = Field(default=10, ge=1, le=30)
    page: int = Field(default=1, ge=1, description="首页为 1，向后翻页加一，返回上一页减一。")
    include_read: bool = Field(
        default=False, description="默认只看新动态和收到的新回复。重看已读内容时设为 true。"
    )


class _SpaceLikeArguments(_ToolArguments):
    feed_id: str = Field(min_length=1, max_length=160)
    unlike: bool = False


class _SpacePostArguments(_ToolArguments):
    source_id: int = Field(gt=0, description="本次空间访问提供的真实经历编号")
    intent: str = Field(
        min_length=1, max_length=1000, description="想公开分享的收获，由回复器撰写正文。"
    )
    image_asset_ids: list[str] | None = Field(
        default=None, max_length=9, description="可选的公开图库素材编号，来自本轮图库清单"
    )


class _SpaceDeleteArguments(_ToolArguments):
    feed_id: str = Field(min_length=1, max_length=160)


class _SpaceCommentArguments(_SpaceDeleteArguments):
    message_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=160,
        description="回复某条消息时照抄它的 message_id，直接评论说说时省略。",
    )
    intent: str = Field(
        min_length=1, max_length=500, description="想回应的内容或意图，由回复器撰写正文。"
    )


type PlatformActionName = Literal[
    "qzone_browse_feeds",
    "qzone_like",
    "qzone_post",
    "qzone_comment",
    "qzone_delete_post",
]


@dataclass(frozen=True)
class PlatformAction:
    """仅在已装配的独立平台处理的工具建议。"""

    name: PlatformActionName
    arguments: dict[str, Any]


def qzone_tool_specs(
    options: PlannerToolOptions,
) -> tuple[tuple[bool, PlatformActionName, str, type[_Arguments]], ...]:
    """根据当前平台能力列出可用的空间动作。"""
    return (
        (
            options.qzone_browse,
            "qzone_browse_feeds",
            "查看 QQ 空间动态与回复，可翻页或重看已读内容",
            _SpaceBrowseArguments,
        ),
        (options.qzone_like, "qzone_like", "为已读空间动态点赞或取消点赞", _SpaceLikeArguments),
        (
            options.qzone_only and options.qzone_post,
            "qzone_post",
            "引用真实经历发表 QQ 空间说说",
            _SpacePostArguments,
        ),
        (
            options.qzone_only and options.qzone_comment,
            "qzone_comment",
            "评论已读的空间动态，或回复其中的一条消息",
            _SpaceCommentArguments,
        ),
        (
            options.qzone_only and options.qzone_post,
            "qzone_delete_post",
            "删除平台确认登记的己方说说",
            _SpaceDeleteArguments,
        ),
    )
