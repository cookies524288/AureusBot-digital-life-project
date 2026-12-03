"""测试日常、集成与完整门禁的参数合同。"""

import pytest

from scripts.check import build_checks, build_test_command, main, parse_args


@pytest.mark.parametrize(
    ("arguments", "suite"),
    [
        ([], "daily"),
        (["--daily"], "daily"),
        (["--all"], "all"),
        (["--integration"], "integration"),
        (["--all", "--collect-only"], "all"),
        (["--fix"], "daily"),
        (["--release"], "daily"),
    ],
)
def test_check_mode_parse(arguments: list[str], suite: str) -> None:
    assert parse_args(arguments).suite == suite


@pytest.mark.parametrize("arguments", [["--all", "--integration"], ["--unknown"]])
def test_check_rejects_ambiguous_or_unknown_arguments(arguments: list[str]) -> None:
    with pytest.raises(SystemExit, match="2"):
        parse_args(arguments)


def test_release_is_opt_in_and_appends_the_gate() -> None:
    assert parse_args([]).release is False
    assert parse_args(["--release"]).release is True
    daily = build_checks("daily")
    released = build_checks("daily", release=True)
    assert not any(name.startswith("发布门禁") for name, _command in daily)
    name, command = released[-1]
    assert name == "发布门禁（release_gate）"
    assert any(
        item.endswith("scripts\\release_gate.py") or item.endswith("scripts/release_gate.py")
        for item in command
    )
    assert "--strict" in command


def test_collect_only_rejects_release() -> None:
    with pytest.raises(SystemExit, match="--release"):
        main(["--release", "--collect-only"])


def test_daily_and_integration_use_complementary_marks() -> None:
    daily_name, daily = build_test_command("daily", collect_only=True)
    integration_name, integration = build_test_command("integration", collect_only=True)
    all_name, full = build_test_command("all", collect_only=True)
    assert "确定性" in daily_name
    assert "集成" in integration_name
    assert "完整" in all_name
    assert daily[daily.index("-m", 3) + 1] == "not (browser or qq_integration or cli_integration)"
    assert (
        integration[integration.index("-m", 3) + 1]
        == "browser or qq_integration or cli_integration"
    )
    assert "-m" not in full[3:]
    assert all("--collect-only" in command for command in (daily, integration, full))
