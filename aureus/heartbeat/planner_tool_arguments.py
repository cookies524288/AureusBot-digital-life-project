"""Static Planner tool inputs shared by catalog construction and validation."""

import re
import unicodedata
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from aureus.common.limits import MAX_INTEREST_CHARS
from aureus.heartbeat.memory_query import CivilDate, PersonReference, check_range, civil_date
from aureus.heartbeat.perception import MAX_FORWARD_DEPTH
from aureus.heartbeat.platform_history import MAX_HISTORY_ROWS
from aureus.heartbeat.subagent_tools import _Arguments, _ToolArguments
from aureus.heartbeat.tool_result_store import READ_DEFAULT_CHARS, READ_MAX_CHARS

# Keep the per-query bound aligned with memory.max_results (D118).
_MAX_QUERY_LIMIT = 20
_SQL_FRAGMENT = re.compile(
    r"(?:--|/\*|\*/|;|'\s*(?:or|and)\b|\"\s*(?:or|and)\b|"
    r"\b(?:select|insert|update|delete|drop|union)\s+|"
    r"\b(?:or|and)\s+\S+\s*=\s*\S+)",
    re.IGNORECASE,
)


class _SessionNoteArguments(_ToolArguments):
    action: Literal["add", "update", "remove", "list"]
    content: str = Field(default="", max_length=200)
    note_id: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1, max_length=300)
    evidence_ref: str = Field(
        pattern=r"^m[1-9][0-9]*$", description="最新来信区标出的来信编号，例如 m123。"
    )


class _ToolSearchArguments(_ToolArguments):
    query: str = Field(min_length=1, max_length=160, description="低频工具名或用途关键词。")
    limit: int = Field(default=5, ge=1, le=10)


class _ReadToolResultArguments(_ToolArguments):
    result_id: str = Field(min_length=1, max_length=40)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=READ_DEFAULT_CHARS, ge=1, le=READ_MAX_CHARS)


class _ExploreArguments(_ToolArguments):
    topic: str | None = Field(default=None, min_length=1, max_length=160)
    thought_id: int | None = Field(default=None, gt=0)


class _RobotArguments(_ToolArguments):
    is_robot: bool
    reason: str = Field(min_length=1, max_length=200)
    platform: str | None = Field(default=None, max_length=64)
    account_id: str | None = Field(default=None, max_length=200)

    @field_validator("platform", "account_id")
    @classmethod
    def _validate_identifier(cls, value: str | None) -> str | None:
        if value is not None and (
            not value
            or any(character.isspace() or character in "/\\" for character in value)
            or _SQL_FRAGMENT.search(value)
        ):
            raise ValueError("平台和账号 ID 不能包含空白、路径或 SQL 片段")
        return value

    @model_validator(mode="after")
    def _validate_target(self) -> Self:
        if {"platform", "account_id"} & self.model_fields_set and (
            self.platform is None or self.account_id is None
        ):
            raise ValueError("平台与账号 ID 必须同时填写")
        return self


class _Commit(_Arguments):
    what: str = Field(min_length=1, max_length=200)
    due: str | None = Field(default=None, max_length=100)


class _Resolution(_Arguments):
    id: int = Field(ge=1)
    result: Literal["done", "dropped"]
    reason: str | None = Field(default=None, max_length=200)


class _Interest(_Arguments):
    action: Literal["add", "remove", "replace"]
    text: str | None = Field(default=None, min_length=1, max_length=MAX_INTEREST_CHARS)
    interest_id: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=1, max_length=100)


_ExpressionText = Annotated[str, Field(min_length=1, max_length=80)]
_ExpressionTerms = _ExpressionText | Annotated[list[_ExpressionText], Field(max_length=3)]


class _Expression(_Arguments):
    focus: _ExpressionTerms | None = None
    reply_act: _ExpressionTerms | None = None
    scene: _ExpressionTerms | None = None
    tone: _ExpressionTerms | None = None
    prefer: _ExpressionTerms | None = None
    avoid: _ExpressionTerms | None = None


class _Emoji(_Arguments):
    emotion: str = Field(default="", max_length=300)
    before_text: bool = False


class ImageLookup(_ToolArguments):
    """Accept the native message pair and two explicit, mutually exclusive extensions."""

    mode: Literal["by_message", "by_text", "by_memory"] = "by_message"
    message_id: str | None = Field(default=None, pattern=r"^[mh][1-9][0-9]{0,18}$")
    component_path: str | None = Field(
        default=None,
        max_length=120,
        pattern=r"^((attachment|segment|forward)\.)?[0-9]+(\.[0-9]+)*$",
    )
    query: str | None = Field(default=None, min_length=1, max_length=256)
    memory_id: str | None = Field(default=None, pattern=r"^t[a-f0-9]{12}$")
    limit: int = Field(default=8, ge=1, le=20)
    include_similar: bool | None = None

    @model_validator(mode="after")
    def check_selector(self) -> Self:
        """Require exactly one non-null selector and prohibit a path as query text."""
        selectors = {
            "by_message": {"message_id", "component_path"},
            "by_text": {"query"},
            "by_memory": {"memory_id"},
        }
        provided = self.model_fields_set - {"mode", "limit", "include_similar", "monologue"}
        if provided != selectors[self.mode] or any(
            getattr(self, name) is None for name in self.model_fields_set - {"monologue"}
        ):
            raise ValueError("只填写所选方式的一组完整图片记忆参数")
        if self.query and re.search(
            r"(?i)(?:[a-z][\w+.-]*://|www\.|[a-z]:[\\/]|[\\/]|[a-f0-9]{32})",
            self.query,
        ):
            raise ValueError("请描述图片或当时发生的事，不填网址、文件路径或摘要")
        return self


