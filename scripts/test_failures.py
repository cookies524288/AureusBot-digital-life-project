"""只读 pytest 基线：传一个文件列出失败簇，传旧、新两个文件对比；--json 输出 JSON。"""

import argparse
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

_NODE = re.compile(r"(?:[A-Za-z]:)?[^:\n]+\.py::[\w.-]+(?:::[\w.-]+)*(?:\[.*\])?")
_HEADING = re.compile(r"_+ (.+?) _+")
_FRAME = re.compile(r"((?:[A-Za-z]:)?[^:\n]+\.py):(\d+): (.+)")
_EXCEPTION = re.compile(r"(?:\w+\.)*([A-Z]\w*)(?=:|$)")
_TOTAL = re.compile(
    r"(?:\d+ (?:failed|passed|skipped|deselected|xfailed|xpassed|errors?|warnings?)"
    r"(?:, )?)+ in [\d.]+s(?: \([\d:]+\))?|no tests ran in [\d.]+s"
)
_UNKNOWN = "未知"


@dataclass
class Baseline:
    """一个输入里有证据的失败 ID、异常/帧，以及 ID 集合是否完整。"""

    failures: dict[str, tuple[str, str]]
    complete: bool

    def groups(self) -> dict[str, dict[str, list[str]]]:
        """分别按文件、异常和最内层帧分组，未报告的维度单列。"""
        groups: dict[str, dict[str, list[str]]] = {
            key: defaultdict(list) for key in ("file", "exception", "frame")
        }
        for node, (exception, frame) in sorted(self.failures.items()):
            groups["file"][node.split("::", 1)[0]].append(node)
            groups["exception"][exception].append(node)
            groups["frame"][frame].append(node)
        return groups


def _node(text: str) -> str | None:
    if _NODE.fullmatch(text) and not text.endswith(("...", "…")):
        path, suffix = text.split("::", 1)
        return path.replace("\\", "/") + "::" + suffix
    return None


def _summary(line: str) -> tuple[str | None, str]:
    text = line.removeprefix("FAILED ")
    for sep in re.finditer(" - ", text):
        node = _node(text[: sep.start()])
        if node:
            error = _EXCEPTION.match(text[sep.end() :])
            return node, error[1] if error else _UNKNOWN
    return _node(text), _UNKNOWN


def parse(text: str) -> Baseline:
    """解析 pytest 标准输出或每行一个 ID 的清单；不以进度符号推断 ID。"""
    lines = re.sub(r"\x1b\[[\d;]*m", "", text).splitlines()
    nonempty = [line.strip() for line in lines if line.strip()]
    if (
        nonempty
        and all(".py::" in line for line in nonempty)
        and not any(line.startswith("FAILED ") for line in nonempty)
    ):
        nodes = [_node(line) for line in nonempty]
        return Baseline({node: (_UNKNOWN, _UNKNOWN) for node in nodes if node}, all(nodes))

    summaries: dict[str, str] = {}
    details: dict[str, list[tuple[str, str, set[str]]]] = defaultdict(list)
    title, frame, exception = "", _UNKNOWN, _UNKNOWN
    paths: set[str] = set()
    section = ""
    total = None
    malformed = False

    def finish_trace() -> None:
        if title:
            details[title].append((exception, frame, paths.copy()))

    for line in lines:
        banner = line.strip("= ")
        heading = _HEADING.fullmatch(line)
        if section != "FAILURES" and _TOTAL.fullmatch(banner):
            count = re.search(r"(\d+) failed", banner)
            total = int(count[1]) if count else 0
        elif line.startswith("===") and banner:
            finish_trace()
            section, title = banner, ""
        elif section == "FAILURES" and heading:
            finish_trace()
            title, frame, exception, paths = heading[1], _UNKNOWN, _UNKNOWN, set()
        elif title and line.startswith("---") and "Captured" in line:
            finish_trace()
            title = ""
        elif title and (match := _FRAME.fullmatch(line)):
            path = match[1].replace("\\", "/")
            paths.add(path)
            frame = f"{path}:{match[2]}"
            if error := _EXCEPTION.match(match[3]):
                exception = error[1]
        elif title and line.startswith("E   "):
            message = line[1:].lstrip()
            if error := _EXCEPTION.match(message):
                exception = error[1]
            elif message.startswith("assert "):
                exception = "AssertionError"
        elif line.startswith("FAILED ") and section in ("", "short test summary info"):
            node, error_name = _summary(line)
            if node:
                summaries[node] = error_name
            else:
                malformed = True
    finish_trace()

    failures = {}
    name_counts = Counter(node.split("::", 1)[1] for node in summaries)
    for node, error_name in summaries.items():
        path, name = node.split("::", 1)
        test, bracket, params = name.partition("[")
        name = test.replace("::", ".") + bracket + params
        matches = details.get(name, [])
        if len(matches) > 1 or name_counts[node.split("::", 1)[1]] > 1:
            matches = [item for item in matches if path in item[2]]
        exception, frame = matches[0][:2] if len(matches) == 1 else (_UNKNOWN, _UNKNOWN)
        failures[node] = (error_name if error_name != _UNKNOWN else exception, frame)
    return Baseline(failures, not malformed and total == len(failures))


def compare(old: Baseline, new: Baseline) -> dict[str, list[str] | None]:
    """仅在被比较的一侧完整时断言 ID 不在其中。"""
    before, after = old.failures.keys(), new.failures.keys()
    return {
        "added": sorted(after - before) if old.complete else None,
        "gone": sorted(before - after) if new.complete else None,
        "remaining": sorted(before & after),
    }


def _read(path: Path) -> Baseline:
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return parse(data.decode(encoding))


def main() -> None:
    """读取显式命名的一个或两个文件，报告到标准输出。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("current", type=Path, nargs="?")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        baseline = _read(args.baseline)
        current = _read(args.current) if args.current else baseline
    except (OSError, UnicodeError) as error:
        parser.exit(2, f"无法读取测试输出：{error}\n")
    groups = current.groups()
    diff = compare(baseline, current) if args.current else None
    if args.json:
        report = {
            "complete": current.complete,
            "ids": sorted(current.failures),
            "groups": groups,
            "comparison": diff,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    status = "完整" if current.complete else "未证实完整"
    print(f"已观察 {len(current.failures)} 个失败 ID；清单{status}")
    for key, group in groups.items():
        print(f"[{key}]")
        for label, nodes in group.items():
            print(f"  {label} ({len(nodes)})")
            for node in nodes:
                print(f"    {node}")
    if diff:
        for label, nodes in diff.items():
            result = "无法从不完整输入判断" if nodes is None else ", ".join(nodes) or "无"
            print(f"[{label}]", result)


if __name__ == "__main__":
    main()
