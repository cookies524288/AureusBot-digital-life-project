"""Closed, package-local UI descriptions. No package code is loaded here."""

import json
from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, field_validator

PLUGIN_ID_PATTERN = r"[a-z0-9][a-z0-9-]{0,63}"
MAX_DESCRIPTION_BYTES = 128 * 1024
_COLLECTION_LIMIT = 32
_ITEM_LIMIT = 64

# Match String.trim in the console, including U+FEFF but excluding U+0085.
_WHITESPACE = "\t\n\v\f\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
    map(chr, range(0x2000, 0x200B))
)


def _nonblank(value: str) -> str:
    if not value.strip(_WHITESPACE):
        raise ValueError("内容不能为空。")
    return value


_Label = Annotated[str, Field(min_length=1, max_length=80), AfterValidator(_nonblank)]
_Text = Annotated[str, Field(min_length=1, max_length=2000), AfterValidator(_nonblank)]
_Id = Annotated[str, Field(pattern=f"^{PLUGIN_ID_PATTERN}$")]


class _Closed(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", json_schema_serialization_defaults_required=True
    )


class OpenPluginRoute(_Closed):
    """Navigate to a declared route in this package."""

    kind: Literal["open_route"]
    route: _Id


class OpenPluginManager(_Closed):
    """Return to the host plugin manager."""

    kind: Literal["open_plugins"]


class RefreshPluginStatus(_Closed):
    """Refresh the explicitly authorized status binding."""

    kind: Literal["refresh_status"]


_Action = Annotated[
    OpenPluginRoute | OpenPluginManager | RefreshPluginStatus, Field(discriminator="kind")
]


class PluginActionItem(_Closed):
    """A labeled host action."""

    label: _Label
    action: _Action


class PluginCommand(PluginActionItem):
    """A named command exposed in the plugin manager."""

    id: _Id


class PluginLiteral(_Closed):
    """A fixed label and literal value."""

    label: _Label
    value: _Text


class PluginBinding(_Closed):
    """A host status field requiring console.read."""

    label: _Label
    binding: Literal["incremental_updates"]


class PluginFacts(_Closed):
    """Ordered labels and their literal or projected values."""

    type: Literal["facts"]
    title: _Label
    items: list[PluginLiteral | PluginBinding] = Field(min_length=1, max_length=_ITEM_LIMIT)


class PluginText(_Closed):
    """Plain content with no markup interpretation."""

    type: Literal["text"]
    text: _Text


class PluginActions(_Closed):
    """Host controls for explicitly selected actions."""

    type: Literal["actions"]
    items: list[PluginActionItem] = Field(min_length=1, max_length=_ITEM_LIMIT)


_Section = Annotated[PluginFacts | PluginText | PluginActions, Field(discriminator="type")]
_Sections = Annotated[list[_Section], Field(min_length=1, max_length=_COLLECTION_LIMIT)]


class PluginRoute(_Closed):
    """One page within the package namespace."""

    id: _Id
    path: str = Field(pattern=rf"^/extensions/{PLUGIN_ID_PATTERN}(/{PLUGIN_ID_PATTERN})*$")
    template: Literal["resource", "settings", "status"]
    title: _Label
    sections: _Sections


class PluginNavigation(_Closed):
    """A link to a route declared in this description."""

    id: _Id
    label: _Label
    route: _Id


class PluginPanel(_Closed):
    """A section of the plugin manager."""

    id: _Id
    slot: Literal["plugins"]
    title: _Label
    sections: _Sections


class PluginSettings(_Closed):
    """Read-only content in the host settings area."""

    id: _Id
    label: _Label
    sections: _Sections


class PluginDescription(_Closed):
    """Normalized UI contract shared with the activation response."""

    schema_version: Literal[1] = Field(alias="schemaVersion")
    routes: list[PluginRoute] = Field(default_factory=list, max_length=_COLLECTION_LIMIT)
    navigation: list[PluginNavigation] = Field(default_factory=list, max_length=_COLLECTION_LIMIT)
    panels: list[PluginPanel] = Field(default_factory=list, max_length=_COLLECTION_LIMIT)
    settings: list[PluginSettings] = Field(default_factory=list, max_length=_COLLECTION_LIMIT)
    commands: list[PluginCommand] = Field(default_factory=list, max_length=_COLLECTION_LIMIT)

    @field_validator("schema_version", mode="before")
    @classmethod
    def _integer_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("版本必须为整数。")
        return value


