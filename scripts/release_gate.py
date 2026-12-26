"""D244 发布门禁：同一候选的后端压测、新壳浏览器基线与迁移冒烟。

脚本只使用合成数据：后端压测在 `--workdir/bench` 下生成假数据，浏览器基线
由现有 pytest 夹具在临时目录里组装合成服务，迁移门禁在临时空库上运行。
不读取 `aureus_home/`、不连接真实模型/QQ、不启停正式实例。

用法：
`uv run python scripts/release_gate.py --workdir .release-gate --runs 5 --strict`
"""

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import traceback
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Never

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import aureus  # noqa: E402
from aureus.common import AureusPaths, SystemClock  # noqa: E402
from aureus.common.statistics import linear_percentile  # noqa: E402
from aureus.core.migrations import prepare_database  # noqa: E402
from scripts import bench_evidence  # noqa: E402
from scripts.bench_evidence import valid_counts as _valid_counts  # noqa: E402
from scripts.bench_evidence import valid_duration as _valid_duration  # noqa: E402

SCRIPT_PATH = Path(__file__).resolve()
BENCH_SCRIPT = PROJECT_ROOT / "scripts" / "bench_web_load.py"
BROWSER_TEST = PROJECT_ROOT / "tests" / "web" / "test_console_release_baseline.py"
CONSOLE_ROOT = PROJECT_ROOT / "aureus" / "web" / "static" / "console"
DEFAULT_WORKDIR = PROJECT_ROOT / ".release-gate"
DEFAULT_BENCH_DURATION = 60.0
SERIAL_LIST_REQUESTS = 100

# 3.134/D244 的后端目标；严格模式再套用 3.126 的单用户列表目标。
BACKEND_P95_MS = 500.0
BACKEND_STRICT_LIST_P95_MS = 150.0
BACKEND_WRITE_HELD_MS = 250.0
BROWSER_REFRESH_MS = 1000.0
BROWSER_INTERACTION_P95_MS = 300.0

LIST_ENDPOINT_PREFIXES = ("expression_list_", "jargon_list_", "emoji_list_")
OUTPUT_TAIL_CHARS = 4_000


@dataclass(frozen=True)
class BackendRun:
    """一次后端压测的命令、原始报告和失败信息。"""

    mode: str
    index: int
    command: list[str]
    report: dict[str, Any] | None
    error: str | None
    stdout_tail: str
    stderr_tail: str

    def to_dict(self) -> dict[str, object]:
        """转成写进发布报告的普通字典。"""
        return {
            "mode": self.mode,
            "index": self.index,
            "command": self.command,
            "report": self.report,
            "error": self.error,
            "stdout_tail": self.stdout_tail,
            "stderr_tail": self.stderr_tail,
        }


@dataclass(frozen=True)
class BrowserRun:
    """一次浏览器基线命令、原始报告和失败信息。"""

    command: list[str]
    report: dict[str, Any] | None
    error: str | None
    returncode: int | None
    stdout_tail: str
    stderr_tail: str

    def to_dict(self) -> dict[str, object]:
        """转成写进发布报告的普通字典。"""
        return {
            "command": self.command,
            "report": self.report,
            "error": self.error,
            "returncode": self.returncode,
            "stdout_tail": self.stdout_tail,
            "stderr_tail": self.stderr_tail,
        }


def _parse_scale(value: str) -> tuple[int, int, int, int, int, int]:
    """解析冒烟用的规模：表达、黑话、表情、收件箱、向量、随机种子。"""
    try:
        parts = tuple(int(item) for item in value.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("--bench-scale 必须是 6 个逗号分隔的整数") from error
    if len(parts) != 6:
        raise argparse.ArgumentTypeError("--bench-scale 必须是 6 个逗号分隔的整数")
    return parts  # type: ignore[return-value]


def parse_args(arguments: list[str] | None = None) -> argparse.Namespace:
    """解析发布门禁参数。"""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--workdir",
        type=Path,
        default=DEFAULT_WORKDIR,
        help="合成数据、报告和临时文件目录，默认项目下 .release-gate/",
    )
    parser.add_argument("--runs", type=int, default=1, help="后端每种模式与浏览器基线各跑几次")
    parser.add_argument("--no-browser", action="store_true", help="只跑后端和迁移，不跑浏览器基线")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="要求干净提交，并额外跑串行列表压测检查单用户 p95 不超过 150 毫秒",
    )
    parser.add_argument(
        "--health-url",
        default=None,
        help="可选：隔离候选的 host /api/health 地址，用于报告 worker 重启与迁移版本",
    )
    parser.add_argument(
        "--bench-duration",
        type=float,
        default=None,
        help="覆盖后端每种模式的压测秒数，仅用于冒烟/排障",
    )
    parser.add_argument(
        "--bench-scale",
        type=_parse_scale,
        default=None,
        help="覆盖后端合成数据规模：表达,黑话,表情,收件箱,向量,种子；仅用于冒烟/排障",
    )
    return parser.parse_args(arguments)


def _tail(text: str) -> str:
    """保留命令输出的末尾，报告不塞整份日志。"""
    return text[-OUTPUT_TAIL_CHARS:]


def _write_text(path: Path, text: str) -> None:
    """显式按 UTF-8 和 LF 写文本。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_json(path: Path, payload: object) -> None:
    """写 UTF-8 JSON 报告。"""
    _write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))


def _configure_stdio() -> None:
    """在 Windows 控制台也按 UTF-8 输出中文；捕获流不支持时保持原样。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        with suppress(OSError, ValueError):
            reconfigure(encoding="utf-8")


