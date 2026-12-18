"""运行配置的网页元数据和 TOML 模板契约（D312）。"""

import re
import tomllib
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel

from aureus.common import RuntimeConfig
from aureus.common.config_meta import meta_field

EXAMPLE = Path(__file__).resolve().parents[2] / "config" / "aureus.example.toml"
COMMENTED_FIELD = re.compile(r"^# ([a-z][a-z_0-9]*\s*=.*)$", re.MULTILINE)


def runtime_fields() -> dict[str, dict[str, Any]]:
    schema = RuntimeConfig.model_json_schema()
    fields = {}
    for name, node in schema["properties"].items():
        if "$ref" in node:
            definition = schema["$defs"][node["$ref"].rsplit("/", 1)[-1]]
            fields.update(
                {f"{name}.{key}": field for key, field in definition["properties"].items()}
            )
        else:
            fields[name] = node
    return fields


def test_model_fields_have_complete_console_metadata() -> None:
    fields = runtime_fields()
    for key, field in fields.items():
        meta = field["x-aureus-meta"]
        if meta["hidden"]:
            continue
        for attribute in ("title", "hint"):
            assert re.search(r"[\u4e00-\u9fff]", meta[attribute]), (key, attribute)
        assert isinstance(meta["tab"], str) and (meta["tab"] or "." not in key), key
        assert meta["effect"] in {"live", "restart"}, key
        if meta["tab"] == "qq":
            assert meta["group"], key
        if dependency := meta.get("depends_on"):
            assert dependency != key and fields[dependency]["type"] == "boolean", key
        choices = next((node["enum"] for node in field.get("anyOf", [field]) if "enum" in node), [])
        if choices:
            labels = meta["choice_labels"]
            assert labels and set(labels) == {str(choice) for choice in choices}, key
            assert all(re.search(r"[\u4e00-\u9fff]", label) for label in labels.values()), key


def test_meta_field_exports_explicit_dependency() -> None:
    class Example(BaseModel):
        enabled: Annotated[bool, meta_field("合成开关", "控制合成功能。", "heartbeat")] = True
        advanced: Annotated[
            bool, meta_field("合成进阶", "开启进阶功能。", "heartbeat", depends_on="enabled")
        ] = True

    properties = Example.model_json_schema()["properties"]
    assert properties["advanced"]["x-aureus-meta"]["depends_on"] == "enabled"
    assert "depends_on" not in properties["enabled"]["x-aureus-meta"]


def test_emoji_vectors_precede_visual_choice_and_obsolete_refresh_is_file_only() -> None:
    fields = runtime_fields()
    assert fields["heartbeat.qq_emoji_semantic_refresh_seconds"]["x-aureus-meta"]["hidden"]
    hint = fields["heartbeat.qq_emoji_visual_enabled"]["x-aureus-meta"]["hint"]
    assert "优先" in hint and "向量" in hint and "未选中" in hint


def test_advanced_subagent_console_metadata() -> None:
    field = runtime_fields()["heartbeat.planner_subagent_async_enabled"]
    meta = field["x-aureus-meta"]
    assert field["default"] is True
    assert meta["depends_on"] == "heartbeat.planner_subagent_enabled"
    assert meta["title"] == "高级子代理"
    assert meta["hint"] == (
        "子代理改为在后台运行：派发后立刻返回任务id，Bot可以继续聊天，"
        "子代理结束时结论作为一条新消息送回并唤醒Planner；同时提供查看和终止后台任务的工具。"
        "需要先开启“子代理任务派发”。"
    )


def test_example_config_covers_console_fields_and_has_no_obsolete_keys() -> None:
    example = EXAMPLE.read_text(encoding="utf-8")
    RuntimeConfig.model_validate(tomllib.loads(example))
    documented = tomllib.loads(COMMENTED_FIELD.sub(r"\1", example))
    keys = {
        path
        for section, items in documented.items()
        for path in (
            [f"{section}.{key}" for key in items] if isinstance(items, dict) else [section]
        )
    }
    fields = runtime_fields()
    public = {key for key, field in fields.items() if not field["x-aureus-meta"]["hidden"]}
    assert not public - keys, public - keys
    assert not keys - fields.keys(), keys - fields.keys()
