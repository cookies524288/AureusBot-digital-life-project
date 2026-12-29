"""文档卫生与 AST 结构门禁的阈值和棘轮测试。"""

import ast
from pathlib import Path

import pytest

from scripts.check import build_checks
from scripts.check_backend_guardrails import THRESHOLDS, Measurement, check, main, scan, snapshot
from scripts.check_docs_hygiene import check_docs_hygiene


def _thought_initializer(tree: ast.Module) -> ast.expr | None:
    for owner in tree.body:
        if not isinstance(owner, ast.ClassDef) or owner.name != "Heartbeat":
            continue
        for method in owner.body:
            if not isinstance(method, ast.FunctionDef) or method.name != "__init__":
                continue
            for statement in method.body:
                match statement:
                    case (
                        ast.AnnAssign(target=target, value=ast.Constant(value=None))
                        | ast.Assign(targets=[target], value=ast.Constant(value=None))
                    ):
                        if ast.unparse(target) == "self._thought":
                            return target
    return None


def _thought_slot_errors(path: str, source: str) -> list[str]:
    if path == "aureus/heartbeat/thought_slot.py":
        return []
    tree = ast.parse(source, filename=path)
    initializer = _thought_initializer(tree) if path == "aureus/heartbeat/main_loop.py" else None
    errors = []
    for node in ast.walk(tree):
        match node:
            case ast.Attribute(attr="_thought", ctx=ast.Store() | ast.Del()):
                if node is not initializer:
                    errors.append((node.lineno, "直接写入或删除 _thought"))
            case ast.Call(func=ast.Name(id="_Thought") | ast.Attribute(attr="_Thought")):
                errors.append((node.lineno, "直接构造 _Thought"))
    return [f"{path}:{line} {reason}" for line, reason in sorted(errors)]


def test_thought_slot_guard_examples() -> None:
    path = "aureus/heartbeat/main_loop.py"
    source = """class Heartbeat:
    def __init__(self):
        self._thought: _Thought | None = None
        other._thought = None
    def update(self):
        _thought = self._thought
        task = asyncio.create_task(work())
        self._thought = _Thought(task)
        del self._thought
        return module._Thought(task)
"""
    assert _thought_slot_errors(path, source) == [
        f"{path}:4 直接写入或删除 _thought",
        f"{path}:8 直接写入或删除 _thought",
        f"{path}:8 直接构造 _Thought",
        f"{path}:9 直接写入或删除 _thought",
        f"{path}:10 直接构造 _Thought",
    ]
    assert _thought_slot_errors("aureus/heartbeat/thought_slot.py", source) == []


def test_thought_slot_only_allows_one_heartbeat_initializer() -> None:
    path = "aureus/heartbeat/main_loop.py"
    source = """class Heartbeat:
    def __init__(self):
        self._thought = None
        self._thought = None
    def reset(self):
        self._thought = None
"""
    assert _thought_slot_errors(path, source) == [
        f"{path}:4 直接写入或删除 _thought",
        f"{path}:6 直接写入或删除 _thought",
    ]
    other = "aureus/heartbeat/other.py"
    assert _thought_slot_errors(other, source)[0] == f"{other}:3 直接写入或删除 _thought"


