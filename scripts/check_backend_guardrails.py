"""检查后端文件、类与函数的结构上限（D312）。"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BASELINE_PATH = Path("scripts/backend_guardrails_baseline.json")
THRESHOLDS = {"max_file_lines": 900, "max_class_methods": 40, "max_func_args": 12}
METRICS = {"files": "max_file_lines", "classes": "max_class_methods", "functions": "max_func_args"}


@dataclass(frozen=True)
class Measurement:
    """用文件和限定名标识测量项，行号仅用于诊断。"""

    category: str
    path: str
    line: int
    symbol: str
    value: int

    @property
    def key(self) -> str:
        """返回与行号无关的基线键。"""
        return f"{self.path}::{self.symbol}" if self.symbol else self.path


class Structure(ast.NodeVisitor):
    """记录类和函数，在控制流内定义的符号仍归所属作用域。"""

    def __init__(self, path: str) -> None:
        self.path = path
        self.scope: list[ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef] = []
        self.measurements: list[Measurement] = []
        self.class_methods: dict[ast.ClassDef, int] = {}

    def _record(self, category: str, line: int, value: int) -> None:
        symbol = ".".join(node.name for node in self.scope)
        self.measurements.append(Measurement(category, self.path, line, symbol, value))

    def generic_visit(self, node: ast.AST) -> None:
        """只访问能包含定义语句的节点。"""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                self.visit(child)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        """统计当前类定义的同步和异步方法。"""
        self.class_methods[node] = 0
        self.scope.append(node)
        self.generic_visit(node)
        self._record("classes", node.lineno, self.class_methods.pop(node))
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """访问同步函数。"""
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        """对异步函数应用相同的参数规则。"""
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        positional = node.args.posonlyargs + node.args.args
        count = len(positional) + len(node.args.kwonlyargs)
        parent = self.scope[-1] if self.scope else None
        if isinstance(parent, ast.ClassDef):
            self.class_methods[parent] += 1
            decorators = {
                decorator.id if isinstance(decorator, ast.Name) else decorator.attr
                for decorator in node.decorator_list
                if isinstance(decorator, (ast.Name, ast.Attribute))
            }
            receiver = "cls" if "classmethod" in decorators else "self"
            if "staticmethod" not in decorators and positional and positional[0].arg == receiver:
                count -= 1
        self.scope.append(node)
        self._record("functions", node.lineno, count)
        self.generic_visit(node)
        self.scope.pop()


def scan(root: Path) -> list[Measurement]:
    """收集高于阈值的生产代码测量项。"""
    source = root / "aureus"
    if not source.is_dir():
        raise ValueError(f"找不到生产代码目录 {source}")
    paths = source.rglob("*.py")
    oversized: dict[tuple[str, str], Measurement] = {}
    for path in sorted(paths):
        name = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        visitor = Structure(name)
        visitor.visit(ast.parse(text, filename=name))
        file_size = Measurement(
            "files", name, 1, "", text.count("\n") + bool(text and not text.endswith("\n"))
        )
        for item in (file_size, *visitor.measurements):
            key = (item.category, item.key)
            previous = oversized.get(key)
            if item.value > THRESHOLDS[METRICS[item.category]] and (
                previous is None or item.value > previous.value
            ):
                oversized[key] = item
    return sorted(oversized.values(), key=lambda item: (item.path, item.line, item.symbol))


def snapshot(items: list[Measurement]) -> dict[str, dict[str, int]]:
    """生成排序稳定的基线，只登记仍高于默认上限的项。"""
    result = {"thresholds": THRESHOLDS, **{category: {} for category in METRICS}}
    for item in items:
        result[item.category][item.key] = item.value
    return result


def check(
    items: list[Measurement], baseline: dict[str, dict[str, int]]
) -> tuple[list[str], list[str]]:
    """比较当前测量和上次基线，返回违规及可收紧项。"""
    current = snapshot(items)
    errors, reductions = [], []
    for item in items:
        metric = METRICS[item.category]
        cap = baseline[item.category].get(item.key, THRESHOLDS[metric])
        if item.value > cap:
            location = f"{item.path}:{item.line}"
            symbol = f" {item.symbol}" if item.symbol else ""
            errors.append(f"{location}{symbol} {metric}={item.value} 超过上限/基线 {cap}")
    for category in METRICS:
        for key, previous in sorted(baseline[category].items()):
            value = current[category].get(key)
            if value is None:
                reductions.append(f"{key} 已达标或移除，可删除基线项 {previous}")
            elif value < previous:
                reductions.append(f"{key} 已从 {previous} 降到 {value}，可收紧基线")
    return errors, reductions


def load_baseline(path: Path) -> dict[str, dict[str, int]]:
    """拒绝遗漏分区、修改固定阈值或填入无效数值的基线。"""
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict) or result.keys() != {"thresholds", *METRICS}:
        raise ValueError("结构基线分区不完整。")
    if result["thresholds"] != THRESHOLDS:
        raise ValueError("结构基线的阈值与门禁阈值不一致。")
    for category, metric in METRICS.items():
        entries = result[category]
        if not isinstance(entries, dict) or any(
            type(value) is not int or value <= THRESHOLDS[metric] for value in entries.values()
        ):
            raise ValueError(f"结构基线分区 {category} 含无效数值。")
    return result


def main(arguments: list[str] | None = None) -> int:
    """运行扫描或显式刷新基线。"""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--update-baseline", action="store_true")
    options = parser.parse_args(arguments)
    path = options.baseline or options.root / BASELINE_PATH
    try:
        items = scan(options.root)
        if options.update_baseline:
            path.write_text(
                json.dumps(snapshot(items), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            print(f"[backend-guardrails] 已写入 {len(items)} 项基线：{path}")
            return 0
        errors, reductions = check(items, load_baseline(path))
    except (OSError, SyntaxError, ValueError) as exc:
        print(f"[backend-guardrails] {exc}", file=sys.stderr)
        return 1
    for reduction in reductions:
        print(f"[backend-guardrails] {reduction}")
    for error in errors:
        print(f"[backend-guardrails] {error}", file=sys.stderr)
    if errors:
        return 1
    print("[backend-guardrails] 后端结构检查通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
