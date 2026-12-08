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


class _SpaceLikeArguments(_ToolArguments):
    feed_id: str = Field(min_length=1, max_length=160)
    unlike: bool = False


class _SpacePostArguments(_ToolArguments):
    source_id: int = Field(gt=0, description="本次空间访问提供的真实经历编号")
    content: str = Field(min_length=1, max_length=1000)
    image_asset_ids: list[str] | None = Field(
        default=None, max_length=9, description="可选的公开图库素材编号，来自本轮图库清单"
    )


class _SpaceDeleteArguments(_ToolArguments):
    feed_id: str = Field(min_length=1, max_length=160)


class _SpaceCommentArguments(_SpaceDeleteArguments):
    content: str = Field(min_length=1, max_length=500)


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
        (options.qzone_browse, "qzone_browse_feeds", "浏览 QQ 空间好友动态", _SpaceBrowseArguments),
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
            "评论已读的空间动态",
            _SpaceCommentArguments,
        ),
        (
            options.qzone_only and options.qzone_post,
            "qzone_delete_post",
            "删除平台确认登记的己方说说",
            _SpaceDeleteArguments,
        ),
    )
