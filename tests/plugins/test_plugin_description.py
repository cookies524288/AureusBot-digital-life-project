"""Shared UI contract and byte-level checks against the exact package entry."""

import json
from pathlib import Path
from typing import Any

import pytest

from aureus.common.plugin_description import (
    MAX_DESCRIPTION_BYTES,
    DescriptionError,
    parse_description,
)

_CASES = Path(__file__).parents[2] / "frontend/aureus-console/tests/plugin-descriptions.json"
_SHARED: list[dict[str, Any]] = json.loads(_CASES.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", _SHARED, ids=[case["name"] for case in _SHARED])
def test_shared_description_cases(case: dict[str, Any]) -> None:
    raw = json.dumps(case["description"]).encode()
    args = raw, case["pluginId"], case["permissions"]
    if case["valid"]:
        description = parse_description(*args)
        normalized = description.model_dump(by_alias=True)
        assert normalized == {
            "routes": [],
            "panels": [],
            "settings": [],
            "commands": [],
            "navigation": [],
            **case["description"],
        }
    else:
        with pytest.raises(DescriptionError, match=r"ui\.entry"):
            parse_description(*args)


def _entry(
    *,
    version: object = 1,
    title: str = "清单",
    text: str = "正文",
    sections: int = 1,
    items: int = 1,
    count: int = 1,
    identifier: str = "panel",
    actions: bool = False,
) -> bytes:
    section = (
        {"type": "actions", "items": [{"label": title, "action": {"kind": "open_plugins"}}] * items}
        if actions
        else {"type": "facts", "title": title, "items": [{"label": title, "value": text}] * items}
    )
    return json.dumps(
        {
            "schemaVersion": version,
            "panels": [
                {
                    "id": identifier if i == 0 else f"panel-{i}",
                    "slot": "plugins",
                    "title": title,
                    "sections": [section] * sections,
                }
                for i in range(count)
            ],
        }
    ).encode()


@pytest.mark.parametrize(
    ("name", "limit"),
    [
        ("count", 32),
        ("sections", 32),
        ("items", 64),
        ("actions", 64),
        ("title", 80),
        ("text", 2000),
        ("identifier", 64),
    ],
)
def test_limits_include_boundary_and_count_unicode_code_points(name: str, limit: int) -> None:
    def document(n: int) -> bytes:
        if name == "actions":
            return _entry(actions=True, items=n)
        if name == "title":
            return _entry(title="📘" * n)
        if name == "text":
            return _entry(text="📘" * n)
        if name == "identifier":
            return _entry(identifier="z" * n)
        if name == "count":
            return _entry(count=n)
        if name == "sections":
            return _entry(sections=n)
        return _entry(items=n)

    parse_description(document(limit), "reading-list", [])
    with pytest.raises(DescriptionError):
        parse_description(document(limit + 1), "reading-list", [])


def test_size_is_measured_before_normalization_and_whitespace_is_preserved() -> None:
    title = "　书架\n📘 "
    raw = _entry(title=title).ljust(MAX_DESCRIPTION_BYTES)
    assert parse_description(raw, "reading-list", []).panels[0].title == title
    with pytest.raises(DescriptionError, match="128 KiB"):
        parse_description(raw + b" ", "reading-list", [])


@pytest.mark.parametrize(
    "content",
    [
        b"\xff",
        b"\xef\xbb\xbf" + _entry(),
        _entry().decode().encode("utf-16"),
        _entry(version=1.0),
        _entry(version="1"),
        _entry(text="\udfff"),
        _entry(title="\ud800"),
        _entry(title="\ufeff"),
        _entry().replace(b'"schemaVersion":', b'"schemaVersion": 1, "schemaVersion":'),
        _entry().replace(b'"label":', b'"label": "ok", "la\\u0062el":'),
        b"[" * 3000 + b"]" * 3000,
        b"null",
        b"[]",
    ],
)
def test_rejects_invalid_encoding_versions_and_duplicate_json_fields(content: bytes) -> None:
    with pytest.raises(DescriptionError, match=r"ui\.entry"):
        parse_description(content, "reading-list", [])


def test_no_package_values_or_unknown_keys_in_diagnostic() -> None:
    raw = _entry().replace(b'"slot":', b'"private-key":"private-value","slot":')
    with pytest.raises(DescriptionError) as raised:
        parse_description(raw, "reading-list", [])
    assert "panels[0]" in str(raised.value)
    assert "private" not in str(raised.value)
