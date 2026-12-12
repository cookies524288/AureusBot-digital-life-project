"""表情资源的编辑、审批与替换请求。"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from aureus.memory.emoji import MAX_EMOJI_DESCRIPTION, MAX_EMOJI_TAG, MAX_EMOJI_TAGS, EmojiVerdict


class EmojiUpdate(BaseModel):
    """只更新明确指定的表情资料、登记或禁用状态。"""

    model_config = ConfigDict(extra="forbid")

    description: str | None = Field(default=None, max_length=MAX_EMOJI_DESCRIPTION)
    tags: tuple[Annotated[str, Field(max_length=MAX_EMOJI_TAG)], ...] | None = Field(
        default=None, max_length=MAX_EMOJI_TAGS
    )
    is_registered: bool | None = None
    is_banned: bool | None = None


class EmojiReviewUpdate(BaseModel):
    """用户对单份表情的审批结论，不接受登记或禁用字段。"""

    model_config = ConfigDict(extra="forbid")

    verdict: EmojiVerdict


class EmojiReplacementConfirm(BaseModel):
    """只接受预览生成的新旧键、状态版本和短时确认凭证。"""

    model_config = ConfigDict(extra="forbid")
    incoming: str = Field(pattern=r"^[a-f0-9]{64}$")
    outgoing: str = Field(pattern=r"^[a-f0-9]{64}$")
    incoming_version: int = Field(ge=0)
    outgoing_version: int = Field(ge=0)
    expires: int = Field(ge=0)
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
