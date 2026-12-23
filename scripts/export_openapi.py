"""离线导出 FastAPI 的 OpenAPI 契约并生成控制台 TypeScript 类型（D317）。"""

import argparse
import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GENERATED_DIR = PROJECT_ROOT / "frontend" / "aureus-console" / "src" / "lib" / "generated"
SCHEMA_REFERENCE = "#/components/schemas/"
HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})
PRIMITIVES = {
    "string": "string",
    "integer": "number",
    "number": "number",
    "boolean": "boolean",
    "null": "null",
}


def _literal(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _object_type(properties: dict[str, dict[str, Any]], required: set[str], indent: str) -> str:
    if not properties:
        return "Record<string, unknown>"
    fields: list[str] = []
    for name, schema in sorted(properties.items()):
        optional = "" if name in required else "?"
        fields.append(
            f"{indent}  {_literal(name)}{optional}: {_schema_type(schema, indent + '  ')};"
        )
    return "{\n" + "\n".join(fields) + f"\n{indent}}}"


def _schema_type(schema: dict[str, Any] | bool, indent: str = "") -> str:
    if isinstance(schema, bool):
        return "unknown" if schema else "never"
    if "$ref" in schema:
        reference: str = schema["$ref"]
        if reference.startswith(SCHEMA_REFERENCE):
            name = reference.removeprefix(SCHEMA_REFERENCE).replace("~1", "/").replace("~0", "~")
            return f'components["schemas"][{_literal(name)}]'
        return "unknown"
    if "const" in schema:
        return _literal(schema["const"])
    if "enum" in schema:
        return " | ".join(_literal(value) for value in schema["enum"]) or "never"
    for field, joiner in (("anyOf", " | "), ("oneOf", " | "), ("allOf", " & ")):
        if field in schema:
            return joiner.join(f"({_schema_type(item, indent)})" for item in schema[field])

    kind = schema.get("type")
    if isinstance(kind, list):
        return " | ".join(_schema_type({**schema, "type": choice}, indent) for choice in kind)
    if kind == "string" and (
        schema.get("format") == "binary"
        or (
            schema.get("contentMediaType") == "application/octet-stream"
            and "contentEncoding" not in schema
        )
    ):
        return "Blob"
    if kind in PRIMITIVES:
        return PRIMITIVES[kind]
    if kind == "array":
        if schema.get("maxItems") == 0:
            return "[]"
        if "prefixItems" in schema:
            items = ", ".join(_schema_type(item, indent) for item in schema["prefixItems"])
            return f"[{items}]"
        return f"Array<{_schema_type(schema.get('items', {}), indent)}>"
    if kind == "object" or "properties" in schema or "additionalProperties" in schema:
        properties = schema.get("properties", {})
        if not properties and schema.get("additionalProperties") is False:
            return "Record<string, never>"
        fields = _object_type(properties, set(schema.get("required", [])), indent)
        additional = schema.get("additionalProperties", False)
        if additional is not False:
            value = _schema_type(additional, indent)
            if properties:
                # TS 的索引签名同时适用于显式属性，必须容许这些属性自身的类型。
                if value != "unknown":
                    value += f" | {fields}[keyof {fields}]"
                return f"{fields} & Record<string, {value}>"
            return f"Record<string, {value}>"
        return fields
    return "unknown"


def _content_type(content: dict[str, Any], indent: str) -> str:
    types: list[str] = []
    for media_type, details in sorted(content.items()):
        schema = details.get("schema")
        if schema is not None:
            value = _schema_type(schema, indent)
        elif media_type == "application/octet-stream" or media_type.startswith(
            ("image/", "audio/", "video/")
        ):
            value = "Blob"
        elif media_type.startswith("text/"):
            value = "string"
        else:
            value = "unknown"
        if value not in types:
            types.append(value)
    return (
        " | ".join(f"({value})" for value in types)
        if len(types) > 1
        else next(iter(types), "unknown")
    )


def _successful_response(responses: dict[str, Any], indent: str) -> tuple[str, str]:
    types: list[str] = []
    media_types: set[str] = set()
    pending = responses.get("202", {}).get("content") == {}
    for status, response in sorted(responses.items()):
        if not status.startswith("2"):
            continue
        content = response.get("content", {})
        media_types.update(content)
        empty = status in {"204", "205"} or (status == "202" and pending)
        value = "void" if empty else _content_type(content, indent)
        if value not in types:
            types.append(value)
    response_type = (
        " | ".join(f"({value})" for value in types)
        if len(types) > 1
        else next(iter(types), "never")
    )
    representations = [_literal(media_type) for media_type in sorted(media_types)]
    if pending:
        # An empty 202 has no media type and must bypass the JSON decoder.
        representations.append("null")
    return response_type, " | ".join(representations)


def _media_type_union(media_types: set[str]) -> str:
    return " | ".join(_literal(media_type) for media_type in sorted(media_types))


def _parameters(
    path_parameters: list[dict[str, Any]], operation_parameters: list[dict[str, Any]], kind: str
) -> dict[str, dict[str, Any]]:
    return {
        parameter["name"]: parameter
        for parameter in (*path_parameters, *operation_parameters)
        if parameter.get("in") == kind
    }


def _operation_fields(path_item: dict[str, Any], operation: dict[str, Any]) -> list[str]:
    indent = "    "
    lines: list[str] = []
    for kind in ("path", "query"):
        parameters = _parameters(
            path_item.get("parameters", []), operation.get("parameters", []), kind
        )
        if parameters:
            required = {name for name, parameter in parameters.items() if parameter.get("required")}
            fields = _object_type(
                {name: parameter.get("schema", {}) for name, parameter in parameters.items()},
                required,
                indent,
            )
            optional = "" if required else "?"
            lines.append(f"{indent}{kind}{optional}: {fields};")
    if "requestBody" in operation:
        body = operation["requestBody"]
        content = body.get("content", {})
        optional = "" if body.get("required") else "?"
        lines.append(f"{indent}body{optional}: {_content_type(content, indent)};")
        if content:
            lines.append(f"{indent}bodyContent: {_media_type_union(set(content))};")
    response_type, response_content = _successful_response(operation["responses"], indent)
    lines.append(f"{indent}response: {response_type};")
    if response_content:
        lines.append(f"{indent}responseContent: {response_content};")
    return lines


def generate_types(openapi: dict[str, Any]) -> str:
    """将 OpenAPI 组件和 HTTP 操作转成控制台使用的 TypeScript 类型。"""
    lines = [
        "// 自动生成，请勿手改。运行 uv run python scripts/export_openapi.py 重新生成。",
        "export interface components {",
        "  schemas: {",
    ]
    for name, schema in sorted(openapi.get("components", {}).get("schemas", {}).items()):
        lines.append(f"    {_literal(name)}: {_schema_type(schema, '    ')};")
    lines.extend(["  };", "}", "", "export interface ApiEndpoints {"])
    for path, path_item in sorted(openapi["paths"].items()):
        for method in sorted(HTTP_METHODS.intersection(path_item)):
            lines.append(f"  {_literal(f'{method.upper()} {path}')}: {{")
            lines.extend(_operation_fields(path_item, path_item[method]))
            lines.append("  };")
    lines.extend(["}", ""])
    return "\n".join(lines)


def build_artifacts() -> dict[str, str]:
    """离线生成契约文件的内容，不改写磁盘。"""
    from aureus.web.schema_app import build_schema_app

    openapi = build_schema_app().openapi()
    return {
        "openapi.json": json.dumps(openapi, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        "api-types.ts": generate_types(openapi),
    }


def main(arguments: list[str] | None = None, *, output_dir: Path = GENERATED_DIR) -> int:
    """写出或逐字节检查生成文件，返回进程退出码。"""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", action="store_true", help="只检查契约是否漂移，不改写文件")
    options = parser.parse_args(arguments)
    artifacts = build_artifacts()
    if not options.check:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name, contents in artifacts.items():
            (output_dir / name).write_text(contents, encoding="utf-8", newline="\n")
        return 0

    changed_paths: list[Path] = []
    for name, contents in artifacts.items():
        path = output_dir / name
        if not path.is_file() or path.read_bytes() != contents.encode("utf-8"):
            changed_paths.append(path)
    if changed_paths:
        for path in changed_paths:
            print(f"[openapi] 契约缺失或有漂移：{path}")
        print("请运行 uv run python scripts/export_openapi.py 重新生成契约。")
        return 1
    print("[openapi] 契约检查通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