class _QueryArguments(_ToolArguments):
    keywords: list[Annotated[str, Field(min_length=2, max_length=20)]] = Field(
        default_factory=list,
        min_length=1,
        max_length=3,
        description="与当前聊天相关的关键词，最多三个；填写字符串数组，"
        "单个字符串也接受，会按逗号、顿号或空白拆分。",
    )
    kind: Literal["lived", "episode"] | None = Field(
        default=None,
        description="亲历的互动和行动结果填 lived，会话中提到的事件和导入经历填 episode。",
    )
    local_date: CivilDate | None = Field(
        default=None,
        description="仅 lived 可填单个当地日期 YYYY-MM-DD，不能与日期范围混用。",
    )
    person: PersonReference | None = Field(
        default=None, description="完整且唯一的人物称呼，或当前来信的“候选记录 123”。不能填写账号。"
    )
    from_date: CivilDate | None = Field(
        default=None, description="当地起始日期 YYYY-MM-DD，含当天。"
    )
    before_date: CivilDate | None = Field(
        default=None, description="当地截止日期 YYYY-MM-DD，不含当天。"
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        le=_MAX_QUERY_LIMIT,
        description="最多返回几条相关记忆；不填时使用设置里的查询默认条数（默认 8），范围 1–20。",
    )

    @model_validator(mode="after")
    def _validate_cues(self) -> Self:
        if self.local_date is not None:
            if self.kind != "lived":
                raise ValueError("仅查询亲历事件时可填写当地日期")
            if self.from_date or self.before_date:
                raise ValueError("单日查询不能同时填写日期范围")
            civil_date(self.local_date)
        elif not (self.keywords or self.person or self.from_date or self.before_date):
            raise ValueError("请提供关键词、人物或日期条件")
        check_range(self.from_date, self.before_date)
        return self


class _MemeArguments(_ToolArguments):
    keyword: str = Field(min_length=1, max_length=200)
    target_record_id: int | None = Field(
        default=None,
        description="从本批候选中选择所查词对应的来信编号，保留正负号。多条候选时必填。",
    )

    @field_validator("keyword", mode="before")
    @classmethod
    def _single_line(cls, value: object) -> object:
        # Check before the shared string validator strips surrounding whitespace.
        if isinstance(value, str) and any(
            unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp"} for char in value
        ):
            raise ValueError("查询词必须为单行且不含控制字符")
        return value


class _ChatArguments(_ToolArguments):
    operation: str
    text: str = Field(
        default="",
        max_length=200,
        description="查询词、提醒意图，或维护员叮嘱；不要写其他会话的原话。",
    )
    seconds: int = Field(
        default=0, ge=0, le=31_536_000, description="距现在多少秒；叮嘱为有效期，最长 3600 秒。"
    )
    identifier: int = Field(default=0, ge=0, le=2**63 - 1, description="仅取消提醒使用其实际编号。")
    target_kind: Literal["group", "private"] | None = Field(
        default=None, description="仅维护员跨流可填；默认原会话。"
    )
    target_id: str = Field(
        default="", max_length=40, description="仅维护员跨流时填写明确的目的群号或好友号。"
    )


class _WaitArguments(_ToolArguments):
    seconds: int = Field(ge=1, le=300)


class _HistoryBoundary(_Arguments):
    source: Literal["inbox", "timeline"]
    id: int = Field(ge=1, le=2**63 - 1)


class _ForwardArguments(_ToolArguments):
    inbox_id: int = Field(ge=1, le=2**63 - 1, description="合并转发的收件箱编号或历史原件 id。")
    card: int = Field(default=1, ge=1, description="同一条消息中的第几张合并转发，从 1 开始。")
    offset: int = Field(default=0, ge=0, description="继续时沿用上一页返回的 offset。")
    path: list[Annotated[int, Field(ge=1)]] = Field(
        default_factory=list,
        max_length=MAX_FORWARD_DEPTH,
        description="逐层追加从 1 开始的子卡序号。[] 读外层，[2,1] 读第二张子卡的第一张子卡。"
        "翻页保持路径不变。",
    )


class _HistoryArguments(_ToolArguments):
    days: int = Field(default=0, ge=0, le=3650, description="最近多少天的聊天记录，0 表示不限。")
    limit: int = Field(default=5, ge=1, le=MAX_HISTORY_ROWS, description="最多返回多少条旧消息。")
    keyword: str | None = Field(
        default=None, min_length=1, max_length=80, description="可选正文关键词。"
    )
    before: _HistoryBoundary | None = Field(
        default=None, description="沿用上一次结果的 next_before。"
    )


class _CleanupArguments(_ToolArguments):
    before_date: str = Field(
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
        description="实例当地日期 YYYY-MM-DD；这一天不包含在清理范围内。",
    )
