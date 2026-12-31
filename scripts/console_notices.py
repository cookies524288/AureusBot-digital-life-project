"""按 npm 锁文件离线核对或生成控制台运行依赖的第三方通知。"""

import argparse
import json
import re
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "frontend/aureus-console"
OUTPUT = ROOT / "aureus/web/static/console-NOTICES.txt"
_NAME = r"[a-z0-9](?:[a-z0-9._-]*[a-z0-9_-])?"
_MODULE = rf"(?:@{_NAME}/)?{_NAME}"
_PACKAGE = re.compile(rf"(?:node_modules/{_MODULE}/)*node_modules/({_MODULE})")
_LICENSES = ("ISC", "MIT", "Unlicense")
# vfile 6.0.4 的浏览器实现把 path-browserify 和 Node 的两段许可放在首个空行前。
_VFILE_HEADER_SHA256 = "2cbb7cb9e3e38859d045baffd4464d8b479729a9f1c755399e1d3e9d9e8b98e5"


def _ordinary(path: Path) -> None:
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"控制台通知不接受链接：{path}")


def _metadata(path: Path) -> dict[str, Any]:
    _ordinary(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"无效的 npm 元数据：{path}")
    return data


def _vfile_notice(directory: Path, version: str) -> str:
    if version != "6.0.4":
        raise ValueError(f"请重新核实 vfile {version} 浏览器实现的附带许可。")
    path = directory / "lib/minpath.browser.js"
    _ordinary(path.parent)
    _ordinary(path)
    header, separator, _ = path.read_text(encoding="utf-8").partition("\n\n")
    if not separator or sha256(header.encode("utf-8")).hexdigest() != _VFILE_HEADER_SHA256:
        raise ValueError("vfile 浏览器实现的附带许可缺失或变化。")
    return f"vfile/lib/minpath.browser.js\n\n{header}"


def _notice(source: Path, key: str, package: dict[str, Any]) -> tuple[str, str]:
    match = _PACKAGE.fullmatch(key)
    if not match or package.get("link"):
        raise ValueError(f"无效的 npm 安装路径：{key}")
    name = match[1]
    version = package.get("version")
    license_id = package.get("license")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9][0-9A-Za-z.+-]*", version):
        raise ValueError(f"无效的锁定版本：{name}")
    if license_id not in _LICENSES:
        raise ValueError(f"尚未核实的许可证：{name} ({license_id})")
    directory = source
    for part in key.split("/"):
        directory /= part
        _ordinary(directory)
    installed = _metadata(directory / "package.json")
    if installed.get("name") != name or package.get("name", name) != name:
        raise ValueError(f"安装包与锁文件的 name 不一致：{key}")
    for field in ("version", "license"):
        if installed.get(field) != package[field]:
            raise ValueError(f"安装包与锁文件的 {field} 不一致：{key}")
    # 按实际文件名匹配，保证大小写敏感与不敏感的文件系统选取同一份声明。
    licenses = [p for p in directory.iterdir() if p.name.lower() in {"license", "license.md"}]
    if not licenses:
        raise FileNotFoundError(f"未找到 LICENSE 或 license.md：{key}")
    if len(licenses) != 1:
        raise ValueError(f"存在多个许可证文件，请核实：{key}")
    path = licenses[0]
    _ordinary(path)
    text = path.read_text(encoding="utf-8").rstrip("\n")
    if not text.strip():
        raise ValueError(f"许可证正文为空：{key}")
    if name == "vfile":
        text += "\n\n" + _vfile_notice(directory, version)
    return f"{name}@{version} ({license_id})", text


def render_notices(source: Path) -> str:
    """读取锁定的非开发依赖，按实际许可证正文合并、排序。"""
    _ordinary(source)
    lock = _metadata(source / "package-lock.json")
    packages = lock.get("packages")
    if lock.get("lockfileVersion") != 3 or not isinstance(packages, dict):
        raise ValueError("需要 npm v3 锁文件和 packages 清单。")
    groups: dict[str, set[str]] = {}
    for key, package in packages.items():
        if not isinstance(package, dict):
            raise ValueError(f"无效的 npm 锁文件条目：{key}")
        if not key or package.get("dev") is True:
            continue
        label, text = _notice(source, key, package)
        groups.setdefault(text, set()).add(label)
    if not groups:
        raise ValueError("控制台锁文件缺少运行依赖。")
    sections = ["Aureus Console - Third-party notices (npm runtime dependencies)"]
    for labels, text in sorted((sorted(names), text) for text, names in groups.items()):
        sections.append("\n".join([*labels, "", text]))
    return "\n\n".join(sections) + "\n"


def console_notices(source: Path, output: Path, *, write: bool = False) -> None:
    """默认只比较随包通知，显式请求时才更新。"""
    expected = render_notices(source)
    _ordinary(output.parent)
    _ordinary(output)
    if write:
        output.write_text(expected, encoding="utf-8", newline="\n")
    elif output.read_text(encoding="utf-8") != expected:
        raise ValueError("控制台第三方通知不一致，核实后运行 scripts/console_notices.py --write。")


def main() -> int:
    """检查或生成当前控制台的第三方通知。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="写入随包通知")
    args = parser.parse_args()
    try:
        console_notices(SOURCE, OUTPUT, write=args.write)
    except (OSError, ValueError) as error:
        print(f"[console-notices] {error}", file=sys.stderr)
        return 1
    print(f"[console-notices] 已{'更新' if args.write else '核对'} {OUTPUT.name}。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
