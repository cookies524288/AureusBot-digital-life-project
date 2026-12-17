"""Generate and validate the Developer Handbook reference pages."""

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
from scripts.handbook_config_translations import TRANSLATIONS as CONFIG_TRANSLATIONS
from scripts.handbook_config_translations_body_social import (
    TRANSLATIONS as BODY_SOCIAL_TRANSLATIONS,
)
from scripts.handbook_config_translations_platform_speech import (
    TRANSLATIONS as PLATFORM_SPEECH_TRANSLATIONS,
)

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "docs" / "handbook"
NOTICE = (
    "This page is generated from declarations. Run `uv run python scripts/export_handbook.py` "
    "to update it. [Handbook index](README.md)"
)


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
    return schema.get("format") or schema.get("type", "unspecified")


def _row(*cells: str) -> str:
    return "| " + " | ".join(cell.replace("|", r"\|").replace("\n", " ") for cell in cells) + " |"


def _contents(names: list[str]) -> str:
    return " · ".join(f"[{name}](#{name.lower()})" for name in names)


def _config_translation(key: str, text: str | None) -> str | None:
    if text is None:
        return None
    return (
        CONFIG_TRANSLATIONS.get(key)
        or BODY_SOCIAL_TRANSLATIONS.get(key)
        or PLATFORM_SPEECH_TRANSLATIONS.get(key)
        or CONFIG_TRANSLATIONS.get(text)
        or BODY_SOCIAL_TRANSLATIONS.get(text)
        or PLATFORM_SPEECH_TRANSLATIONS.get(text)
        or text
    )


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
        "# Runtime Configuration",
        "",
        NOTICE,
        "",
        "The prefix before the dot is the section in `aureus.toml`. Values in the table are code "
        "defaults; `null` means unspecified. Numeric ranges, lengths, and format constraints come "
        "from JSON Schema; see each section's source for cross-field validation.",
        "",
        "The web column follows the "
        "[configuration editing rules](../../aureus/web/config_files.py). “Hidden” means omitted "
        "from ordinary forms. The appearance page can apply theme packs immediately. Password "
        "verification for `safety` and `web` is handled by the same service.",
        "",
        _contents(["Top-level", *models, *nested]),
        "",
    ]
    top = {k: v for k, v in fields.items() if k not in models}
    for section in ["Top-level", *models, *nested]:
        prefix = section + "." if section in models else ""
        if section == "Top-level":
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
        section_key = section if section in nested else section.lower().replace("-", "_")
        description_key = f"def.{section_key}" if section in nested else f"section.{section_key}"
        if description := _config_translation(description_key, definition.get("description")):
            lines += [description.splitlines()[0], ""]
        if owner and (source := inspect.getsourcefile(owner)):
            path = Path(source).relative_to(ROOT).as_posix()
            lines += [f"Declared by [{owner.__name__}](../../{path}).", ""]
        lines += [
            "| Key | Type | Default | Constraints | Web / Effect | Description |",
            "|---|---|---|---|---|---|",
        ]
        for name, field in sorted(definition["properties"].items()):
            key = prefix + name
            meta = field.get("x-aureus-meta", {})
            translation_prefix = f"{section.lower().replace('-', '_')}.{name}"
            if section == "Top-level":
                translation_prefix = f"top.{name}"
            elif section in nested:
                translation_prefix = f"def.{section}.{name}"
            access = "Hidden" if key in HIDDEN_CONFIG or meta.get("hidden") else "Editable"
            if key in READONLY_CONFIG or meta.get("readonly_reason"):
                access = "Read-only" if access != "Hidden" else "Hidden, read-only"
            if key in NO_DEFAULT_CONFIG:
                access += ", default cannot be restored"
            if section in nested:
                access = "Inherited from parent field"
            else:
                access += " / " + {"live": "Live", "restart": "Restart"}[meta["effect"]]
            note = " ".join(
                filter(
                    None,
                    (
                        _config_translation(f"{translation_prefix}.title", meta.get("title")),
                        _config_translation(f"{translation_prefix}.hint", meta.get("hint")),
                        _config_translation(
                            f"{translation_prefix}.readonly_reason", meta.get("readonly_reason")
                        ),
                    ),
                )
            )
            if choices := meta.get("choice_labels"):
                rendered_choices = [
                    f"`{choice}`: "
                    f"{_config_translation(f'{translation_prefix}.choice.{choice}', label)}"
                    for choice, label in choices.items()
                ]
                note = " ".join(filter(None, (note, "Choices: " + "; ".join(rendered_choices))))
            if depends := meta.get("depends_on"):
                note += f" Depends on `{depends}`."
            default = (
                f"`{json.dumps(values[name], ensure_ascii=False)}`"
                if name in values
                else "Required"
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
        ", ".join(
            f"`{mime}` `{_type(detail.get('schema', {}))}`"
            for mime, detail in owner.get("content", {}).items()
        )
        or "empty"
    )


