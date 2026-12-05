"""运行配置的网页元数据和 TOML 模板契约（D312）。"""

import re
import tomllib
from pathlib import Path
from typing import Any

from aureus.common import RuntimeConfig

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
    for key, field in runtime_fields().items():
        meta = field["x-aureus-meta"]
        if meta["hidden"]:
            continue
        for attribute in ("title", "hint"):
            assert re.search(r"[\u4e00-\u9fff]", meta[attribute]), (key, attribute)
        assert isinstance(meta["tab"], str) and (meta["tab"] or "." not in key), key
        assert meta["effect"] in {"live", "restart"}, key
        if meta["tab"] == "qq":
            assert meta["group"], key
        choices = next((node["enum"] for node in field.get("anyOf", [field]) if "enum" in node), [])
        if choices:
            labels = meta["choice_labels"]
            assert labels and set(labels) == {str(choice) for choice in choices}, key
            assert all(re.search(r"[\u4e00-\u9fff]", label) for label in labels.values()), key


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
