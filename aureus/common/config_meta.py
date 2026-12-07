"""供操作台读取的运行配置字段元数据（D312）。"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import Field
from pydantic.fields import FieldInfo


@dataclass(frozen=True, slots=True)
class ConfigFieldMeta:
    """字段的中文展示信息，与 Pydantic 校验独立。"""

    title: str
    hint: str
    tab: str
    group: str = ""
    effect: Literal["live", "restart"] = "restart"
    choice_labels: Mapping[str, str] | None = None
    order: int = 100
    hidden: bool = False
    readonly_reason: str | None = None
    depends_on: str | None = None


def meta_field(
    title: str,
    hint: str,
    tab: str,
    *,
    group: str = "",
    effect: Literal["live", "restart"] = "restart",
    choice_labels: Mapping[str, str] | None = None,
    order: int = 100,
    hidden: bool = False,
    readonly_reason: str | None = None,
    depends_on: str | None = None,
) -> FieldInfo:
    """把界面信息附加到 Annotated，保留字段声明原有的默认值和限制。"""
    meta = ConfigFieldMeta(
        title, hint, tab, group, effect, choice_labels, order, hidden, readonly_reason, depends_on
    )
    return Field(
        json_schema_extra={
            "x-aureus-meta": {
                "title": meta.title,
                "hint": meta.hint,
                "tab": meta.tab,
                "group": meta.group,
                "effect": meta.effect,
                "choice_labels": dict(meta.choice_labels) if meta.choice_labels else None,
                "order": meta.order,
                "hidden": meta.hidden,
                "readonly_reason": meta.readonly_reason,
                **({"depends_on": meta.depends_on} if meta.depends_on is not None else {}),
            }
        }
    )


FILE_ONLY_FIELD = meta_field("", "", "", hidden=True)
