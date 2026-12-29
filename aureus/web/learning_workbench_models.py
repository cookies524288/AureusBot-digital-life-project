"""MaiBot 062d45c 学习工作台的同源资料契约，GPL-3.0。

来源 https://github.com/Mai-with-u/MaiBot/tree/062d45c/src/webui/routers。
使用 Aureus 登录、当前来源授权、权威存储和可逆移除，D109 不提供语言审批门槛。
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class LegacyMapping(BaseModel):
    """旧表达来源与当前目标会话的对应关系。"""

    model_config = ConfigDict(extra="forbid")

    old_chat_id: str = Field(min_length=1, max_length=4096)
    target_chat_id: str | None = Field(default=None, max_length=4096)
    target_chat_ids: list[Annotated[str, Field(min_length=1, max_length=4096)]] = Field(
        default_factory=list,
        max_length=100,
    )


class LegacyConfirmation(BaseModel):
    """指定预览批次及确认导入的映射。"""

    model_config = ConfigDict(extra="forbid")

    db_path: str = Field(min_length=1, max_length=64)
    mappings: list[LegacyMapping] = Field(min_length=1, max_length=10000)


class ExpressionFields(BaseModel):
    """表达正文和创建来源；来源更正由专门的授权流程处理。"""

    model_config = ConfigDict(extra="forbid")
    situation: str | None = Field(default=None, max_length=160)
    style: str | None = Field(default=None, max_length=80)
    chat_id: str | None = Field(default=None, max_length=4096)
    is_global: bool = False
    is_enabled: bool | None = None


class JargonFields(BaseModel):
    """黑话含义与定性分别维护。"""

    model_config = ConfigDict(extra="forbid")
    content: str | None = Field(default=None, max_length=80)
    meaning: str | None = Field(default=None, max_length=160)
    session_id: str | None = Field(default=None, max_length=4096)
    session_ids: list[str] | None = Field(default=None, max_length=100)
    is_global: bool | None = None
    is_jargon: bool | None = None
    created_by: Literal["AI", "MANUAL"] | None = None
    is_enabled: bool | None = None


class LanguageListQuery(BaseModel):
    """Keep expression and jargon query fields in their original validation order."""

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    search: str = Field(default="", max_length=200)
    chat_id: str = ""
    session_id: str = ""
    chat_ids: list[str] | None = None
    session_ids: list[str] | None = None
    sort_by: Literal["time", "time_asc", "created", "created_asc"] = "time"
    jargon_status: str | None = None
    is_jargon: bool | None = None
    is_global: bool | None = None
    is_complete: bool | None = None
    removed: bool = False

    def targets(self) -> set[str]:
        """Merge single and repeated aliases, discarding empty identifiers."""
        identifiers = (
            self.chat_id,
            self.session_id,
            *(self.chat_ids or []),
            *(self.session_ids or []),
        )
        return set(filter(None, identifiers))


class LanguageBatch(BaseModel):
    """整批目标编号。"""

    ids: list[Annotated[int, Field(gt=0)]] | None = Field(default=None, max_length=100)
    chat_id: str | None = Field(default=None, max_length=4096)
    session_id: str | None = Field(default=None, max_length=4096)
    is_global: bool = False
    include_chat_info: bool = False


class LanguageExport(BaseModel):
    """上游导出请求可选指定 ID；不与批量移除契约共用请求模型。"""

    model_config = ConfigDict(extra="forbid")
    ids: list[Annotated[int, Field(gt=0)]] | None = Field(default=None, max_length=100)
    chat_id: str | None = Field(default=None, max_length=4096)
    is_global: bool = False
    include_chat_info: bool = False


class LanguageImport(BaseModel):
    """MaiBot 表达资源 v1；黑话保留额外元数据字段。"""

    model_config = ConfigDict(extra="forbid")
    chat_id: str | None = None
    session_id: str | None = None
    session_ids: list[str] = Field(default_factory=list, max_length=100)
    target_session_ids: list[str] = Field(default_factory=list, max_length=100)
    is_global: bool = False
    conflict_strategy: Literal["skip", "overwrite"] = "skip"
    expressions: list[dict[str, Any]] = Field(default_factory=list, max_length=10000)
    jargons: list[dict[str, Any]] = Field(default_factory=list, max_length=10000)


class JargonBatch(BaseModel):
    """单独的黑话词义定性。"""

    ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=100)
    is_jargon: bool


class SessionLanguageDisable(BaseModel):
    """整会话表达与黑话停用请求。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    scope: str = Field(min_length=1, max_length=4096)