def _http() -> str:
    openapi = build_schema_app().openapi()
    paths = sorted(openapi["paths"].items())
    groups = {
        name: list(entries) for name, entries in groupby(paths, key=lambda x: x[0].split("/")[2])
    }
    count = sum(len(HTTP_METHODS.intersection(item)) for _, item in paths)
    lines = [
        "# HTTP API",
        "",
        NOTICE,
        "",
        f"The offline Web contract contains {len(paths)} paths and {count} operations. "
        "Search by the first path segment. Parameter prefixes indicate their source; "
        "`?` means optional. Request and response schema names can be found in "
        "[OpenAPI JSON](../../frontend/aureus-console/src/lib/generated/openapi.json) "
        " under `components.schemas` or in the "
        "[console type index](../../frontend/aureus-console/src/lib/generated/api-types.ts).",
        "",
        "A response shown as “unspecified” means the contract does not describe its structure. "
        "Search handlers in [web](../../aureus/web/) using the operation ID prefix. "
        "See [real-time communication](../../aureus/web/chat_socket.py) for WebSocket details.",
        "",
        _contents(list(groups)),
        "",
    ]
    for group, items in groups.items():
        lines += [
            f"## {group}",
            "",
            "| Method and path | Operation ID | Parameters | Request body | Successful responses |",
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
                request = (
                    ("" if body.get("required") else "Optional ") + _media(body) if body else "—"
                )
                responses = [
                    f"{status} {_media(r)}"
                    for status, r in op["responses"].items()
                    if status.startswith("2")
                ]
                lines.append(
                    _row(
                        f"`{method.upper()} {path}`",
                        f"`{op['operationId']}`",
                        ", ".join(arguments) or "—",
                        request,
                        ", ".join(responses) or "—",
                    )
                )
        lines.append("")
    return "\n".join(lines)


def _events() -> str:
    lines = [
        "# Heartbeat Timeline Events",
        "",
        NOTICE,
        "",
        "`TimelineRecord.event_type` records the event kind. Heartbeat producers and consumers "
        "share the [event constants](../../aureus/heartbeat/events.py). Only events with "
        "[effective activity completion evidence](behavior.md) reset global boredom.",
        "",
        "| Persisted label | Python constant |",
        "|---|---|",
    ]
    for name, value in sorted(vars(events).items()):
        if name.startswith("EVENT_"):
            lines.append(_row(f"`{value}`", f"`{name}`"))
    return "\n".join([*lines, ""])


def main(
    arguments: list[str] | None = None, *, output_dir: Path = DIRECTORY, root: Path = ROOT
) -> int:
    """Write or read-only check the three reference pages and return an exit code."""
    parser = argparse.ArgumentParser(
        description=(
            "Generate handbook indexes for configuration, HTTP operations, and timeline events "
            "from public declarations."
        )
    )
    parser.add_argument("--check", action="store_true", help="Check for generated-output drift")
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
