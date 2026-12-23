"""验证离线 OpenAPI 导出、类型映射和漂移门禁（D317）。"""

import json
import sqlite3
from os import stat_result
from pathlib import Path
from socket import socket
from threading import Thread
from typing import IO, Any

import pytest

from scripts.check import build_checks
from scripts.export_openapi import build_artifacts, generate_types, main


def test_export_is_offline_and_byte_stable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = tmp_path / "must-not-be-used" / "aureus_home"

    def unexpected_use(*_args: object, **_kwargs: object) -> None:
        pytest.fail("导出不应连接网络、启动线程或连接数据库")

    original_open = Path.open
    original_stat = Path.stat

    def reject_user_path(path: Path) -> None:
        assert not path.absolute().is_relative_to(fake_home)

    def checked_open(path: Path, *args: Any, **kwargs: Any) -> IO[Any]:
        reject_user_path(path)
        return original_open(path, *args, **kwargs)

    def checked_stat(path: Path, *args: Any, **kwargs: Any) -> stat_result:
        reject_user_path(path)
        return original_stat(path, *args, **kwargs)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AUREUS_HOME", str(fake_home))
    monkeypatch.setattr(Path, "open", checked_open)
    monkeypatch.setattr(Path, "stat", checked_stat)
    monkeypatch.setattr(sqlite3, "connect", unexpected_use)
    monkeypatch.setattr(socket, "connect", unexpected_use)
    monkeypatch.setattr(Thread, "start", unexpected_use)
    first = tmp_path / "first"
    second = tmp_path / "second"
    assert main([], output_dir=first) == 0
    assert main([], output_dir=second) == 0
    for name in ("api-types.ts", "openapi.json"):
        data = (first / name).read_bytes()
        assert data == (second / name).read_bytes()
        assert data.endswith(b"\n")
        assert b"\r" not in data
        assert not data.startswith(b"\xef\xbb\xbf")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["first", "second"]


def test_check_reports_drift_and_missing_files_without_rewriting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([], output_dir=tmp_path) == 0
    assert main(["--check"], output_dir=tmp_path) == 0
    drifted = tmp_path / "api-types.ts"
    contents = drifted.read_bytes().replace(b"\n", b"\r\n")
    drifted.write_bytes(contents)
    missing = tmp_path / "openapi.json"
    missing.unlink()
    assert main(["--check"], output_dir=tmp_path) == 1
    output = capsys.readouterr().out
    assert str(drifted) in output
    assert str(missing) in output
    assert "uv run python scripts/export_openapi.py" in output
    assert drifted.read_bytes() == contents
    assert not missing.exists()


def test_pilot_openapi_uses_component_schemas() -> None:
    artifacts = build_artifacts()
    openapi = json.loads(artifacts["openapi.json"])
    assert openapi["openapi"].startswith("3.1.")
    paths = openapi["paths"]
    schemas = openapi["components"]["schemas"]
    pilot_endpoints = {
        "/api/login": ("post",),
        "/api/logout": ("post",),
        "/api/password": ("post",),
        "/api/status": ("get",),
        "/api/overview": ("get",),
        "/api/config": ("get", "put"),
        "/api/config/restore-default": ("post",),
        "/api/config/restore-defaults": ("post",),
        "/api/theme-packs": ("get",),
        "/api/theme-packs/active": ("get", "put"),
        "/api/theme-packs/import": ("post",),
        "/api/monitor/issues": ("get",),
        "/api/organs/{organ}/index-progress": ("get",),
        "/api/organs/{organ}/planner-tools": ("get",),
        "/api/organs/{organ}/prompt-preview": ("get",),
    }
    for path, methods in pilot_endpoints.items():
        for method in methods:
            contract = paths[path][method]["responses"]["200"]["content"]["application/json"]
            schema = contract["schema"]
            reference = schema.get("$ref") or schema.get("items", {}).get("$ref")
            assert reference, f"{method.upper()} {path} 缺少响应组件"
            assert schemas[reference.rsplit("/", 1)[-1]]["properties"]
    assert paths["/api/login"]["post"]["requestBody"]["required"] is True
    assert 'bodyContent: "multipart/form-data";' in artifacts["api-types.ts"]
    assert '"file": Blob;' in artifacts["api-types.ts"]
    assert (
        artifacts["api-types.ts"]
        .split('"DELETE /api/theme-packs/{pack_id}"', 1)[1]
        .startswith(': {\n    path: {\n      "pack_id": string;\n    };\n    response: void;')
    )
    assert (
        '"GET /api/theme-packs/template.zip": {\n    response: Blob;\n'
        '    responseContent: "application/zip";' in artifacts["api-types.ts"]
    )


