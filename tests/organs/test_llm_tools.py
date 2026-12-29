"""工具调用收集器无效原因的单元测试。"""

from types import SimpleNamespace

import pytest

from aureus.organs.llm_tools import ToolCallCollector


def _choice(calls: object = None, *, finish_reason: str | None = None) -> object:
    return SimpleNamespace(
        message=SimpleNamespace(tool_calls=calls),
        finish_reason=finish_reason,
    )


def _fragment(
    *, call_id: object = "call-1", name: object = "read", arguments: object = "{}"
) -> object:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


@pytest.mark.parametrize(
    ("choice", "names", "reason"),
    [
        (_choice(calls="bad"), set(), "invalid_tool_calls_shape"),
        (_choice(calls=[{"type": "other"}]), set(), "invalid_tool_call_fragment"),
        (
            SimpleNamespace(delta=SimpleNamespace(tool_calls=[{"index": -1}]), finish_reason=None),
            set(),
            "invalid_tool_call_index",
        ),
        (_choice(calls=[], finish_reason="tool_calls"), set(), "missing_tool_calls"),
        (_choice(calls=[_fragment()], finish_reason="length"), {"read"}, "output_truncated"),
        (
            _choice(calls=[_fragment()], finish_reason="content_filter"),
            {"read"},
            "output_filtered",
        ),
        (_choice(calls=[_fragment(call_id="")]), {"read"}, "missing_call_id"),
        (_choice(calls=[_fragment(name="")]), {"read"}, "missing_tool_name"),
        (_choice(calls=[_fragment(arguments="{")]), {"read"}, "invalid_arguments_json"),
        (_choice(calls=[_fragment(arguments="[]")]), {"read"}, "arguments_not_object"),
        (_choice(calls=[_fragment(name="other")]), {"read"}, "undeclared_tool"),
        (
            _choice(calls=[_fragment(), _fragment()]),
            {"read"},
            "duplicate_call_id",
        ),
    ],
)
def test_collector_records_each_invalid_reason(
    choice: object, names: set[str], reason: str
) -> None:
    collector = ToolCallCollector(names)
    collector.read_choice(choice, stream=hasattr(choice, "delta"))

    assert collector.finish() is None
    assert collector.invalid_reason == reason


def test_collector_success_has_no_reason() -> None:
    collector = ToolCallCollector({"read"})
    collector.read_choice(_choice([_fragment()]), stream=False)

    assert collector.finish() is not None
    assert collector.invalid_reason == ""
    assert collector.invalid_detail == ""


def test_invalid_detail_is_capped_and_single_line() -> None:
    name = "bad\n" + "x" * 100
    collector = ToolCallCollector({"read"})
    collector.read_choice(_choice([_fragment(name=name)]), stream=False)

    assert collector.finish() is None
    assert len(collector.invalid_detail) <= 64
    assert "\n" not in collector.invalid_detail
    assert collector.invalid_detail.startswith("bad?")
