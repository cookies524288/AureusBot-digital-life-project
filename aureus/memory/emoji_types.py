"""表情目录、审核与向量操作共享的数据类型。"""

from dataclasses import dataclass
from typing import Literal

from aureus.memory.history import MemorySource

type EmojiStatus = Literal["", "registered", "unregistered", "known", "unknown", "banned"]
type EmojiReview = Literal["unreviewed", "approved", "rejected"]
type EmojiVerdict = Literal["approved", "rejected"]
type EmojiVectorKind = Literal["tag", "image"]
type EmojiVectorAxis = Literal["", "emotion", "content"]
type EmojiFormat = Literal["", "png", "jpeg", "gif", "webp"]
type EmojiSort = Literal["recent", "most_used", "most_collected", "last_used"]


@dataclass(frozen=True)
class EmojiTags:
    """表情语义按情绪与内容分组。"""

    emotion: tuple[str, ...] = ()
    content: tuple[str, ...] = ()


@dataclass(frozen=True)
class EmojiRecord:
    """一份表情媒体及其当前登记、使用和可读状态。"""

    digest: str | None
    description: str
    tags: tuple[str, ...]
    is_registered: bool
    is_banned: bool
    collection_count: int
    use_count: int
    has_file: bool
    source: str | None = None
    is_removed: bool = False
    media_type: str | None = None
    review: EmojiReview = "unreviewed"
    collected_at: float | None = None
    last_used_at: float | None = None
    emotion_tags: tuple[str, ...] = ()
    content_tags: tuple[str, ...] = ()

    @property
    def entry_key(self) -> str:
        """有摘要时定位媒体，否则定位保留的迁入原件。"""
        return f"asset:{self.digest}" if self.digest else f"source:{self.source}"

    @property
    def grouped_tags(self) -> EmojiTags:
        """返回按新维度分组的标签，并兼容旧平铺标签。"""
        content = self.content_tags
        if not content and not self.emotion_tags:
            content = self.tags
        return EmojiTags(self.emotion_tags, content)

    def vector_text(self, axis: EmojiVectorAxis) -> str | None:
        """返回对应维度的标签文本；没有内容标签时使用可读描述。"""
        tags = self.grouped_tags.emotion if axis == "emotion" else self.grouped_tags.content
        if not tags and axis == "content" and not self.grouped_tags.emotion:
            return self.description.strip() or None
        return "，".join(tags) or None


@dataclass(frozen=True)
class EmojiReviewResult:
    """同一事务内的审批与实际登记结果。"""

    review: EmojiVerdict
    is_registered: bool
    reason: str | None = None


@dataclass(frozen=True)
class EmojiIntegrityPreview:
    """当前活跃登记条目的原件检查统计与问题示例。"""

    checked: int
    unavailable: int
    examples: tuple[str, ...]


@dataclass(frozen=True)
class EmojiReplacement:
    """指定新旧内容地址及当前可审核的登记版本，不携带文件路径。"""

    incoming: str
    outgoing: str
    incoming_version: int
    outgoing_version: int
    incoming_description: str
    outgoing_description: str


@dataclass(frozen=True)
class EmojiMaterial:
    """一份经过预检的素材及其来源声明；不带登记或审批权限。"""

    digest: str
    data: bytes
    description: str
    source_license: str


@dataclass(frozen=True)
class ImportedEmoji:
    """一条旧表情记录的稳定来源、媒体地址及原始元数据。"""

    source: MemorySource
    digest: str | None
    description: str
    is_registered: bool
    is_banned: bool
    collection_count: int
    use_count: int
    collected_at: float | None
    last_used_at: float | None
    original: str