def _subprocess_env(workdir: Path) -> dict[str, str]:
    """给子进程隔离的数据根、临时目录和编码设置。"""
    for name in ("home", "tmp", "logs", "reports"):
        (workdir / name).mkdir(parents=True, exist_ok=True)
    environment = {**os.environ}
    environment.update(
        {
            "AUREUS_HOME": str(workdir / "home"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "TMPDIR": str(workdir / "tmp"),
            "TEMP": str(workdir / "tmp"),
            "TMP": str(workdir / "tmp"),
        }
    )
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        str(PROJECT_ROOT)
        if not existing_pythonpath
        else str(PROJECT_ROOT) + os.pathsep + existing_pythonpath
    )
    environment.pop("PYTEST_ADDOPTS", None)
    return environment


def _guard_workdir(workdir: Path) -> None:
    """拒绝把真实数据根当成合成工作目录。"""
    resolved = workdir.resolve()
    project_home = (PROJECT_ROOT / "aureus_home").resolve()
    if resolved == project_home or resolved.is_relative_to(project_home):
        raise ValueError("--workdir 不能是项目下的 aureus_home/ 或其子目录。")
    try:
        from aureus.common import resolve_home

        configured_home = resolve_home().resolve()
    except (OSError, RuntimeError, ValueError):
        configured_home = None
    if configured_home is not None and (
        resolved == configured_home or resolved.is_relative_to(configured_home)
    ):
        raise ValueError("--workdir 不能是当前配置的数据根或其子目录。")