def test_only_thought_slot_owns_thought_tasks() -> None:
    root = Path(__file__).resolve().parents[1]
    errors = []
    for path in sorted((root / "aureus").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if "_thought" in source or "_Thought" in source:
            errors.extend(_thought_slot_errors(path.relative_to(root).as_posix(), source))
    assert not errors, "\n".join(errors)


def _valid_docs(root: Path) -> None:
    docs = root / "docs"
    docs.mkdir(parents=True)
    (docs / "08-roadmap.md").write_text("阶段 | 状态\n", encoding="utf-8")
    (docs / "10-decisions.md").write_bytes(b"\r\n")


def test_document_guardrails_find_handoff_roadmap_and_decision_line_violations(
    tmp_path: Path,
) -> None:
    _valid_docs(tmp_path)
    docs = tmp_path / "docs"
    (docs / "handoff.md").write_text("\n" * 121, encoding="utf-8")
    (docs / "08-roadmap.md").write_text("2026-12-05 收尾记录\n", encoding="utf-8")
    (docs / "10-decisions.md").write_bytes(b"one\ntwo\r\n")
    errors = check_docs_hygiene(tmp_path)
    assert len(errors) == 3
    assert any("handoff.md" in error for error in errors)
    assert any("08-roadmap.md:1" in error for error in errors)
    assert any("非 CRLF" in error for error in errors)


def test_document_guardrails_accept_public_checkout_and_optional_handoff(tmp_path: Path) -> None:
    _valid_docs(tmp_path)
    assert check_docs_hygiene(tmp_path) == []
    (tmp_path / "docs/handoff.md").write_text("当前状态\n", encoding="utf-8")
    assert check_docs_hygiene(tmp_path) == []


def test_document_guardrails_require_public_policies(tmp_path: Path) -> None:
    assert check_docs_hygiene(tmp_path) == [
        "缺少 docs/08-roadmap.md。",
        "缺少 docs/10-decisions.md。",
    ]


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_backend_guardrails_enforce_file_class_and_function_limits(
    tmp_path: Path, offset: int
) -> None:
    source = tmp_path / "aureus"
    source.mkdir()
    lines = source / "large.py"
    lines.write_text("\n" * (899 + offset) + "pass", encoding="utf-8")
    methods = "\n".join(f"    def method_{index}(self): pass" for index in range(40 + offset))
    params = ", ".join(f"value_{index}" for index in range(12 + offset))
    target = source / "structure.py"
    target.write_text(f"class Large:\n{methods}\ndef too_wide({params}): pass\n", encoding="utf-8")
    baseline = {"thresholds": THRESHOLDS, "files": {}, "classes": {}, "functions": {}}
    errors, _ = check(scan(tmp_path), baseline)
    if offset <= 0:
        assert errors == []
        return
    assert len(errors) == 3
    assert any("max_file_lines=901" in error for error in errors)
    assert any("Large max_class_methods=41" in error for error in errors)
    assert any("too_wide max_func_args=13" in error for error in errors)


def test_backend_guardrails_ratcheting_allows_reduction_and_rejects_growth(tmp_path: Path) -> None:
    source = tmp_path / "aureus"
    source.mkdir()
    file_path = source / "large.py"
    file_path.write_text("\n" * 950, encoding="utf-8")
    previous = Measurement("files", "aureus/large.py", 1, "", 1000)
    baseline = snapshot([previous])
    errors, reductions = check(scan(tmp_path), baseline)
    assert errors == []
    assert reductions

    file_path.write_text("\n" * 1001, encoding="utf-8")
    errors, _ = check(scan(tmp_path), baseline)
    assert len(errors) == 1
    assert "max_file_lines=1001 超过上限/基线 1000" in errors[0]

    file_path.write_text("\n" * 900, encoding="utf-8")
    errors, reductions = check(scan(tmp_path), baseline)
    assert not errors
    assert len(reductions) == 1 and "可删除基线项" in reductions[0]


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_backend_argument_counts_handle_receivers_and_nested_scopes(
    tmp_path: Path, offset: int
) -> None:
    source = tmp_path / "aureus"
    source.mkdir()
    params = ", ".join(f"value_{index}" for index in range(11 + offset))
    (source / "methods.py").write_text(
        f"""class Example:
    def instance(self, /, {params}, *args, keyword, **kwargs): pass
    @classmethod
    async def constructor(cls, /, {params}, *, keyword): pass
    @staticmethod
    def static(self, /, {params}, *, keyword): pass
    def parent(self):
        def local(self, /, {params}, *, keyword): pass
""",
        encoding="utf-8",
    )
    expected = {}
    if offset >= 0:
        expected["aureus/methods.py::Example.static"] = 13 + offset
        expected["aureus/methods.py::Example.parent.local"] = 13 + offset
    if offset > 0:
        expected["aureus/methods.py::Example.instance"] = 13
        expected["aureus/methods.py::Example.constructor"] = 13
    assert snapshot(scan(tmp_path))["functions"] == expected


def test_binding_report_resolves_only_cross_module_functions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    package = tmp_path / "aureus" / "sample"
    package.mkdir(parents=True)
    (package / "operations.py").write_text(
        """LIMIT = 1
def run(self): pass
async def create(cls): pass
class Descriptor:
    def __get__(self, instance, owner): pass
descriptor = Descriptor()
def replaced(): pass
replaced = property(replaced)
@property
def decorated(): pass
raise AssertionError('Production code must never execute during review')
""",
        encoding="utf-8",
    )
    (package / "host.py").write_text(
        """from . import operations as ops
from .operations import create as factory, LIMIT
import aureus.sample.operations as imported
import aureus.sample.operations
alias = ops.run
def local(self): pass
class Host:
    run = ops.run
    _compat = run
    build = classmethod(factory)
    start: object = staticmethod(imported.run)
    answer = ops.LIMIT
    limit = LIMIT
    descriptor = ops.descriptor
    property_value = property(ops.run)
    imported_property = ops.decorated
    replaced = ops.replaced
    local_alias = local
    missing = ops.unknown
    factory = 7
    shadowed = factory
    @staticmethod
    def direct():
        assignment = ops.run
        def nested(): pass
    class Child:
        execute = alias
        another = aureus.sample.operations.run
        @classmethod
        async def own(cls): pass
def make(ops, *alias, **imported):
    class Inner:
        shadowed = ops.run
        positional = alias
        keyword = imported.run
        first = second = factory
""",
        encoding="utf-8",
    )
    arguments = ["--root", str(tmp_path), "--baseline", str(tmp_path / "baseline.json")]
    assert main([*arguments, "--update-baseline"]) == 0
    assert main([*arguments, "--report-bindings"]) == 0
    output = capsys.readouterr().out
    assert "Host direct_methods=1 bound_functions=4 public_bindings=3" in output
    assert "Host.Child direct_methods=1 bound_functions=2 public_bindings=2" in output
    assert "make.Inner direct_methods=0 bound_functions=2 public_bindings=2" in output
    assert "[backend-bindings] total=8" in output
    run = "aureus/sample/operations.py:2 aureus.sample.operations.run"
    create = "aureus/sample/operations.py:3 aureus.sample.operations.create"
    assert f"aureus/sample/host.py:8 Host.run [method] <- {run}" in output
    assert f"Host._compat [method] <- {run}" in output
    assert f"Host.build [classmethod] <- {create}" in output
    assert f"Host.start [staticmethod] <- {run}" in output
    assert f"Host.Child.execute [method] <- {run}" in output
    assert f"Host.Child.another [method] <- {run}" in output
    assert f"make.Inner.first [method] <- {create}" in output
    assert f"make.Inner.second [method] <- {create}" in output


def test_binding_report_follows_explicit_reexports_and_stops_at_cycles(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "aureus"
    source.mkdir()
    (source / "operations.py").write_text(
        "def execute(self): pass\nlegacy = execute\n", encoding="utf-8"
    )
    (source / "__init__.py").write_text(
        "from .operations import legacy as exported\nfrom .other import loop\n", encoding="utf-8"
    )
    (source / "other.py").write_text("from . import loop\n", encoding="utf-8")
    (source / "owner.py").write_text(
        "from aureus import exported, loop\nclass Owner:\n    run = exported\n    cycle = loop\n",
        encoding="utf-8",
    )
    arguments = ["--root", str(tmp_path), "--baseline", str(tmp_path / "baseline.json")]
    assert main([*arguments, "--update-baseline", "--report-bindings"]) == 0
    output = capsys.readouterr().out
    assert "Owner.run [method] <- aureus/operations.py:1 aureus.operations.execute" in output
    assert "[backend-bindings] total=1" in output


def test_new_binding_is_visible_only_on_request_and_does_not_consume_direct_method_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "aureus"
    source.mkdir()
    (source / "work.py").write_text("def perform(self): pass", encoding="utf-8")
    owner = source / "owner.py"
    methods = "\n".join(f"    def method_{index}(self): pass" for index in range(40))
    initial = f"from aureus import work\nclass Owner:\n{methods}\n"
    owner.write_text(initial, encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    arguments = ["--root", str(tmp_path), "--baseline", str(baseline)]
    review = [*arguments, "--report-bindings"]
    assert main([*arguments, "--update-baseline"]) == 0
    original = baseline.read_bytes()
    assert main(review) == 0
    assert "[backend-bindings] total=0" in capsys.readouterr().out

    changed = initial + "    delegated = work.perform\n"
    owner.write_text(changed, encoding="utf-8")
    assert scan(tmp_path) == []
    assert main(arguments) == 0
    assert capsys.readouterr().out == "[backend-guardrails] 后端结构检查通过。\n"
    assert main(review) == 0
    output = capsys.readouterr().out
    assert "Owner direct_methods=40 bound_functions=1 public_bindings=1" in output
    assert "Owner.delegated [method] <- aureus/work.py:1 aureus.work.perform" in output
    assert main([*review, "--update-baseline"]) == 0
    assert baseline.read_bytes() == original

    owner.write_text(changed + "    def extra(self): pass\n", encoding="utf-8")
    assert main(arguments) == 1
    error = capsys.readouterr().err
    assert "Owner max_class_methods=41" in error
    assert main(review) == 1
    assert capsys.readouterr().err == error
    assert baseline.read_bytes() == original


def test_backend_cli_excludes_test_files_and_only_refreshes_explicitly(tmp_path: Path) -> None:
    source = tmp_path / "aureus"
    source.mkdir()
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "large.py").write_text("\n" * 990, encoding="utf-8")
    migrations = tmp_path / "migrations" / "versions"
    migrations.mkdir(parents=True)
    (migrations / "0001_initial.py").write_text("\n" * 990, encoding="utf-8")
    module = source / "legacy.py"
    module.write_text("\n" * 950, encoding="utf-8")
    baseline = tmp_path / "guardrails.json"
    arguments = ["--root", str(tmp_path), "--baseline", str(baseline)]
    assert main(arguments) == 1
    assert main([*arguments, "--update-baseline"]) == 0
    assert main(arguments) == 0
    original = baseline.read_bytes()
    assert b'"aureus/legacy.py": 950' in original
    assert b"tests/large.py" not in original
    assert b"migrations/versions" not in original
    module.write_text("\n" * 951, encoding="utf-8")
    assert main(arguments) == 1
    assert baseline.read_bytes() == original


def test_check_runs_static_document_and_backend_gates_before_tooling() -> None:
    for suite in ("daily", "all"):
        names = [name for name, _command in build_checks(suite)]
        assert names[:2] == [
            "文档卫生（check_docs_hygiene）",
            "后端结构门禁（check_backend_guardrails）",
        ]