def test_inbox_image_exports_bytes_and_description_for_the_same_success() -> None:
    artifacts = build_artifacts()
    openapi = json.loads(artifacts["openapi.json"])
    path = "/api/inbox/messages/{identifier}/images/{position}"
    operation = openapi["paths"][path]["get"]
    view = next(item for item in operation["parameters"] if item["name"] == "view")
    assert view["in"] == "query" and not view["required"]
    assert view["schema"]["default"] == "image"
    assert view["schema"]["enum"] == ["image", "description"]

    content = operation["responses"]["200"]["content"]
    images = {"image/gif", "image/jpeg", "image/png", "image/webp"}
    assert set(content) == images | {"application/json"}
    for mime in images:
        assert content[mime]["schema"] == {"type": "string", "format": "binary"}
    assert content["application/json"]["schema"] == {
        "$ref": "#/components/schemas/InboxImageDescriptionResponse"
    }
    model = openapi["components"]["schemas"]["InboxImageDescriptionResponse"]
    assert set(model["required"]) == {"description", "source", "reason"}
    assert model["properties"]["vlm_available"]["type"] == "boolean"

    types = artifacts["api-types.ts"]
    endpoint = types.split(f'"GET {path}": {{', 1)[1].split("\n  };", 1)[0]
    assert '"view"?: "image" | "description";' in endpoint
    assert (
        'response: (components["schemas"]["InboxImageDescriptionResponse"]) | (Blob);' in endpoint
    )
    media_types = " | ".join(json.dumps(mime) for mime in sorted(content))
    assert f"responseContent: {media_types};" in endpoint


def test_memory_downloads_and_retired_export_use_distinct_responses() -> None:
    artifacts = build_artifacts()
    paths = json.loads(artifacts["openapi.json"])["paths"]
    base = "/api/resources/memory"
    export = base + "/bundles/export"
    assert set(paths[export]["get"]["responses"]) == {"409"}
    assert f'"GET {export}": {{\n    response: never;' in artifacts["api-types.ts"]
    for path, method, media_type in (
        (export, "post", "application/zip"),
        (base + "/bundles/{installation_id}/download", "get", "application/zip"),
        (base + "/transfer", "get", "application/x-ndjson"),
    ):
        assert paths[path][method]["responses"]["200"]["content"] == {
            media_type: {"schema": {"type": "string", "format": "binary"}}
        }


def test_generated_types_map_composed_models_and_path_and_query_parameters() -> None:
    openapi = {
        "components": {
            "schemas": {
                "Catalogue": {
                    "type": "object",
                    "required": ["mapping", "nullable"],
                    "properties": {
                        "mapping": {
                            "type": "object",
                            "additionalProperties": {"type": "integer"},
                        },
                        "nullable": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        "choices": {"oneOf": [{"enum": ["new", 0]}, {"type": "boolean"}]},
                        "labels": {"type": "array", "items": {"type": "string"}},
                        "open": {"type": "object"},
                    },
                },
                "Combined": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Catalogue"},
                        {"type": "object", "properties": {"extra": {"type": "boolean"}}},
                    ]
                },
            }
        },
        "paths": {
            "/api/example/{id}": {
                "parameters": [
                    {"in": "path", "name": "id", "required": True, "schema": {"type": "string"}}
                ],
                "get": {
                    "parameters": [{"in": "query", "name": "limit", "schema": {"type": "integer"}}],
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Combined"}
                                }
                            }
                        },
                        "204": {},
                    },
                },
            }
        },
    }
    types = generate_types(openapi)
    assert '"mapping": Record<string, number>' in types
    assert '"nullable": (string) | (null)' in types
    assert '"choices"?: ("new" | 0) | (boolean)' in types
    assert '"labels"?: Array<string>' in types
    assert '"open"?: Record<string, unknown>' in types
    assert '"Combined": (components["schemas"]["Catalogue"]) & ({' in types
    assert '"GET /api/example/{id}": {' in types
    assert 'path: {\n      "id": string;' in types
    assert 'query?: {\n      "limit"?: number;' in types
    assert 'response: (components["schemas"]["Combined"]) | (void);' in types


@pytest.mark.parametrize(
    ("responses", "response_type", "response_content"),
    [
        ({"409": {"description": "Conflict"}}, "never", None),
        (
            {
                "200": {
                    "content": {
                        "application/json": {
                            "schema": {"type": "array", "minItems": 0, "maxItems": 0}
                        }
                    }
                }
            },
            "[]",
            '"application/json"',
        ),
        ({"200": {}}, "unknown", None),
        ({"202": {}}, "unknown", None),
        ({"202": {"content": {}}}, "void", "null"),
        (
            {"200": {"content": {"image/webp": {}}}, "202": {"content": {}}},
            "(Blob) | (void)",
            '"image/webp" | null',
        ),
        (
            {"202": {"content": {"application/json": {"schema": {"type": "boolean"}}}}},
            "boolean",
            '"application/json"',
        ),
        (
            {
                "200": {
                    "content": {
                        "application/json": {
                            "schema": {"type": "object", "additionalProperties": False}
                        }
                    }
                }
            },
            "Record<string, never>",
            '"application/json"',
        ),
    ],
)
def test_generated_types_distinguish_empty_missing_and_rejected_responses(
    responses: dict[str, Any], response_type: str, response_content: str | None
) -> None:
    types = generate_types({"paths": {"/api/example": {"get": {"responses": responses}}}})
    assert f"response: {response_type};" in types
    if response_content is None:
        assert "responseContent:" not in types
    else:
        assert f"responseContent: {response_content};" in types


def test_daily_gate_checks_contract_before_heavier_checks() -> None:
    checks = build_checks("daily")
    name, command = checks[2]
    assert name == "契约漂移（export_openapi --check）"
    assert Path(command[1]).name == "export_openapi.py"
    assert command[2:] == ["--check"]
