"""测试日常、集成与完整门禁的参数合同。"""

import sys
from pathlib import Path

import pytest

from scripts import build_console, check, release_gate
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
    wheel = [sys.executable, str(check.PROJECT_ROOT / "scripts" / "check_wheel.py")]
    assert all(command != wheel for _, command in daily)
    console = [sys.executable, str(check.PROJECT_ROOT / "scripts" / "build_console.py"), "--check"]
    assert all(command != console for _, command in daily)
    source = [
        sys.executable,
        str(check.PROJECT_ROOT / "scripts" / "release_source.py"),
        "--check-wheel",
    ]
    assert all(command != source for _, command in daily)
    assert released[:-4] == daily
    assert released[-4][1] == console
    assert released[-3][1] == wheel
    assert released[-2][1] == source
    name, command = released[-1]
    assert name == "发布门禁（release_gate）"
    assert any(
        item.endswith("scripts\\release_gate.py") or item.endswith("scripts/release_gate.py")
        for item in command
    )
    assert "--strict" in command


@pytest.mark.parametrize(
    ("script", "label"),
    [
        ("check_wheel.py", "安装包（check_wheel）"),
        ("release_source.py", "发行包与配套源码（release_source --check-wheel）"),
        ("build_console.py", "控制台（build_console --check）"),
    ],
)
def test_failed_package_check_fails_release(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], script: str, label: str
) -> None:
    commands: list[list[str]] = []

    def run(_name: str, command: list[str]) -> bool:
        commands.append(command)
        return str(check.PROJECT_ROOT / "scripts" / script) not in command

    monkeypatch.setattr(check, "run", run)
    assert main(["--release"]) == 1
    assert "--strict" in commands[-1]
    assert f"未通过：{label}" in capsys.readouterr().out


