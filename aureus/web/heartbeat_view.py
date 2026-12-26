"""Read-only heartbeat interface and conversation keys shared by Web projections."""

import json
from typing import Any, Protocol

from fastapi import HTTPException

from aureus.core import CognitiveState
from aureus.heartbeat.heartbeat_observation import VitalSignsReading
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.organs import VisionImage
from aureus.timeline import TimelineRecord, VisibilityScope

CONVERSATION_FIELDS = ("platform", "account_id", "kind", "recipient_id")


class HeartbeatView(Protocol):
    """时间线和总览只读的心跳接口；调用经 CoreBridge 回到核心循环（D203）。"""

    async def async_describe_state(self) -> str:
        """当前状态的文字说明。"""
        ...

    def memory_work_status(self, purpose: str = "summary") -> tuple[str, bool]:
        """Return current admission gates and permission to request one reviewed attempt."""
        ...

    def vital_signs(self) -> VitalSignsReading | None:
        """最近一拍的生命节律读数。"""
        ...

    def context_message_limit(self) -> int:
        """当前回复上下文的条数。"""
        ...

    async def working_memory_summaries(self) -> dict[str, str]:
        """已持久化的注意力滚动摘要。"""
        ...

    def working_memory_capacity(self) -> int | None:
        """当前配置启用的工作记忆容量。"""
        ...

    async def working_memory_focus(self) -> tuple[int, int | None] | None:
        """启用工作记忆时返回容量和全局焦点边界。"""
        ...

    @property
    def cognitive_state(self) -> CognitiveState | None:
        """最近一拍的认知状态。"""
        ...

    @property
    def is_thinking(self) -> bool:
        """是否有进行中的想法。"""
        ...

    def is_replying_to(
        self,
        *,
        conversation: ConversationKey | None = None,
        web_visibility: VisibilityScope | None = None,
    ) -> bool:
        """指定会话是否有进行中的回复。"""
        ...

    def live_round_snapshot(
        self, conversation: ConversationKey | None = None
    ) -> dict[str, Any] | None:
        """读取当前轮次的安全调用快照。"""
        ...

    def live_background_image_snapshot(
        self, conversation: ConversationKey | None = None
    ) -> dict[str, Any] | None:
        """读取匹配会话的后台图片描述快照。"""
        ...

    def pseudo_cli_snapshot(self) -> Any | None:
        """最近一次注入模型的伪 CLI 屏幕快照。"""
        ...

    def pseudo_cli_image(self, image_ref: str) -> VisionImage | None:
        """Look up a submitted image on the authorized core snapshot."""
        ...

    async def selected_timeline_record(self, identifier: int) -> TimelineRecord | None:
        """Return a still-visible, selected timeline source."""
        ...

    async def pseudo_cli_memory_snapshot(self, before: str | None = None) -> dict[str, object]:
        """精选工作记忆、滚动摘要和最近轨迹。"""
        ...


def conversation_filter(value: str) -> ConversationKey:
    """把网页传来的会话键转成时间线 metadata 条件（平台、账号、类型、对方，D123）。"""
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        decoded = None
    return _decode_conversation(decoded)


def _decode_conversation(decoded: object) -> ConversationKey:
    if not isinstance(decoded, dict):
        raise HTTPException(422, detail="会话过滤参数要是包含平台、账号、类型和对方的 JSON 对象。")
    fields: dict[str, str] = {}
    for name in CONVERSATION_FIELDS:
        item = decoded.get(name)
        if not isinstance(item, str) or not item:
            raise HTTPException(422, detail="会话过滤参数缺少平台、账号、类型或对方。")
        fields[name] = item
    temporary_group = decoded.get("temporary_group_id")
    if temporary_group is not None and (
        not isinstance(temporary_group, str) or not temporary_group
    ):
        raise HTTPException(422, detail="临时会话参数必须是非空字符串。")
    return ConversationKey(
        fields["platform"],
        fields["account_id"],
        fields["kind"],
        fields["recipient_id"],
        temporary_group,
    )


def snapshot_conversation(snapshot: dict[str, Any] | None) -> ConversationKey | None:
    """后台与前台快照使用同一完整会话键。"""
    try:
        return _decode_conversation(snapshot.get("conversation") if snapshot else None)
    except HTTPException:
        return None
