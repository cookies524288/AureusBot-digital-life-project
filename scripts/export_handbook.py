"""从公开声明生成开发手册的参数、HTTP 操作和时间线事件索引。"""

import argparse
import inspect
import json
import re
from itertools import groupby
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from aureus.common.config import RuntimeConfig
from aureus.heartbeat import events
from aureus.web.config_files import HIDDEN_CONFIG, NO_DEFAULT_CONFIG, READONLY_CONFIG
from aureus.web.schema_app import build_schema_app
from scripts.export_openapi import HTTP_METHODS

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "docs" / "handbook"
NOTICE = "此页由声明生成。`uv run python scripts/export_handbook.py` 更新。[手册目录](README.md)"


def handbook_link_errors(directory: Path, *, root: Path = ROOT) -> list[str]:
    """检查手册内部的文件和 Markdown 标题链接。"""
    errors: list[str] = []
    headings: dict[Path, set[str]] = {}
    for source in sorted(directory.glob("*.md")):
        if not source.resolve().is_relative_to(root):
            errors.append(f"{source.name} 位于工作区外")
            continue
        content = source.read_text(encoding="utf-8")
        for target in re.findall(r"\[[^\]\n]+\]\(([^)\n]+)\)", content):
            link = urlsplit(target)
            if link.scheme or link.netloc:
                continue
            path = (source.parent / unquote(link.path)).resolve() if link.path else source.resolve()
            if not path.is_relative_to(root):
                errors.append(f"{source.name} 指向工作区外：{target}")
            elif not path.exists():
                errors.append(f"{source.name} 指向缺失路径：{target}")
            elif link.fragment and path.suffix.lower() == ".md" and path.is_file():
                if path not in headings:
                    text = path.read_text(encoding="utf-8")
                    headings[path] = {
                        re.sub(r"[^\w-]", "", title.lower().replace(" ", "-"))
                        for title in re.findall(r"^#{1,6} (.+)$", text, re.M)
                    }
                if unquote(link.fragment) not in headings[path]:
                    errors.append(f"{source.name} 指向缺失标题：{target}")
    return errors