@pytest.mark.parametrize("arguments", [[], ["--release"]])
def test_handbook_drift_fails_summary_without_skipping_later_checks(
    arguments: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    handbook = [
        sys.executable,
        str(check.PROJECT_ROOT / "scripts" / "export_handbook.py"),
        "--check",
    ]
    commands: list[list[str]] = []

    def run(_name: str, command: list[str]) -> bool:
        commands.append(command)
        return command != handbook

    monkeypatch.setattr(check, "run", run)
    assert main(arguments) == 1
    assert commands.count(handbook) == 1
    assert commands.index(handbook) < commands.index(build_test_command("daily")[1])
    if "--release" in arguments:
        assert "--strict" in commands[-1]
    assert "未通过：开发手册（export_handbook --check）" in capsys.readouterr().out


@pytest.mark.parametrize("scenario", ["unset", "relative", "missing", "file", "same", "alias"])
def test_full_release_stops_before_fixes_without_independent_console(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scenario: str,
) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    file = tmp_path / "file"
    file.touch()
    monkeypatch.setattr(build_console, "CONSOLE_BUNDLE", bundle)
    paths = {
        "relative": Path("bundle"),
        "missing": tmp_path / "absent",
        "file": file,
        "same": bundle,
        "alias": bundle / ".." / "bundle",
    }
    if scenario == "unset":
        monkeypatch.delenv("AUREUS_PLUGIN_TEST_CONSOLE", raising=False)
    else:
        monkeypatch.setenv("AUREUS_PLUGIN_TEST_CONSOLE", str(paths[scenario]))
    monkeypatch.setattr(check, "run", lambda *_: pytest.fail("不得进入修正或检查"))
    assert main(["--all", "--release", "--fix"]) == 1
    error = capsys.readouterr().err
    assert "AUREUS_PLUGIN_TEST_CONSOLE" in error
    assert "独立" in error


def test_full_release_rejects_conflicting_aureus_source_before_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    conflicting_package = tmp_path / "aureus"
    conflicting_package.mkdir()
    conflicting_init = conflicting_package / "__init__.py"
    conflicting_init.write_text("", encoding="utf-8")
    console = tmp_path / "console"
    console.mkdir()
    monkeypatch.setenv("AUREUS_PLUGIN_TEST_CONSOLE", str(console))
    monkeypatch.setattr(check, "check_plugin_console", lambda: 0)
    monkeypatch.setattr(check, "_AUREUS_SPEC_ORIGIN", str(conflicting_init))
    monkeypatch.setattr(check, "run", lambda *_: pytest.fail("不得进入耗时检查"))

    assert main(["--all", "--release"]) == 1
    error = capsys.readouterr().err
    assert "候选源码预检失败" in error
    assert "重建隔离环境" in error


_FRONTEND_PACKAGES = [
    ("aureus-console", "vite"),
    ("aureus-console", "typescript"),
    ("aureus-console", "vitest"),
    ("maibot-learning", "vite"),
    ("maibot-learning", "@tailwindcss/vite"),
]


@pytest.fixture
def candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    tmp_path = tmp_path / "release candidate"
    monkeypatch.setattr(check, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(check, "_AUREUS_SPEC_ORIGIN", str(tmp_path / "aureus" / "__init__.py"))
    monkeypatch.setattr(check, "check_plugin_console", lambda: 0)
    monkeypatch.setattr(check, "has_import_contracts", lambda: True)
    monkeypatch.setattr(check, "run", lambda *_: pytest.fail("不得进入修正或检查"))
    monkeypatch.setattr(
        release_gate, "_git_output", lambda *args: "" if args[0] == "status" else "synthetic"
    )
    for project, package in _FRONTEND_PACKAGES:
        directory = tmp_path / "frontend" / project / "node_modules" / package
        directory.mkdir(parents=True)
        (directory / "package.json").write_text("{}", encoding="utf-8")
    return tmp_path


def test_full_release_accepts_clean_candidate(
    candidate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []
    monkeypatch.setattr(check, "run", lambda _name, command: commands.append(command) or True)

    assert main(["--all", "--release"]) == 0
    [pytest_command] = [command for command in commands if "--junitxml" in command]
    assert pytest_command[:-1] == [*build_test_command("all")[1], "--junitxml"]
    report = Path(pytest_command[-1])
    assert report.is_absolute() and report.is_relative_to(candidate / ".release-gate")
    assert report.suffix == ".xml"
    assert "--strict" in commands[-1]


def test_failed_full_release_preserves_each_report(
    candidate: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reports: list[Path] = []
    commands: list[list[str]] = []

    def run(_name: str, command: list[str]) -> bool:
        commands.append(command)
        if "pytest" not in command:
            return True
        report = Path(command[command.index("--junitxml") + 1])
        assert not report.exists()
        reports.append(report)
        report.write_text(str(len(reports)), encoding="utf-8")
        return False

    monkeypatch.setattr(check, "run", run)
    for _ in range(2):
        commands.clear()
        assert main(["--all", "--release"]) == 1
        assert "--strict" in commands[-1]
    assert [report.read_text(encoding="utf-8") for report in reports] == ["1", "2"]


@pytest.mark.parametrize(
    ("head", "status", "message"),
    [
        (None, "", "HEAD"),
        ("synthetic", None, "git status"),
        ("synthetic", " M tracked", "干净工作区"),
        ("synthetic", "?? new-file", "干净工作区"),
    ],
)
def test_full_release_rejects_unverified_or_dirty_candidate_before_fixes(
    candidate: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    head: str | None,
    status: str | None,
    message: str,
) -> None:
    def git_output(*arguments: str) -> str | None:
        if arguments[0] == "status":
            assert "--untracked-files=all" in arguments
            return status
        return head

    monkeypatch.setattr(release_gate, "_git_output", git_output)
    assert main(["--all", "--release", "--fix"]) == 1
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(("project", "package"), _FRONTEND_PACKAGES)
def test_full_release_requires_each_local_frontend_package_before_fixes(
    candidate: Path, capsys: pytest.CaptureFixture[str], project: str, package: str
) -> None:
    manifest = candidate / "frontend" / project / "node_modules" / package / "package.json"
    manifest.unlink()
    assert main(["--all", "--release", "--fix"]) == 1
    error = capsys.readouterr().err
    assert f"frontend/{project}" in error
    assert package in error
    assert "npm ci" in error


@pytest.mark.parametrize(
    "arguments", [[], ["--all"], ["--integration"], ["--release"], ["--all", "--collect-only"]]
)
def test_non_full_release_skips_preflight(
    arguments: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AUREUS_PLUGIN_TEST_CONSOLE", raising=False)
    monkeypatch.setattr(release_gate, "_git_output", lambda *_: pytest.fail("不得查询 Git"))
    commands: list[list[str]] = []
    monkeypatch.setattr(check, "run", lambda _name, command: commands.append(command) or True)
    assert main(arguments) == 0
    assert all("--junitxml" not in command for command in commands)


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
