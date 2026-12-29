"""纯文字提示词的登记和组合，不读取运行配置。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from string import Template
from typing import Literal, Self


class PromptTemplateError(ValueError):
    """提交的提示词模板无效。"""


class PromptTemplate:
    """用标准库的纯文字占位语法登记可编辑片段。"""

    def __init__(
        self,
        key: str,
        label: str,
        default: str | Template,
        *,
        editable: bool = True,
        strict_on_load: bool = False,
    ) -> None:
        self.key = key
        self.label = label
        self.default = Template(default) if isinstance(default, str) else default
        self.editable = editable
        self.strict_on_load = strict_on_load
        self.variables = tuple(self.default.get_identifiers())
        self.compile(self.default.template)

    def compile(self, source: str) -> Template:
        """校验语法和变量集合。变量值在运行时单次插入。"""
        template = type(self.default)(source)
        if not source.strip() or not template.is_valid():
            raise PromptTemplateError("请输入有效模板。变量用 $名称，美元符号用 $$。")
        variables = set(template.get_identifiers())
        required = set(self.variables)
        if unknown := variables - required:
            raise PromptTemplateError("未知变量：" + "、".join(sorted(unknown)))
        if missing := required - variables:
            raise PromptTemplateError("缺少变量：" + "、".join(sorted(missing)))
        return template

    def fill(self, **values: str) -> PromptText:
        """绑定材料，由模型适配器或预览选择当前模板版本。"""
        return PromptText(self.default.substitute(values), template=self, values=values)


class PromptText(str):
    """携带模板和输入的字符串，旧的假器官和调用者仍可直接使用默认文字。"""

    template: PromptTemplate | None
    values: Mapping[str, str]
    parts: tuple[str, ...]
    separator: str

    def __new__(
        cls,
        default: str,
        *,
        template: PromptTemplate | None = None,
        values: Mapping[str, str] | None = None,
        parts: Sequence[str] = (),
        separator: str = "",
    ) -> PromptText:
        """创建默认文本及其渲染材料。"""
        text = super().__new__(cls, default)
        text.template = template
        text.values = values or {}
        text.parts = tuple(parts)
        text.separator = separator
        return text

    def render(self, overrides: Mapping[str, Template]) -> str:
        """沿同一份组合渲染，使用单次请求取得的覆盖快照。"""
        if self.template is not None:
            template = overrides.get(self.template.key, self.template.default)
            return template.substitute(
                {name: render_prompt(value, overrides) for name, value in self.values.items()}
            )
        return self.separator.join(render_prompt(part, overrides) for part in self.parts)

    def template_keys(self) -> set[str]:
        """返回本片段及内含片段的登记名。"""
        keys = {self.template.key} if self.template is not None else set()
        for part in (*self.parts, *self.values.values()):
            if isinstance(part, PromptText):
                keys.update(part.template_keys())
        return keys


def render_prompt(text: str, overrides: Mapping[str, Template]) -> str:
    """渲染登记模板或原样交付普通文字。"""
    return text.render(overrides) if isinstance(text, PromptText) else text


@dataclass(frozen=True, slots=True)
class PromptSlot:
    """One complete picture marker in the current text, independent of its spelling."""

    start: int
    end: int
    location: tuple[int, int] = field(repr=False)
    record_id: int
    kind: Literal["image", "sticker"]
    described: bool = False
    preview: bool = False
    earlier: str = field(default="", repr=False)
    description: str = field(default="", repr=False)

    def shifted(self, count: int) -> Self:
        """Move both ends by the same number of characters."""
        return replace(self, start=self.start + count, end=self.end + count)


class PromptRuns(str):
    """A string whose structural positions survive only explicit composition and clipping."""

    slots: tuple[PromptSlot, ...]

    def __new__(cls, text: str, slots: Iterable[PromptSlot] = ()) -> Self:
        """Bind only structured producer ranges to this text."""
        value = super().__new__(cls, text)
        value.slots = tuple(slots)
        return value

    @property
    def text(self) -> str:
        """Return plain text without structural metadata."""
        return str(self)

    def clipped(self, start: int, end: int) -> PromptRuns:
        """A fragment of a marker cannot accept an image."""
        start, end, _ = slice(start, end).indices(len(self))
        return PromptRuns(
            self[start:end],
            (s.shifted(-start) for s in self.slots if start <= s.start and s.end <= end),
        )

    @staticmethod
    def combine(parts: Iterable[str], separator: str = "") -> PromptRuns:
        """Compose text in order and translate each producer's ranges."""
        strings: list[str] = []
        slots: list[PromptSlot] = []
        offset = 0
        for part in parts:
            if isinstance(part, PromptRuns):
                slots.extend(slot.shifted(offset) for slot in part.slots)
            strings.append(part)
            offset += len(part) + len(separator)
        return PromptRuns(separator.join(strings), slots)


def render_prompt_runs(text: str, overrides: Mapping[str, Template]) -> PromptRuns:
    """Follow Template's own matches in substitution order, including repeated variables."""
    if isinstance(text, PromptRuns):
        return text
    if not isinstance(text, PromptText):
        return PromptRuns(text)
    if text.template is None:
        return PromptRuns.combine(
            (render_prompt_runs(part, overrides) for part in text.parts), text.separator
        )
    template = overrides.get(text.template.key, text.template.default)
    values = {key: render_prompt_runs(value, overrides) for key, value in text.values.items()}
    rendered = template.substitute({key: str(value) for key, value in values.items()})
    slots: list[PromptSlot] = []
    shift = 0
    for match in template.pattern.finditer(template.template):
        name = match["named"] or match["braced"]
        if name is None:
            length = len(template.delimiter)
        else:
            value = values[name]
            slots.extend(slot.shifted(match.start() + shift) for slot in value.slots)
            length = len(value)
        shift += length - len(match[0])
    return PromptRuns(rendered, slots)


def join_prompt(parts: Sequence[str], separator: str = "\n\n") -> PromptText:
    """拼接片段并保留登记模板，直到最终发送时再渲染。"""
    return PromptText(separator.join(parts), parts=parts, separator=separator)


def prompt_template_keys(*texts: str) -> set[str]:
    """查询消息使用的模板，包括内含的共用片段。"""
    return join_prompt(texts).template_keys()
