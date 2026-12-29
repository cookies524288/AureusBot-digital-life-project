"""静态检查：网页路由不得直接读取核心内存对象（D203 第 2 条）。

选 AST 检查而不是 import-linter：路由模块会合法地 import 心跳的数据类型（会话键、
可见范围等），import 层规则会把它们一起挡掉；真正要管的是「有没有拿核心对象的
属性或调用它的方法」。白名单只放逐项确认线程安全的成员，并在这里写明理由。

已知局限：检查按变量根名判断，别名（例如 `self._attention = attention` 后再访问
`self._attention`）不会被发现，函数参数改名也会绕过；它挡的是常见的直接写法，
不能当作线程安全的证明，复审仍要按 D203 的白名单逐项核对。
"""

import ast
from pathlib import Path

WEB_DIR = Path(__file__).parents[2] / "aureus" / "web"
BRIDGE_METHODS = {"call", "run", "call_sync", "run_sync"}

# 这些名字代表只在核心循环里使用的对象；访问它们必须出现在 bridge.call/run 里。
FORBIDDEN_ROOTS = {
    "heartbeat",
    "channel",
    "live",
    "recall",
    "progress",
    "embedding_progress",
    "model_runtime",
    "attention",
    "qq_link",
    "qq_desktop",
    "qq_avatars",
    "links",
}

# 逐项确认过的白名单：只有这些成员可以在网页线程直接使用。
ALLOWED_MEMBERS = {
    # WebChannel/LiveEventHub 的订阅表在 3.116 中加了锁，登记/取消只改字典。
    ("channel", "user_visibility"),
    ("channel", "subscribe"),
    ("channel", "unsubscribe"),
    ("live", "publish"),
    ("live", "subscribe"),
    ("live", "unsubscribe"),
    # available_organs 是只读的 frozenset；热切换整体替换引用，允许短暂看到旧值。
    ("model_runtime", "available_organs"),
    # 下面三项只在 create_app 组装时或安装阶段读取，之后网页线程不再使用。
    ("model_runtime", "key_resolver"),
    ("model_runtime", "prompts"),
    # prepare 只构造、不应用，ModelRuntime 的 docstring 明确允许在线程中执行。
    ("model_runtime", "prepare"),
    # 这个判断由 inbox_api 包在 bridge.run 里调用；在此登记便于静态检查。
    ("heartbeat", "is_replying_to"),
    # D426: PeopleAttention.special_ids returns an atomically swapped frozenset snapshot.
    ("attention", "special_ids"),
}

# 组装层和桥本身当然可以持有核心对象；这不是路由。
SKIP_FILES = {"assemble.py", "runner.py", "core_bridge.py", "__init__.py"}


def _root_name(node: ast.AST) -> str | None:
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


class _DirectAccess(ast.NodeVisitor):
    def __init__(self) -> None:
        self._bridge_depth = 0
        self.violations: list[str] = []
        self._progress_names = {"progress", "embedding_progress"}
        self._function = ""

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        previous, names = self._function, self._progress_names
        self._function = node.name
        self._progress_names = names.copy()
        self.generic_visit(node)
        self._function, self._progress_names = previous, names

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        # Wire the frozen service's worker-safe store once, before requests begin.
        if (
            self._function == "create_app_from_context"
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "cluster_store"
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "expression_index"
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id == "embedding_progress"
        ):
            return
        for target in node.targets:
            if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                for name, value in zip(target.elts, node.value.elts, strict=False):
                    self._track_progress(name, value)
            else:
                self._track_progress(target, node.value)
        self.generic_visit(node)

    def _track_progress(self, name: ast.expr, value: ast.expr) -> None:
        if isinstance(name, ast.Name) and (
            (isinstance(value, ast.Name) and value.id in self._progress_names)
            or (isinstance(value, ast.Attribute) and value.attr == "embedding_progress")
        ):
            self._progress_names.add(name.id)

    def visit_Call(self, node: ast.Call) -> None:
        function = node.func
        is_bridge = (
            isinstance(function, ast.Attribute)
            and function.attr in BRIDGE_METHODS
            and isinstance(function.value, ast.Name)
            and function.value.id == "bridge"
        )
        # Resolving a bound method here already reads the service on the Web thread.
        if (
            is_bridge
            and node.args
            and isinstance(node.args[0], ast.Attribute)
            and _root_name(node.args[0]) in self._progress_names
        ):
            self.visit(node.args[0])
        if is_bridge:
            self._bridge_depth += 1
        try:
            self.generic_visit(node)
        finally:
            if is_bridge:
                self._bridge_depth -= 1

    def visit_Attribute(self, node: ast.Attribute) -> None:
        root = _root_name(node)
        if (
            self._bridge_depth == 0
            and (root in FORBIDDEN_ROOTS or root in self._progress_names)
            and (root, node.attr) not in ALLOWED_MEMBERS
        ):
            self.violations.append(f"line {node.lineno}: {root}.{node.attr}")
        self.generic_visit(node)


def test_progress_aliases_are_checked_inside_callbacks() -> None:
    checker = _DirectAccess()
    checker.visit(
        ast.parse("""
def create_app_from_context(context):
    embedding_progress = context.services.embedding_progress
    cluster_store = embedding_progress.expression_index
    async def read():
        service = embedding_progress
        other, recall = service, None
        await bridge.call(lambda: service.read(organ), name="embedding.read")
        await bridge.call(service.expression_scopes, name="embedding.scopes")
        return service.expression_index, other.emoji_coverage, embedding_progress.models
""")
    )
    assert [violation.split(": ")[1] for violation in checker.violations] == [
        "service.expression_scopes",
        "service.expression_index",
        "other.emoji_coverage",
        "embedding_progress.models",
    ]


def test_no_direct_core_access() -> None:
    violations: list[str] = []
    for path in sorted(WEB_DIR.glob("*.py")):
        if path.name in SKIP_FILES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        checker = _DirectAccess()
        checker.visit(tree)
        violations.extend(f"{path.name}: {item}" for item in checker.violations)
    assert not violations, (
        "网页线程直接访问了核心对象；改走 bridge.call/run，或在本测试写明白名单理由：\n"
        + "\n".join(violations)
    )
