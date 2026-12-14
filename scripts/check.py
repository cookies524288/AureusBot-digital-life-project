"""执行格式、规范、类型、架构规则与指定的测试门禁（D174）。"""

import argparse
import os
import subprocess
import sys
import tempfile
import tomllib
from importlib.util import find_spec
from pathlib import Path

# 项目根目录：本文件在 scripts/ 下，往上一层就是根目录。
PROJECT_ROOT = Path(__file__).resolve().parent.parent
_AUREUS_SPEC = find_spec("aureus")
_AUREUS_SPEC_ORIGIN = _AUREUS_SPEC.origin if _AUREUS_SPEC is not None else None

# Windows 上 uv 生成的 pyright、pytest、lint-imports 启动器会报 trampoline 错误，
# 所以这几个工具改用当前解释器运行（ruff 是原生程序，没有这个问题）。
# import-linter 没有 __main__ 模块，只能调它的命令行入口函数。
LINT_IMPORTS_SNIPPET = (
    "import sys; from importlinter.cli import lint_imports_command; "
    "sys.argv = ['lint-imports']; sys.exit(lint_imports_command())"
)

# 加 --fix 时先跑这些，自动修正能修的问题。
FIXES: list[tuple[str, list[str]]] = [
    ("自动修正格式", ["ruff", "format", "."]),
    ("自动修正可修的问题", ["ruff", "check", "--fix", "."]),
]
INTEGRATION_MARKS = "browser or qq_integration or cli_integration"


def parse_args(arguments: list[str] | None = None) -> argparse.Namespace:
    """解析检查模式，不允许同时指定完整和仅集成。"""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--daily", dest="suite", action="store_const", const="daily", help="日常确定性套件"
    )
    modes.add_argument("--all", dest="suite", action="store_const", const="all", help="完整套件")
    modes.add_argument(
        "--integration", dest="suite", action="store_const", const="integration", help="只跑集成"
    )
    parser.set_defaults(suite="daily")
    parser.add_argument("--fix", action="store_true", help="检查前自动修正代码规范和格式")
    parser.add_argument("--collect-only", action="store_true", help="只收集所选套件，不执行检查")
    parser.add_argument(
        "--release",
        action="store_true",
        help="追加控制台重建、安装包、配套源码、后端压测、浏览器基线和迁移冒烟",
    )
    return parser.parse_args(arguments)


def build_test_command(suite: str, collect_only: bool = False) -> tuple[str, list[str]]:
    """生成测试命令；完整套件不使用任何标记过滤。"""
    name = {"daily": "日常确定性", "integration": "仅集成", "all": "完整"}[suite]
    command = [sys.executable, "-m", "pytest", "-q"]
    if suite == "daily":
        command.extend(["-m", f"not ({INTEGRATION_MARKS})"])
    elif suite == "integration":
        command.extend(["-m", INTEGRATION_MARKS])
    if collect_only:
        command.append("--collect-only")
    return f"测试（pytest，{name}）", command


def has_import_contracts() -> bool:
    """判断 pyproject.toml 里是否已经写了 import-linter 的架构规则。

    子系统建好之前还没有规则可查，这时运行 import-linter 会直接报错，
    所以没有规则就跳过它。
    """
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as file:
        config = tomllib.load(file)
    contracts = config.get("tool", {}).get("importlinter", {}).get("contracts", [])
    return len(contracts) > 0


def build_checks(suite: str, *, release: bool = False) -> list[tuple[str, list[str]]]:
    """列出本次要跑的检查，每一项是（显示名称，命令），按从快到慢排列。"""
    checks = [
        (
            "文档卫生（check_docs_hygiene）",
            [sys.executable, str(PROJECT_ROOT / "scripts" / "check_docs_hygiene.py")],
        ),
        (
            "后端结构门禁（check_backend_guardrails）",
            [sys.executable, str(PROJECT_ROOT / "scripts" / "check_backend_guardrails.py")],
        ),
        (
            "契约漂移（export_openapi --check）",
            [sys.executable, str(PROJECT_ROOT / "scripts" / "export_openapi.py"), "--check"],
        ),
        (
            "开发手册（export_handbook --check）",
            [sys.executable, str(PROJECT_ROOT / "scripts" / "export_handbook.py"), "--check"],
        ),
        ("格式（ruff format）", ["ruff", "format", "--check", "."]),
        ("代码规范（ruff check）", ["ruff", "check", "."]),
        ("类型（pyright）", [sys.executable, "-m", "pyright"]),
    ]
    if has_import_contracts():
        checks.append(("架构规则（import-linter）", [sys.executable, "-c", LINT_IMPORTS_SNIPPET]))
    else:
        print("提示：还没有架构规则，本次跳过 import-linter。")
    test_name, test_command = build_test_command(suite)
    if suite == "all" and release:
        report_root = PROJECT_ROOT / ".release-gate"
        report_root.mkdir(exist_ok=True)
        report_dir = Path(tempfile.mkdtemp(prefix="pytest-", dir=report_root))
        test_command.extend(["--junitxml", str(report_dir / "junit.xml")])
    checks.append((test_name, test_command))
    if release:
        checks.append(
            (
                "控制台（build_console --check）",
                [sys.executable, str(PROJECT_ROOT / "scripts" / "build_console.py"), "--check"],
            )
        )
        checks.append(
            (
                "安装包（check_wheel）",
                [sys.executable, str(PROJECT_ROOT / "scripts" / "check_wheel.py")],
            )
        )
        checks.append(
            (
                "发行包与配套源码（release_source --check-wheel）",
                [
                    sys.executable,
                    str(PROJECT_ROOT / "scripts" / "release_source.py"),
                    "--check-wheel",
                ],
            )
        )
        checks.append(
            (
                "发布门禁（release_gate）",
                [
                    sys.executable,
                    str(PROJECT_ROOT / "scripts" / "release_gate.py"),
                    "--strict",
                ],
            )
        )
    return checks