def _git_output(*arguments: str) -> str | None:
    """读取 git 信息；失败时返回 None，不伪造提交号。"""
    try:
        completed = subprocess.run(
            ["git", *arguments],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip()


def _git_info() -> dict[str, object]:
    """报告候选提交、分支和工作区是否干净。"""
    commit = _git_output("rev-parse", "--verify", "HEAD^{commit}")
    branch = _git_output("rev-parse", "--abbrev-ref", "HEAD")
    status = _git_output("status", "--porcelain", "--untracked-files=all")
    return {
        "hash": commit,
        "branch": branch,
        "dirty": bool(status) if status is not None else None,
        "changed_files": len(status.splitlines()) if status is not None else None,
    }


def evaluate_commit(commit: dict[str, object]) -> dict[str, str] | None:
    """完整发布预检和严格门禁都只接受可核实的干净候选。"""
    if not commit.get("hash"):
        return {"gate": "commit.missing", "detail": "无法确定候选提交，请检查 Git HEAD。"}
    if commit.get("dirty") is None:
        return {"gate": "commit.status", "detail": "git status 查询失败，无法确认工作区状态。"}
    if commit["dirty"]:
        return {
            "gate": "commit.dirty",
            "detail": f"严格模式要求干净工作区，当前有 {commit.get('changed_files')} 个改动。",
        }
    return None


def _run_bench_mode(
    workdir: Path,
    *,
    mode: str,
    index: int,
    duration: float,
    scale: tuple[int, int, int, int, int, int] | None,
) -> BackendRun:
    """运行一次默认或无后台写入的后端压测，并读取 JSON 报告。"""
    command = [
        sys.executable,
        str(BENCH_SCRIPT),
        "--workdir",
        str(workdir / "bench"),
        "--duration",
        str(duration),
    ]
    if scale is not None:
        expressions, jargons, emojis, inbox, vectors, seed = scale
        command.extend(
            [
                "--expressions",
                str(expressions),
                "--jargons",
                str(jargons),
                "--emojis",
                str(emojis),
                "--inbox",
                str(inbox),
                "--vectors",
                str(vectors),
                "--seed",
                str(seed),
            ]
        )
    if mode == "no_writers":
        command.append("--no-writers")
    return _run_bench_command(
        workdir,
        mode=mode,
        index=index,
        command=command,
        timeout=max(300.0, duration * 3.0 + 300.0),
    )


def _run_bench_serial(
    workdir: Path,
    *,
    index: int,
    scale: tuple[int, int, int, int, int, int] | None,
) -> BackendRun:
    """运行一次单用户串行列表压测，用于严格模式的 150 毫秒目标。"""
    command = [
        sys.executable,
        str(BENCH_SCRIPT),
        "--workdir",
        str(workdir / "bench"),
        "--serial",
        "--serial-requests",
        str(SERIAL_LIST_REQUESTS),
    ]
    if scale is not None:
        expressions, jargons, emojis, inbox, vectors, seed = scale
        command.extend(
            [
                "--expressions",
                str(expressions),
                "--jargons",
                str(jargons),
                "--emojis",
                str(emojis),
                "--inbox",
                str(inbox),
                "--vectors",
                str(vectors),
                "--seed",
                str(seed),
            ]
        )
    return _run_bench_command(
        workdir,
        mode="serial",
        index=index,
        command=command,
        timeout=600.0,
    )


def _load_report(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read one report without conflating invalid evidence with a missing run."""
    try:
        return _read_json_object(path.read_bytes()), None
    except OSError as error:
        return None, f"无法读取 JSON 报告：{type(error).__name__}"
    except ValueError as error:
        return None, f"JSON 报告无效：{error}"


def _run_bench_command(
    workdir: Path,
    *,
    mode: str,
    index: int,
    command: list[str],
    timeout: float,
) -> BackendRun:
    """执行一条压测命令，保存原始输出并读取 JSON 报告。"""
    report_path = workdir / "reports" / f"backend-{mode}-{index}.json"
    report_path.unlink(missing_ok=True)
    command = [*command, "--json-report", str(report_path)]

    try:
        completed = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            env=_subprocess_env(workdir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout if isinstance(error.stdout, str) else ""
        stderr = error.stderr if isinstance(error.stderr, str) else ""
        _write_text(workdir / "logs" / f"backend-{mode}-{index}.stdout.log", stdout)
        _write_text(workdir / "logs" / f"backend-{mode}-{index}.stderr.log", stderr)
        return BackendRun(
            mode,
            index,
            command,
            None,
            f"压测命令超时（{timeout:.0f} 秒）",
            _tail(stdout),
            _tail(stderr),
        )

    _write_text(workdir / "logs" / f"backend-{mode}-{index}.stdout.log", completed.stdout)
    _write_text(workdir / "logs" / f"backend-{mode}-{index}.stderr.log", completed.stderr)
    if completed.returncode != 0:
        return BackendRun(
            mode,
            index,
            command,
            None,
            f"压测命令退出码 {completed.returncode}",
            _tail(completed.stdout),
            _tail(completed.stderr),
        )
    if not report_path.is_file():
        return BackendRun(
            mode,
            index,
            command,
            None,
            "压测命令没有生成 JSON 报告",
            _tail(completed.stdout),
            _tail(completed.stderr),
        )
    report, report_error = _load_report(report_path)
    return BackendRun(
        mode,
        index,
        command,
        report,
        report_error,
        _tail(completed.stdout),
        _tail(completed.stderr),
    )


def _run_browser(workdir: Path, runs: int) -> BrowserRun:
    """调用现有 pytest 浏览器基线，读取它写出的指标报告。"""
    if not (CONSOLE_ROOT / "index.html").is_file() or not any(
        (CONSOLE_ROOT / "assets").glob("*.js")
    ):
        return BrowserRun(
            [],
            None,
            "缺少新壳静态产物；本门禁不构建 aureus/web/static/console",
            None,
            "",
            "",
        )

    report_path = workdir / "reports" / "browser.json"
    report_path.unlink(missing_ok=True)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        str(BROWSER_TEST),
    ]
    environment = _subprocess_env(workdir)
    environment["AUREUS_RELEASE_BROWSER_REPORT"] = str(report_path)
    environment["AUREUS_RELEASE_BROWSER_RUNS"] = str(runs)
    timeout = max(300.0, runs * 90.0 + 120.0)
    try:
        completed = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout if isinstance(error.stdout, str) else ""
        stderr = error.stderr if isinstance(error.stderr, str) else ""
        _write_text(workdir / "logs" / "browser.stdout.log", stdout)
        _write_text(workdir / "logs" / "browser.stderr.log", stderr)
        return BrowserRun(
            command,
            None,
            f"浏览器基线超时（{timeout:.0f} 秒）",
            None,
            _tail(stdout),
            _tail(stderr),
        )

    _write_text(workdir / "logs" / "browser.stdout.log", completed.stdout)
    _write_text(workdir / "logs" / "browser.stderr.log", completed.stderr)
    report: dict[str, Any] | None = None
    errors: list[str] = []
    if completed.returncode != 0:
        errors.append(f"浏览器基线 pytest 退出码 {completed.returncode}")
    if report_path.is_file():
        report, report_error = _load_report(report_path)
        if report_error:
            errors.append(report_error)
    elif not errors:
        errors.append("浏览器基线报告缺失（可能因缺少 Chrome 被跳过）")
    return BrowserRun(
        command,
        report,
        "；".join(errors) if errors else None,
        completed.returncode,
        _tail(completed.stdout),
        _tail(completed.stderr),
    )


def _run_migration(workdir: Path) -> dict[str, object]:
    """在临时空库上跑一次候选迁移，不碰真实数据。"""
    try:
        with tempfile.TemporaryDirectory(
            dir=workdir, prefix="migration-", ignore_cleanup_errors=True
        ) as directory:
            paths = AureusPaths(Path(directory))
            result = prepare_database(paths, SystemClock())
        return {
            "status": "passed",
            "aureus_package": str(Path(aureus.__file__).resolve()),
            "from_version": result.from_version,
            "to_version": result.to_version,
            "fresh": result.fresh,
            "backup_created": result.backup_path is not None,
            "error": None,
        }
    except Exception as error:
        # 迁移失败必须进报告，不能吞掉；原始异常类型和消息保留在 error 字段。
        return {
            "status": "failed",
            "aureus_package": str(Path(aureus.__file__).resolve()),
            "from_version": None,
            "to_version": None,
            "fresh": None,
            "backup_created": None,
            "error": f"{type(error).__name__}: {error}",
        }


def _reject_constant(_value: str) -> Never:
    raise ValueError("非法 JSON 数值")


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 字段重复")
    return result


def _read_json_object(data: bytes) -> dict[str, Any]:
    """Reject ambiguous restart counts and load samples before evaluating evidence."""
    try:
        payload = json.loads(
            data.decode("utf-8"), parse_constant=_reject_constant, object_pairs_hook=_unique_fields
        )
    except (ValueError, RecursionError) as error:
        raise ValueError("不是有效的 UTF-8 JSON 记录") from error
    if not isinstance(payload, dict):
        raise ValueError("JSON 记录必须是一个对象")
    return payload


def _report_arguments(arguments: list[str]) -> list[str]:
    """Keep the invocation reproducible without storing health URLs or credentials."""
    result = []
    for index, argument in enumerate(arguments):
        if index and arguments[index - 1] == "--health-url":
            result.append("<redacted>")
        elif argument.startswith("--health-url="):
            result.append("--health-url=<redacted>")
        else:
            result.append(argument)
    return result


def _probe_health(url: str) -> dict[str, object]:
    """Require the aggregate host response. A direct worker cannot attest restarts."""
    try:
        with httpx.Client(timeout=3.0, trust_env=False) as client:
            response = client.get(url)
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError) as error:
        return {"status": "failed", "error": f"无法读取健康接口：{type(error).__name__}"}
    if response.status_code != 200:
        return {
            "status": "failed",
            "http_status": response.status_code,
            "error": f"健康接口返回 HTTP {response.status_code}",
        }
    try:
        payload = _read_json_object(response.content)
    except ValueError as error:
        return {"status": "failed", "error": f"健康接口响应无效：{error}"}
    if payload.get("role") != "host":
        return {"status": "failed", "error": "健康接口未返回 host 汇总状态。"}
    for field in ("state", "status", "worker"):
        if payload.get(field) != "ready":
            return {"status": "failed", "error": f"健康接口的 {field} 缺失或未就绪。"}
    if payload.get("scheduler") not in ("ready", "disabled"):
        return {"status": "failed", "error": "健康接口的 scheduler 缺失或未就绪。"}
    if "error" not in payload or payload["error"] is not None:
        return {"status": "failed", "error": "健康接口未明确报告无错误状态。"}
    restarts = payload.get("restarts")
    return {
        "status": "passed",
        "http_status": response.status_code,
        "state": payload["state"],
        "worker": payload["worker"],
        "scheduler": payload["scheduler"],
        "schema_version": payload.get("schema_version"),
        "restarts": restarts if type(restarts) is int and restarts >= 0 else None,
        "error": None,
    }


def _is_list_endpoint(name: str) -> bool:
    """判断是否是 3.126 的黑话/表情/表达列表接口。"""
    return name.startswith(LIST_ENDPOINT_PREFIXES)


def _is_candidate_package(value: object) -> bool:
    """确认报告里的 aureus 包来自当前工作树，而不是另一个 editable 安装。"""
    if not isinstance(value, str):
        return False
    try:
        candidate_path = Path(value)
        if not candidate_path.is_absolute():
            return False
        candidate = candidate_path.resolve(strict=True)
        expected = (PROJECT_ROOT / "aureus" / "__init__.py").resolve(strict=True)
        return candidate == expected and candidate.is_file()
    except (OSError, RuntimeError, ValueError):
        return False


def _evaluate_evidence(
    report: dict[str, Any], mode: str, expected_wiring: str | None
) -> list[dict[str, str]]:
    """Retain independent performance findings even if comparison evidence is incomplete."""
    try:
        identity = bench_evidence.validate_benchmark(
            report,
            serial=mode == "serial",
            expected_wiring=expected_wiring,
            limit=BACKEND_WRITE_HELD_MS,
        )
        if identity is not None:
            if expected_wiring is not None and identity[1] != _git_output("rev-parse", "HEAD"):
                raise ValueError("报告不是当前候选版本")
            if mode != "serial":
                bench_evidence.require_writers(
                    set(report["writes"]), report["duration_seconds"], report["no_writers"]
                )
    except ValueError as error:
        return [{"gate": f"backend.{mode}.evidence", "detail": str(error)}]
    return []


def _evaluate_endpoints(report: dict[str, Any], mode: str) -> list[dict[str, str]]:
    """先核对并发和串行报告的样本与汇总，再按模式判断耗时。"""
    prefix = f"backend.{mode}"
    endpoints = report.get("endpoints")
    if not isinstance(endpoints, dict) or not endpoints:
        return [{"gate": f"{prefix}.endpoints", "detail": "报告里没有接口耗时样本。"}]
    failures: list[dict[str, str]] = []
    requests = failed = 0
    serial = mode == "serial"
    limit = BACKEND_STRICT_LIST_P95_MS if serial else BACKEND_P95_MS
    for name, stats in endpoints.items():
        gate = f"{prefix}.{name}"
        if not isinstance(stats, dict):
            failures.append({"gate": gate, "detail": "接口统计不是对象。"})
            continue
        count, errors = stats.get("count"), stats.get("non_2xx")
        if not _valid_counts(count, errors):
            failures.append(
                {
                    "gate": f"{gate}.samples",
                    "detail": f"无效计数：count={count!r}, non_2xx={errors!r}。",
                }
            )
        else:
            requests += stats["count"]
            failed += stats["non_2xx"]
        if serial and not _is_list_endpoint(name):
            failures.append({"gate": f"{gate}.unexpected", "detail": "串行模式出现了非列表接口。"})
        p95 = stats.get("p95_ms")
        if not _valid_duration(p95):
            failures.append({"gate": f"{gate}.p95", "detail": f"无效耗时：p95_ms={p95!r}。"})
        elif (serial or not _is_list_endpoint(name)) and p95 > limit:
            failures.append(
                {"gate": f"{gate}.p95", "detail": f"p95 {p95:.1f}ms 超过 {limit:.0f}ms。"}
            )
    totals = report.get("totals")
    if (
        not isinstance(totals, dict)
        or not _valid_counts(totals.get("requests"), totals.get("non_2xx"))
        or (totals["requests"], totals["non_2xx"]) != (requests, failed)
    ):
        failures.append(
            {
                "gate": f"{prefix}.totals",
                "detail": f"汇总无效或与接口合计不符：requests={requests}, non_2xx={failed}。",
            }
        )
    elif failed:
        failures.append({"gate": f"{prefix}.non_2xx", "detail": f"共 {failed} 个非 2xx 响应。"})
    return failures


def _evaluate_backend(
    report: dict[str, Any], *, mode: str, expected_wiring: str | None = None
) -> list[dict[str, str]]:
    """按 D244/3.134 阈值检查一次后端报告。"""
    failures = _evaluate_evidence(report, mode, expected_wiring)
    if not _is_candidate_package(report.get("aureus_package")):
        failures.append(
            {
                "gate": f"backend.{mode}.candidate",
                "detail": (
                    f"压测导入了 {report.get('aureus_package')!r}，不是当前工作树的 aureus 包。"
                ),
            }
        )
    if report.get("no_writers") is not (mode == "no_writers"):
        failures.append(
            {
                "gate": f"backend.{mode}.mode",
                "detail": "压测报告的无写入标记与请求模式不一致。",
            }
        )
    failures.extend(_evaluate_endpoints(report, mode))
    failures.extend(_evaluate_writes(report, mode))
    return failures


def _evaluate_writes(report: dict[str, Any], mode: str) -> list[dict[str, str]]:
    failures: list[dict[str, str]] = []
    writes = report.get("writes")
    if not isinstance(writes, dict) or not writes:
        failures.append(
            {
                "gate": f"backend.{mode}.writes",
                "detail": "报告里没有写事务样本，无法验证最长持有时间。",
            }
        )
    else:
        for operation, stats in writes.items():
            gate = f"backend.{mode}.{operation}"
            if not isinstance(stats, dict):
                failures.append(
                    {
                        "gate": gate,
                        "detail": "写事务统计不是对象。",
                    }
                )
                continue
            count = stats.get("count")
            if type(count) is not int or count <= 0:
                failures.append(
                    {
                        "gate": f"{gate}.count",
                        "detail": f"无效写事务计数：count={count!r}。",
                    }
                )
            failed_count = stats.get("failed_count")
            if type(failed_count) is not int or failed_count != 0:
                failures.append(
                    {
                        "gate": f"{gate}.failed_count",
                        "detail": f"写事务失败计数应为整数 0：failed_count={failed_count!r}。",
                    }
                )
            elif "max_held_sample" in stats:
                peak = stats["max_held_sample"]
                if not isinstance(peak, dict) or peak.get("result") != "committed":
                    failures.append(
                        {
                            "gate": f"{gate}.failed_count",
                            "detail": "failed_count 为 0，但最长持有样本未确认提交。",
                        }
                    )
            for field in ("max_held_ms", "max_wait_ms"):
                value = stats.get(field)
                if not _valid_duration(value):
                    failures.append(
                        {
                            "gate": f"{gate}.{field.removesuffix('_ms')}",
                            "detail": f"无效耗时：{field}={value!r}。",
                        }
                    )
            held = stats.get("max_held_ms")
            if _valid_duration(held) and held > BACKEND_WRITE_HELD_MS:
                failures.append(
                    {
                        "gate": f"{gate}.max_held",
                        "detail": (f"最长持有 {held:.1f}ms 超过 {BACKEND_WRITE_HELD_MS:.0f}ms。"),
                    }
                )
    return failures


def _evaluate_serial(
    report: dict[str, Any], *, expected_wiring: str | None = None
) -> list[dict[str, str]]:
    """严格模式用串行列表结果验证 D244 的单用户 150 毫秒目标。"""
    failures = _evaluate_evidence(report, "serial", expected_wiring)
    if not _is_candidate_package(report.get("aureus_package")):
        failures.append(
            {
                "gate": "backend.serial.candidate",
                "detail": (
                    f"串行压测导入了 {report.get('aureus_package')!r}，不是当前工作树的 aureus 包。"
                ),
            }
        )
    if not report.get("serial"):
        failures.append(
            {
                "gate": "backend.serial.mode",
                "detail": "严格模式的压测报告不是串行列表模式。",
            }
        )
    failures.extend(_evaluate_endpoints(report, "serial"))
    if report.get("writes"):
        failures.extend(_evaluate_writes(report, "serial"))
    return failures


def _numeric_list(value: object) -> list[float]:
    """把报告里的样本数组转成浮点数；非数字直接忽略。"""
    if not isinstance(value, list):
        return []
    return [float(item) for item in value if isinstance(item, (int, float))]


def _evaluate_browser(report: dict[str, Any]) -> list[dict[str, str]]:
    """按 3.137/3.138 的刷新、切页、点击目标检查浏览器报告。"""
    failures: list[dict[str, str]] = []
    if report.get("status") != "ok":
        failures.append(
            {
                "gate": "browser.status",
                "detail": f"浏览器基线未成功：{report.get('error') or '未知原因'}",
            }
        )
        return failures
    if not _is_candidate_package(report.get("aureus_package")):
        failures.append(
            {
                "gate": "browser.candidate",
                "detail": (
                    f"浏览器基线导入了 {report.get('aureus_package')!r}，"
                    "不是当前工作树的 aureus 包。"
                ),
            }
        )
    refresh = _numeric_list(report.get("refresh_ms"))
    tab = _numeric_list(report.get("tab_ms"))
    click = _numeric_list(report.get("click_ms"))
    if not refresh or not tab or not click:
        failures.append(
            {
                "gate": "browser.samples",
                "detail": "浏览器报告缺少刷新、切页或点击样本。",
            }
        )
        return failures
    refresh_max = max(refresh)
    tab_p95 = linear_percentile(tab, 0.95)
    click_p95 = linear_percentile(click, 0.95)
    if refresh_max > BROWSER_REFRESH_MS:
        failures.append(
            {
                "gate": "browser.refresh",
                "detail": f"刷新到可操作 {refresh_max:.1f}ms 超过 {BROWSER_REFRESH_MS:.0f}ms。",
            }
        )
    if tab_p95 > BROWSER_INTERACTION_P95_MS:
        failures.append(
            {
                "gate": "browser.tab.p95",
                "detail": f"切页 p95 {tab_p95:.1f}ms 超过 {BROWSER_INTERACTION_P95_MS:.0f}ms。",
            }
        )
    if click_p95 > BROWSER_INTERACTION_P95_MS:
        failures.append(
            {
                "gate": "browser.click.p95",
                "detail": f"点击 p95 {click_p95:.1f}ms 超过 {BROWSER_INTERACTION_P95_MS:.0f}ms。",
            }
        )
    return failures


def _evaluate_migration(report: dict[str, object]) -> list[dict[str, str]]:
    """迁移冒烟失败或没有目标版本时阻塞发布。"""
    if report.get("status") != "passed":
        return [
            {
                "gate": "process.migration",
                "detail": f"临时空库迁移失败：{report.get('error') or '未知原因'}",
            }
        ]
    failures: list[dict[str, str]] = []
    if not _is_candidate_package(report.get("aureus_package")):
        failures.append(
            {
                "gate": "process.migration.candidate",
                "detail": (
                    f"迁移导入了 {report.get('aureus_package')!r}，不是当前工作树的 aureus 包。"
                ),
            }
        )
    if not report.get("to_version"):
        failures.append(
            {
                "gate": "process.migration.version",
                "detail": "迁移报告没有目标版本。",
            }
        )
    return failures


def _evaluate_health(
    report: dict[str, object], *, strict: bool, expected_schema: object
) -> list[dict[str, str]]:
    """健康接口未 ready、版本不一致或严格模式下有重启时阻塞发布。"""
    failures: list[dict[str, str]] = []
    if report.get("status") != "passed":
        failures.append(
            {
                "gate": "process.worker.health",
                "detail": f"worker 健康未通过：{report.get('error') or report.get('state')}",
            }
        )
        return failures
    schema_version = report.get("schema_version")
    if (
        not isinstance(expected_schema, str)
        or not expected_schema
        or schema_version != expected_schema
    ):
        failures.append(
            {
                "gate": "process.worker.schema",
                "detail": "健康接口迁移版本缺失或与迁移冒烟结果不一致。",
            }
        )
    restarts = report.get("restarts")
    if type(restarts) is not int or restarts < 0:
        failures.append(
            {
                "gate": "process.worker.restarts",
                "detail": "健康接口的 worker 重启次数必须为非负整数。",
            }
        )
    elif strict and restarts > 0:
        failures.append(
            {
                "gate": "process.worker.restarts",
                "detail": f"严格模式下 worker 已重启 {restarts} 次。",
            }
        )
    return failures


def _backend_summary(runs: list[BackendRun]) -> dict[str, object]:
    """汇总所有成功后端运行的最差 p50/p95/最大和写事务持有。"""
    p50_max = 0.0
    p50_endpoint = None
    p95_max: float | None = None
    p95_endpoint = None
    maximum = 0.0
    maximum_endpoint = None
    write_held_max: float | None = None
    write_operation = None
    non_2xx: int | None = 0
    for run in runs:
        report = run.report
        if not isinstance(report, dict):
            continue
        totals = report.get("totals")
        if not isinstance(totals, dict) or not _valid_counts(
            totals.get("requests"), totals.get("non_2xx")
        ):
            non_2xx = None
        elif non_2xx is not None:
            non_2xx += totals["non_2xx"]
        endpoints = report.get("endpoints")
        if isinstance(endpoints, dict):
            for name, stats in endpoints.items():
                if not isinstance(stats, dict):
                    continue
                p50 = stats.get("p50_ms")
                p95 = stats.get("p95_ms")
                endpoint_max = stats.get("max_ms")
                if _valid_duration(p50) and p50 > p50_max:
                    p50_max = p50
                    p50_endpoint = name
                if _valid_duration(p95) and (p95_max is None or p95 > p95_max):
                    p95_max = p95
                    p95_endpoint = name
                if _valid_duration(endpoint_max) and endpoint_max > maximum:
                    maximum = endpoint_max
                    maximum_endpoint = name
        writes = report.get("writes")
        if isinstance(writes, dict):
            for operation, stats in writes.items():
                if not isinstance(stats, dict):
                    continue
                held = stats.get("max_held_ms")
                if _valid_duration(held) and (write_held_max is None or held > write_held_max):
                    write_held_max = held
                    write_operation = operation
    return {
        "p50_max_ms": p50_max,
        "p50_max_endpoint": p50_endpoint,
        "p95_max_ms": p95_max,
        "p95_max_endpoint": p95_endpoint,
        "max_ms": maximum,
        "max_endpoint": maximum_endpoint,
        "max_write_held_ms": write_held_max,
        "max_write_operation": write_operation,
        "non_2xx": non_2xx,
    }


def _browser_summary(report: dict[str, Any] | None) -> dict[str, object]:
    """汇总浏览器原始样本；报告失败时也保留已有数字。"""
    if not isinstance(report, dict):
        return {
            "refresh_max_ms": None,
            "tab_p95_ms": None,
            "click_p95_ms": None,
        }
    refresh = _numeric_list(report.get("refresh_ms"))
    tab = _numeric_list(report.get("tab_ms"))
    click = _numeric_list(report.get("click_ms"))
    return {
        "refresh_max_ms": max(refresh) if refresh else None,
        "tab_p95_ms": linear_percentile(tab, 0.95) if tab else None,
        "click_p95_ms": linear_percentile(click, 0.95) if click else None,
    }


def _environment_info() -> dict[str, object]:
    """记录机器差异，避免把不同机器的数字直接比较。"""
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
    }


def _format_p95(summary: dict[str, Any]) -> str:
    """缺少有效样本时不打印零毫秒。"""
    value = summary["p95_max_ms"]
    return f"{value:.1f}ms" if value is not None else "无有效样本"


def _format_write_held(summary: dict[str, Any]) -> str:
    """缺少合法写持有样本时不打印零毫秒。"""
    value = summary["max_write_held_ms"]
    return f"{value:.1f}ms" if value is not None else "无有效样本"


def _print_summary(report: dict[str, object], report_path: Path) -> None:
    """打印报告位置、关键数字、未验证范围和失败项。"""
    commit = report.get("commit")
    commit_hash = commit.get("hash") if isinstance(commit, dict) else None
    print(f"\n发布门禁报告：{report_path}")
    print(f"候选：{commit_hash or '未知提交'}（{report.get('branch') or '未知分支'}）")
    backend = report.get("backend")
    summary = backend.get("summary") if isinstance(backend, dict) else None
    if isinstance(summary, dict):
        print(
            "后端：p95 最大 "
            f"{_format_p95(summary)}"
            f"（{summary.get('p95_max_endpoint') or '无'}），"
            f"最大 {float(summary.get('max_ms', 0.0)):.1f}ms，"
            f"写事务最长持有 {_format_write_held(summary)}，"
            f"非 2xx {summary.get('non_2xx', 0)}。"
        )
    serial_summary = backend.get("serial_summary") if isinstance(backend, dict) else None
    if isinstance(serial_summary, dict):
        print(
            "严格串行列表：p95 最大 "
            f"{_format_p95(serial_summary)}"
            f"（{serial_summary.get('p95_max_endpoint') or '无'}），"
            f"最大 {float(serial_summary.get('max_ms', 0.0)):.1f}ms，"
            f"非 2xx {serial_summary.get('non_2xx', 0)}。"
        )
    browser = report.get("browser")
    if isinstance(browser, dict):
        print(
            "浏览器："
            f"刷新最大 {browser.get('refresh_max_ms')}ms，"
            f"切页 p95 {browser.get('tab_p95_ms')}ms，"
            f"点击 p95 {browser.get('click_p95_ms')}ms。"
        )
    process = report.get("process")
    migration = process.get("migration") if isinstance(process, dict) else None
    if isinstance(migration, dict):
        print(
            "迁移："
            f"{migration.get('status')} "
            f"{migration.get('from_version')} → {migration.get('to_version')}"
        )
    unverified = report.get("unverified")
    if isinstance(unverified, list) and unverified:
        print("未验证范围：")
        for item in unverified:
            print(f"- {item}")
    failures = report.get("failures")
    if isinstance(failures, list) and failures:
        print("发布门禁未通过：")
        for failure in failures:
            if isinstance(failure, dict):
                print(f"- {failure.get('gate')}：{failure.get('detail')}")
    else:
        print("发布门禁通过（未验证范围见报告）。")


def _report_path(workdir: Path) -> Path:
    """报告固定写到工作目录根，便于 check.py 和人工查找。"""
    return workdir / "release-gate.json"


def main(arguments: list[str] | None = None) -> int:
    """运行发布门禁并返回进程退出码：0 通过，1 未通过。"""
    _configure_stdio()
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    options = parse_args(arguments)
    if options.runs < 1:
        raise SystemExit("--runs 必须大于 0")
    if options.bench_duration is not None and options.bench_duration <= 0:
        raise SystemExit("--bench-duration 必须大于 0")

    workdir = options.workdir.resolve()
    try:
        _guard_workdir(workdir)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    for name in ("bench", "home", "logs", "reports", "tmp"):
        (workdir / name).mkdir(parents=True, exist_ok=True)

    started_at = SystemClock().now().isoformat()
    commit = _git_info()
    report: dict[str, object] = {
        "schema": 1,
        "started_at": started_at,
        "finished_at": None,
        "command": [sys.executable, str(SCRIPT_PATH), *_report_arguments(arguments)],
        "workdir": str(workdir),
        "environment": _environment_info(),
        "commit": commit,
        "branch": commit.get("branch"),
        "runs": options.runs,
        "strict": options.strict,
        "no_browser": options.no_browser,
        "scale": None,
        "data": {
            "backend": {
                "runner": "scripts/bench_web_load.py",
                "workdir": str(workdir / "bench"),
            },
            "browser": {
                "runner": "tests/web/test_console_release_baseline.py",
                "fixture": "tests/web/test_console_browser.py 合成服务",
            },
        },
        "backend": {"runs": [], "summary": {}},
        "browser": {},
        "process": {
            "migration": {},
            "worker": {},
        },
        "unverified": [],
        "failures": [],
        "passed": False,
    }
    failures: list[dict[str, str]] = []
    unverified: list[str] = []
    report["unverified"] = unverified

    if options.strict and (failure := evaluate_commit(commit)):
        failures.append(failure)

    migration = _run_migration(workdir)
    report["process"] = {"migration": migration, "worker": {}}
    failures.extend(_evaluate_migration(migration))

    duration = (
        options.bench_duration if options.bench_duration is not None else DEFAULT_BENCH_DURATION
    )
    backend_runs: list[BackendRun] = []
    stop_backend = False
    for index in range(1, options.runs + 1):
        for mode in ("default", "no_writers"):
            run = _run_bench_mode(
                workdir,
                mode=mode,
                index=index,
                duration=duration,
                scale=options.bench_scale,
            )
            backend_runs.append(run)
            if run.error is not None:
                failures.append(
                    {
                        "gate": f"backend.{mode}.run{index}",
                        "detail": run.error,
                    }
                )
                stop_backend = True
                break
            assert run.report is not None
            failures.extend(_evaluate_backend(run.report, mode=mode))
        if stop_backend:
            break

    serial_run: BackendRun | None = None
    if options.strict:
        serial_run = _run_bench_serial(
            workdir,
            index=1,
            scale=options.bench_scale,
        )
        backend_runs.append(serial_run)
        if serial_run.error is not None:
            failures.append(
                {
                    "gate": "backend.serial.run1",
                    "detail": serial_run.error,
                }
            )
        elif serial_run.report is not None:
            failures.extend(_evaluate_serial(serial_run.report))

    backend = report["backend"]
    assert isinstance(backend, dict)
    backend["runs"] = [run.to_dict() for run in backend_runs]
    backend["summary"] = _backend_summary(backend_runs)
    backend["serial"] = serial_run.to_dict() if serial_run is not None else None
    backend["serial_summary"] = _backend_summary([serial_run]) if serial_run is not None else None
    scales = [
        run.report.get("scale")
        for run in backend_runs
        if isinstance(run.report, dict) and isinstance(run.report.get("scale"), dict)
    ]
    if scales:
        report["scale"] = scales[0]
        if any(scale != scales[0] for scale in scales[1:]):
            failures.append(
                {
                    "gate": "backend.scale",
                    "detail": "多次压测使用的合成数据规模不一致。",
                }
            )
    if any(
        run.report is not None
        and (
            run.report.get("wiring", "standalone") != "standalone"
            or run.report.get("revision", commit["hash"]) != commit["hash"]
        )
        for run in backend_runs
    ):
        failures.append({"gate": "backend.identity", "detail": "压测装配或版本与候选不符。"})

    if options.no_browser:
        browser: dict[str, object] = {
            "status": "not-run",
            "command": None,
            "report": None,
            "error": None,
            "returncode": None,
            "stdout_tail": "",
            "stderr_tail": "",
            **_browser_summary(None),
        }
        report["browser"] = browser
        unverified.append("浏览器刷新/切页/点击基线未运行（--no-browser）。")
        if options.strict:
            failures.append(
                {
                    "gate": "browser.strict",
                    "detail": "严格模式要求浏览器基线，不能同时使用 --no-browser。",
                }
            )
    else:
        browser_run = _run_browser(workdir, options.runs)
        browser_status = "blocked" if browser_run.error is not None else "passed"
        browser = {
            **browser_run.to_dict(),
            **_browser_summary(browser_run.report),
            "status": browser_status,
        }
        report["browser"] = browser
        if browser_run.error is not None:
            failures.append(
                {
                    "gate": "browser.run",
                    "detail": browser_run.error,
                }
            )
        if browser_run.report is not None:
            browser_failures = _evaluate_browser(browser_run.report)
            failures.extend(browser_failures)
            if browser_failures:
                browser["status"] = "failed"
            bundle = browser_run.report.get("bundle")
            if isinstance(bundle, dict):
                unverified.append(
                    "浏览器基线使用工作树现有 static/console 构建"
                    f"（index SHA-256 {bundle.get('index_sha256') or '未知'}）；"
                    "3.138 最终唯一构建未由本门禁生成或验证。"
                )
            else:
                unverified.append(
                    "浏览器基线没有记录 static/console 构建摘要；3.138 最终构建未验证。"
                )
        elif browser_run.error is None:
            failures.append(
                {
                    "gate": "browser.report",
                    "detail": "浏览器基线没有生成报告。",
                }
            )

    if options.health_url is not None:
        health = _probe_health(options.health_url)
        expected_schema = migration.get("to_version")
        worker_failures = _evaluate_health(
            health, strict=options.strict, expected_schema=expected_schema
        )
        if worker_failures:
            health["status"] = "failed"
            if health.get("schema_version") != expected_schema:
                health["schema_version"] = None
            failures.extend(worker_failures)
        report["process"]["worker"] = health  # type: ignore[index]
    else:
        worker = {
            "status": "not-verified",
            "restarts": None,
            "state": None,
            "scheduler": None,
            "schema_version": None,
            "error": None,
        }
        report["process"]["worker"] = worker  # type: ignore[index]
        unverified.append(
            "worker 重启/实时健康未验证（未提供 --health-url）；迁移只验证了临时空库。"
        )

    unverified.append(
        "未运行 3.141/3.142/3.145 的完整专项；本门禁只验证后端压测、"
        "新壳浏览器基线、临时空库迁移和可选健康接口。"
    )
    report["failures"] = failures
    report["passed"] = not failures
    report["finished_at"] = SystemClock().now().isoformat()
    report_path = _report_path(workdir)
    try:
        _write_json(report_path, report)
    except OSError as error:
        print(f"无法写发布门禁报告：{error}", file=sys.stderr)
        traceback.print_exc()
        return 1
    _print_summary(report, report_path)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