class DescriptionError(ValueError):
    """Safe field-level diagnostic, without values or unknown keys from the package."""


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise DescriptionError("ui.entry：JSON 字段重复。")
    return result


def _location(error: ValidationError) -> str:
    # Union tags and arbitrary extra keys must never become public error text.
    first = error.errors(include_url=False, include_context=False, include_input=False)[0]
    path = first["loc"][:-1] if first["type"] == "extra_forbidden" else first["loc"]
    location = "ui.entry"
    for part in path:
        if isinstance(part, int):
            location += f"[{part}]"
        elif part not in (
            "PluginLiteral",
            "PluginBinding",
            "facts",
            "actions",
            "open_route",
            "open_plugins",
            "refresh_status",
        ) and not (part == "text" and location.endswith(".text")):
            location += "." + part
    return location


def parse_description(
    content: bytes, plugin_id: str, permissions: Sequence[str]
) -> PluginDescription:
    """Decode once from the entry bytes supplied to the package digest."""
    if len(content) > MAX_DESCRIPTION_BYTES:
        raise DescriptionError("ui.entry：界面描述超过 128 KiB。")
    try:
        raw = json.loads(content.decode("utf-8"), object_pairs_hook=_object)
    except DescriptionError:
        raise
    except (ValueError, RecursionError) as error:
        raise DescriptionError("ui.entry：需要有效的 UTF-8 JSON。") from error
    try:
        description = PluginDescription.model_validate(raw)
    except ValidationError as error:
        raise DescriptionError(f"{_location(error)}：界面描述字段无效。") from error
    _check_references(description, plugin_id, permissions)
    return description


def _check_references(view: PluginDescription, plugin_id: str, permissions: Sequence[str]) -> None:
    if not (view.routes or view.panels or view.settings or view.commands):
        raise DescriptionError("ui.entry：至少需要一项可见内容。")
    for name, rows in (
        ("routes", view.routes),
        ("navigation", view.navigation),
        ("panels", view.panels),
        ("settings", view.settings),
        ("commands", view.commands),
    ):
        if len({row.id for row in rows}) != len(rows):
            raise DescriptionError(f"ui.entry.{name}：扩展 ID 重复。")
    routes = {route.id for route in view.routes}
    paths: set[str] = set()
    for index, route in enumerate(view.routes):
        if route.path.split("/")[2] != plugin_id or route.path in paths:
            raise DescriptionError(f"ui.entry.routes[{index}].path：路径越界或重复。")
        paths.add(route.path)
    linked: set[str] = set()
    for index, nav in enumerate(view.navigation):
        if nav.route not in routes or nav.route in linked:
            raise DescriptionError(f"ui.entry.navigation[{index}].route：目标不存在或重复。")
        linked.add(nav.route)

    actions = [(f"commands[{i}].action", item.action) for i, item in enumerate(view.commands)]
    has_binding = False
    for name, group in (
        ("routes", view.routes),
        ("panels", view.panels),
        ("settings", view.settings),
    ):
        for index, row in enumerate(group):
            for offset, section in enumerate(row.sections):
                location = f"{name}[{index}].sections[{offset}].items"
                if isinstance(section, PluginFacts):
                    for i, fact in enumerate(section.items):
                        if isinstance(fact, PluginBinding):
                            if "console.read" not in permissions:
                                raise DescriptionError(
                                    f"ui.entry.{location}[{i}].binding：缺少 console.read 权限。"
                                )
                            has_binding = True
                elif isinstance(section, PluginActions):
                    actions.extend(
                        (f"{location}[{i}].action", item.action)
                        for i, item in enumerate(section.items)
                    )
    for location, action in actions:
        if isinstance(action, OpenPluginRoute) and action.route not in routes:
            raise DescriptionError(f"ui.entry.{location}.route：未声明目标路由。")
        if isinstance(action, RefreshPluginStatus) and not has_binding:
            raise DescriptionError(f"ui.entry.{location}：未声明状态绑定。")
