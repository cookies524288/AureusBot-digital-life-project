"""会话内 QQ 原生工具参数（D340）。"""

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field, model_validator

from aureus.heartbeat.subagent_tools import _ToolArguments

type QQNativeName = Literal[
    "qq_poke",
    "qq_react",
    "qq_recall",
    "qq_send_face",
    "qq_send_asset",
    "qq_resend_image",
    "qq_send_like",
    "qq_open_private_chat",
    "qq_plus_one",
    "qq_group_ban",
    "qq_group_kick",
]


class QQMemberArguments(_ToolArguments):
    """用当前会话的来信或明确的 QQ 账号选择互动对象。"""

    target_record_id: int | None = Field(default=None, description="当前会话的消息记录编号。")
    user_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,19}$")

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if self.target_record_id is not None and self.user_id is not None:
            raise ValueError("请选择一种方式指定目标成员")
        return self


class QQRecordArguments(_ToolArguments):
    """选择当前会话中的消息记录。"""

    target_record_id: int = Field(description="当前会话的消息记录编号。")


class QQReactionArguments(QQRecordArguments):
    """为群消息选择贴表情编号。"""

    emoji_id: str = Field(pattern=r"^[1-9][0-9]{0,9}$")


class QQRecallArguments(_ToolArguments):
    """通过记录编号或平台编号选择己方消息。"""

    target_record_id: int | None = Field(default=None, description="当前会话的己方消息记录编号。")
    message_id: str | None = Field(default=None, min_length=1, max_length=40)

    @model_validator(mode="after")
    def _one_message(self) -> Self:
        if (self.target_record_id is None) == (self.message_id is None):
            raise ValueError("请指定一条己方消息的记录编号或平台消息号")
        return self


class QQFaceArguments(_ToolArguments):
    """选择 QQ 原生表情编号。"""

    face_id: int = Field(ge=0, le=9_999_999_999)


class QQAssetArguments(_ToolArguments):
    """选择当前会话登记的素材。"""

    name: str = Field(min_length=1, max_length=80, description="当前会话中已登记的素材名称。")


class QQImageArguments(QQRecordArguments):
    """选择原消息中某一张图片。"""

    image_number: int = Field(default=1, ge=1, description="原消息里从 1 起数的图片位置。")


class QQLikeArguments(QQMemberArguments):
    """选择名片点赞对象与数量。"""

    times: int = Field(default=1, ge=1, le=10)


class QQOpenPrivateArguments(QQMemberArguments):
    """选择群成员与切换后读取的消息数。"""

    read_count: int = Field(default=12, ge=1, le=30)


class QQPlusOneArguments(_ToolArguments):
    """按下 QQ 复读按钮 +1，不需要额外参数。"""


class QQGroupBanArguments(QQMemberArguments):
    """禁言或解除禁言当前群成员。"""

    duration_seconds: int = Field(
        ge=0,
        le=2_592_000,
        description="禁言时长（秒），0 表示解除禁言，最长 2592000 秒（30 天）。",
    )


class QQGroupKickArguments(QQMemberArguments):
    """将当前群成员移出群聊。"""

    reject_add_request: bool = Field(
        default=False,
        description="是否拒绝此人再次加群申请，默认 false。",
    )


@dataclass(frozen=True)
class QQNativeRequest:
    """解析后的 QQ 工具请求，由当前会话执行。"""

    name: QQNativeName
    arguments: _ToolArguments


@dataclass(frozen=True)
class QQNativeTool:
    """声明原生工具及其适用范围。"""

    name: QQNativeName
    description: str
    arguments: type[_ToolArguments]
    group_only: bool = False
    admin_only: bool = False


QQ_NATIVE_TOOLS = (
    QQNativeTool(
        "qq_poke",
        "戳一戳。私聊缺省为对方，群聊应指定成员。"
        "收到对方戳一戳时，通常可直接戳回去后调用 stop，不必开口说话。",
        QQMemberArguments,
    ),
    QQNativeTool("qq_recall", "撤回当前会话里自己已送达的消息。", QQRecallArguments),
    QQNativeTool("qq_send_face", "单独发送原生 QQ 小黄脸。", QQFaceArguments),
    QQNativeTool("qq_send_asset", "发送当前会话中已登记的素材。", QQAssetArguments),
    QQNativeTool("qq_resend_image", "重发当前会话里指定消息的原图。", QQImageArguments),
    QQNativeTool("qq_send_like", "给当前已认识的 QQ 对象名片点赞。", QQLikeArguments),
    QQNativeTool("qq_react", "给当前群聊内的指定消息贴表情。", QQReactionArguments, True),
    QQNativeTool(
        "qq_open_private_chat",
        "打开当前群内指定成员的私聊窗口。",
        QQOpenPrivateArguments,
        True,
    ),
    QQNativeTool(
        "qq_group_ban",
        "禁言当前群内的指定成员，或将 duration_seconds 设为 0 以解除禁言（仅群管理员/群主可用）。",
        QQGroupBanArguments,
        True,
        True,
    ),
    QQNativeTool(
        "qq_group_kick",
        "将当前群内的指定成员移出群聊（仅群管理员/群主可用）。",
        QQGroupKickArguments,
        True,
        True,
    ),
    # Keep qq_plus_one last so toggling it never shifts earlier tool prefixes (D434).
    QQNativeTool(
        "qq_plus_one",
        "按下 QQ 复读按钮“+1”，复读当前会话里连续出现的相同消息"
        "(调用后按下复读，这个按钮让人有种想按下去的冲动)。",
        QQPlusOneArguments,
    ),
)
QQ_NATIVE_NAMES = frozenset(tool.name for tool in QQ_NATIVE_TOOLS)