def _type(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "anyOf" in schema:
        return " / ".join(_type(item) for item in schema["anyOf"])
    if "enum" in schema:
        return " / ".join(map(str, schema["enum"]))
    if schema.get("type") == "array":
        return f"array<{_type(schema['items'])}>"
    if isinstance(schema.get("additionalProperties"), dict):
        return f"map<string, {_type(schema['additionalProperties'])}>"
    return schema.get("format") or schema.get("type", "未指定")


def _row(*cells: str) -> str:
    return "| " + " | ".join(cell.replace("|", r"\|").replace("\n", " ") for cell in cells) + " |"


def _contents(names: list[str]) -> str:
    return " · ".join(f"[{name}](#{name.lower()})" for name in names)


def _limits(schema: dict[str, Any]) -> str:
    names = (
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "maxProperties",
        "pattern",
    )
    limits = [f"{name}={schema[name]}" for name in names if name in schema]
    for key in ("items", "propertyNames"):
        if key in schema and (child := _limits(schema[key])):
            limits.append(f"{key}({child})")
    for item in schema.get("anyOf", []):
        if child := _limits(item):
            limits.append(f"{_type(item)}({child})")
    return ", ".join(limits)


def _config() -> str:
    schema = RuntimeConfig.model_json_schema()
    runtime = RuntimeConfig()
    defaults = runtime.model_dump(mode="json")
    fields = schema["properties"]
    models = {k: v["$ref"].split("/")[-1] for k, v in fields.items() if "$ref" in v}
    nested = sorted(schema["$defs"].keys() - set(models.values()))
    lines = [
        "# 运行参数",
        "",
        NOTICE,
        "",
        "点号前是 `aureus.toml` 配置节。表中是代码默认值，`null` 表示未指定。"
        "数值范围、长度和格式约束来自 JSON Schema，跨字段校验见各节源文件。",
        "",
        "网页列沿用[配置编辑规则](../../aureus/web/config_files.py)。“隐藏”指普通表单不展示。"
        "外观页可即时应用材质包。`safety`、`web` 的密码验证见同一服务。",
        "",
        _contents(["顶层", *models, *nested]),
        "",
    ]
    top = {k: v for k, v in fields.items() if k not in models}
    for section in ["顶层", *models, *nested]:
        prefix = section + "." if section in models else ""
        if section == "顶层":
            definition: dict[str, Any] = {"properties": top}
            values = defaults
            owner = RuntimeConfig
        elif section in models:
            definition = schema["$defs"][models[section]]
            values = defaults[section]
            owner = type(getattr(runtime, section))
        else:
            definition = schema["$defs"][section]
            values = {
                k: v["default"] for k, v in definition["properties"].items() if "default" in v
            }
            owner = None
        lines += [f"## {section}", ""]
        if description := definition.get("description"):
            lines += [description.splitlines()[0], ""]
        if owner and (source := inspect.getsourcefile(owner)):
            path = Path(source).relative_to(ROOT).as_posix()
            lines += [f"声明：[{owner.__name__}](../../{path})。", ""]
        lines += [
            "| 键名 | 类型 | 默认值 | 约束 | 网页 / 生效 | 说明 |",
            "|---|---|---|---|---|---|",
        ]
        for name, field in sorted(definition["properties"].items()):
            key = prefix + name
            meta = field.get("x-aureus-meta", {})
            access = "隐藏" if key in HIDDEN_CONFIG or meta.get("hidden") else "可编辑"
            if key in READONLY_CONFIG or meta.get("readonly_reason"):
                access = "只读" if access != "隐藏" else "隐藏、只读"
            if key in NO_DEFAULT_CONFIG:
                access += "、不可恢复默认"
            if section in nested:
                access = "随所属字段"
            else:
                access += " / " + {"live": "即时", "restart": "重启"}[meta["effect"]]
            note = " ".join(
                filter(None, (meta.get("title"), meta.get("hint"), meta.get("readonly_reason")))
            )
            if depends := meta.get("depends_on"):
                note += f" 依赖 `{depends}`。"
            default = (
                f"`{json.dumps(values[name], ensure_ascii=False)}`" if name in values else "必填"
            )
            lines.append(
                _row(
                    f"`{key}`",
                    f"`{_type(field)}`",
                    default,
                    _limits(field) or "—",
                    access,
                    note or "—",
                )
            )
        lines.append("")
    return "\n".join(lines)


def _media(owner: dict[str, Any]) -> str:
    return (
        "、".join(
            f"`{mime}` `{_type(detail.get('schema', {}))}`"
            for mime, detail in owner.get("content", {}).items()
        )
        or "空"
    )


def _http() -> str:
    openapi = build_schema_app().openapi()
    paths = sorted(openapi["paths"].items())
    groups = {
        name: list(entries) for name, entries in groupby(paths, key=lambda x: x[0].split("/")[2])
    }
    count = sum(len(HTTP_METHODS.intersection(item)) for _, item in paths)
    lines = [
        "# HTTP 接口",
        "",
        NOTICE,
        "",
        f"离线 Web 契约包含 {len(paths)} 条路径、{count} 个操作。按路径首段检索。"
        "参数前缀是来源，`?` 表示可选。请求、响应的结构名可在 "
        "[OpenAPI JSON](../../frontend/aureus-console/src/lib/generated/openapi.json) "
        "的 `components.schemas` 或"
        "[控制台类型表](../../frontend/aureus-console/src/lib/generated/api-types.ts)中搜索。",
        "",
        "返回“未指定”表示契约未描述响应结构。按操作 ID 的前缀可在 "
        "[web](../../aureus/web/) 中检索处理函数。"
        "WebSocket 见[实时通信](../../aureus/web/chat_socket.py)。",
        "",
        _contents(list(groups)),
        "",
    ]
    for group, items in groups.items():
        lines += [
            f"## {group}",
            "",
            "| 方法与路径 | 操作 ID | 参数 | 请求体 | 成功响应 |",
            "|---|---|---|---|---|",
        ]
        for path, item in items:
            for method in sorted(HTTP_METHODS.intersection(item)):
                op = item[method]
                params = {
                    (p["in"], p["name"]): p
                    for p in [*item.get("parameters", []), *op.get("parameters", [])]
                }
                arguments = [
                    f"{kind} `{name}`{'?' if not p.get('required') else ''} "
                    f"`{_type(p.get('schema', {}))}`"
                    for (kind, name), p in params.items()
                ]
                body = op.get("requestBody")
                request = ("" if body.get("required") else "可选 ") + _media(body) if body else "—"
                responses = [
                    f"{status} {_media(r)}"
                    for status, r in op["responses"].items()
                    if status.startswith("2")
                ]
                lines.append(
                    _row(
                        f"`{method.upper()} {path}`",
                        f"`{op['operationId']}`",
                        "、".join(arguments) or "—",
                        request,
                        "、".join(responses) or "—",
                    )
                )
        lines.append("")
    return "\n".join(lines)


def _events() -> str:
    lines = [
        "# 心跳时间线事件",
        "",
        NOTICE,
        "",
        "`TimelineRecord.event_type` 记录事件种类。心跳生产者与消费者共用"
        "[事件常量](../../aureus/heartbeat/events.py)。只有取得"
        "[有效活动完成凭据](behavior.md)的事件才会重置全局无聊。",
        "",
        "| 持久化标签 | Python 常量 |",
        "|---|---|",
    ]
    for name, value in sorted(vars(events).items()):
        if name.startswith("EVENT_"):
            lines.append(_row(f"`{value}`", f"`{name}`"))
    return "\n".join([*lines, ""])


def main(
    arguments: list[str] | None = None, *, output_dir: Path = DIRECTORY, root: Path = ROOT
) -> int:
    """写出或只读检查三份参考页，返回退出码。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="检查生成结果是否漂移")
    check = parser.parse_args(arguments).check
    if not check:
        output_dir.mkdir(parents=True, exist_ok=True)
    errors = handbook_link_errors(output_dir, root=root) if check else []
    for name, page in (("config.md", _config()), ("http.md", _http()), ("events.md", _events())):
        path = output_dir / name
        if check:
            if not path.resolve().is_relative_to(root) or not path.is_file():
                errors.append(f"缺失或不可读取：{path}")
            elif path.read_text(encoding="utf-8") != page:
                errors.append(f"内容漂移：{path}")
        else:
            path.write_text(page, encoding="utf-8", newline="\n")
    for error in errors:
        print(f"[handbook] {error}")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
