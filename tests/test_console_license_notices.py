"""控制台第三方通知以本地锁定依赖为唯一来源。"""

import json
import sys
from pathlib import Path

import pytest

from scripts import console_notices

_PACKAGE = {"version": "1.2.3", "license": "MIT"}
_TEXT = "Copyright A\nCopyright B\n\nFull license text.\n"


def _lock(source: Path, packages: dict[str, object], version: int = 3) -> None:
    data = {"lockfileVersion": version, "packages": {"": {}, **packages}}
    (source / "package-lock.json").write_text(json.dumps(data), encoding="utf-8")


def _install(source: Path, key: str, text: str = _TEXT, **fields: str) -> Path:
    package = source / key
    package.mkdir(parents=True)
    metadata = {"name": key.split("node_modules/")[-1], **_PACKAGE, **fields}
    (package / "package.json").write_text(json.dumps(metadata), encoding="utf-8")
    (package / "LICENSE").write_text(text, encoding="utf-8")
    return package


def test_sorted_grouped_runtime_licenses_only(tmp_path: Path) -> None:
    nested = "node_modules/lib/node_modules/@scope/sub"
    packages: dict[str, object] = {
        "node_modules/tool": {"dev": True},
        "node_modules/lib": _PACKAGE,
        "node_modules/free": {**_PACKAGE, "license": "Unlicense"},
        "node_modules/slug": {**_PACKAGE, "license": "ISC"},
        nested: _PACKAGE,
    }
    _lock(tmp_path, packages)
    _install(tmp_path, "node_modules/lib")
    _install(tmp_path, nested)
    _install(tmp_path, "node_modules/free", "Other text", license="Unlicense")
    _install(tmp_path, "node_modules/slug", "ISC text", license="ISC")
    result = console_notices.render_notices(tmp_path)
    assert result.endswith(
        f"@scope/sub@1.2.3 (MIT)\nlib@1.2.3 (MIT)\n\n{_TEXT}\n"
        "free@1.2.3 (Unlicense)\n\nOther text\n\n"
        "slug@1.2.3 (ISC)\n\nISC text\n"
    )
    assert result.count(_TEXT) == 1
    assert "tool" not in result
    _lock(tmp_path, dict(reversed(packages.items())))
    assert console_notices.render_notices(tmp_path) == result


def test_cli_read_only_unless_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "console-NOTICES.txt"
    _lock(tmp_path, {"node_modules/lib": _PACKAGE})
    package = _install(tmp_path, "node_modules/lib")
    monkeypatch.setattr(console_notices, "SOURCE", tmp_path)
    monkeypatch.setattr(console_notices, "OUTPUT", output)
    monkeypatch.setattr(sys, "argv", ["console_notices.py"])
    assert console_notices.main() == 1
    assert not output.exists()
    monkeypatch.setattr(sys, "argv", ["console_notices.py", "--write"])
    assert console_notices.main() == 0
    generated = output.read_bytes()
    assert _TEXT.encode() in generated
    monkeypatch.setattr(sys, "argv", ["console_notices.py"])
    assert console_notices.main() == 0
    (package / "LICENSE").write_text("Other copyright", encoding="utf-8")
    assert console_notices.main() == 1
    assert "通知不一致" in capsys.readouterr().err
    assert output.read_bytes() == generated


@pytest.mark.parametrize("field", ["name", "version", "license"])
def test_installed_package_must_match_lock(tmp_path: Path, field: str) -> None:
    _lock(tmp_path, {"node_modules/lib": _PACKAGE})
    _install(tmp_path, "node_modules/lib", **{field: "other"})
    with pytest.raises(ValueError, match=field):
        console_notices.render_notices(tmp_path)


def test_missing_package_and_license(tmp_path: Path) -> None:
    _lock(tmp_path, {"node_modules/lib": _PACKAGE})
    with pytest.raises(FileNotFoundError, match=r"package\.json"):
        console_notices.render_notices(tmp_path)
    package = _install(tmp_path, "node_modules/lib", " \n")
    with pytest.raises(ValueError, match="正文为空"):
        console_notices.render_notices(tmp_path)
    (package / "LICENSE").unlink()
    with pytest.raises(FileNotFoundError, match="LICENSE"):
        console_notices.render_notices(tmp_path)


def test_unreviewed_or_incomplete_lock(tmp_path: Path) -> None:
    _lock(tmp_path, {}, version=2)
    with pytest.raises(ValueError, match="v3"):
        console_notices.render_notices(tmp_path)
    _lock(tmp_path, {})
    with pytest.raises(ValueError, match="缺少运行依赖"):
        console_notices.render_notices(tmp_path)
    _lock(tmp_path, {"node_modules/lib": {**_PACKAGE, "license": "unknown"}})
    with pytest.raises(ValueError, match="尚未核实"):
        console_notices.render_notices(tmp_path)


@pytest.mark.parametrize(
    "key",
    [
        "node_modules/../outside",
        "node_modules/@scope/..",
        "node_modules/lib/other",
        "node_modules/lib/",
        r"node_modules\lib",
        "/node_modules/lib",
        "C:/node_modules/lib",
    ],
)
def test_reject_invalid_package_path(tmp_path: Path, key: str) -> None:
    _lock(tmp_path, {key: _PACKAGE})
    with pytest.raises(ValueError, match="安装路径"):
        console_notices.render_notices(tmp_path)


@pytest.mark.parametrize("component", ["node_modules", "package.json", "LICENSE", "out.txt"])
def test_reject_linked_inputs_and_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, component: str
) -> None:
    _lock(tmp_path, {"node_modules/lib": _PACKAGE})
    _install(tmp_path, "node_modules/lib")
    monkeypatch.setattr(Path, "is_junction", lambda path: path.name == component)
    with pytest.raises(ValueError, match="不接受链接"):
        console_notices.console_notices(tmp_path, tmp_path / "out.txt", write=True)
    assert not (tmp_path / "out.txt").exists()