def run(name: str, command: list[str]) -> bool:
    """在项目根目录运行一条命令，返回它是否成功。"""
    print(f"\n==> {name}：{' '.join(command)}", flush=True)
    result = subprocess.run(command, cwd=PROJECT_ROOT, check=False)
    return result.returncode == 0


def check_plugin_console() -> int:
    """完整发布前确认插件浏览器测试使用独立且与当前包一致的控制台。"""
    from scripts import build_console

    directory = Path(os.environ.get("AUREUS_PLUGIN_TEST_CONSOLE", ""))
    bundle = build_console.CONSOLE_BUNDLE
    if not directory.is_absolute() or not directory.is_dir() or directory.samefile(bundle):
        raise build_console.ConsoleBuildError("请指定独立于当前控制台发布包的绝对目录。")
    return build_console.compare_console_bundles(bundle, directory)


def check_aureus_source() -> None:
    """拒绝从非当前候选源码目录导入项目包。"""
    expected = (PROJECT_ROOT / "aureus" / "__init__.py").resolve()
    actual = Path(_AUREUS_SPEC_ORIGIN).resolve() if _AUREUS_SPEC_ORIGIN else None
    if actual != expected:
        raise ValueError(
            "当前 Python 环境解析到的 aureus 包不在此候选源码目录；请重建隔离环境后重试。"
        )


def check_release_candidate() -> None:
    """确认候选工作区及两个前端各自的本地依赖已就绪。"""
    from scripts import release_gate

    failure = release_gate.evaluate_commit(release_gate._git_info())
    if failure:
        raise ValueError(failure["detail"])
    dependencies = {
        "frontend/aureus-console": ("vite", "typescript", "vitest"),
        "frontend/maibot-learning": ("vite", "@tailwindcss/vite"),
    }
    errors: list[str] = []
    for project, packages in dependencies.items():
        modules = PROJECT_ROOT / project / "node_modules"
        missing = [name for name in packages if not (modules / name / "package.json").is_file()]
        if missing:
            errors.append(f"缺少本地依赖 {'、'.join(missing)}，请在 {project} 下运行 npm ci。")
    if errors:
        raise ValueError("\n".join(errors))


def main(arguments: list[str] | None = None) -> int:
    """执行修正（可选）和全部检查，返回进程退出码：0 表示全部通过。"""
    options = parse_args(arguments)
    if options.collect_only and options.fix:
        raise SystemExit("--collect-only 不可与 --fix 同时使用。")
    if options.collect_only and options.release:
        raise SystemExit("--collect-only 不可与 --release 同时使用。")
    if options.suite == "all" and options.release:
        try:
            check_plugin_console()
        except (OSError, ValueError) as error:
            print(f"AUREUS_PLUGIN_TEST_CONSOLE 预检失败：{error}", file=sys.stderr)
            return 1
        try:
            check_aureus_source()
        except ValueError as error:
            print(f"候选源码预检失败：{error}", file=sys.stderr)
            return 1
        try:
            check_release_candidate()
        except ValueError as error:
            print(f"发布候选预检失败：{error}", file=sys.stderr)
            return 1
    if options.fix:
        for name, command in FIXES:
            run(name, command)

    if options.collect_only:
        return 0 if run(*build_test_command(options.suite, collect_only=True)) else 1

    # 前面的检查失败了也继续跑后面的，最后统一汇总——这样一次就能看到所有问题。
    failed = [
        name
        for name, command in build_checks(options.suite, release=options.release)
        if not run(name, command)
    ]

    print("\n" + "=" * 40)
    if failed:
        print("未通过：" + "、".join(failed))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    if not __package__:
        sys.path.insert(0, str(PROJECT_ROOT))
    sys.exit(main())
