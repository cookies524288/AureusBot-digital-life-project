"""离线核对锁定 Python 依赖的许可证声明与随包证据。"""

import argparse
import csv
import hashlib
import importlib.metadata as metadata
import io
import json
import re
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from typing import Any

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
_KNOWN_UPSTREAM = {
    ("jieba", "0.42.1"),
    ("tokenizers", "0.23.3"),
    ("streamlit", "1.67.0"),
}
_EVIDENCE_NAME = re.compile(r"(?:license|licence|copying|notice|copyright)", re.I)


def _export(*, all_extras: bool) -> dict[str, str]:
    command = [
        "uv",
        "export",
        "--offline",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "--no-hashes",
        "--no-annotate",
        "--no-header",
    ]
    if all_extras:
        command.append("--all-extras")
    result = subprocess.run(command, cwd=ROOT, encoding="utf-8", stdout=subprocess.PIPE, check=True)
    requirements: dict[str, str] = {}
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        requirement = Requirement(line)
        if requirement.marker is not None and not requirement.marker.evaluate():
            continue
        name = canonicalize_name(requirement.name)
        pins = list(requirement.specifier)
        if len(pins) != 1 or pins[0].operator != "==" or "*" in pins[0].version:
            raise ValueError(f"依赖未锁定：{line}")
        version = pins[0].version
        if requirements.setdefault(name, version) != version:
            raise ValueError(f"锁定版本冲突：{name}")
    if not requirements:
        raise ValueError("锁文件未导出运行依赖")
    return requirements


def _license(dist: metadata.Distribution) -> str:
    fields = dist.metadata
    for key in ("License-Expression", "License"):
        value = fields.get(key, "").strip()
        if value and value.upper() != "UNKNOWN":
            return value
    classifiers = [
        item.removeprefix("License :: ").strip()
        for item in fields.get_all("Classifier", [])
        if item.startswith("License :: ") and item.removeprefix("License :: ").strip()
    ]
    if classifiers:
        return "; ".join(classifiers)
    raise ValueError(f"缺少许可证声明：{dist.metadata['Name']}=={dist.version}")


def _evidence(dist: metadata.Distribution, name: str, version: str) -> list[dict[str, str]]:
    evidence: list[dict[str, str]] = []
    root = Path(str(dist.locate_file(""))).resolve(strict=True)
    record = dist.read_text("RECORD")
    if not record or not record.strip():
        raise ValueError(f"缺少安装记录：{name}")
    for row in csv.reader(io.StringIO(record), strict=True):
        if len(row) != 3 or not row[0]:
            raise ValueError(f"安装记录格式错误：{name}")
        relative = PureWindowsPath(row[0])
        if not _EVIDENCE_NAME.search(relative.name):
            continue
        if relative.anchor or ".." in relative.parts or ":" in row[0]:
            raise ValueError(f"许可证证据越界：{name}/{relative}")
        if not any(part.endswith(".dist-info") for part in relative.parts):
            continue
        folder = relative.parts[0]
        package, _, installed = folder.removesuffix(".dist-info").rpartition("-")
        if (
            not folder.endswith(".dist-info")
            or canonicalize_name(package) != name
            or installed != version
        ):
            raise ValueError(f"许可证证据目录不属于本包：{name}/{relative}")
        directory = root / folder
        path = root.joinpath(*relative.parts)
        resolved = path.resolve()
        if directory.resolve() != directory or not resolved.is_relative_to(directory):
            raise ValueError(f"许可证证据越界：{name}/{relative}")
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"许可证证据不是普通文件：{name}/{relative}")
        data = path.read_bytes()
        if not data.strip():
            raise ValueError(f"许可证证据为空：{name}/{relative}")
        evidence.append(
            {
                "path": relative.as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return sorted(evidence, key=lambda value: value["path"])


def inspect() -> dict[str, Any]:
    """核对默认与全部可选运行依赖，并返回稳定报告。"""
    default = _export(all_extras=False)
    expanded = _export(all_extras=True)
    for name, version in default.items():
        if expanded.get(name) != version:
            raise ValueError(f"扩展清单未覆盖默认锁定版本：{name}=={version}")
    entries: list[dict[str, Any]] = []
    for name, version in sorted(expanded.items()):
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError as error:
            raise ValueError(f"缺少安装包：{name}=={version}") from error
        if canonicalize_name(dist.metadata["Name"]) != name or dist.version != version:
            raise ValueError(f"安装包与锁定版本不匹配：{name}=={version} ({dist.version})")
        declaration = _license(dist)
        evidence = _evidence(dist, name, version)
        if not evidence and (name, version) not in _KNOWN_UPSTREAM:
            raise ValueError(f"缺少随包许可证证据：{name}=={version}")
        entries.append(
            {
                "name": name,
                "version": version,
                "scope": "default" if name in default else "all-extras",
                "license": declaration,
                "evidence": evidence,
                "upstream_evidence_required": not evidence,
            }
        )
    return {"format": 1, "python": sys.version.split()[0], "packages": entries}


def main() -> int:
    """运行许可证据核对命令。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="将稳定 JSON 写到标准输出")
    args = parser.parse_args()
    try:
        report = inspect()
    except (OSError, subprocess.SubprocessError, ValueError, csv.Error) as error:
        print(f"[python-notices] {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True))
    else:
        print(f"[python-notices] 已核对 {len(report['packages'])} 个锁定依赖。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
